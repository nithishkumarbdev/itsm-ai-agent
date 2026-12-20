"""Static checks of the AWS deployment files (infra/aws, deploy/aws, deploy.yml).

These read the files only. They cannot prove the stack can be created in a real AWS account (only
`aws cloudformation deploy` can), but they catch the mistakes that are catchable without one:
open inbound ports, missing encryption, over-broad IAM, a weak OIDC trust, undefined references,
services this project deliberately does not use, and unsafe shell scripts.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]

if not (ROOT / "infra" / "aws" / "itsm-stack.yaml").exists():
    pytest.skip("AWS files are not part of the test image; run these checks on the host", allow_module_level=True)

TEMPLATE_PATH = ROOT / "infra" / "aws" / "itsm-stack.yaml"
DEPLOY_WORKFLOW = ROOT / ".github" / "workflows" / "deploy.yml"
SCRIPTS = sorted((ROOT / "deploy" / "aws").glob("*.sh"))
PSEUDO = {"AWS::Region", "AWS::AccountId", "AWS::Partition", "AWS::StackName", "AWS::NoValue"}

ALLOWED_TYPES = {
    "AWS::EC2::VPC", "AWS::EC2::InternetGateway", "AWS::EC2::VPCGatewayAttachment", "AWS::EC2::Subnet",
    "AWS::EC2::RouteTable", "AWS::EC2::Route", "AWS::EC2::SubnetRouteTableAssociation",
    "AWS::EC2::SecurityGroup", "AWS::EC2::Volume", "AWS::EC2::VolumeAttachment", "AWS::EC2::Instance",
    "AWS::S3::Bucket", "AWS::S3::BucketPolicy", "AWS::ECR::Repository", "AWS::Logs::LogGroup",
    "AWS::IAM::Role", "AWS::IAM::InstanceProfile", "AWS::IAM::OIDCProvider", "AWS::DLM::LifecyclePolicy",
    "AWS::CloudWatch::Alarm", "AWS::Budgets::Budget",
}
# Resource-level permissions are not supported for these actions, so "*" is unavoidable.
STAR_RESOURCE_OK = {"ecr:GetAuthorizationToken", "ssm:GetCommandInvocation", "ssm:ListCommandInvocations"}


class CfnLoader(yaml.SafeLoader):
    """YAML loader that turns CloudFormation short tags (!Ref, !Sub, ...) and Compose's !reset into dicts."""


def _tag(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)
    if suffix == "GetAtt" and isinstance(value, str):
        value = value.split(".", 1)
    return {("Ref" if suffix == "Ref" else f"Fn::{suffix}"): value}


CfnLoader.add_multi_constructor("!", _tag)


def _load(path: Path) -> dict:
    return yaml.load(path.read_text(), Loader=CfnLoader)


@pytest.fixture(scope="module")
def template() -> dict:
    return _load(TEMPLATE_PATH)


@pytest.fixture(scope="module")
def resources(template) -> dict:
    return template["Resources"]


def _of_type(resources: dict, type_name: str) -> dict:
    return {k: v for k, v in resources.items() if v["Type"] == type_name}


def _walk(node):
    """Yield every value nested anywhere in a parsed template."""
    yield node
    if isinstance(node, dict):
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def _statements(resource: dict) -> list[dict]:
    out = []
    for policy in resource["Properties"].get("Policies", []):
        out.extend(policy["PolicyDocument"]["Statement"])
    return out


def _actions(statement: dict) -> list[str]:
    action = statement["Action"]
    return [action] if isinstance(action, str) else list(action)


# ------------------------------------------------------------------ scope: only what the project needs
def test_only_the_planned_resource_types_exist(resources):
    unexpected = {r["Type"] for r in resources.values()} - ALLOWED_TYPES
    assert not unexpected, f"unplanned resource types (cost and scope creep): {sorted(unexpected)}"


