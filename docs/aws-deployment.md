# AWS deployment

> **Status: prepared, not deployed.** Everything below is written and statically checked, but **nothing has been created in any AWS account**, no AWS identity has been verified, and no cost has been incurred. Provisioning waits for an explicit approval of the plan and the cost estimate.

```text
 your machine ──(AWS Systems Manager tunnel, TLS, IAM-authenticated)──┐
                                                                      ▼
   GitHub Actions ──OIDC──► deploy role ──► ECR images + S3 bundle ──► ┌──────────────────────── EC2 (private: no inbound port) ─┐
     (manual, approved)        │                  SSM Run Command ───► │ Docker Compose (the Phase 13 stack)                       │
                               │                                       │   dashboard · FastAPI · n8n · PostgreSQL                  │
   CloudWatch Logs ◄───────────┼───────────────────────────────────────│   data on a separate encrypted EBS disk (/data)           │
   S3 backups (nightly dump) ◄─┴───────────────────────────────────────│   secrets read from SSM Parameter Store at deploy time    │
                                                                       └───────────────────────────────────────────────────────────┘
```

**Why one EC2 instance with Docker Compose** (not ECS Fargate with RDS): the project is a small single-team workload that already runs as one Compose stack. Reusing that stack means no second way of running the application. ECS with an ALB, RDS and either a NAT gateway or public task addresses costs several times more for no benefit at this size (ALB about $17/month and one `db.t3.medium` about $72/month before any Fargate task, using the prices below). The price of the simple option is honest and stays visible: one host (no automatic failover beyond recovery of the same instance), and you own PostgreSQL patching, backups and restores. The upgrade path to RDS is a data move, not a redesign.

**Why there is no public URL.** The dashboard and API now require a sign-in (see [Security and privacy](security-and-privacy.md)), but the plan still has **no public endpoint**: HTTPS and a domain are not set up (the session cookie should be `Secure`, which needs TLS), the authentication code has not yet been run against a real database and browser, and there is no multi-factor sign-in or rate limiting beyond the account lock. The instance therefore has **no inbound rule at all** and no SSH key; you reach it through Session Manager port forwarding, where the browser talks to `http://localhost` and `SESSION_COOKIE_SECURE` stays `false`. Add HTTPS, a domain and a review of the sign-in before any public exposure. A consequence: external systems cannot call n8n webhooks, though n8n's outbound calls (Slack, backend) work.

**Region.** The configured region is unknown (no AWS CLI configuration was available when this was prepared). `ap-south-1` (Mumbai) is the proposal: it is the closest mature region to India and has every service used here. `ap-south-2` (Hyderabad) listed the same price as Mumbai for `t3.small` and `t3.xlarge` (I did not see `t3.medium` there). The region is a stack parameter, never written in application code.

## What gets created (`infra/aws/itsm-stack.yaml`, CloudFormation)

One VPC with one public subnet (free), one `t3.medium` instance with a public IPv4 address for **outbound** traffic only (the security group admits nothing inbound and allows outbound HTTPS only), an encrypted data volume with daily snapshots (7 kept), two ECR repositories (immutable tags, scan on push, last 10 images kept), one private encrypted S3 bucket, four CloudWatch log groups with bounded retention, three alarms, the instance role, the GitHub deploy role, and an optional monthly budget. It creates **no** load balancer, NAT gateway, RDS, ECS/EKS, Lambda, SNS/SQS, Secrets Manager, Route 53 or Elastic IP. CloudFormation was chosen over Terraform because its state lives in AWS: no state file to lose or leak, no state bucket to pay for, and `--no-execute-changeset` previews every change.

## Estimated monthly cost (Mumbai, on demand, 24/7, before tax)

