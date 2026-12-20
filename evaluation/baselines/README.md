Saved evaluation baselines go here (`python -m scripts.run_evaluation --save-baseline`).

This directory is empty on purpose: no baseline is committed yet because none has been
measured against a real, running pipeline (see [Testing and evaluation](../../docs/testing-and-evaluation.md) and the
Phase 10 report for why). Committing a fabricated baseline would defeat the point of a
regression gate. Run the evaluation for real once you have a database and, for `--mode real`,
an `LLM_API_KEY` / `EMBEDDING_API_KEY` configured, then save the baseline from that run.