@pytest.mark.parametrize("forbidden", ["NatGateway", "EIP", "LoadBalancer", "RDS", "ECS", "EKS", "Lambda",
                                       "SNS", "SQS", "SecretsManager", "Route53", "ElastiCache", "ApiGateway"])
def test_no_unnecessary_or_expensive_services(resources, forbidden):
    assert not [r for r in resources.values() if forbidden in r["Type"]]


def test_no_hard_coded_region_or_account(template):
    text = TEMPLATE_PATH.read_text()
    assert not re.search(r"\b(?:us|eu|ap|sa|ca|me|af)-[a-z]+-\d\b", text), "use ${AWS::Region}"
    assert not re.search(r"\b\d{12}\b", text), "use ${AWS::AccountId}"
    for path in (ROOT / "app").rglob("*.py"):
        assert not re.search(r"\bap-south-\d\b", path.read_text()), path


# ------------------------------------------------------------------ network and instance hardening
def test_nothing_can_connect_in_and_outbound_is_https_only(resources):
    (group,) = _of_type(resources, "AWS::EC2::SecurityGroup").values()
    assert "SecurityGroupIngress" not in group["Properties"]
    egress = group["Properties"]["SecurityGroupEgress"]
    assert [(e["IpProtocol"], e["FromPort"], e["ToPort"]) for e in egress] == [("tcp", 443, 443)]
    assert not _of_type(resources, "AWS::EC2::SecurityGroupIngress")


def test_instance_is_hardened(resources):
    (instance,) = _of_type(resources, "AWS::EC2::Instance").values()
    props = instance["Properties"]
    assert props["MetadataOptions"]["HttpTokens"] == "required"
    assert props["MetadataOptions"]["HttpPutResponseHopLimit"] == 1
    assert all(m["Ebs"]["Encrypted"] is True for m in props["BlockDeviceMappings"])
    assert props["CreditSpecification"]["CPUCredits"] == "standard"
    assert "KeyName" not in props, "no SSH key pair: administration is through Session Manager only"
    assert "SecurityGroupIds" not in props and len(props["NetworkInterfaces"][0]["GroupSet"]) == 1


def test_user_data_never_reformats_an_existing_data_disk_and_verifies_downloads(resources):
    (instance,) = _of_type(resources, "AWS::EC2::Instance").values()
    script = instance["Properties"]["UserData"]["Fn::Base64"]["Fn::Sub"]
    assert "if ! blkid" in script and script.index("if ! blkid") < script.index("mkfs")
    assert "sha256sum -c" in script
    assert "nofail" in script  # a missing data disk must not wedge the boot


def test_data_survives_deletion_and_is_encrypted_and_snapshotted(resources, template):
    (volume,) = _of_type(resources, "AWS::EC2::Volume").values()
    assert volume["Properties"]["Encrypted"] is True and volume["DeletionPolicy"] == "Snapshot"
    assert {"Key": "Backup", "Value": "daily"} in volume["Properties"]["Tags"]
    (policy,) = _of_type(resources, "AWS::DLM::LifecyclePolicy").values()
    assert policy["Properties"]["PolicyDetails"]["TargetTags"] == [{"Key": "Backup", "Value": "daily"}]
    assert policy["Properties"]["PolicyDetails"]["Schedules"][0]["RetainRule"]["Count"] >= 7


def test_backup_bucket_is_private_encrypted_and_never_deleted_with_the_stack(resources):
    (bucket,) = _of_type(resources, "AWS::S3::Bucket").values()
    assert bucket["DeletionPolicy"] == "Retain" and bucket["UpdateReplacePolicy"] == "Retain"
    block = bucket["Properties"]["PublicAccessBlockConfiguration"]
    assert block == {"BlockPublicAcls": True, "BlockPublicPolicy": True, "IgnorePublicAcls": True, "RestrictPublicBuckets": True}
    assert bucket["Properties"]["BucketEncryption"]["ServerSideEncryptionConfiguration"][0]["ServerSideEncryptionByDefault"]["SSEAlgorithm"] == "AES256"
    prefixes = {r["Prefix"]: r["ExpirationInDays"] for r in bucket["Properties"]["LifecycleConfiguration"]["Rules"]}
    assert set(prefixes) == {"backups/", "releases/"}
    (bucket_policy,) = _of_type(resources, "AWS::S3::BucketPolicy").values()
    deny = bucket_policy["Properties"]["PolicyDocument"]["Statement"][0]
    assert deny["Effect"] == "Deny" and deny["Condition"]["Bool"]["aws:SecureTransport"] == "false"