| Item | Basis | Per month |
|---|---|---|
| EC2 `t3.medium` | $0.0448/hour x 730 | $32.70 |
| EBS gp3, 20 GB root + 20 GB data | $0.0912/GB-month x 40 | $3.65 |
| Public IPv4 address | $0.005/hour x 730 (AWS announcement) | $3.65 |
| Snapshots, S3 dumps, ECR, CloudWatch logs and alarms | small volumes; **assumed**, not priced individually | about $1 to $3 |
| **Total** | | **about $41 to $43** |

With `t3.small` ($0.0224/hour) the total is about $25 to $27, but 2 GB of memory is tight for PostgreSQL, n8n and the backend together. A stopped instance costs about $5 to $7 (the disks, snapshots and bucket; the auto-assigned public address is released). Not included: AI provider usage (OpenAI/Anthropic bill separately), taxes, and data transfer beyond the free allowance (outbound volume here is small). Sources: EC2 and EBS prices from third-party aggregators that agree with each other and with a Mumbai price list dated November 2026; the IPv4 price from AWS's own announcement. **These are estimates: confirm them in the AWS Pricing Calculator for your region before approving.** An AWS Budget (set `BudgetEmail`) emails you; it does not stop spending.

## One-time setup (after approval)

Run these yourself with an IAM user or role that can create the resources (never the root account).

```bash
# 1. The AMI id for your region (passed in explicitly so a stack update can never swap the instance)
aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 \
  --query Parameter.Value --output text

# 2. Preview, read the change set, then create. CreateGitHubOidcProvider is "false" if the account already has one.
aws cloudformation deploy --stack-name itsm-ai-agent --template-file infra/aws/itsm-stack.yaml \
  --capabilities CAPABILITY_IAM --no-execute-changeset --parameter-overrides \
  AmiId=ami-XXXX GitHubRepository=OWNER/itsm-ai-agent CreateGitHubOidcProvider=true BudgetEmail=you@example.com
# review it in the console, then run the same command without --no-execute-changeset

# 3. Secrets and settings, one SecureString each (values come from you; they are never in Git or the template)
aws ssm put-parameter --type SecureString --name /itsm-ai-agent/POSTGRES_PASSWORD    --value '<letters-and-digits>'
aws ssm put-parameter --type SecureString --name /itsm-ai-agent/N8N_ENCRYPTION_KEY   --value '<64 hex characters>'
aws ssm put-parameter --type SecureString --name /itsm-ai-agent/INTEGRATION_API_KEY  --value '<random secret>'
aws ssm put-parameter --type SecureString --name /itsm-ai-agent/LLM_API_KEY          --value '<provider key>'
aws ssm put-parameter --type SecureString --name /itsm-ai-agent/EMBEDDING_API_KEY    --value '<provider key>'
aws ssm put-parameter --type String       --name /itsm-ai-agent/LLM_MODEL            --value '<model>'
aws ssm put-parameter --type String       --name /itsm-ai-agent/EMBEDDING_MODEL      --value '<model>'
```

Back up `N8N_ENCRYPTION_KEY` somewhere safe: without it n8n cannot decrypt its saved credentials. In GitHub, create the environment **aws-demo** with required reviewers, and set the repository variables `AWS_REGION`, `AWS_ROLE_ARN`, `INSTANCE_ID`, `BACKUP_BUCKET` from the stack outputs. None of them is a secret, and no AWS access key is stored anywhere.

## Deploying, and reaching the application

**Actions -> Deploy (AWS) -> Run workflow** (from `main` or a `v*` tag). It runs the full CI, waits for the environment approval, assumes the deploy role through OIDC, builds and pushes `backend` and `frontend` images tagged `sha-<commit>` (existing tags are never overwritten), uploads the release bundle, and runs `deploy.sh` on the instance through Run Command. `deploy.sh` takes a database backup, reads the secrets, pulls, starts, and checks `/health`, the dashboard, n8n, and n8n's connection to the backend. If any step fails the previous release is started again and the job still **fails**. The first deployment then needs the knowledge base once:

