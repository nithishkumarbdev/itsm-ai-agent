"""deploy/aws/deploy.sh control flow, run against stub `docker`, `aws` and `curl` commands.

This tests the SCRIPT'S LOGIC (never report a failed deployment as a success, restore the previous
release, refuse bad input). It does not talk to Docker or AWS, so it says nothing about whether the
real commands work on the instance.
"""

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEPLOY_SH = ROOT / "deploy" / "aws" / "deploy.sh"

if not DEPLOY_SH.exists() or shutil.which("bash") is None:
    pytest.skip("deploy scripts are not part of the test image (or bash is missing)", allow_module_level=True)

DOCKER = r"""#!/usr/bin/env bash
state="$STUB_STATE"
failing() { case " $STUB_FAIL_TAG " in *" $1 "*) return 0;; esac; return 1; }
args=" $* "
echo "docker $*" >> "$state/calls"
case "$args" in
  *" login "*) cat >/dev/null; exit 0 ;;
  *" compose "*" ps -q "*) echo "cid-${args##* }" | tr -d ' '; exit 0 ;;
  *" inspect "*) [ "$STUB_FAIL_VERB" = "unhealthy" ] && [ "$(cat "$state/running_tag" 2>/dev/null)" = "$STUB_FAIL_TAG" ] && { echo starting; exit 0; }; echo healthy; exit 0 ;;
  *" ps -q"*)
    case "$args" in
      *service=database*) [ -f "$state/db_running" ] && echo dbcontainer; exit 0 ;;
      *service=n8n*)      [ -f "$state/db_running" ] && echo n8ncontainer; exit 0 ;;
    esac; exit 0 ;;
  *" exec "*) [ "$STUB_FAIL_VERB" = "n8nexec" ] && failing "$(cat "$state/running_tag" 2>/dev/null)" && exit 1; exit 0 ;;
  *" compose "*)
    for verb in config pull up ps; do
      case "$args" in *" $verb "*)
        if [ "$STUB_FAIL_VERB" = "$verb" ] && failing "$IMAGE_TAG"; then echo "stub: $verb failed for $IMAGE_TAG" >&2; exit 1; fi
        if [ "$verb" = "up" ]; then touch "$state/db_running"; echo "$IMAGE_TAG" > "$state/running_tag"; echo "up $IMAGE_TAG" >> "$state/ups"; fi
        exit 0 ;;
      esac
    done ;;
esac
exit 0
"""

AWS = r"""#!/usr/bin/env bash
case "$*" in
  *"ssm get-parameters-by-path"*) printf '/itsm-ai-agent/POSTGRES_PASSWORD\ts3cretvalue\n/itsm-ai-agent/LLM_MODEL\tmodel-x\n' ;;
  *"ecr get-login-password"*) echo token ;;
esac
exit 0
"""

CURL = r"""#!/usr/bin/env bash
state="$STUB_STATE"
failing() { case " $STUB_FAIL_TAG " in *" $1 "*) return 0;; esac; return 1; }
for url in :8000/health :3000/ :5678/healthz; do
  case "$*" in *"$url"*)
    if [ "$STUB_FAIL_VERB" = "health$url" ] && failing "$(cat "$state/running_tag" 2>/dev/null)"; then exit 22; fi ;;
  esac
done
exit 0
"""

BACKUP = "#!/usr/bin/env bash\necho \"backup $1\" >> \"$STUB_STATE/calls\"\n[ \"$STUB_FAIL_VERB\" = backup ] && exit 1\nexit 0\n"


class Sandbox:
    def __init__(self, base: Path):
        self.base = base
        self.app = base / "app"
        self.state = base / "state"
        self.bin = base / "bin"
        for d in (self.app / "releases", self.state, self.bin):
            d.mkdir(parents=True)
        for name, body in (("docker", DOCKER), ("aws", AWS), ("curl", CURL)):
            path = self.bin / name
            path.write_text(body)
            path.chmod(path.stat().st_mode | stat.S_IEXEC)
        (base / "instance.env").write_text("PROJECT=itsm-ai-agent\nAWS_REGION=ap-south-1\nBACKUP_BUCKET=b\nECR_REGISTRY=r\n")

    def add_release(self, name: str) -> None:
        release = self.app / "releases" / name
        (release / "deploy" / "aws").mkdir(parents=True)
        (release / "compose.yaml").write_text("services: {}\n")
        shutil.copy(DEPLOY_SH, release / "deploy" / "aws" / "deploy.sh")
        backup = release / "deploy" / "aws" / "backup.sh"
        backup.write_text(BACKUP)
        backup.chmod(backup.stat().st_mode | stat.S_IEXEC)

    def deploy(self, release: str, fail_verb: str = "", fail_tag: str = "") -> subprocess.CompletedProcess:
        env = {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "ITSM_APP_DIR": str(self.app),
            "ITSM_INSTANCE_ENV": str(self.base / "instance.env"),
            "STUB_STATE": str(self.state),
            "STUB_FAIL_VERB": fail_verb,
            "STUB_FAIL_TAG": fail_tag,
            "ITSM_HEALTH_TRIES": "2",
            "ITSM_HEALTH_SLEEP": "0",
        }
        script = self.app / "releases" / release / "deploy" / "aws" / "deploy.sh" if (self.app / "releases" / release).exists() else DEPLOY_SH
        return subprocess.run(["bash", str(script), release], env=env, capture_output=True, text=True, timeout=60)

    def read(self, name: str) -> str:
        path = self.app / name
        return path.read_text().strip() if path.exists() else ""

    def ups(self) -> list[str]:
        path = self.state / "ups"
        return path.read_text().split("\n")[:-1] if path.exists() else []


