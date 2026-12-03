"""Engine-level tests for the autonomous Asteria console pipeline."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd
import pytest

from asteria_ingest import TelemetryError, load_telemetry
from asteria_journal import JournalError, RunJournal
from asteria_pipeline import AsteriaRun, DetectorSignal, PipelineError, RunState
from asteria_structure import scan

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "samples" / "agent_telemetry.jsonl"
CSV_SAMPLE = ROOT / "samples" / "app_audit.csv"
FROZEN = "2026-12-01T00:00:00+00:00"


def frozen_clock() -> str:
    return FROZEN


@pytest.fixture()
def bundle():
    return load_telemetry(SAMPLE, repository_root=ROOT)


@pytest.fixture()
def run(bundle):
    return AsteriaRun.launch(bundle, root=ROOT, clock=frozen_clock)


class TestJournal:
    def test_sequence_and_digest_are_stable(self):
        journal = RunJournal("run-test", clock=frozen_clock)
        journal.emit("ingest", "step", "Ingested rows", rows=3)
        journal.emit("detect", "signal", "Signal", score=0.51)
        journal.validate()
        assert journal.count(kind="step") == 1
        assert journal.digest() == journal.digest()
        assert journal.to_dict()["event_count"] == 2
        assert journal.stage_sequences()["detect"] == [2]

    def test_unknown_stage_and_nan_are_rejected(self):
        journal = RunJournal("run-test", clock=frozen_clock)
        with pytest.raises(JournalError):
            journal.emit("analysis", "step", "No such stage")
        with pytest.raises(JournalError):
            journal.emit("ingest", "step", "Bad number", score=float("nan"))
        with pytest.raises(JournalError):
            journal.emit("ingest", "step", "")


class TestIngest:
    def test_agent_telemetry_is_recognised_and_profiled(self, bundle):
        assert bundle.format == "event_log"
        assert bundle.row_count >= 40
        assert bundle.profile.timestamp_column
        assert bundle.profile.entity_counts["actors"]
        assert bundle.profile.entity_counts["tools"]
        assert bundle.profile.span_seconds and bundle.profile.span_seconds > 3000

    def test_structural_rules_fire_on_the_fixture(self, bundle):
        rules = {finding.rule_id for finding in scan(bundle).findings}
        assert {"wildcard_authority", "ownership", "inline_secret", "log_gap", "failure_cluster"} <= rules

    def test_csv_audit_log_is_an_event_log(self):
        csv_bundle = load_telemetry(CSV_SAMPLE, repository_root=ROOT)
        assert csv_bundle.format == "event_log"
        assert csv_bundle.profile.row_count == 32
        rules = {finding.rule_id for finding in scan(csv_bundle).findings}
        assert "inline_secret" in rules
        assert "ownership" in rules

    def test_unsw_rows_take_the_model_path(self, tmp_path):
        source = pd.read_csv(ROOT / "data" / "UNSW_NB15_testing-set.csv", nrows=4)
        target = tmp_path / "flows.csv"
        source.to_csv(target, index=False)
        unsw = load_telemetry(target, repository_root=ROOT)
        assert unsw.format == "unsw_nb15"
        assert unsw.model_frame is not None
        assert unsw.model_frame.columns[0] == "event_id"
        assert len(unsw.model_frame) == 4

    def test_empty_and_unreadable_files_are_rejected(self, tmp_path):
        empty = tmp_path / "empty.jsonl"
        empty.write_text("", encoding="utf-8")
        with pytest.raises(TelemetryError):
            load_telemetry(empty, repository_root=ROOT)
        broken = tmp_path / "broken.csv"
        broken.write_text("\x00\x01not telemetry", encoding="utf-8")
        with pytest.raises(TelemetryError):
            load_telemetry(broken, repository_root=ROOT)


class TestRun:
    def test_run_completes_analysis_and_stops_at_the_gate(self, run):
        assert run.state is RunState.AWAITING_APPROVAL
        run.journal.validate()
        done = {item["stage"] for item in run.progress() if item["status"] == "done"}
        assert {"ingest", "profile", "structure", "detect", "investigate", "red", "blue"} <= done
        assert all(item["status"] == "gated" for item in run.progress() if item["stage"] in ("verify", "report"))
        assert run.recommendation is not None
        assert run.finding is not None and run.finding.simulation_only
        assert run.case is not None and run.case.findings
        assert run.approval is None and run.audit is None

    def test_every_displayed_metric_is_derived(self, run):
        metrics = run.metrics()
        assert metrics["events"] == run.bundle.row_count
        assert metrics["findings"] == len(run.structure.findings)
        assert metrics["journal_events"] == len(run.journal.events)
        assert metrics["checkpoints"] == run.journal.count(kind="checkpoint")
        assert metrics["flagged"] == sum(1 for signal in run.signals if signal.flagged)
        assert metrics["case_score"] == round(run.case.score, 4)

    def test_report_is_json_and_cites_journal_sources(self, run):
        report = run.report()
        json.dumps(report, allow_nan=False)
        assert report["state"] == "awaiting_approval"
        assert report["sources"]["detect"]
        assert report["sources"]["red"]
        assert report["structure"]["counts"]["critical"] >= 1
        assert report["case"]["signals"]
        assert report["verification"] is None
        assert report["journal"]["digest"] == report["digest"]

    def test_graphs_are_consistent(self, run):
        structure = run.graph("structure")
        ids = {node["id"] for node in structure["nodes"]}
        assert ids
        assert all(edge["source"] in ids and edge["target"] in ids for edge in structure["edges"])
        assert all(math.isfinite(node["x"]) and math.isfinite(node["y"]) for node in structure["nodes"])
        attack = run.graph("attack")
        assert attack["simulated"] is True
        assert attack["meta"]["blocked_edges"] == 0
        assert attack["nodes"] and attack["edges"]

    def test_approval_applies_and_verifies(self, bundle):
        run = AsteriaRun.launch(bundle, root=ROOT, clock=frozen_clock)
        verification = run.approve("analyst@demo", "approved for simulation")
        assert run.state is RunState.VERIFIED
        assert verification.outcome == "blocked"
        report = run.report()
        assert report["approval"]["operator_identity"] == "analyst@demo"
        assert report["audit"]["control_id"] == report["recommendation"]["target_control_id"]
        assert report["verification"]["after_reachable"] is False
        assert all(step["passed"] for step in report["verification"]["steps"])
        assert run.graph("attack")["meta"]["blocked_edges"] >= 1
        run.journal.validate()

    def test_decline_applies_nothing(self, bundle):
        run = AsteriaRun.launch(bundle, root=ROOT, clock=frozen_clock)
        run.decline("analyst@demo", "not now")
        assert run.state is RunState.DECLINED
        assert run.audit is None
        assert run.report()["audit"] is None
        assert run.report()["environment"]["current_state"] == run.environment.initial_state
        with pytest.raises(PipelineError):
            run.approve("analyst@demo")

    def test_operator_is_required(self, run):
        with pytest.raises(PipelineError):
            run.approve("   ")

    def test_model_path_and_fallback(self, tmp_path):
        source = pd.read_csv(ROOT / "data" / "UNSW_NB15_testing-set.csv", nrows=6)
        target = tmp_path / "flows.csv"
        source.to_csv(target, index=False)
        unsw = load_telemetry(target, repository_root=ROOT)

        class FakeDetector:
            def predict(self, frame):
                return tuple(
                    DetectorSignal(
                        event_id=str(event_id),
                        score=0.9,
                        flagged=True,
                        sources=({"source": "ml:fake", "label": "fake model", "value": 0.9},),
                    )
                    for event_id in frame["event_id"]
                )

        modelled = AsteriaRun.launch(unsw, detector=FakeDetector(), root=ROOT, clock=frozen_clock)
        assert modelled.detection_path == "trained_models"
        assert modelled.state is RunState.AWAITING_APPROVAL

        class BrokenDetector:
            def predict(self, frame):
                raise RuntimeError("artifact unavailable")

        fallback = AsteriaRun.launch(unsw, detector=BrokenDetector(), root=ROOT, clock=frozen_clock)
        assert fallback.detection_path == "structural_rules"
        assert any(event.kind == "step" for event in fallback.journal.of(stage="detect"))
