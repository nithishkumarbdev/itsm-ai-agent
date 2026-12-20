"""Run the evaluation dataset against the real pipeline and print a report.

Every ticket this creates is a REAL row in whatever database DATABASE_URL points to (the
same database the app itself would use) -- there is no separate evaluation database, the
same as scripts/seed_knowledge.py and scripts/index_knowledge.py. Point DATABASE_URL at a
database you do not mind seeing ~40 extra throwaway tickets in before running this.

Usage (from the repository root, with DATABASE_URL set in .env):

    python -m scripts.run_evaluation
    python -m scripts.run_evaluation --mode real
    python -m scripts.run_evaluation --json-out /tmp/report.json
    python -m scripts.run_evaluation --save-baseline
    python -m scripts.run_evaluation --check-regression evaluation/baselines/v1-deterministic.json

Modes:
  deterministic (default) -- a keyword classifier and a hashing embedder; no API key needed.
    Measures PIPELINE correctness (routing, retrieval, guardrails, tools), not model quality.
  real -- the actual configured LLM_MODEL / EMBEDDING_MODEL. Requires LLM_API_KEY and
    EMBEDDING_API_KEY in .env. This is the only mode that measures classification and
    resolution QUALITY.

Exit code: 0 if the run completed and (when --check-regression is given) passed the
regression gate; 1 if the regression gate failed; 2 for a setup error (bad dataset, etc).
"""

import argparse
import sys
from pathlib import Path

from app.api.deps import get_embedding_client, get_llm_client
from app.core.config import settings
from app.db.database import SessionLocal, engine
from app.db.schema_state import require_current_schema
from app.evaluation.baseline import check_regression, load_baseline, save_baseline
from app.evaluation.providers import EvaluationEmbeddingClient, KeywordClassifierLLM
from app.evaluation.report import compute_metrics, render_json_report, render_text_report
from app.evaluation.runner import run_dataset
from app.evaluation.schema import load_dataset
from app.services.classification import ClassificationService
from app.services.resolution import ResolutionService
from app.services.retrieval import RetrievalService

# The mock embedder's bag-of-words scores run lower than a real embedding model's, the same
# reason the test suite uses 0.20 instead of the app's default 0.30 (see tests/conftest.py
# and docs/ai-and-rag.md, Retrieval). Measured by hand against the shipped dataset before
# this threshold was chosen.
DETERMINISTIC_MIN_SCORE = 0.20


def build_services(mode: str) -> tuple[ClassificationService, RetrievalService, ResolutionService, str]:
    if mode == "deterministic":
        llm = KeywordClassifierLLM()
        embedder = EvaluationEmbeddingClient()
        retriever = RetrievalService(embedder, top_k=settings.retrieval_top_k, min_score=DETERMINISTIC_MIN_SCORE)
    else:
        llm = get_llm_client()
        embedder = get_embedding_client()
        retriever = RetrievalService(embedder, top_k=settings.retrieval_top_k, min_score=settings.retrieval_min_score)
    return ClassificationService(llm), retriever, ResolutionService(llm), llm.name


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mode", choices=["deterministic", "real"], default="deterministic")
    parser.add_argument("--dataset", type=Path, default=None, help="Defaults to evaluation/cases/v1.yaml")
    parser.add_argument("--json-out", type=Path, default=None, help="Also write the full machine-readable report here")
    parser.add_argument("--save-baseline", action="store_true", help="Save this run's metrics as the new baseline")
    parser.add_argument("--check-regression", type=Path, default=None, help="Compare against this baseline file")
    args = parser.parse_args()

    try:
        dataset = load_dataset(args.dataset)
    except ValueError as exc:
        print(f"Could not load the dataset: {exc}", file=sys.stderr)
        return 2

    classifier, retriever, resolver, model_name = build_services(args.mode)
    print(f"Mode: {args.mode}  |  model: {model_name}  |  embedding: {retriever.embedding_model}")
    print(f"Dataset: {args.dataset or 'evaluation/cases/v1.yaml'}  ({len(dataset)} cases, version {dataset.version})\n")

    require_current_schema(engine)  # tables come from migrations only: `alembic upgrade head`
    with SessionLocal() as db:
        results = run_dataset(db, dataset.cases, classifier=classifier, retriever=retriever, resolver=resolver)

    metrics = compute_metrics(
        results, dataset.cases, dataset_version=dataset.version, provider_mode=args.mode, top_k=retriever.top_k
    )
    print(render_text_report(results, metrics))

    # Always refresh the "latest" snapshot the dashboard's evaluation page reads
    # (GET /evaluation/latest), in addition to any explicit --json-out path.
    latest_path = Path(__file__).resolve().parents[1] / "evaluation" / "reports" / "latest.json"
    latest_path.parent.mkdir(parents=True, exist_ok=True)
    latest_path.write_text(render_json_report(results, metrics))

    if args.json_out:
        args.json_out.write_text(render_json_report(results, metrics))
        print(f"\nFull report written to {args.json_out}")

    if args.save_baseline:
        path = save_baseline(metrics)
        print(f"\nBaseline saved to {path}")

    exit_code = 0
    if args.check_regression:
        try:
            baseline = load_baseline(args.check_regression)
        except (FileNotFoundError, ValueError) as exc:
            print(f"\nCould not load baseline {args.check_regression}: {exc}", file=sys.stderr)
            return 2
        regression = check_regression(baseline, metrics)
        print(f"\nRegression gate ({args.check_regression}): {'PASS' if regression.passed else 'FAIL'}")
        for line in regression.regressions:
            print(f"  - {line}")
        for name in regression.missing_in_baseline:
            print(f"  (not in baseline, not checked: {name})")
        if not regression.passed:
            exit_code = 1

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