@pytest.fixture()
def box(tmp_path):
    return Sandbox(tmp_path)


def _two_good_releases(box: Sandbox) -> None:
    box.add_release("r1")
    box.add_release("r2")
    assert box.deploy("r1").returncode == 0
    assert box.deploy("r2").returncode == 0


def test_a_first_deployment_succeeds_and_is_recorded(box):
    box.add_release("r1")
    result = box.deploy("r1")
    assert result.returncode == 0, result.stderr
    assert box.read("current-release") == "r1"
    assert (box.app / "current").is_symlink()
    assert "backup" not in (box.state / "calls").read_text()  # nothing to back up before the first deployment


def test_a_second_deployment_backs_up_first_and_remembers_the_previous_release(box):
    _two_good_releases(box)
    assert box.read("current-release") == "r2" and box.read("previous-release") == "r1"
    assert "backup pre-deploy" in (box.state / "calls").read_text()


@pytest.mark.parametrize(
    "fail_verb",
    ["config", "pull", "up", "unhealthy", "health:8000/health", "health:3000/", "health:5678/healthz", "n8nexec"],
)
def test_any_failing_step_fails_the_deployment_and_restores_the_previous_release(box, fail_verb):
    _two_good_releases(box)
    box.add_release("r3")
    result = box.deploy("r3", fail_verb=fail_verb, fail_tag="r3")
    assert result.returncode != 0, f"a failed '{fail_verb}' step was reported as success"
    assert box.read("current-release") == "r2", "a failed release must never become the current one"
    assert box.read("previous-release") == "r1"
    if fail_verb != "config":  # config fails before anything starts; the others had started r3
        assert box.ups()[-1] == "up r2", "the previous release should have been started again"


def test_a_failed_first_deployment_records_nothing(box):
    box.add_release("r1")
    result = box.deploy("r1", fail_verb="up", fail_tag="r1")
    assert result.returncode != 0
    assert box.read("current-release") == ""


def test_a_failed_backup_stops_the_deployment_before_anything_changes(box):
    _two_good_releases(box)
    box.add_release("r3")
    before = box.ups()
    result = box.deploy("r3", fail_verb="backup", fail_tag="r3")
    assert result.returncode != 0
    assert box.ups() == before and box.read("current-release") == "r2"


def test_a_failed_recovery_is_still_reported_as_failure(box):
    _two_good_releases(box)
    box.add_release("r3")
    # r3 fails to start, and the attempt to start r2 again fails too.
    result = box.deploy("r3", fail_verb="up", fail_tag="r3 r2")
    assert result.returncode != 0, "a failed deployment with a failed recovery must still fail"
    assert box.read("current-release") == "r2"
    assert "CRITICAL" in (box.app / "deploy.log").read_text()


@pytest.mark.parametrize("bad", ["", "../x", "a b", "r1;rm -rf /", "x" * 80])
def test_unsafe_release_ids_are_refused(box, bad):
    box.add_release("r1")
    result = subprocess.run(["bash", str(DEPLOY_SH), bad], env={**os.environ, "ITSM_APP_DIR": str(box.app),
                            "ITSM_INSTANCE_ENV": str(box.base / "instance.env")}, capture_output=True, text=True, timeout=30)
    assert result.returncode == 2


def test_a_missing_release_bundle_is_refused(box):
    result = box.deploy("ghost")
    assert result.returncode == 2


def test_secrets_are_not_printed(box):
    box.add_release("r1")
    result = box.deploy("r1")
    assert "s3cretvalue" not in result.stdout + result.stderr
    assert "s3cretvalue" not in (box.app / "deploy.log").read_text()
    assert "s3cretvalue" in (box.app / ".env").read_text()
    assert oct((box.app / ".env").stat().st_mode & 0o777) == "0o600"
