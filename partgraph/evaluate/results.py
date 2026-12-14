"""Read the PUBLISHED evaluation results (never the answer key).

Lives in the evaluate package so that the rest of the code never needs to
refer to the evaluation folder directly (the leakage test enforces this).
"""

import json
from pathlib import Path

RESULTS_DIR = Path("evaluation/results")
METRICS_FILE = RESULTS_DIR / "metrics.json"
REPORT_FILE = RESULTS_DIR / "report.md"


def load_metrics() -> dict | None:
    return json.loads(METRICS_FILE.read_text()) if METRICS_FILE.exists() else None


def report_path() -> Path:
    return REPORT_FILE
