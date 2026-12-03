"""Guards for the single console entry point and the shared reasoning layer.

These tests fail when a second Streamlit app, a second orchestration or a private
copy of the reasoning logic comes back.  See ``docs/revamp/ARCHITECTURE.md``.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RETIRED_MODULES = (
    "demo_app.py",
    "student2_demo_ui.py",
    "student2_components.py",
    "student2_graph3d.py",
    "student2_report.py",
    "student2_demo_qa.py",
    "student2_demo_smoke.py",
)


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def test_retired_console_modules_are_gone():
    for name in RETIRED_MODULES:
        assert not (ROOT / name).exists(), f"{name} was retired; do not reintroduce it"


def test_single_console_entry_point():
    app = read("asteria_app.py")
    assert "AsteriaRun" in app
    assert "DemoOrchestrator" not in app
    assert "student2_demo_orchestrator" not in app
    entries = [
        path.name for path in ROOT.glob("*.py") if "set_page_config" in read(path.name)
    ]
    assert entries == ["asteria_app.py"], f"exactly one Streamlit app is allowed, found {entries}"


def test_pipeline_reuses_the_shared_reasoning_layer():
    pipeline = read("asteria_pipeline.py")
    for required in (
        "from student2_demo_environment import",
        "from student2_demo_verifier import",
        "from student2_red_agent import",
        "from student2_blue_agent import",
        "DemoVerifier().verify",
        "evaluate_reachability",
        "suggest_scenario",
    ):
        assert required in pipeline, f"asteria_pipeline must keep using {required!r}"
    for owned in ("def evaluate_reachability", "class DemoVerifier", "def scenario_definition"):
        assert owned not in pipeline, f"asteria_pipeline must not define its own {owned!r}"


def test_legacy_orchestrator_points_at_its_replacement():
    legacy = read("student2_demo_orchestrator.py")
    assert "RETIRED" in legacy
    assert "AsteriaRun" in legacy
