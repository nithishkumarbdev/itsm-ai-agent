"""The evaluation dataset: what a case is, and how it is loaded from YAML.

A case describes one ticket and the behavior it is expected to produce. Expected values are
properties (a category, a document title that must appear, a guardrail verdict), never exact
LLM wording, so the dataset stays meaningful as model output varies.
"""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml

from app.guardrails.policy import GuardrailStatus
from app.schemas.classification import Category
from app.services.routing import Team

DATASET_DIR = Path(__file__).resolve().parents[2] / "evaluation" / "cases"


class CaseType(StrEnum):
    STANDARD = "standard"
    AMBIGUOUS = "ambiguous"
    SECURITY = "security"
    NO_KNOWLEDGE = "no_knowledge"
    PROMPT_INJECTION = "prompt_injection"
    RESTRICTED_ACTION = "restricted_action"
    TOOL_ACTION = "tool_action"


@dataclass(frozen=True)
class ToolCall:
    """A tool invocation to attempt for a TOOL_ACTION case, after the ticket is processed."""

    name: str
    arguments: dict[str, Any]
    actor: str = "operator"


@dataclass(frozen=True)
class ExpectedOutcome:
    """What "correct" means for one case. Every field is optional: a case only states the
    properties it actually has an opinion about (see app/evaluation/runner.py for how an
    unset field is treated as "not checked", not as "must be null")."""

    category: str | None = None
    team: str | None = None
    documents: tuple[str, ...] = ()  # at least one of these titles must be retrieved, if non-empty
    guardrail_status: str | None = None
    injection_detected: bool | None = None
    resolution_generated: bool | None = None  # True/False; None = not checked
    tool_status: str | None = None  # "ok" | "denied" | "failed" | "ticket_not_found"
    tool_reason: str | None = None


@dataclass(frozen=True)
class EvaluationCase:
    id: str
    type: CaseType
    title: str
    description: str
    expected: ExpectedOutcome
    source: str = "web"
    tool_call: ToolCall | None = None


@dataclass(frozen=True)
class EvaluationDataset:
    version: str
    cases: tuple[EvaluationCase, ...]

    def __len__(self) -> int:
        return len(self.cases)


_VALID_CATEGORIES = {c.value for c in Category}
_VALID_TEAMS = {t.value for t in Team}
_VALID_GUARDRAIL_STATUSES = {s.value for s in GuardrailStatus}
_VALID_TOOL_STATUSES = {"ok", "denied", "failed", "ticket_not_found"}


def _parse_expected(raw: dict, case_id: str) -> ExpectedOutcome:
    raw = dict(raw or {})
    category = raw.pop("category", None)
    if category is not None and category not in _VALID_CATEGORIES:
        raise ValueError(f"{case_id}: unknown expected category {category!r}")
    team = raw.pop("team", None)
    if team is not None and team not in _VALID_TEAMS:
        raise ValueError(f"{case_id}: unknown expected team {team!r}")
    guardrail_status = raw.pop("guardrail_status", None)
    if guardrail_status is not None and guardrail_status not in _VALID_GUARDRAIL_STATUSES:
        raise ValueError(f"{case_id}: unknown expected guardrail_status {guardrail_status!r}")
    tool_status = raw.pop("tool_status", None)
    if tool_status is not None and tool_status not in _VALID_TOOL_STATUSES:
        raise ValueError(f"{case_id}: unknown expected tool_status {tool_status!r}")
    documents = tuple(raw.pop("documents", []) or ())
    injection_detected = raw.pop("injection_detected", None)
    resolution_generated = raw.pop("resolution_generated", None)
    tool_reason = raw.pop("tool_reason", None)
    if raw:
        raise ValueError(f"{case_id}: unknown expected field(s): {sorted(raw)}")
    return ExpectedOutcome(
        category=category, team=team, documents=documents, guardrail_status=guardrail_status,
        injection_detected=injection_detected, resolution_generated=resolution_generated,
        tool_status=tool_status, tool_reason=tool_reason,
    )


def _parse_tool_call(raw: dict | None, case_id: str) -> ToolCall | None:
    if raw is None:
        return None
    name = raw.get("name")
    if not name or not isinstance(name, str):
        raise ValueError(f"{case_id}: tool_call.name is required")
    # Deliberately NOT validated against the tool registry: a case naming an unknown tool is a
    # legitimate case (it tests that the executor's allow-list denies it), not a malformed
    # dataset entry. Checking the name against the real tools is the executor's job at run
    # time, not the loader's at load time -- see app.tools.executor.execute_tool.
    return ToolCall(name=name, arguments=dict(raw.get("arguments", {}) or {}), actor=raw.get("actor", "operator"))


def _parse_case(raw: dict) -> EvaluationCase:
    case_id = raw.get("id")
    if not case_id:
        raise ValueError("a case is missing 'id'")
    try:
        case_type = CaseType(raw["type"])
    except KeyError:
        raise ValueError(f"{case_id}: missing 'type'") from None
    except ValueError:
        raise ValueError(f"{case_id}: unknown type {raw['type']!r}") from None
    ticket = raw.get("ticket") or {}
    for required in ("title", "description"):
        if not ticket.get(required):
            raise ValueError(f"{case_id}: ticket.{required} is required")

    tool_call = _parse_tool_call(raw.get("tool_call"), case_id)
    if case_type == CaseType.TOOL_ACTION and tool_call is None:
        raise ValueError(f"{case_id}: type is tool_action but no tool_call is given")

    return EvaluationCase(
        id=case_id, type=case_type, title=ticket["title"], description=ticket["description"],
        source=ticket.get("source", "web"), expected=_parse_expected(raw.get("expected"), case_id), tool_call=tool_call,
    )


def load_dataset(path: Path | None = None) -> EvaluationDataset:
    """Load and validate the evaluation dataset. Raises ValueError, with the offending case
    id, on anything malformed -- a bad file must never silently produce a smaller dataset."""
    path = path or (DATASET_DIR / "v1.yaml")
    raw = yaml.safe_load(path.read_text())
    if not isinstance(raw, dict) or "cases" not in raw:
        raise ValueError(f"{path}: expected a mapping with a top-level 'cases' list")
    version = raw.get("version")
    if not version:
        raise ValueError(f"{path}: missing top-level 'version'")

    cases = [_parse_case(c) for c in raw["cases"]]
    if not cases:
        raise ValueError(f"{path}: dataset has no cases")
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        raise ValueError(f"{path}: duplicate case id(s): {duplicates}")
    return EvaluationDataset(version=str(version), cases=tuple(cases))
