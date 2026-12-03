"""Headless interaction check for the Streamlit console.

Run inside the demo virtual environment (the one ``run_demo.ps1`` uses), because
the Anaconda base interpreter has binaries built against NumPy 1.x::

    "C:\\Users\\phila\\AppData\\Local\\Asteria\\demo-venv\\Scripts\\python.exe" tests/check_console_app.py

It drives the real app with ``streamlit.testing.v1.AppTest``: start a run from the
sample, walk every screen, approve the control and confirm the verified report.
"""

from __future__ import annotations

import sys
from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "asteria_app.py"
VIEWS = [
    "Command Center",
    "Ingest & Structure",
    "Workflow",
    "Investigation",
    "Attack Graph",
    "Blue Response",
    "Sandbox & Verify",
    "Report",
]


def markdown_text(at: AppTest) -> str:
    return "\n".join(element.value for element in at.markdown)


def button(at: AppTest, label: str):
    for candidate in at.button:
        if candidate.label == label:
            return candidate
    raise AssertionError(f"button '{label}' not found; have {[item.label for item in at.button]}")


def choose(at: AppTest, view: str) -> AppTest:
    """Select a screen on the navigation radio (other screens add their own radios)."""

    navigation = next(item for item in at.radio if item.label == "Navigation")
    return navigation.set_value(view).run()


def check(at: AppTest, label: str) -> None:
    if at.exception:
        raise AssertionError(f"{label}: {[item.message for item in at.exception]}")
    print(f"ok · {label}")


def main() -> int:
    at = AppTest.from_file(str(APP), default_timeout=180).run()
    check(at, "app boots")
    assert "Upload telemetry" in markdown_text(at)

    button(at, "Analyse agent telemetry sample").click().run()
    check(at, "sample run starts from the Command Center")
    text = markdown_text(at).lower()
    assert "awaiting operator decision" in text, markdown_text(at)[:600]
    assert "run workflow" in text
    assert at.session_state["run"] is not None
    run = at.session_state["run"]
    print(f"   run {run.journal.run_id} · {len(run.journal.events)} journal events · findings {len(run.structure.findings)}")
    assert run.state.value == "awaiting_approval"
    assert run.recommendation is not None

    for view in VIEWS[1:6]:
        choose(at, view)
        check(at, f"screen '{view}' renders")
        if view == "Investigation":
            assert "Signals attached to the case" in markdown_text(at)

    choose(at, "Blue Response")
    check(at, "blue response shows the gate")
    assert "gate" in markdown_text(at).lower()
    operator = next(item for item in at.text_input if item.label == "Operator")
    operator.set_value("check@asteria.local").run()
    button(at, "Approve control").click().run()
    check(at, "approval applies the simulated control and verifies")
    text = markdown_text(at)
    assert "blocked" in text.lower()
    assert at.session_state["run"].state.value == "verified"

    choose(at, "Report")
    check(at, "report screen renders after verification")
    assert "sha256:" in markdown_text(at)

    choose(at, "Sandbox & Verify")
    check(at, "sandbox screen shows the verifier steps")
    assert "Verification" in markdown_text(at) or "verification" in markdown_text(at)
    print("PASS · console flow verified headlessly")
    return 0


if __name__ == "__main__":
    sys.exit(main())