def test_registries_are_immutable_scanned_and_pruned(resources):
    repos = _of_type(resources, "AWS::ECR::Repository")
    assert len(repos) == 2
    for repo in repos.values():
        assert repo["Properties"]["ImageTagMutability"] == "IMMUTABLE"
        assert repo["Properties"]["ImageScanningConfiguration"]["ScanOnPush"] is True
        assert "imageCountMoreThan" in repo["Properties"]["LifecyclePolicy"]["LifecyclePolicyText"]


def test_logs_have_bounded_retention(resources):
    groups = _of_type(resources, "AWS::Logs::LogGroup")
    assert len(groups) == 4
    assert all("RetentionInDays" in g["Properties"] for g in groups.values())


# ------------------------------------------------------------------ IAM
def test_iam_is_scoped(resources):
    for name, role in _of_type(resources, "AWS::IAM::Role").items():
        for arn in role["Properties"].get("ManagedPolicyArns", []):
            assert not re.search(r"Administrator|PowerUser|FullAccess", arn), f"{name}: {arn}"
        for statement in _statements(role):
            actions = _actions(statement)
            assert not any(a in ("*", "*:*") or a.endswith(":*") for a in actions), f"{name}: wildcard action"
            if statement["Resource"] == "*":
                assert set(actions) <= STAR_RESOURCE_OK, f"{name}: Resource * for {actions}"


def test_github_oidc_trust_is_pinned_to_one_repository_and_environment(resources, template):
    role = resources["DeployRole"]["Properties"]
    (statement,) = role["AssumeRolePolicyDocument"]["Statement"]
    assert statement["Action"] == "sts:AssumeRoleWithWebIdentity"
    condition = statement["Condition"]["StringEquals"]
    assert condition["token.actions.githubusercontent.com:aud"] == "sts.amazonaws.com"
    sub = condition["token.actions.githubusercontent.com:sub"]["Fn::Sub"]
    assert sub == "repo:${GitHubRepository}:environment:${GitHubEnvironment}" and "*" not in sub
    assert "StringLike" not in statement["Condition"]
    assert role["MaxSessionDuration"] <= 3600


def test_deploy_role_can_only_run_commands_on_this_instance(resources):
    statements = {s["Sid"]: s for s in _statements(resources["DeployRole"])}
    send = statements["RunCommandOnThisInstanceOnly"]
    assert send["Action"] == "ssm:SendCommand"
    assert any("AWS-RunShellScript" in json.dumps(r) for r in send["Resource"])
    # exactly this instance: a wildcard such as instance/* would let the role run commands on any instance
    assert {"Fn::Sub": "arn:${AWS::Partition}:ec2:${AWS::Region}:${AWS::AccountId}:instance/${Instance}"} in send["Resource"]
    assert not any("*" in json.dumps(r) for r in send["Resource"])
    assert statements["UploadReleaseBundles"]["Action"] == "s3:PutObject"
    assert "releases/*" in json.dumps(statements["UploadReleaseBundles"]["Resource"])


def test_instance_role_reads_only_its_own_parameters_and_no_account_wide_data(resources):
    statements = {s["Sid"]: s for s in _statements(resources["InstanceRole"])}
    assert json.dumps(statements["ReadOwnParameters"]["Resource"]).endswith("parameter/${ProjectName}/*\"}")
    assert "s3:DeleteObject" not in json.dumps(statements)