```bash
aws ssm start-session --target <instance-id> --document-name AWS-StartPortForwardingSession \
  --parameters portNumber=3000,localPortNumber=3000      # also 8000 (API) and 5678 (n8n), one session each
# then in http://localhost:3000, and on the instance (aws ssm start-session --target <instance-id>):
sudo docker exec itsm-ai-agent-backend-1 python -m scripts.seed_knowledge
sudo docker exec itsm-ai-agent-backend-1 python -m scripts.index_knowledge     # calls the real embedding API
```

Keep the local ports 3000, 8000 and 5678: the dashboard is built to call `http://localhost:8000`, and the API allows the origin `http://localhost:3000`.

## Migrations

Migrations are explicit: `deploy.sh` backs the database up, then `docker compose up -d` runs the one-shot `migrate` service (`alembic upgrade head`) before the backend starts, so a failed migration stops the release and the previous one is restored with the database as the (transactional) migration left it, which is unchanged. **The schema is not rolled back with the application**: to undo a bad migration restore the backup taken before the deployment (see [Database and migrations](database-and-migrations.md)). The first deployment creates the schema; then create the first administrator through an SSM session: `sudo docker compose -p itsm-ai-agent run --rm backend python -m scripts.manage_users create --username YOU --role admin`.

## Logs, monitoring

CloudWatch log groups `/itsm-ai-agent/{backend,frontend,database,n8n}` (retention 30 days by default). Alarms: host hardware failure (the instance is automatically recovered), instance status failure, and low CPU credits. They notify nobody, because that would need SNS, which this plan avoids: look at them in the console, or add a notification later. There is no disk-space or application-health alarm (that needs the CloudWatch agent or a load balancer). The backend's own logging is sparse: only warnings and errors from application code, plus uvicorn's access log.

## Backups and restore

Two independent mechanisms: a nightly `pg_dump` (and one before every deployment) to the private S3 bucket (encrypted, kept 30 days, never deleted by a stack delete), and daily EBS snapshots of the whole data disk (7 kept; this also covers n8n). **A backup is not verified until restored.** On the instance, with the stack running:

```bash
sudo /opt/itsm/current/deploy/aws/restore-test.sh        # restores the newest dump into a scratch database, compares row counts, drops it
```

It never writes to the live database. The restore test has **not been run**, because nothing is deployed. Recovery limits: the logical dump loses up to a day of data; the disk snapshot is crash-consistent, not application-consistent.

## Rollback

```bash
sudo /opt/itsm/current/deploy/aws/rollback.sh            # redeploys the previous release (with a backup first)
```

This rolls the **application images** back only. It never touches the database, and a schema change is not undone by rolling back the application. Today schema changes are manual, so that decision stays with you.

## Stopping, deleting, and deleting data are three different things

| Goal | How | Data |
|---|---|---|
| Stop paying for compute | `aws ec2 stop-instances --instance-ids <id>` (start it again later) | kept |
| Remove the infrastructure | empty both ECR repositories, then `aws cloudformation delete-stack --stack-name itsm-ai-agent` | the data disk is **snapshotted first** and the S3 bucket is **retained** |
| Delete the data | delete those snapshots and the retained bucket by hand, deliberately | gone |

Anything that keeps billing after a stack delete is exactly what was kept on purpose: the final disk snapshot and the backup bucket.

## Limits

Single host, single availability zone, no automatic failover beyond instance recovery. No public HTTPS, no domain, no multi-factor sign-in. The template, scripts and workflow have been checked only by static tests and stub-based script tests (`tests/test_aws_config.py`, `tests/test_aws_deploy_script.py`), never against AWS: `cfn-lint`, `aws cloudformation validate-template`, Docker and the AWS CLI were not available when this was written. The Compose plugin release (`ComposeVersion`), `n8n` image tag and OIDC provider options are unverified against live AWS and Docker Hub. The deploy workflow's OIDC action is pinned to the commit SHA shown in GitHub's documentation, whose release has not been confirmed.
