"""Structural loophole analysis over any telemetry bundle.

Every rule is a statement about the file itself (its schema or its values), and
every finding cites the event IDs that triggered it.  Rules whose required
fields are absent are reported as skipped with the missing field, never silently
dropped, so the console can show what was and was not examined.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

import pandas as pd

from asteria_ingest import (
    TelemetryBundle,
    _FAILURE_OUTCOME,
    _INLINE_SECRET,
    _SENSITIVE_RESOURCE,
    _WILDCARD_SCOPE,
    _scalar,
    _to_datetime,
)

SEVERITIES = ("critical", "high", "medium", "low")
_SEVERITY_RANK = {name: index for index, name in enumerate(SEVERITIES)}


@dataclass(frozen=True)
class StructureFinding:
    finding_id: str
    rule_id: str
    severity: str
    category: str
    title: str
    detail: str
    evidence_event_ids: tuple[str, ...]
    basis: tuple[str, ...]
    hint: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "rule_id": self.rule_id,
            "severity": self.severity,
            "category": self.category,
            "title": self.title,
            "detail": self.detail,
            "evidence_event_ids": list(self.evidence_event_ids),
            "basis": list(self.basis),
            "hint": self.hint,
        }


@dataclass(frozen=True)
class RuleEvaluation:
    rule_id: str
    title: str
    status: str
    detail: str
    evidence_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "title": self.title,
            "status": self.status,
            "detail": self.detail,
            "evidence_count": self.evidence_count,
        }


@dataclass(frozen=True)
class StructureScan:
    findings: tuple[StructureFinding, ...]
    evaluations: tuple[RuleEvaluation, ...]

    def counts(self) -> dict[str, int]:
        result = {severity: 0 for severity in SEVERITIES}
        for finding in self.findings:
            result[finding.severity] += 1
        return result

    def to_dict(self) -> dict[str, Any]:
        return {
            "findings": [finding.to_dict() for finding in self.findings],
            "evaluations": [evaluation.to_dict() for evaluation in self.evaluations],
            "counts": self.counts(),
        }


def severity_rank(severity: str) -> int:
    return _SEVERITY_RANK.get(severity, len(SEVERITIES))


def highest_severity(findings: tuple[StructureFinding, ...]) -> str | None:
    if not findings:
        return None
    return min((finding.severity for finding in findings), key=severity_rank)


class _Builder:
    def __init__(self, bundle: TelemetryBundle) -> None:
        self.bundle = bundle
        self.frame = bundle.frame
        self.event_ids = tuple(event.event_id for event in bundle.events)
        self.findings: list[StructureFinding] = []
        self.evaluations: list[RuleEvaluation] = []

    # -- helpers -----------------------------------------------------------
    def column(self, canonical: str) -> str | None:
        return self.bundle.columns.get(canonical)

    def series(self, canonical: str) -> pd.Series | None:
        return self.bundle.series(canonical)

    def ids(self, mask: pd.Series, limit: int = 6) -> tuple[str, ...]:
        positions = list(mask[mask].index[:limit])
        return tuple(self.event_ids[index] for index in positions if index < len(self.event_ids))

    def note(self, rule_id: str, title: str, status: str, detail: str, evidence: int = 0) -> None:
        self.evaluations.append(RuleEvaluation(rule_id, title, status, detail, evidence))

    def add(
        self,
        rule_id: str,
        severity: str,
        category: str,
        title: str,
        detail: str,
        evidence: tuple[str, ...],
        basis: tuple[str, ...],
        hint: str,
    ) -> None:
        self.findings.append(
            StructureFinding(
                finding_id=f"S{len(self.findings) + 1:02d}-{rule_id}",
                rule_id=rule_id,
                severity=severity,
                category=category,
                title=title,
                detail=detail,
                evidence_event_ids=evidence,
                basis=basis,
                hint=hint,
            )
        )

    # -- rules -------------------------------------------------------------
    def attribution(self) -> None:
        rule, title = "attribution", "Activity attribution"
        actor_column = self.column("actor")
        if actor_column is None:
            self.add(
                rule,
                "medium",
                "identity",
                "Telemetry cannot attribute activity to an identity",
                f"{self.bundle.source_name} has no actor, user or agent field, so no event can be tied to a person, agent or service account.",
                self.event_ids[:5],
                ("schema",),
                "Add an actor/agent field at the collection point, or join this stream to an identity log.",
            )
            self.note(rule, title, "triggered", "No actor field exists in the schema.", 5)
            return
        blanks = self.frame[actor_column].map(_scalar).eq("")
        ratio = float(blanks.mean())
        if ratio > 0.05:
            evidence = self.ids(blanks)
            self.add(
                rule,
                "high",
                "identity",
                "Some events have no attributable actor",
                f"{ratio * 100:.0f}% of rows leave '{actor_column}' empty, which leaves those events unattributable during an investigation.",
                evidence,
                (actor_column,),
                "Reject unattributed events at ingestion or fill the actor from the authenticated session.",
            )
            self.note(rule, title, "triggered", f"{ratio * 100:.0f}% of rows have an empty actor.", len(evidence))
        else:
            self.note(rule, title, "clear", f"'{actor_column}' is populated on at least 95% of rows.")

    def wildcard_authority(self) -> None:
        rule, title = "wildcard_authority", "Wildcard or administrative authority"
        scope_column = self.column("scope")
        if scope_column is None:
            self.note(rule, title, "skipped", "No scope, permission or role field is present.")
            return
        values = self.frame[scope_column].astype(str)
        matched = values.str.contains(_WILDCARD_SCOPE, na=False)
        if not matched.any():
            self.note(rule, title, "clear", f"No wildcard or administrative value in '{scope_column}'.")
            return
        actor_column = self.column("actor")
        actors: list[str] = []
        if actor_column is not None:
            actors = sorted({_scalar(value) for value in self.frame.loc[matched, actor_column]} - {""})
        actor_text = ", ".join(actors[:3]) or "an unnamed principal"
        evidence = self.ids(matched)
        self.add(
            rule,
            "critical",
            "authority",
            "An agent holds authority far beyond one task",
            f"{actor_text} carries a wildcard or administrative value in '{scope_column}', so a single mistake or injection can reach every resource the runtime can see.",
            evidence,
            (scope_column,),
            "Replace the wildcard with the smallest permission set the agent's tasks require.",
        )
        self.note(rule, title, "triggered", f"{len(actors) or 1} principal(s) with wildcard authority.", len(evidence))

    def fan_out(self) -> None:
        rule, title = "fan_out", "Single agent spanning the estate"
        actor_column, resource_column = self.column("actor"), self.column("resource")
        if actor_column is None or resource_column is None:
            self.note(rule, title, "skipped", "Actor and resource fields are both required.")
            return
        working = self.frame[[actor_column, resource_column]].copy()
        working[actor_column] = working[actor_column].map(_scalar)
        working[resource_column] = working[resource_column].map(_scalar)
        working = working[(working[actor_column] != "") & (working[resource_column] != "")]
        resources = working[resource_column].nunique()
        if resources < 4 or working.empty:
            self.note(rule, title, "clear", f"Only {resources} distinct resources are referenced.")
            return
        grouped = working.groupby(actor_column)[resource_column].nunique().sort_values(ascending=False)
        top_actor, top_count = str(grouped.index[0]), int(grouped.iloc[0])
        threshold = max(4, math.ceil(resources * 0.6))
        if top_count < threshold:
            self.note(rule, title, "clear", f"The widest agent reaches {top_count} of {resources} resources.")
            return
        mask = working[actor_column].eq(top_actor)
        evidence = self.ids(mask.reindex(self.frame.index, fill_value=False))
        self.add(
            rule,
            "high",
            "blast_radius",
            "One agent reaches most of the resource estate",
            f"{top_actor} touches {top_count} of {resources} distinct resources, so its blast radius is effectively the whole environment.",
            evidence,
            (actor_column, resource_column),
            "Split the agent's tasks or bind each task to its own narrow credential.",
        )
        self.note(rule, title, "triggered", f"{top_actor} reaches {top_count}/{resources} resources.", len(evidence))

    def failure_cluster(self) -> None:
        rule, title = "failure_cluster", "Repeated denied or failed actions"
        outcome_column = self.column("outcome")
        if outcome_column is None:
            self.note(rule, title, "skipped", "No outcome, result or status field is present.")
            return
        failures = self.frame[outcome_column].astype(str).str.contains(_FAILURE_OUTCOME, na=False)
        total = int(failures.sum())
        if total < 3:
            self.note(rule, title, "clear", f"Only {total} failed or denied rows were found.")
            return
        actor_column = self.column("actor")
        worst_actor, worst_ratio, worst_count = "", 0.0, total
        if actor_column is not None:
            table = pd.DataFrame(
                {"actor": self.frame[actor_column].map(_scalar), "failed": failures}
            )
            table = table[table["actor"] != ""]
            grouped = table.groupby("actor")["failed"].agg(["sum", "count"])
            grouped["ratio"] = grouped["sum"] / grouped["count"]
            grouped = grouped.sort_values(["ratio", "sum"], ascending=False)
            if not grouped.empty:
                worst_actor = str(grouped.index[0])
                worst_ratio = float(grouped.iloc[0]["ratio"])
                worst_count = int(grouped.iloc[0]["sum"])
        mask = failures if not worst_actor else failures & self.frame[actor_column].map(_scalar).eq(worst_actor)
        evidence = self.ids(mask)
        actor_text = worst_actor or "the stream"
        ratio = worst_ratio if worst_actor else total / max(len(self.frame), 1)
        severity = "high" if ratio >= 0.5 and worst_count >= 5 else "medium"
        self.add(
            rule,
            severity,
            "behaviour",
            "An agent is repeatedly denied or failing",
            f"{actor_text} produced {worst_count} failed or denied actions ({ratio * 100:.0f}% of its rows); repeated denials often mean a task is probing beyond its grant.",
            evidence,
            (outcome_column, *((actor_column,) if actor_column else ())),
            "Alert on denial clusters and review the agent's intended task scope.",
        )
        self.note(rule, title, "triggered", f"{worst_count} failures on {actor_text}.", len(evidence))

    def timestamps(self) -> None:
        rule, title = "timeline", "Orderable timeline"
        timestamp_column = self.column("timestamp")
        if timestamp_column is None:
            self.add(
                rule,
                "medium",
                "observability",
                "Events cannot be ordered",
                f"{self.bundle.source_name} has no timestamp field, so an investigation cannot reconstruct sequence, dwell time or gaps.",
                self.event_ids[:4],
                ("schema",),
                "Record an event time at the source and keep it immutable through the pipeline.",
            )
            self.note(rule, title, "triggered", "No timestamp field exists in the schema.", 4)
            return
        parsed = _to_datetime(self.frame[timestamp_column])
        valid_ratio = float(parsed.notna().mean())
        if valid_ratio < 0.9:
            self.add(
                rule,
                "medium",
                "observability",
                "Timestamps are missing or unparseable",
                f"Only {valid_ratio * 100:.0f}% of '{timestamp_column}' values parse as a timestamp, so ordering is unreliable.",
                self.event_ids[:4],
                (timestamp_column,),
                "Enforce one ISO-8601 timestamp format at collection.",
            )
            self.note(rule, title, "triggered", f"{valid_ratio * 100:.0f}% of timestamps parse.", 4)
            return
        self.note(rule, title, "clear", f"'{timestamp_column}' parses on at least 90% of rows.")

    def inline_secrets(self) -> None:
        rule, title = "inline_secret", "Live secrets inside telemetry"
        hits: list[int] = []
        hit_columns: set[str] = set()
        for column in self.frame.columns:
            if pd.api.types.is_numeric_dtype(self.frame[column]):
                continue
            text = self.frame[column].astype(str)
            for position in text.index[text.str.contains(_INLINE_SECRET, na=False)]:
                hits.append(int(position))
                hit_columns.add(str(column))
        if not hits:
            self.note(rule, title, "clear", "No credential-shaped value was found in text fields.")
            return
        positions = sorted(set(hits))
        evidence = tuple(self.event_ids[index] for index in positions[:6] if index < len(self.event_ids))
        columns = ", ".join(sorted(hit_columns))
        self.add(
            rule,
            "critical",
            "secrets",
            "Telemetry contains credential material",
            f"{len(positions)} row(s) carry a bearer token, password or key in plain text ({columns}). Logs are copied, indexed and retained far beyond their source, so this is a durable exposure.",
            evidence,
            tuple(sorted(hit_columns)),
            "Redact credential values at the shipper and rotate anything that reached the store.",
        )
        self.note(rule, title, "triggered", f"{len(positions)} rows contain credential-shaped text.", len(evidence))

    def log_gap(self) -> None:
        rule, title = "log_gap", "Blind spot in the timeline"
        timestamp_column = self.column("timestamp")
        if timestamp_column is None:
            self.note(rule, title, "skipped", "A parsed timestamp field is required.")
            return
        parsed = _to_datetime(self.frame[timestamp_column])
        ordered = parsed.dropna().sort_values()
        if len(ordered) < 4:
            self.note(rule, title, "clear", "Too few timestamped rows to measure a gap.")
            return
        gaps = ordered.drop_duplicates().diff().dropna().dt.total_seconds()
        if gaps.empty:
            self.note(rule, title, "clear", "All events share one timestamp.")
            return
        median = float(gaps.median())
        maximum = float(gaps.max())
        threshold = max(60.0, median * 6) if median > 0 else 60.0
        if maximum < threshold:
            self.note(rule, title, "clear", f"The largest gap is {maximum:.0f}s.")
            return
        unique = ordered.drop_duplicates()
        deltas = unique.diff().dt.total_seconds()
        position = int(deltas.idxmax())
        previous = unique.loc[:position].iloc[-2]
        after = unique.loc[position]
        evidence = tuple(
            self.event_ids[index]
            for index in parsed.index[(parsed == previous) | (parsed == after)][:4]
            if index < len(self.event_ids)
        )
        minutes = maximum / 60
        severity = "medium" if maximum >= max(300.0, median * 12) else "low"
        self.add(
            rule,
            severity,
            "observability",
            "Collection stopped for a stretch of the run",
            f"No telemetry arrived for {minutes:.1f} minutes between {previous.isoformat()} and {after.isoformat()}, while the normal interval is {median:.0f}s. Activity in that window is invisible.",
            evidence,
            (timestamp_column,),
            "Add a heartbeat and alert when an agent's event stream goes quiet.",
        )
        self.note(rule, title, "triggered", f"Largest gap is {minutes:.1f} minutes.", len(evidence))

    def sensitive_exposure(self) -> None:
        rule, title = "sensitive_exposure", "Sensitive resources reachable by a weak principal"
        resource_column, actor_column = self.column("resource"), self.column("actor")
        scope_column, outcome_column = self.column("scope"), self.column("outcome")
        if resource_column is None or actor_column is None:
            self.note(rule, title, "skipped", "Actor and resource fields are both required.")
            return
        sensitive = self.frame[resource_column].astype(str).str.contains(_SENSITIVE_RESOURCE, na=False)
        if not sensitive.any():
            self.note(rule, title, "clear", "No resource name matches a sensitive pattern.")
            return
        wildcard_actors: set[str] = set()
        if scope_column is not None:
            wildcard = self.frame[scope_column].astype(str).str.contains(_WILDCARD_SCOPE, na=False)
            wildcard_actors = set(self.frame.loc[wildcard, actor_column].map(_scalar)) - {""}
        risky = sensitive.copy()
        if wildcard_actors:
            risky &= self.frame[actor_column].map(_scalar).isin(wildcard_actors)
        else:
            risky = pd.Series(False, index=self.frame.index)
        if not risky.any():
            risky = sensitive & (
                self.frame[outcome_column].astype(str).str.contains(_FAILURE_OUTCOME, na=False)
                if outcome_column is not None
                else False
            )
        if not risky.any():
            self.note(rule, title, "clear", f"{int(sensitive.sum())} sensitive rows, none tied to a weak principal.")
            return
        names = sorted(set(self.frame.loc[sensitive, resource_column].map(_scalar)))[:4]
        actors = sorted(set(self.frame.loc[risky, actor_column].map(_scalar)) - {""})[:3]
        evidence = self.ids(risky)
        self.add(
            rule,
            "high",
            "exposure",
            "Sensitive resources sit behind an over-broad agent",
            f"{', '.join(actors) or 'An unnamed principal'} reaches sensitive targets ({', '.join(names)}). With wildcard authority or repeated denials on the same targets, one compromised agent exposes them all.",
            evidence,
            (resource_column, actor_column, *((scope_column,) if scope_column else ())),
            "Separate sensitive resources behind a distinct credential and require per-action approval.",
        )
        self.note(rule, title, "triggered", f"{len(evidence)} risky rows touching sensitive resources.", len(evidence))

    def ownership(self) -> None:
        rule, title = "ownership", "Agent ownership"
        actor_column, owner_column = self.column("actor"), self.column("owner")
        if actor_column is None:
            self.note(rule, title, "skipped", "No actor field to attach an owner to.")
            return
        if owner_column is None:
            self.add(
                rule,
                "medium",
                "governance",
                "Agents have no recorded owner",
                "Nothing in the telemetry says which team owns each agent, so a risky agent has no accountable responder and no owner to disable it.",
                self.event_ids[:4],
                (actor_column,),
                "Require an owner or owning service on every agent registration.",
            )
            self.note(rule, title, "triggered", "No owner or team field exists.", 4)
            return
        blanks = self.frame[owner_column].map(_scalar).eq("")
        actors = sorted(set(self.frame.loc[blanks, actor_column].map(_scalar)) - {""})
        if blanks.any() and actors:
            evidence = self.ids(blanks)
            self.add(
                rule,
                "medium",
                "governance",
                "Some agents are unowned",
                f"{len(actors)} agent(s) have no owner value ({', '.join(actors[:3])}), leaving no accountable team for containment.",
                evidence,
                (owner_column,),
                "Block registration of agents without an owner.",
            )
            self.note(rule, title, "triggered", f"{len(actors)} agents have no owner.", len(evidence))
        else:
            self.note(rule, title, "clear", f"'{owner_column}' is populated for every attributed row.")

    def numeric_outlier(self) -> None:
        rule, title = "measurement_outlier", "Measurement outliers"
        candidates = [
            column for column in self.frame.columns
            if pd.api.types.is_numeric_dtype(self.frame[column])
            and not pd.api.types.is_bool_dtype(self.frame[column])
            and self.frame[column].nunique(dropna=True) >= 8
        ]
        if not candidates or len(self.frame) < 10:
            self.note(rule, title, "skipped", "Too few numeric rows or columns to measure a distribution.")
            return
        best: tuple[float, str, int] | None = None
        for column in candidates[:12]:
            numeric = pd.to_numeric(self.frame[column], errors="coerce")
            deviation = (numeric - numeric.mean()).abs()
            std = float(numeric.std(ddof=0))
            if not std or math.isnan(std):
                continue
            score = float(deviation.max() / std)
            if best is None or score > best[0]:
                best = (score, str(column), int(deviation.idxmax()))
        if best is None or best[0] < 4:
            self.note(rule, title, "clear", "No column exceeds four standard deviations.")
            return
        score, column, position = best
        self.add(
            rule,
            "low",
            "anomaly",
            "A measurement sits far outside its own distribution",
            f"'{column}' has a value {score:.1f} standard deviations from the column mean at row {position + 1}; this is a measurement outlier, not a verdict.",
            (self.event_ids[position],) if position < len(self.event_ids) else (),
            (column,),
            "Inspect the raw row before treating it as malicious.",
        )
        self.note(rule, title, "triggered", f"'{column}' reaches {score:.1f} standard deviations.", 1)


# The evaluated rule set, declared once so coverage claims in the UI are the
# same list this module actually runs.
RULE_METHODS: tuple[str, ...] = (
    "attribution",
    "timestamps",
    "wildcard_authority",
    "fan_out",
    "failure_cluster",
    "sensitive_exposure",
    "ownership",
    "inline_secrets",
    "log_gap",
    "numeric_outlier",
)


def rule_count() -> int:
    return len(RULE_METHODS)


def scan(bundle: TelemetryBundle) -> StructureScan:
    """Evaluate every structural rule against one bundle."""

    builder = _Builder(bundle)
    for name in RULE_METHODS:
        rule = getattr(builder, name)
        try:
            rule()
        except (KeyError, TypeError, ValueError) as error:  # pragma: no cover - defensive
            builder.note(name, name, "error", f"Rule could not complete: {error}")
    return StructureScan(tuple(builder.findings), tuple(builder.evaluations))