# ------------------------------------------------------------------ template integrity
def test_every_reference_resolves(template):
    declared = set(template["Parameters"]) | set(template["Resources"]) | PSEUDO
    for node in _walk(template):
        if isinstance(node, dict) and set(node) == {"Ref"}:
            assert node["Ref"] in declared, f"Ref to unknown {node['Ref']}"
        if isinstance(node, dict) and set(node) == {"Fn::GetAtt"}:
            assert node["Fn::GetAtt"][0] in template["Resources"]
        if isinstance(node, dict) and set(node) == {"Fn::Sub"}:
            text = node["Fn::Sub"]
            text = text if isinstance(text, str) else text[0]
            for variable in re.findall(r"\$\{([^}!]+)\}", text):
                assert variable.split(".")[0] in declared, f"Sub variable {variable} is undefined"


def test_parameters_hold_no_secrets_and_critical_ones_have_no_default(template):
    for name in template["Parameters"]:
        assert not re.search(r"PASSWORD|SECRET|TOKEN|KEY", name.upper().replace("AMIID", "")), name
    for name in ("GitHubRepository", "CreateGitHubOidcProvider", "AmiId"):
        assert "Default" not in template["Parameters"][name], f"{name} must be chosen explicitly"
    assert template["Parameters"]["InstanceType"]["Default"] in template["Parameters"]["InstanceType"]["AllowedValues"]


def test_outputs_give_what_the_pipeline_and_operator_need(template):
    assert {"InstanceId", "BackupBucketName", "DeployRoleArn", "BackendRepositoryUri", "FrontendRepositoryUri",
            "OpenDashboard"} <= set(template["Outputs"])


# ------------------------------------------------------------------ the compose override
def test_compose_override_matches_the_template_and_the_base_file():
    override = _load(ROOT / "deploy" / "aws" / "compose.aws.yaml")
    base = yaml.safe_load((ROOT / "compose.yaml").read_text())
    template = _load(TEMPLATE_PATH)
    assert set(override["services"]) == {"backend", "migrate", "frontend", "database", "n8n"} <= set(base["services"])
    for service in ("backend", "migrate", "frontend"):
        assert override["services"][service]["image"].startswith("${ECR_REGISTRY:?}/itsm-ai-agent/" + ("backend" if service == "migrate" else service))
        assert override["services"][service]["pull_policy"] == "always"
        assert override["services"][service]["build"] == {"Fn::reset": "null"}  # Compose `!reset null`: no build on the host
    default_project = template["Parameters"]["ProjectName"]["Default"]
    groups = {s: v["logging"]["options"]["awslogs-group"] for s, v in override["services"].items()}
    expected_group = {s: f"/{default_project}/{'backend' if s == 'migrate' else s}" for s in groups}  # the migration logs to the backend group
    assert groups == expected_group
    assert all(v["logging"]["driver"] == "awslogs" for v in override["services"].values())
    assert all("ports" not in v for v in override["services"].values()), "ports stay on 127.0.0.1 as in compose.yaml"
    devices = {name: v["driver_opts"]["device"] for name, v in override["volumes"].items()}
    assert devices == {"postgres_data": "/data/postgres", "n8n_data": "/data/n8n"}
    assert "n8n_data:/home/node/.n8n" in base["services"]["n8n"]["volumes"]


# ------------------------------------------------------------------ the deploy workflow
@pytest.fixture(scope="module")
def deploy() -> dict:
    return yaml.safe_load(DEPLOY_WORKFLOW.read_text())


def test_deploy_is_manual_gated_and_least_privileged(deploy):
    triggers = deploy.get("on") or deploy.get(True)
    assert set(triggers) == {"workflow_dispatch"}
    assert deploy["permissions"] == {"contents": "read"}
    job = deploy["jobs"]["deploy"]
    assert job["permissions"] == {"contents": "read", "id-token": "write"}
    assert job["environment"] == "aws-demo"
    assert "id-token" not in json.dumps(deploy["jobs"]["verify"]) and "permissions" not in deploy["jobs"]["verify"]
    assert deploy["concurrency"]["cancel-in-progress"] is False
    assert "refs/heads/main" in job["if"] and "refs/tags/v" in job["if"]
    assert job["needs"] == "verify" and deploy["jobs"]["verify"]["uses"] == "./.github/workflows/ci.yml"


