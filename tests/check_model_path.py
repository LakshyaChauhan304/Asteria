"""Check the trained-model path end to end inside the demo venv.

    "C:\\Users\\phila\\AppData\\Local\\Asteria\\demo-venv\\Scripts\\python.exe" tests/check_model_path.py

It loads the saved XGBoost / logistic / isolation artifacts, scores a UNSW slice
and runs the autonomous pipeline.  If the local model artifacts are incompatible
with the installed library versions the console falls back to structural rules;
this script makes that visible instead of silent.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from asteria_ingest import default_unsw_sample  # noqa: E402
from asteria_pipeline import AsteriaRun, ModelDetector  # noqa: E402


def main() -> int:
    detector = ModelDetector(ROOT, training_rows=8_000)
    bundle = default_unsw_sample(ROOT, 30)
    run = AsteriaRun.launch(bundle, detector=detector, root=ROOT)
    metrics = run.metrics()
    print(
        f"format={bundle.format} rows={bundle.row_count} path={run.detection_path} "
        f"state={run.state.value if run.state else None} flagged={metrics['flagged']} "
        f"findings={metrics['findings']}"
    )
    if run.finding is not None:
        print(
            f"scenario={run.finding.scenario_id} reachable={run.finding.candidate_path.reachable} "
            f"control={run.recommendation.target_control_id}"
        )
    assert run.detection_path == "trained_models", run.detection_note
    assert run.state is not None
    print("PASS · trained-model path reached the approval gate")
    return 0


if __name__ == "__main__":
    sys.exit(main())
