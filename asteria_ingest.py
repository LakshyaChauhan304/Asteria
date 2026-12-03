"""Format-agnostic telemetry ingestion and structural profiling.

Asteria is not tied to one dataset.  This module accepts three shapes of input
and normalises all of them into the same bundle:

* ``unsw_nb15``  - network-flow rows that carry the trained model features;
* ``event_log``  - agent / application telemetry with actor, action, resource
  and outcome fields (CSV, JSON array or JSON Lines);
* ``table``      - any other tabular telemetry that can only be profiled
  structurally.

The profiler describes what is actually in the file: column kinds, null ratios,
distinct values, timestamp coverage and the entities (actors, tools, resources)
the rows mention.  Nothing here guesses a value that is not present.
"""

from __future__ import annotations

import io
import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping

import pandas as pd

UNSW = "unsw_nb15"
EVENT_LOG = "event_log"
TABLE = "table"

FORMAT_LABELS = {
    UNSW: "UNSW-NB15 network flows",
    EVENT_LOG: "Agent / application event log",
    TABLE: "Generic telemetry table",
}

DEFAULT_MAX_ROWS = 400

_ALIASES: dict[str, tuple[str, ...]] = {
    "timestamp": (
        "timestamp", "ts", "time", "@timestamp", "event_time", "eventtime",
        "datetime", "logged_at", "occurred_at", "date",
    ),
    "actor": (
        "actor", "actor_id", "user", "user_id", "username", "principal",
        "agent", "agent_id", "caller", "identity", "subject", "service_account",
    ),
    "action": (
        "action", "operation", "event_action", "event_type", "event", "method",
        "activity", "verb",
    ),
    "tool": ("tool", "tool_name", "function", "command", "capability", "plugin"),
    "resource": (
        "resource", "resource_id", "target", "object", "path", "endpoint",
        "destination", "dataset", "table", "bucket", "queue",
    ),
    "outcome": ("outcome", "result", "status", "decision", "error", "level"),
    "source_ip": ("source_ip", "src_ip", "client_ip", "ip", "remote_addr", "source_address"),
    "scope": ("scope", "scopes", "permissions", "permission", "role", "roles", "authority", "grant"),
    "owner": ("owner", "team", "service_owner", "owner_team", "owning_team", "business_unit"),
    "credential": (
        "credential", "credentials", "token", "api_key", "authorization",
        "auth_header", "secret",
    ),
}

_EVENT_ID_ALIASES = ("event_id", "eventid", "id", "uuid", "trace_id", "span_id")
_SENSITIVE_RESOURCE = re.compile(
    r"(?:prod|secret|vault|credential|admin|root|billing|payment|pii|customer|audit[-_]?log|"
    r"backup|private|keychain|token)",
    re.IGNORECASE,
)
_WILDCARD_SCOPE = re.compile(r"(?:^|[\s,;|])\*(?:$|[\s,;|])|admin|superuser|owner|full[-_ ]?access", re.IGNORECASE)
_FAILURE_OUTCOME = re.compile(r"fail|denied|deny|error|refus|reject|401|403|500|timeout|forbidden", re.IGNORECASE)
_INLINE_SECRET = re.compile(
    r"(?:bearer\s+[a-z0-9._\-]{8,}|password\s*[:=]\s*\S+|api[_-]?key\s*[:=]\s*\S+|"
    r"token\s*[:=]\s*\S+|secret\s*[:=]\s*\S+|eyj[a-z0-9_\-]{10,}\.)",
    re.IGNORECASE,
)


class TelemetryError(ValueError):
    """Raised when a supplied telemetry file cannot be read safely."""


@dataclass(frozen=True)
class ColumnProfile:
    name: str
    kind: str
    null_ratio: float
    distinct: int
    examples: tuple[str, ...]


@dataclass(frozen=True)
class TelemetryProfile:
    row_count: int
    column_count: int
    columns: tuple[ColumnProfile, ...]
    timestamp_column: str | None
    start: str | None
    end: str | None
    span_seconds: float | None
    median_gap_seconds: float | None
    max_gap_seconds: float | None
    entity_counts: dict[str, tuple[tuple[str, int], ...]]
    numeric_summary: dict[str, tuple[float, float, float]]


