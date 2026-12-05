"""Serve the most recent evaluation report (written by scripts/run_evaluation.py).

This never runs the evaluation itself over HTTP: an evaluation pass creates real tickets and
can call a real paid LLM/embedding provider (see scripts/run_evaluation.py's own docstring),
so it stays a deliberate, manually-run command, not something a browser click can trigger.
"""

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

REPORT_PATH = Path(__file__).resolve().parents[3] / "evaluation" / "reports" / "latest.json"

router = APIRouter(prefix="/evaluation", tags=["evaluation"])


class EvaluationReport(BaseModel):
    metrics: dict
    cases: list[dict]


@router.get(
    "/latest",
    response_model=EvaluationReport,
    responses={404: {"description": "No evaluation has been run yet"}},
)
def get_latest_evaluation():
    """The metrics and per-case results from the last `python -m scripts.run_evaluation` run.

    404 (never a fabricated empty report) if evaluation has never been run, or its report file
    cannot be parsed -- there is nothing fake to show in that case.
    """
    if not REPORT_PATH.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No evaluation report found. Run: python -m scripts.run_evaluation")
    try:
        data = json.loads(REPORT_PATH.read_text())
    except (json.JSONDecodeError, OSError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="The evaluation report is unreadable. Re-run the evaluation.")
    return EvaluationReport(metrics=data["metrics"], cases=data["cases"])