def test_deploy_uses_oidc_and_no_stored_credentials(deploy):
    text = DEPLOY_WORKFLOW.read_text()
    assert not re.search(r"AWS_ACCESS_KEY|AWS_SECRET|aws-access-key|aws-secret", text)
    assert not re.search(r"\$\{\{\s*secrets\.", text)
    assert "pull_request" not in text
    steps = deploy["jobs"]["deploy"]["steps"]
    (login,) = [s for s in steps if str(s.get("uses", "")).startswith("aws-actions/")]
    assert re.fullmatch(r"aws-actions/configure-aws-credentials@[0-9a-f]{40}", login["uses"]), "pin to a full commit SHA"
    assert "vars.AWS_ROLE_ARN" in login["with"]["role-to-assume"]
    other = [s["uses"] for s in steps if "uses" in s and s is not login]
    assert all(u.startswith("actions/") for u in other)


def test_deploy_environment_name_matches_the_oidc_trust(deploy, template=None):
    template = _load(TEMPLATE_PATH)
    assert deploy["jobs"]["deploy"]["environment"] == template["Parameters"]["GitHubEnvironment"]["Default"]


def test_untrusted_input_is_never_interpolated_into_deploy_shell_code(deploy):
    unsafe = re.compile(r"\$\{\{[^}]*(github\.event|head_ref|ref_name|inputs\.|secrets\.|vars\.)[^}]*\}\}")
    for job in deploy["jobs"].values():
        for step in job.get("steps", []):
            assert not unsafe.search(step.get("run", "")), step.get("name")


def test_deploy_fails_unless_the_instance_reports_success(deploy):
    run = next(s["run"] for s in deploy["jobs"]["deploy"]["steps"] if "send-command" in s.get("run", ""))
    assert run.startswith("set -euo pipefail")
    assert '[ "$STATUS" = "Success" ] ||' in run and "exit 1" in run


def test_images_are_tagged_by_commit_and_never_latest():
    text = DEPLOY_WORKFLOW.read_text()
    assert 'RELEASE=sha-${GITHUB_SHA::12}' in text and ":latest" not in text


# ------------------------------------------------------------------ the shell scripts
@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_scripts_are_safe_bash(script):
    text = script.read_text()
    assert text.startswith("#!/usr/bin/env bash")
    assert "set -Eeuo pipefail" in text
    assert subprocess.run(["bash", "-n", str(script)], capture_output=True).returncode == 0
    assert not re.search(r"curl[^\n|]*\|\s*(sh|bash)", text), "never pipe a download into a shell"
    assert "down -v" not in text and "rm -rf /" not in text
    assert "--password" not in text or "--password-stdin" in text


def test_deploy_script_validates_its_input_and_other_scripts_hardcode_no_account_details():
    assert "^[A-Za-z0-9._-]{1,64}$" in (ROOT / "deploy" / "aws" / "deploy.sh").read_text()
    for script in SCRIPTS:
        assert not re.search(r"\b\d{12}\b|ap-south|amazonaws\.com", script.read_text().replace("ECR_REGISTRY", ""))


def test_aws_directories_stay_out_of_the_backend_image_build_context():
    lines = {line.strip() for line in (ROOT / ".dockerignore").read_text().splitlines()}
    assert {"infra/", "deploy/"} <= lines


def test_docs_document_every_secret_parameter_the_stack_needs():
    doc = (ROOT / "docs" / "aws-deployment.md").read_text()
    assert doc.startswith("# AWS deployment")
    for name in ("POSTGRES_PASSWORD", "N8N_ENCRYPTION_KEY"):
        assert f"/itsm-ai-agent/{name}" in doc