@dataclass(frozen=True)
class TelemetryEvent:
    event_id: str
    timestamp: str | None
    actor: str | None
    tool: str | None
    action: str | None
    resource: str | None
    outcome: str | None
    source_ip: str | None
    extra: dict[str, str]

    @property
    def label(self) -> str:
        return self.resource or self.action or self.event_id


@dataclass
class TelemetryBundle:
    source_name: str
    format: str
    frame: pd.DataFrame
    events: tuple[TelemetryEvent, ...]
    profile: TelemetryProfile
    columns: dict[str, str]
    event_id_column: str | None
    notes: tuple[str, ...]
    model_frame: pd.DataFrame | None
    model_missing_features: tuple[str, ...]

    @property
    def row_count(self) -> int:
        return self.profile.row_count

    @property
    def format_label(self) -> str:
        return FORMAT_LABELS.get(self.format, self.format)

    @property
    def event_ids(self) -> tuple[str, ...]:
        return tuple(event.event_id for event in self.events)

    @property
    def has_actor_signal(self) -> bool:
        return "actor" in self.columns

    @property
    def has_tool_signal(self) -> bool:
        return "tool" in self.columns

    def series(self, canonical: str) -> pd.Series | None:
        column = self.columns.get(canonical)
        if column is None or column not in self.frame.columns:
            return None
        return self.frame[column]

    def value(self, event: TelemetryEvent, canonical: str) -> str | None:
        return getattr(event, canonical, None)


def _model_features(root: Path) -> tuple[str, ...]:
    metadata_path = root / "models" / "model_metadata.json"
    try:
        payload = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ()
    features = payload.get("input_features")
    if not isinstance(features, list) or not all(isinstance(item, str) for item in features):
        return ()
    return tuple(features)


def _read_source(source: Any, filename: str | None) -> tuple[str, bytes]:
    if isinstance(source, Path):
        name = filename or source.name
        try:
            return name, source.read_bytes()
        except OSError as error:
            raise TelemetryError(f"could not read {name}") from error
    getter = getattr(source, "getvalue", None)
    if callable(getter):
        name = filename or getattr(source, "name", "upload")
        return str(name), bytes(getter())
    if isinstance(source, (bytes, bytearray)):
        return filename or "upload", bytes(source)
    if isinstance(source, str):
        candidate = Path(source)
        if candidate.is_file():
            return filename or candidate.name, candidate.read_bytes()
    raise TelemetryError("supply a file path, uploaded file or raw bytes")


def _parse_frame(name: str, payload: bytes) -> pd.DataFrame:
    suffix = Path(name).suffix.lower()
    text = payload.decode("utf-8-sig", errors="replace")
    if not text.strip():
        raise TelemetryError("the telemetry file is empty")
    try:
        if suffix in (".jsonl", ".ndjson"):
            rows = [json.loads(line) for line in text.splitlines() if line.strip()]
            frame = pd.json_normalize(rows)
        elif suffix == ".json":
            document = json.loads(text)
            if isinstance(document, dict):
                for key in ("events", "records", "logs", "data", "rows"):
                    if isinstance(document.get(key), list):
                        document = document[key]
                        break
            if not isinstance(document, list):
                raise TelemetryError("a JSON telemetry file must contain a list of events")
            frame = pd.json_normalize(document)
        else:
            frame = pd.read_csv(io.StringIO(text))
    except (json.JSONDecodeError, pd.errors.ParserError, ValueError) as error:
        raise TelemetryError(f"{name} is not readable telemetry: {error}") from error
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise TelemetryError("the telemetry file contains no rows")
    return frame


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text).strip().lower()).strip("_")


def _lookup(columns: Iterable[Any]) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for column in columns:
        lookup.setdefault(_key(column), str(column))
    return lookup


def _canonical_columns(columns: Iterable[Any]) -> dict[str, str]:
    lookup = _lookup(columns)
    resolved: dict[str, str] = {}
    for canonical, aliases in _ALIASES.items():
        for alias in aliases:
            if alias in lookup:
                resolved[canonical] = lookup[alias]
                break
    return resolved


def _to_datetime(series: pd.Series) -> pd.Series:
    try:
        return pd.to_datetime(series, errors="coerce", utc=True, format="mixed")
    except (TypeError, ValueError):
        return pd.to_datetime(series, errors="coerce", utc=True)


