"""Fail if the repository contains something that looks like a committed secret.

Dependency-free on purpose, so CI can run it with nothing installed and so can you:

    python scripts/scan_secrets.py            # scans the files Git tracks (or, outside Git, the tree)
    python scripts/scan_secrets.py PATH ...   # scans the given files or directories

It looks for well-known credential formats, private-key blocks, database URLs that carry a real
password, secret-looking environment assignments, and committed .env files. It is a safety net,
not a full scanner: it cannot find a secret that has no recognisable shape, so also turn on GitHub's
secret scanning and push protection (see docs/github-actions.md).

A match prints the file, line, rule and a redacted hint, never the secret. A line can be exempted
with the comment  scan-secrets: ignore  (use it for a documented fake value, never for a real one).

Exit code: 0 clean, 1 findings, 2 the scan itself could not run.
"""

import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", "node_modules", "dist", "__pycache__", ".venv", "venv", ".pytest_cache"}
MAX_BYTES = 1_000_000
IGNORE_MARKER = "scan-secrets: ignore"

# Throwaway values that are documented as fake and may appear in files.
# "nobody" is the deliberately dead database URL in tests/conftest.py (nothing listens on port 1).
PLACEHOLDER_VALUES = {"PASSWORD", "x", "ci_only_not_a_secret", "nobody"}

RULES: list[tuple[str, re.Pattern[str]]] = [
    ("Anthropic API key", re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")),
    ("OpenAI-style API key", re.compile(r"(?<![A-Za-z0-9])sk-(?:proj-)?[A-Za-z0-9_\-]{32,}")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{50,}")),
    ("AWS access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("Slack incoming webhook", re.compile(r"hooks\.slack\.com/services/T[A-Za-z0-9]+/B[A-Za-z0-9]+/[A-Za-z0-9]{16,}")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}")),
    ("Private key block", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY")),
    # user and password are plain characters: ${VAR}-style or <placeholder> URLs never match.
    ("Database URL with a password", re.compile(r"postgres(?:ql)?(?:\+\w+)?://[A-Za-z0-9_.\-]+:([^@\s$<{]{6,})@")),
    (
        "Secret-looking assignment",
        re.compile(r"\b[A-Z0-9_]*(?:API_KEY|SECRET|PASSWORD|ENCRYPTION_KEY|TOKEN)[A-Z0-9_]*\s*[=:]\s*['\"]?([A-Za-z0-9+/_\-]{20,})['\"]?"),
    ),
]


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str
    hint: str

    def render(self) -> str:
        return f"{self.path}:{self.line}: {self.rule} ({self.hint})"


def _redact(text: str) -> str:
    return f"{text[:4]}{'*' * 6}" if len(text) > 4 else "******"


def _is_env_file(path: Path) -> bool:
    name = path.name
    return (name == ".env" or name.startswith(".env.")) and not name.endswith(".example")


def scan_text(text: str, path: str = "<text>") -> list[Finding]:
    findings: list[Finding] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if IGNORE_MARKER in line:
            continue
        for rule, pattern in RULES:
            match = pattern.search(line)
            if not match:
                continue
            secret = match.group(1) if pattern.groups else match.group(0)
            if secret in PLACEHOLDER_VALUES:
                continue
            findings.append(Finding(path, number, rule, f"starts with {_redact(secret)!r}"))
            break  # one finding per line is enough
    return findings


def scan_file(path: Path, display: str) -> list[Finding]:
    findings: list[Finding] = []
    if _is_env_file(path):
        findings.append(Finding(display, 1, "Committed environment file", "only .env.example may be committed"))
    try:
        if path.stat().st_size > MAX_BYTES:
            return findings
        raw = path.read_bytes()
    except OSError:
        return findings
    if b"\x00" in raw:  # binary
        return findings
    findings.extend(scan_text(raw.decode("utf-8", errors="replace"), display))
    return findings


def _tracked_files(root: Path) -> list[Path] | None:
    """Files Git tracks, or None when this is not a Git checkout (or Git is missing)."""
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True, timeout=30
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return [root / name for name in out.decode().split("\0") if name]


def _walk(path: Path) -> list[Path]:
    if path.is_file():
        return [path]
    return [
        p for p in sorted(path.rglob("*"))
        if p.is_file() and not (SKIP_DIRS & set(p.relative_to(path).parts[:-1]))
    ]


def scan_paths(paths: list[Path], root: Path) -> list[Finding]:
    findings: list[Finding] = []
    for path in paths:
        try:
            display = str(path.relative_to(root))
        except ValueError:
            display = str(path)
        findings.extend(scan_file(path, display))
    return findings


def main(argv: list[str]) -> int:
    if argv:
        paths = [p for arg in argv for p in _walk(Path(arg))]
        root = Path.cwd()
    else:
        paths = _tracked_files(ROOT) or _walk(ROOT)
        root = ROOT
    if not paths:
        print("No files to scan: refusing to report a clean result.", file=sys.stderr)
        return 2
    findings = scan_paths(paths, root)
    for finding in findings:
        print(finding.render())
    if findings:
        print(f"\n{len(findings)} possible secret(s) found in {len(paths)} files. Remove them and rotate any real credential.")
        return 1
    print(f"No secrets found in {len(paths)} files.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
