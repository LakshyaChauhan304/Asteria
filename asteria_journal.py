"""Append-only journal for one Asteria run.

The console is only allowed to display figures that can be counted from this
journal, so the journal is deliberately strict: every event has a contiguous
sequence number, a known stage and kind, and a JSON-serialisable payload.  A
report can therefore cite the sequence numbers that produced each of its
numbers, and a reviewer can replay the same reasoning from the journal alone.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from numbers import Real
from typing import Any, Callable

STAGES = (
    "ingest",
    "profile",
    "structure",
    "detect",
    "investigate",
    "red",
    "blue",
    "approval",
    "remediate",
    "verify",
    "report",
)

STAGE_TITLES = {
    "ingest": "Ingest telemetry",
    "profile": "Profile structure",
    "structure": "Scan for structural loopholes",
    "detect": "Score events",
    "investigate": "Investigate the case",
    "red": "Model the attack path",
    "blue": "Propose a control",
    "approval": "Operator decision",
    "remediate": "Apply simulated control",
    "verify": "Recompute and verify",
    "report": "Assemble the report",
}

KINDS = ("step", "checkpoint", "finding", "signal", "decision", "audit", "error")


class JournalError(ValueError):
    """Raised when a run tries to record something untraceable."""


def default_clock() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def jsonable(value: Any, *, path: str = "data") -> Any:
    """Return a JSON-safe copy or raise, so no NaN or object leaks into a report."""

    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, Real):
        number = float(value)
        if not math.isfinite(number):
            raise JournalError(f"{path} contains a non-finite number")
        return int(number) if number.is_integer() and not isinstance(value, float) else number
    if isinstance(value, dict):
        return {str(key): jsonable(item, path=f"{path}.{key}") for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item, path=f"{path}[{index}]") for index, item in enumerate(value)]
    item = getattr(value, "item", None)
    if callable(item):
        try:
            return jsonable(item(), path=path)
        except (TypeError, ValueError) as error:  # pragma: no cover - defensive
            raise JournalError(f"{path} could not be converted") from error
    raise JournalError(f"{path} contains an unsupported value of type {type(value).__name__}")


@dataclass(frozen=True)
class JournalEvent:
    seq: int
    at: str
    stage: str
    kind: str
    title: str
    detail: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "at": self.at,
            "stage": self.stage,
            "kind": self.kind,
            "title": self.title,
            "detail": self.detail,
            "data": self.data,
        }


class RunJournal:
    """Ordered, immutable-in-practice record of one run."""

    def __init__(self, run_id: str, *, clock: Callable[[], str] | None = None) -> None:
        if not isinstance(run_id, str) or not run_id.strip():
            raise JournalError("run_id must be a non-empty string")
        self.run_id = run_id.strip()
        self._clock = clock or default_clock
        self._events: list[JournalEvent] = []

    @property
    def events(self) -> tuple[JournalEvent, ...]:
        return tuple(self._events)

    def emit(
        self,
        stage: str,
        kind: str,
        title: str,
        detail: str = "",
        **data: Any,
    ) -> JournalEvent:
        if stage not in STAGES:
            raise JournalError(f"unknown journal stage: {stage}")
        if kind not in KINDS:
            raise JournalError(f"unknown journal kind: {kind}")
        if not isinstance(title, str) or not title.strip():
            raise JournalError("journal events need a title")
        event = JournalEvent(
            seq=len(self._events) + 1,
            at=self._clock(),
            stage=stage,
            kind=kind,
            title=title.strip(),
            detail=str(detail),
            data=jsonable(data),
        )
        self._events.append(event)
        return event

    def of(self, *, stage: str | None = None, kind: str | None = None) -> tuple[JournalEvent, ...]:
        return tuple(
            event
            for event in self._events
            if (stage is None or event.stage == stage) and (kind is None or event.kind == kind)
        )

    def count(self, *, stage: str | None = None, kind: str | None = None) -> int:
        return len(self.of(stage=stage, kind=kind))

    def latest(self, stage: str) -> JournalEvent | None:
        for event in reversed(self._events):
            if event.stage == stage:
                return event
        return None

    def stage_sequences(self) -> dict[str, list[int]]:
        return {
            stage: [event.seq for event in self._events if event.stage == stage]
            for stage in STAGES
        }

    def digest(self) -> str:
        canonical = json.dumps(
            [event.to_dict() for event in self._events],
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "digest": self.digest(),
            "event_count": len(self._events),
            "events": [event.to_dict() for event in self._events],
        }

    def validate(self) -> None:
        expected = 1
        previous_at = ""
        for event in self._events:
            if event.seq != expected:
                raise JournalError(f"journal sequence gap at {event.seq}, expected {expected}")
            if event.stage not in STAGES or event.kind not in KINDS:
                raise JournalError(f"event {event.seq} has an unknown stage or kind")
            if not event.title.strip():
                raise JournalError(f"event {event.seq} has an empty title")
            if event.at < previous_at:
                raise JournalError(f"event {event.seq} is timestamped before its predecessor")
            previous_at = event.at
            json.dumps(event.to_dict(), allow_nan=False)
            expected += 1