def _scalar(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and math.isnan(value):
        return ""
    text = str(value).strip()
    return "" if text.lower() in ("nan", "none", "null", "nat", "<na>") else text


def _column_kind(series: pd.Series, parsed: pd.Series | None) -> str:
    if parsed is not None and parsed.notna().mean() >= 0.8:
        return "timestamp"
    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    if pd.api.types.is_numeric_dtype(series):
        return "numeric"
    return "text"


def _profile(frame: pd.DataFrame, columns: Mapping[str, str], events: tuple[TelemetryEvent, ...]) -> TelemetryProfile:
    profiles: list[ColumnProfile] = []
    parsed_timestamps: pd.Series | None = None
    timestamp_column = columns.get("timestamp")
    if timestamp_column is not None and timestamp_column in frame.columns:
        parsed_timestamps = _to_datetime(frame[timestamp_column])
    for column in frame.columns:
        series = frame[column]
        parsed = parsed_timestamps if column == timestamp_column else None
        examples = tuple(dict.fromkeys(text for text in (_scalar(value) for value in series.head(80)) if text))[:3]
        profiles.append(
            ColumnProfile(
                name=str(column),
                kind=_column_kind(series, parsed),
                null_ratio=float(series.isna().mean()),
                distinct=int(series.nunique(dropna=True)),
                examples=examples,
            )
        )
    start = end = span = median_gap = max_gap = None
    if parsed_timestamps is not None:
        valid = parsed_timestamps.dropna().sort_values()
        if not valid.empty:
            start = valid.iloc[0].isoformat()
            end = valid.iloc[-1].isoformat()
            span = float((valid.iloc[-1] - valid.iloc[0]).total_seconds())
            unique = valid.drop_duplicates()
            if len(unique) > 1:
                gaps = unique.diff().dropna().dt.total_seconds()
                if not gaps.empty:
                    median_gap = float(gaps.median())
                    max_gap = float(gaps.max())
    actor_counts = Counter(event.actor for event in events if event.actor)
    tool_counts = Counter(event.tool for event in events if event.tool)
    resource_counts = Counter(event.resource for event in events if event.resource)
    numeric_summary: dict[str, tuple[float, float, float]] = {}
    for column in frame.columns:
        if pd.api.types.is_numeric_dtype(frame[column]) and not pd.api.types.is_bool_dtype(frame[column]):
            numeric = pd.to_numeric(frame[column], errors="coerce").dropna()
            if not numeric.empty:
                numeric_summary[str(column)] = (
                    float(numeric.min()), float(numeric.max()), float(numeric.mean())
                )
    return TelemetryProfile(
        row_count=len(frame),
        column_count=len(frame.columns),
        columns=tuple(profiles),
        timestamp_column=timestamp_column,
        start=start,
        end=end,
        span_seconds=span,
        median_gap_seconds=median_gap,
        max_gap_seconds=max_gap,
        entity_counts={
            "actors": tuple(actor_counts.most_common(12)),
            "tools": tuple(tool_counts.most_common(12)),
            "resources": tuple(resource_counts.most_common(12)),
        },
        numeric_summary=numeric_summary,
    )


def load_telemetry(
    source: Any,
    *,
    filename: str | None = None,
    max_rows: int = DEFAULT_MAX_ROWS,
    repository_root: Path | None = None,
) -> TelemetryBundle:
    """Read telemetry, normalise it and describe its structure."""

    if type(max_rows) is not int or max_rows < 1:
        raise TelemetryError("max_rows must be a positive integer")
    root = (repository_root or Path(__file__).resolve().parent).resolve()
    name, payload = _read_source(source, filename)
    frame = _parse_frame(name, payload)
    notes: list[str] = []
    if len(frame) > max_rows:
        notes.append(f"Read the first {max_rows} of {len(frame)} rows.")
        frame = frame.head(max_rows).copy()
    frame.columns = [str(column) for column in frame.columns]
    columns = _canonical_columns(frame.columns)
    features = _model_features(root)
    present = set(frame.columns)
    missing = tuple(feature for feature in features if feature not in present)
    is_unsw = bool(features) and not missing
    if is_unsw:
        telemetry_format = UNSW
        notes.append("Every trained-model feature is present, so the model path is available.")
    elif "actor" in columns and ("action" in columns or "resource" in columns):
        telemetry_format = EVENT_LOG
        notes.append("Actor and action/resource fields were recognised, so structural log analysis applies.")
    else:
        telemetry_format = TABLE
        notes.append("No event-log identity fields were recognised; only structural profiling applies.")

    key_lookup = _lookup(frame.columns)
    event_id_column = next(
        (key_lookup[alias] for alias in _EVENT_ID_ALIASES if alias in key_lookup),
        None,
    )

    events: list[TelemetryEvent] = []
    used_columns = set(columns.values())
    if event_id_column is not None:
        used_columns.add(event_id_column)
    extra_columns = [column for column in frame.columns if column not in used_columns][:10]
    for index, row in frame.iterrows():
        raw_id = _scalar(row[event_id_column]) if event_id_column is not None else ""
        if is_unsw:
            event_id = f"UNSW-{raw_id}" if raw_id else f"UNSW-ROW-{index + 1}"
        else:
            event_id = raw_id or f"EVT-{index + 1:05d}"
        timestamp = _scalar(row[columns["timestamp"]]) if "timestamp" in columns else ""
        events.append(
            TelemetryEvent(
                event_id=event_id,
                timestamp=timestamp or None,
                actor=_scalar(row[columns["actor"]]) or None if "actor" in columns else None,
                tool=_scalar(row[columns["tool"]]) or None if "tool" in columns else None,
                action=_scalar(row[columns["action"]]) or None if "action" in columns else None,
                resource=_scalar(row[columns["resource"]]) or None if "resource" in columns else None,
                outcome=_scalar(row[columns["outcome"]]) or None if "outcome" in columns else None,
                source_ip=_scalar(row[columns["source_ip"]]) or None if "source_ip" in columns else None,
                extra={column: _scalar(row[column])[:120] for column in extra_columns},
            )
        )
    model_frame = None
    if is_unsw:
        model_frame = frame.loc[:, ["event_id", *features]].copy() if "event_id" in frame.columns else None
        if model_frame is None:
            model_frame = frame.loc[:, list(features)].copy()
            model_frame.insert(0, "event_id", [event.event_id for event in events])
        else:
            model_frame = model_frame.rename(columns={"event_id": "_supplied_event_id"})
            model_frame.insert(0, "event_id", [event.event_id for event in events])
            model_frame = model_frame.drop(columns=["_supplied_event_id"])
    profile = _profile(frame, columns, tuple(events))
    if profile.start is None and telemetry_format == EVENT_LOG:
        notes.append("Timestamps could not be parsed, so ordering and log gaps are unknown.")
    return TelemetryBundle(
        source_name=name,
        format=telemetry_format,
        frame=frame,
        events=tuple(events),
        profile=profile,
        columns=columns,
        event_id_column=event_id_column,
        notes=tuple(notes),
        model_frame=model_frame,
        model_missing_features=missing,
    )


def default_unsw_sample(root: Path, rows: int = 40) -> TelemetryBundle:
    """Load a small deterministic slice of the bundled UNSW-NB15 testing set."""

    path = root / "data" / "UNSW_NB15_testing-set.csv"
    if not path.is_file():
        raise TelemetryError("the bundled UNSW-NB15 testing set is unavailable")
    frame = pd.read_csv(path, nrows=max(rows * 4, rows))
    if len(frame) > rows:
        frame = frame.iloc[:: max(1, len(frame) // rows)].head(rows).copy()
    buffer = io.StringIO()
    frame.to_csv(buffer, index=False)
    return load_telemetry(buffer.getvalue().encode("utf-8"), filename="UNSW_sample.csv", repository_root=root,
                          max_rows=rows)


def describe_columns(bundle: TelemetryBundle) -> list[dict[str, Any]]:
    """Flatten the profile for tables and journal payloads."""

    return [
        {
            "column": column.name,
            "kind": column.kind,
            "nulls": f"{column.null_ratio * 100:.0f}%",
            "distinct": column.distinct,
            "examples": ", ".join(column.examples) or "-",
        }
        for column in bundle.profile.columns
    ]


def format_span(profile: TelemetryProfile) -> str:
    if profile.span_seconds is None:
        return "unknown"
    seconds = profile.span_seconds
    if seconds >= 3600:
        return f"{seconds / 3600:.1f} h"
    if seconds >= 60:
        return f"{seconds / 60:.1f} min"
    return f"{seconds:.0f} s"
