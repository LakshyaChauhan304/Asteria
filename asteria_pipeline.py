"""Autonomous Asteria run: telemetry in, verified report out.

The run performs every analytical step on its own and then stops at the
operator approval gate.  Nothing is applied without an affirmative decision,
and no step touches infrastructure: the remediation target is an in-memory
control holder.

Every stage writes to :mod:`asteria_journal`; the console and the report read
their numbers from that journal rather than from constants of their own.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any, Callable

import pandas as pd

from asteria_graph import attack_graph, structure_graph
from asteria_ingest import UNSW, TelemetryBundle, describe_columns, format_span
from asteria_journal import RunJournal, default_clock, jsonable
from asteria_structure import (
    StructureFinding,
    StructureScan,
    highest_severity,
    scan,
    severity_rank,
)
from student2_blue_agent import DefensiveRecommendation
from student2_demo_environment import (
    ApprovalDecision,
    ApprovalEvent,
    DemoEnvironment,
)
from student2_demo_verifier import DemoVerifier, VerificationResult, VerificationStatus
from student2_red_agent import (
    AttackPath,
    RedAgentFinding,
    evaluate_reachability,
    graph_exposure,
    scenario_definition,
)
from student2_scenario_selector import suggest_scenario

ROOT = Path(__file__).resolve().parent

# One declaration of the pass, used by the run itself and by the console so the
# screens cannot drift from the pipeline.
STAGES: tuple[tuple[str, str], ...] = (
    ("ingest", "Ingest telemetry"),
    ("profile", "Profile structure"),
    ("structure", "Scan loopholes"),
    ("detect", "Score events"),
    ("investigate", "Investigate case"),
    ("red", "Model attack path"),
    ("blue", "Propose control"),
    ("approval", "Operator gate"),
    ("remediate", "Apply simulated control"),
    ("verify", "Recompute and verify"),
    ("report", "Emit report"),
)

RECOMMENDATION_TITLES = {
    "exposed_api": "Restrict public ingress to approved sources",
    "credential_misuse": "Rotate and invalidate the simulated service credential",
    "suspicious_egress": "Restrict unapproved external egress",
}

_SEVERITY_WEIGHT = {"critical": 0.45, "high": 0.32, "medium": 0.18, "low": 0.08}
_FLAGGED_AT = 0.5
_STRUCTURAL_AT = 0.3
_AUTH_TEXT = re.compile(r"credential|token|secret|password|login|auth|ssh|ftp|smtp|key", re.IGNORECASE)
_EGRESS_TEXT = re.compile(r"export|upload|egress|external|bucket|send|post|sync|replicate", re.IGNORECASE)
_SENSITIVE_TEXT = re.compile(r"prod|secret|vault|billing|payment|pii|customer|admin|credential", re.IGNORECASE)


class RunState(StrEnum):
    AWAITING_APPROVAL = "awaiting_approval"
    VERIFIED = "verified"
    DECLINED = "declined"
    FAILED = "failed"


class PipelineError(ValueError):
    """Raised when a run cannot continue safely."""


@dataclass(frozen=True)
class DetectorSignal:
    event_id: str
    score: float
    flagged: bool
    sources: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "score": round(self.score, 4),
            "flagged": self.flagged,
            "sources": list(self.sources),
        }


class ModelDetector:
    """Loads the trusted saved artifacts once and scores raw feature rows."""

    def __init__(self, root: Path | None = None, *, training_rows: int = 12_000) -> None:
        from student2_demo_data import initialize_baseline_engine, load_demo_data
        from student2_detection_facade import Student2DetectionFacade
        from student2_xgboost_runtime import XGBoostRuntime

        self.root = (root or ROOT).resolve()
        bundle = load_demo_data(
            repository_root=self.root, training_rows=training_rows, event_count=1
        )
        baseline = initialize_baseline_engine(bundle)
        self.training_rows = len(bundle.training_features)
        self.facade = Student2DetectionFacade(baseline.engine, XGBoostRuntime.load(repository_root=self.root))

    def predict(self, frame: pd.DataFrame) -> tuple[DetectorSignal, ...]:
        results = self.facade.predict(frame)
        signals: list[DetectorSignal] = []
        for result in results:
            probabilities = {
                "xgboost": float(result.xgboost_probability),
                "logistic": float(result.logistic_score or 0.0),
                "isolation": float(result.anomaly_score or 0.0),
            }
            sources = [
                {
                    "source": "ml:xgboost",
                    "label": f"XGBoost p={probabilities['xgboost']:.3f}",
                    "value": probabilities["xgboost"],
                    "prediction": int(result.xgboost_prediction),
                },
                {
                    "source": "ml:logistic",
                    "label": f"Logistic p={probabilities['logistic']:.3f}",
                    "value": probabilities["logistic"],
                    "prediction": int(result.logistic_prediction or 0),
                },
                {
                    "source": "ml:isolation_forest",
                    "label": f"Isolation score={probabilities['isolation']:.3f}",
                    "value": probabilities["isolation"],
                    "prediction": int(result.anomaly_prediction or 0),
                },
            ]
            flagged = any(
                int(value)
                for value in (
                    result.xgboost_prediction,
                    result.logistic_prediction or 0,
                    result.anomaly_prediction or 0,
                )
            )
            signals.append(
                DetectorSignal(
                    event_id=str(result.event_id),
                    score=max(probabilities["xgboost"], probabilities["logistic"]),
                    flagged=flagged,
                    sources=tuple(sources),
                )
            )
        return tuple(signals)


@dataclass
class CaseFile:
    case_id: str
    event_id: str
    detection_path: str
    score: float
    signals: tuple[dict[str, Any], ...]
    findings: tuple[StructureFinding, ...]
    hypotheses: tuple[dict[str, str], ...]
    questions: tuple[str, ...]
    limitations: tuple[str, ...]
    timeline: tuple[dict[str, str], ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "event_id": self.event_id,
            "detection_path": self.detection_path,
            "score": round(self.score, 4),
            "signals": list(self.signals),
            "linked_findings": [finding.finding_id for finding in self.findings],
            "hypotheses": list(self.hypotheses),
            "questions": list(self.questions),
            "limitations": list(self.limitations),
            "timeline": list(self.timeline),
        }


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _run_id(bundle: TelemetryBundle) -> str:
    seed = f"{bundle.source_name}:{bundle.row_count}:{bundle.event_ids[0] if bundle.event_ids else ''}"
    return "run-" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8]


def _structural_signals(bundle: TelemetryBundle, structure: StructureScan) -> tuple[DetectorSignal, ...]:
    per_event: dict[str, list[dict[str, Any]]] = {}
    for finding in structure.findings:
        for event_id in finding.evidence_event_ids:
            per_event.setdefault(event_id, []).append(
                {
                    "source": f"rule:{finding.rule_id}",
                    "label": finding.title,
                    "value": finding.severity,
                    "weight": _SEVERITY_WEIGHT[finding.severity],
                    "finding_id": finding.finding_id,
                }
            )
    signals: list[DetectorSignal] = []
    for event in bundle.events:
        sources = list(per_event.get(event.event_id, ()))
        if event.outcome and re.search(
            r"fail|denied|deny|error|refus|reject|401|403|500|timeout|forbidden",
            event.outcome,
            re.IGNORECASE,
        ):
            sources.append(
                {
                    "source": "observed:outcome",
                    "label": f"Outcome '{event.outcome}' is a failure",
                    "value": event.outcome,
                    "weight": 0.2,
                }
            )
        target = " ".join(filter(None, (event.resource, event.action, event.tool)))
        if target and _SENSITIVE_TEXT.search(target):
            sources.append(
                {
                    "source": "observed:sensitive_target",
                    "label": f"Target '{event.resource or event.action}' is sensitive",
                    "value": event.resource or event.action,
                    "weight": 0.15,
                }
            )
        total = min(0.98, sum(float(source.get("weight", 0.0)) for source in sources))
        signals.append(
            DetectorSignal(
                event_id=event.event_id,
                score=total,
                flagged=total >= _FLAGGED_AT,
                sources=tuple(sources),
            )
        )
    return tuple(signals)


def _scenario_for(bundle: TelemetryBundle, event_id: str) -> tuple[str, str, tuple[str, ...]]:
    events = bundle.events
    index = next((position for position, event in enumerate(events) if event.event_id == event_id), 0)
    event = events[index]
    if bundle.format == UNSW:
        row = bundle.frame.iloc[index]
        suggestion = suggest_scenario(
            {
                "service": str(row.get("service", "")),
                "protocol": str(row.get("proto", "")),
                "source_bytes": float(row.get("sbytes", 0) or 0),
                "destination_bytes": float(row.get("dbytes", 0) or 0),
            }
        )
        return suggestion.scenario_id, suggestion.rationale, suggestion.basis
    text = " ".join(filter(None, (event.action, event.tool, event.resource, event.outcome)))
    basis = (
        f"agent={event.actor or 'unknown'}",
        f"action={event.action or 'unknown'}",
        f"resource={event.resource or 'unknown'}",
    )
    if _AUTH_TEXT.search(text):
        return (
            "credential_misuse",
            f"The event touches credential-bearing material ({event.resource or event.action}), so credential misuse is the closest simulated scenario.",
            basis,
        )
    if _EGRESS_TEXT.search(text):
        return (
            "suspicious_egress",
            f"The event moves data toward an external or export target ({event.resource or event.action}), so an outbound-data path is the closest simulated scenario.",
            basis,
        )
    if _SENSITIVE_TEXT.search(text):
        return (
            "credential_misuse",
            "The event reaches a sensitive, privileged target, so an authority-abuse path is the closest simulated scenario.",
            basis,
        )
    return (
        "exposed_api",
        "The event reaches a service boundary without credential or egress indicators, so the exposed-service path is the closest simulated scenario.",
        basis,
    )


class AsteriaRun:
    """One autonomous run over one telemetry bundle."""

    def __init__(
        self,
        bundle: TelemetryBundle,
        *,
        detector: Any | None = None,
        root: Path | None = None,
        clock: Callable[[], str] | None = None,
    ) -> None:
        if not isinstance(bundle, TelemetryBundle):
            raise TypeError("bundle must be a TelemetryBundle")
        self.bundle = bundle
        self.detector = detector
        self.root = (root or ROOT).resolve()
        self.journal = RunJournal(_run_id(bundle), clock=clock or default_clock)
        self.environment = DemoEnvironment()
        self.state: RunState | None = None
        self.structure: StructureScan | None = None
        self.signals: tuple[DetectorSignal, ...] = ()
        self.case: CaseFile | None = None
        self.finding: RedAgentFinding | None = None
        self.recommendation: DefensiveRecommendation | None = None
        self.approval: ApprovalEvent | None = None
        self.audit: Any | None = None
        self.verification: VerificationResult | None = None
        self.detection_path = ""
        self.detection_note = ""
        self.threshold = _FLAGGED_AT
        self.scenario_rationale = ""
        self.scenario_basis: tuple[str, ...] = ()
        self._structure_graph: dict[str, Any] | None = None
        self._attack_graph: dict[str, Any] | None = None

    # -- lifecycle ---------------------------------------------------------
    @classmethod
    def launch(
        cls,
        bundle: TelemetryBundle,
        *,
        detector: Any | None = None,
        root: Path | None = None,
        clock: Callable[[], str] | None = None,
        allow_fallback: bool = True,
    ) -> "AsteriaRun":
        run = cls(bundle, detector=detector, root=root, clock=clock)
        run._ingest()
        run._profile()
        run._scan_structure()
        run._detect(allow_fallback=allow_fallback)
        run._investigate()
        if run.case is not None:
            run._red()
            run._blue()
        return run

    def _ingest(self) -> None:
        self.journal.emit(
            "ingest",
            "step",
            f"Ingested {self.bundle.row_count} events",
            f"{self.bundle.format_label} from {self.bundle.source_name}",
            source=self.bundle.source_name,
            format=self.bundle.format,
            rows=self.bundle.row_count,
            columns=self.bundle.profile.column_count,
            notes=list(self.bundle.notes),
        )

    def _profile(self) -> None:
        profile = self.bundle.profile
        self.journal.emit(
            "profile",
            "step",
            "Profiled the telemetry structure",
            f"{profile.column_count} columns, cover {format_span(profile)}",
            columns=describe_columns(self.bundle)[:24],
            timestamp_column=profile.timestamp_column,
            start=profile.start,
            end=profile.end,
            span_seconds=profile.span_seconds,
            median_gap_seconds=profile.median_gap_seconds,
            max_gap_seconds=profile.max_gap_seconds,
            entities={
                kind: [list(item) for item in values]
                for kind, values in profile.entity_counts.items()
            },
        )
        self.journal.emit(
            "profile",
            "checkpoint",
            "Structure is known before any detection runs",
            f"{len(profile.entity_counts.get('actors', ()))} actors, "
            f"{len(profile.entity_counts.get('tools', ()))} tools, "
            f"{len(profile.entity_counts.get('resources', ()))} resources observed.",
            entity_kinds=sorted(self.bundle.profile.entity_counts),
        )

    def _scan_structure(self) -> None:
        self.structure = scan(self.bundle)
        counts = self.structure.counts()
        evaluated = sum(1 for item in self.structure.evaluations if item.status != "skipped")
        skipped = sum(1 for item in self.structure.evaluations if item.status == "skipped")
        for finding in self.structure.findings:
            self.journal.emit(
                "structure",
                "finding",
                finding.title,
                finding.detail,
                finding_id=finding.finding_id,
                rule_id=finding.rule_id,
                severity=finding.severity,
                category=finding.category,
                evidence_event_ids=list(finding.evidence_event_ids),
                basis=list(finding.basis),
                hint=finding.hint,
            )
        self.journal.emit(
            "structure",
            "step",
            f"{len(self.structure.findings)} structural findings",
            f"{evaluated} rules evaluated, {skipped} skipped for missing fields.",
            counts=counts,
            evaluated=evaluated,
            skipped=skipped,
        )
        self.journal.emit(
            "structure",
            "checkpoint",
            "Schema and behaviour loopholes mapped",
            f"Highest severity: {highest_severity(self.structure.findings) or 'none'}.",
            finding_ids=[finding.finding_id for finding in self.structure.findings],
            counts=counts,
        )

    def _detect(self, *, allow_fallback: bool) -> None:
        if self.detector is not None and self.bundle.model_frame is not None:
            try:
                self.signals = tuple(self.detector.predict(self.bundle.model_frame))
                self.detection_path = "trained_models"
                self.detection_note = "XGBoost, logistic regression and isolation forest scored every row independently."
            except Exception as error:  # the model path must never hide the structural path
                if not allow_fallback:
                    raise
                self.detection_path = "structural_rules"
                self.detection_note = (
                    f"Trained models unavailable ({type(error).__name__}); structural rules scored the rows instead."
                )
                self.journal.emit(
                    "detect",
                    "step",
                    "Model path unavailable, continuing structurally",
                    str(error)[:400],
                    error=type(error).__name__,
                )
        else:
            self.detection_path = "structural_rules"
            if self.detector is None:
                self.detection_note = "No trained model was attached; structural rules scored the rows."
            else:
                self.detection_note = (
                    "The uploaded rows do not carry every trained-model feature, so structural rules scored them."
                )
        if not self.signals:
            self.signals = _structural_signals(self.bundle, self.structure or scan(self.bundle))
        self.threshold = _FLAGGED_AT if self.detection_path == "trained_models" else _STRUCTURAL_AT
        if self.detection_path != "trained_models":
            self.signals = tuple(
                DetectorSignal(signal.event_id, signal.score, signal.score >= self.threshold, signal.sources)
                for signal in self.signals
            )
        flagged = [signal for signal in self.signals if signal.flagged]
        top = sorted(self.signals, key=lambda item: -item.score)[:8]
        self.journal.emit(
            "detect",
            "step",
            f"{len(flagged)} of {len(self.signals)} events carried a detection signal",
            self.detection_note,
            path=self.detection_path,
            flagged=len(flagged),
            scored=len(self.signals),
            threshold=self.threshold,
            top=[signal.to_dict() for signal in top],
        )
        for signal in flagged[:10]:
            labels = ", ".join(str(source.get("label")) for source in signal.sources[:4])
            self.journal.emit(
                "detect",
                "signal",
                f"Signal on {signal.event_id}",
                labels or "model signal",
                event_id=signal.event_id,
                score=round(signal.score, 4),
                sources=[jsonable(source) for source in signal.sources],
            )
        self.journal.emit(
            "detect",
            "checkpoint",
            "Independent signals recorded",
            f"Detection path: {self.detection_path}.",
            flagged_event_ids=[signal.event_id for signal in flagged],
        )

    def _investigate(self) -> None:
        if not self.signals:
            raise PipelineError("no events were scored")
        best = max(self.signals, key=lambda item: (item.score, item.flagged))
        if not best.flagged:
            self.state = RunState.FAILED
            self.journal.emit(
                "investigate",
                "step",
                "No event crossed the review threshold",
                f"Highest score was {best.score:.2f}; nothing was escalated.",
                threshold=self.threshold,
                highest=round(best.score, 4),
            )
            self.journal.emit(
                "investigate",
                "checkpoint",
                "Analysis complete: nothing to escalate",
                "The structural findings still stand on their own; no case was opened and no control is proposed.",
                escalated=False,
            )
            return
        event = next(item for item in self.bundle.events if item.event_id == best.event_id)
        linked = tuple(
            finding
            for finding in (self.structure.findings if self.structure else ())
            if best.event_id in finding.evidence_event_ids
        )
        ordered_linked = tuple(sorted(linked, key=lambda finding: severity_rank(finding.severity)))
        sources_seqs = [
            signal.seq
            for signal in self.journal.of(stage="detect", kind="signal")
            if signal.data.get("event_id") == event.event_id
        ]
        hypotheses = tuple(
            {
                "statement": hypothesis,
                "status": status,
            }
            for hypothesis, status in (
                (
                    f"Agent '{event.actor or 'unknown'}' acted outside the scope its task requires.",
                    "supported" if any(item.category in ("authority", "blast_radius", "exposure") for item in ordered_linked) else "needs_evidence",
                ),
                (
                    "The observed resource access is consistent with a compromised or over-broad credential.",
                    "supported" if any(item.category in ("secrets", "identity") for item in ordered_linked) else "needs_evidence",
                ),
                (
                    "Collection itself is complete enough for this conclusion.",
                    "needs_evidence" if any(item.category == "observability" for item in ordered_linked) else "supported",
                ),
            )
        )
        timeline = (
            {"step": "case_opened", "detail": f"Case opened on {event.event_id} with score {best.score:.2f}."},
            {"step": "signals_aligned", "detail": f"{len(best.sources)} independent signal(s) attached."},
            {"step": "structure_linked", "detail": f"{len(ordered_linked)} structural finding(s) cite this event."},
            {"step": "hypotheses_stated", "detail": f"{len(hypotheses)} hypotheses recorded with status."},
        )
        self.case = CaseFile(
            case_id=f"case:{self.journal.run_id}:{event.event_id}",
            event_id=event.event_id,
            detection_path=self.detection_path,
            score=best.score,
            signals=(best.to_dict(),),
            findings=ordered_linked,
            hypotheses=hypotheses,
            questions=(
                "What task was this agent asked to perform, and does that task justify the target?",
                "Which credential did the agent use, and who can rotate it?",
                "Was the same target reached successfully before this run?",
            ),
            limitations=(
                "Structural rules infer risk from schema and values; they do not prove compromise.",
                "No infrastructure, credential or production system is contacted by this run.",
            ),
            timeline=timeline,
        )
        self.journal.emit(
            "investigate",
            "step",
            f"Case opened on {event.event_id}",
            f"Score {best.score:.2f} from {self.detection_path}.",
            case_id=self.case.case_id,
            event_id=event.event_id,
            actor=event.actor,
            action=event.action,
            resource=event.resource,
            outcome=event.outcome,
            signal_seq=sources_seqs,
        )
        for hypothesis in hypotheses:
            self.journal.emit(
                "investigate",
                "checkpoint",
                hypothesis["statement"],
                f"Hypothesis status: {hypothesis['status']}",
                status=hypothesis["status"],
            )
        self.journal.emit(
            "investigate",
            "checkpoint",
            "Evidence packet assembled",
            f"{len(ordered_linked)} structural finding(s) and {len(best.sources)} signal(s) attached to the case.",
            finding_ids=[finding.finding_id for finding in ordered_linked],
            questions=list(self.case.questions),
        )

    def _red(self) -> None:
        assert self.case is not None
        scenario_id, rationale, basis = _scenario_for(self.bundle, self.case.event_id)
        self.scenario_rationale, self.scenario_basis = rationale, basis
        scenario = scenario_definition(scenario_id)
        path: AttackPath = evaluate_reachability(scenario.graph, self.environment.current_state)
        evidence_ids = tuple(finding.finding_id for finding in self.case.findings) or (
            f"event:{self.case.event_id}",
        )
        self.finding = RedAgentFinding(
            finding_id=f"red:{scenario_id}:{self.case.case_id}",
            investigation_id=self.case.case_id,
            event_id=self.case.event_id,
            scenario_id=scenario_id,
            candidate_path=path,
            preconditions=tuple(basis),
            supporting_model_signal_ids=tuple(
                str(source.get("source")) for source in self.case.signals[0].get("sources", ())
            ) or ("observed:structure",),
            supporting_evidence_reference_ids=evidence_ids,
            explanation=(
                f"{rationale} The bounded traversal "
                + ("reaches" if path.reachable else "cannot reach")
                + f" the target through {len(path.edge_ids)} edge(s) in the isolated graph."
            ),
            limitations=(
                "Simulation only; not evidence of compromise in real infrastructure.",
                "The scenario graph is a fixed, reviewable model, not a live network scan.",
            ),
            simulation_only=True,
        )
        exposure = graph_exposure(scenario.graph, self.environment.current_state)
        names = {node.node_id: node.display_name for node in scenario.graph.nodes}
        self.journal.emit(
            "red",
            "step",
            f"Modelled scenario '{scenario_id}'",
            rationale,
            scenario_id=scenario_id,
            basis=list(basis),
            control_id=scenario.control_id,
            reachable=path.reachable,
            path=[names[node_id] for node_id in path.node_ids],
            exposure=exposure,
        )
        self.journal.emit(
            "red",
            "checkpoint",
            "Candidate path computed from the graph and controls",
            f"{len(path.node_ids)} nodes, {len(path.edge_ids)} edges on the path; target "
            + ("reachable" if path.reachable else "blocked") + ".",
            route_edge_ids=list(path.edge_ids),
        )

    def _blue(self) -> None:
        assert self.case is not None and self.finding is not None
        scenario = scenario_definition(self.finding.scenario_id)
        evidence_ids = tuple(
            finding.finding_id for finding in self.case.findings
        ) or (f"signal:{self.case.event_id}",)
        severity = highest_severity(self.case.findings) or "medium"
        self.recommendation = DefensiveRecommendation(
            recommendation_id=f"recommendation:{self.finding.finding_id}",
            investigation_id=self.case.case_id,
            red_finding_id=self.finding.finding_id,
            scenario_id=self.finding.scenario_id,
            target_control_id=scenario.control_id,
            title=RECOMMENDATION_TITLES.get(
                self.finding.scenario_id, "Apply the simulated mitigating control"
            ),
            rationale=(
                f"A reachable path exists only in the isolated graph. Setting '{scenario.control_id}' "
                "removes every route that crosses the blocked edges, which the verifier recomputes."
            ),
            supporting_evidence_ids=evidence_ids,
            expected_security_effect=f"Simulated {scenario.control_id} becomes active.",
            expected_verifier_condition="Recomputed simulated path is blocked.",
            operational_impact="Simulation-only control transition; no infrastructure is changed.",
            priority="high" if severity in ("critical", "high") else "medium",
        )
        self.journal.emit(
            "blue",
            "step",
            f"Recommendation ready: {self.recommendation.title}",
            self.recommendation.rationale,
            recommendation_id=self.recommendation.recommendation_id,
            control_id=scenario.control_id,
            priority=self.recommendation.priority,
            evidence_ids=list(evidence_ids),
        )
        self.journal.emit(
            "blue",
            "checkpoint",
            "Autonomy stops here: operator approval required",
            "No control is applied until a named operator approves the recommendation.",
            approval_required=True,
        )
        self.state = RunState.AWAITING_APPROVAL

    # -- decision ----------------------------------------------------------
    def approve(self, operator: str, note: str = "") -> VerificationResult:
        self._require(RunState.AWAITING_APPROVAL)
        assert self.recommendation is not None and self.finding is not None
        if not isinstance(operator, str) or not operator.strip():
            raise PipelineError("an approving operator must be named")
        approval = ApprovalEvent(
            approval_id=f"approval:{self.recommendation.recommendation_id}:1",
            recommendation_id=self.recommendation.recommendation_id,
            investigation_id=self.recommendation.investigation_id,
            operator_identity=operator.strip(),
            decision=ApprovalDecision.APPROVED,
            timestamp=_now(),
            note=note[:500],
        )
        self.approval = approval
        self.journal.emit(
            "approval",
            "decision",
            f"Approved by {approval.operator_identity}",
            note or "No note supplied.",
            approval_id=approval.approval_id,
            recommendation_id=approval.recommendation_id,
            decision=approval.decision.value,
        )
        self.audit = self.environment.apply(self.recommendation, approval)
        # Exposure changed: any cached attack-graph payload is now stale.
        self._attack_graph = None
        self.journal.emit(
            "remediate",
            "audit",
            f"Simulated control '{self.audit.control_id}' applied",
            f"before={self.audit.before_state} after={self.audit.after_state} inside {self.audit.environment_id}",
            audit_id=self.audit.audit_id,
            control_id=self.audit.control_id,
            before_state=self.audit.before_state,
            after_state=self.audit.after_state,
        )
        self.verification = DemoVerifier().verify(
            self.finding, self.recommendation, approval, self.audit, self.environment
        )
        steps = [
            {"sequence": step.sequence, "name": step.name, "passed": step.passed, "detail": step.detail}
            for step in self.verification.steps
        ]
        self.journal.emit(
            "verify",
            "step",
            f"Verification {self.verification.status.value}: {self.verification.outcome}",
            self.verification.explanation,
            outcome=self.verification.outcome,
            before_reachable=self.verification.before_graph_reachable,
            after_reachable=self.verification.after_graph_reachable,
            steps=steps,
            checks=[
                {"name": check.name, "passed": check.passed, "explanation": check.explanation}
                for check in self.verification.checks
            ],
        )
        self.journal.emit(
            "verify",
            "checkpoint",
            "Independent recomputation finished",
            f"{sum(1 for step in steps if step['passed'])} of {len(steps)} checks passed.",
            passed=sum(1 for step in steps if step["passed"]),
            total=len(steps),
        )
        self.state = (
            RunState.VERIFIED
            if self.verification.status is VerificationStatus.VERIFIED
            else RunState.FAILED
        )
        self.journal.emit(
            "report",
            "step",
            "Report sources finalised",
            f"Run finished in state '{self.state.value}'.",
            digest=self.journal.digest(),
            state=self.state.value,
        )
        return self.verification

    def decline(self, operator: str, note: str = "") -> None:
        self._require(RunState.AWAITING_APPROVAL)
        assert self.recommendation is not None
        if not isinstance(operator, str) or not operator.strip():
            raise PipelineError("a deciding operator must be named")
        self.approval = ApprovalEvent(
            approval_id=f"approval:{self.recommendation.recommendation_id}:1",
            recommendation_id=self.recommendation.recommendation_id,
            investigation_id=self.recommendation.investigation_id,
            operator_identity=operator.strip(),
            decision=ApprovalDecision.DECLINED,
            timestamp=_now(),
            note=note[:500],
        )
        self.journal.emit(
            "approval",
            "decision",
            f"Declined by {self.approval.operator_identity}",
            note or "No note supplied.",
            approval_id=self.approval.approval_id,
            recommendation_id=self.approval.recommendation_id,
            decision=self.approval.decision.value,
        )
        self.state = RunState.DECLINED
        self.journal.emit(
            "report",
            "step",
            "Report sources finalised",
            "Run finished in state 'declined'; nothing was applied.",
            digest=self.journal.digest(),
            state=self.state.value,
        )

    def _require(self, state: RunState) -> None:
        if self.state is not state:
            raise PipelineError(f"run is '{self.state.value if self.state else 'unstarted'}', not '{state.value}'")

    # -- views -------------------------------------------------------------
    def progress(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        finished = self.state in (RunState.VERIFIED, RunState.DECLINED, RunState.FAILED)
        for stage, label in STAGES:
            events = self.journal.of(stage=stage)
            if events:
                status = "done"
                detail = events[-1].title
            elif stage == "approval" and self.state is RunState.AWAITING_APPROVAL:
                status = "action"
                detail = "Waiting for a named operator"
            elif stage in ("remediate", "verify") and self.state is RunState.DECLINED:
                status = "skipped"
                detail = "Declined: nothing applied"
            elif stage == "report" and finished:
                status = "done"
                detail = "Report available from the journal"
            elif stage in ("remediate", "verify", "report"):
                status = "gated"
                detail = "Runs only after approval"
            else:
                status = "pending"
                detail = "Not reached"
            result.append(
                {
                    "stage": stage,
                    "label": label,
                    "status": status,
                    "detail": detail,
                    "events": len(events),
                    "seq": events[-1].seq if events else None,
                }
            )
        return result

    def exposure(self) -> dict[str, Any]:
        if self.finding is None:
            return {}
        scenario = scenario_definition(self.finding.scenario_id)
        return graph_exposure(scenario.graph, self.environment.current_state)

    def metrics(self) -> dict[str, Any]:
        counts = self.structure.counts() if self.structure else {}
        flagged = [signal for signal in self.signals if signal.flagged]
        return {
            "events": self.bundle.row_count,
            "columns": self.bundle.profile.column_count,
            "actors": len(self.bundle.profile.entity_counts.get("actors", ())),
            "tools": len(self.bundle.profile.entity_counts.get("tools", ())),
            "resources": len(self.bundle.profile.entity_counts.get("resources", ())),
            "findings": len(self.structure.findings) if self.structure else 0,
            "critical": counts.get("critical", 0),
            "high": counts.get("high", 0),
            "medium": counts.get("medium", 0),
            "low": counts.get("low", 0),
            "flagged": len(flagged),
            "scored": len(self.signals),
            "case_score": round(self.case.score, 4) if self.case else None,
            "journal_events": len(self.journal.events),
            "checkpoints": self.journal.count(kind="checkpoint"),
        }

    def graph(self, mode: str = "structure") -> dict[str, Any]:
        if mode == "structure":
            if self._structure_graph is None:
                self._structure_graph = structure_graph(
                    self.bundle, tuple(self.structure.findings) if self.structure else ()
                )
            return self._structure_graph
        if mode == "attack":
            if self._attack_graph is None:
                assert self.finding is not None
                exposure = self.exposure()
                event = next(
                    (item for item in self.bundle.events if item.event_id == self.case.event_id),
                    None,
                )
                self._attack_graph = attack_graph(
                    self.finding.scenario_id,
                    self.environment.current_state,
                    exposure,
                    evidence_event_id=self.case.event_id if self.case else None,
                    evidence_label=(
                        f"{event.actor or 'unknown'} → {event.resource or event.action or event.event_id}"
                        if event
                        else None
                    ),
                    path_edge_ids=self.finding.candidate_path.edge_ids,
                    path_node_ids=self.finding.candidate_path.node_ids,
                )
            return self._attack_graph
        raise PipelineError("graph mode must be 'structure' or 'attack'")

    def report(self) -> dict[str, Any]:
        sequences = self.journal.stage_sequences()
        findings = tuple(self.structure.findings) if self.structure else ()
        verification = (
            {
                "status": self.verification.status.value,
                "outcome": self.verification.outcome,
                "explanation": self.verification.explanation,
                "before_reachable": self.verification.before_graph_reachable,
                "after_reachable": self.verification.after_graph_reachable,
                "checks": [
                    {"name": check.name, "passed": check.passed, "explanation": check.explanation}
                    for check in self.verification.checks
                ],
                "steps": [
                    {
                        "sequence": step.sequence,
                        "name": step.name,
                        "passed": step.passed,
                        "detail": step.detail,
                    }
                    for step in self.verification.steps
                ],
            }
            if self.verification
            else None
        )
        report: dict[str, Any] = {
            "run_id": self.journal.run_id,
            "generated_at": default_clock(),
            "state": self.state.value if self.state else "running",
            "digest": self.journal.digest(),
            "source": {
                "name": self.bundle.source_name,
                "format": self.bundle.format,
                "format_label": self.bundle.format_label,
                "rows": self.bundle.row_count,
                "columns": self.bundle.profile.column_count,
                "span": format_span(self.bundle.profile),
                "start": self.bundle.profile.start,
                "end": self.bundle.profile.end,
            },
            "profile": {
                "columns": describe_columns(self.bundle),
                "entities": {
                    kind: [list(item) for item in values]
                    for kind, values in self.bundle.profile.entity_counts.items()
                },
                "notes": list(self.bundle.notes),
            },
            "structure": self.structure.to_dict() if self.structure else {"findings": [], "evaluations": []},
            "detection": {
                "path": self.detection_path,
                "note": self.detection_note,
                "flagged": [signal.to_dict() for signal in self.signals if signal.flagged],
                "scored": len(self.signals),
                "threshold": self.threshold,
            },
            "case": self.case.to_dict() if self.case else None,
            "scenario": {
                "scenario_id": self.finding.scenario_id if self.finding else None,
                "rationale": self.scenario_rationale,
                "basis": list(self.scenario_basis),
            },
            "red": self.finding.to_dict() if self.finding else None,
            "exposure": self.exposure(),
            "recommendation": self.recommendation.to_dict() if self.recommendation else None,
            "approval": self.approval.to_dict() if self.approval else None,
            "audit": self.audit.to_dict() if self.audit else None,
            "verification": verification,
            "environment": {
                "environment_id": self.environment.environment_id,
                "initial_state": self.environment.initial_state,
                "current_state": self.environment.current_state,
            },
            "limitations": [
                "Simulation only: no infrastructure, credential or network is touched.",
                "Structural findings describe the telemetry's schema and values, not proven attacks.",
                "Every figure in this report is derived from the cited journal events.",
            ],
            "metrics": self.metrics(),
            "sources": sequences,
            "journal": self.journal.to_dict(),
        }
        jsonable(report)
        return report

    def report_json(self) -> str:
        import json

        return json.dumps(self.report(), indent=2, ensure_ascii=False)
