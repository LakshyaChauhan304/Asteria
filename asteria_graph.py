"""Deterministic graph payloads for the console.

Two graphs are produced, both derived from run data rather than authored by hand:

* ``structure`` - the entity graph the telemetry itself describes (agent -> tool,
  agent -> resource), so the shape of the estate can be inspected;
* ``attack``    - the simulated attack graph for one scenario, annotated with the
  exposure state the red agent computed, so open and blocked routes are visible.

Layout is computed here so the browser only draws.  Position never depends on
random numbers, so the same run always renders the same picture.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any, Iterable, Mapping

from asteria_ingest import TelemetryBundle
from asteria_structure import StructureFinding
from student2_red_agent import scenario_definition

_KIND_ORDER = {"agent": 0, "tool": 1, "resource": 2}
_KIND_RADIUS = {"agent": 0.34, "tool": 0.64, "resource": 0.94}
_KIND_LABEL = {"agent": "Agent", "tool": "Tool", "resource": "Resource"}


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-") or "unknown"


def _hash_unit(value: str) -> float:
    return int(hashlib.sha1(value.encode("utf-8")).hexdigest()[:8], 16) / 0xFFFFFFFF


def _label(value: str, limit: int = 34) -> str:
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _node(
    node_id: str,
    label: str,
    kind: str,
    *,
    x: float,
    y: float,
    weight: int = 1,
    criticality: str = "medium",
    zone: str = "internal",
    flags: Iterable[str] = (),
    status: str = "observed",
    subtitle: str = "",
) -> dict[str, Any]:
    return {
        "id": node_id,
        "label": _label(label),
        "full_label": label,
        "kind": kind,
        "kind_label": _KIND_LABEL.get(kind, kind.replace("_", " ").title()),
        "x": round(x, 5),
        "y": round(y, 5),
        "weight": int(weight),
        "criticality": criticality,
        "zone": zone,
        "flags": sorted(set(flags)),
        "status": status,
        "subtitle": subtitle,
    }


def structure_graph(
    bundle: TelemetryBundle,
    findings: tuple[StructureFinding, ...] = (),
    *,
    max_agents: int = 12,
    max_tools: int = 12,
    max_resources: int = 18,
) -> dict[str, Any]:
    """Build the observed entity graph for one bundle."""

    weights: dict[str, int] = {}
    flags: dict[str, set[str]] = {}
    labels: dict[str, str] = {}
    edges: dict[tuple[str, str, str], int] = {}

    event_nodes: dict[str, tuple[str, ...]] = {}
    for event in bundle.events:
        nodes: list[str] = []
        if event.actor:
            actor_id = f"agent:{_slug(event.actor)}"
            weights[actor_id] = weights.get(actor_id, 0) + 1
            labels[actor_id] = event.actor
            nodes.append(actor_id)
        if event.tool:
            tool_id = f"tool:{_slug(event.tool)}"
            weights[tool_id] = weights.get(tool_id, 0) + 1
            labels[tool_id] = event.tool
            nodes.append(tool_id)
            if event.actor:
                key = (f"agent:{_slug(event.actor)}", tool_id, "invokes")
                edges[key] = edges.get(key, 0) + 1
        if event.resource:
            resource_id = f"resource:{_slug(event.resource)}"
            weights[resource_id] = weights.get(resource_id, 0) + 1
            labels[resource_id] = event.resource
            nodes.append(resource_id)
            if event.actor:
                key = (f"agent:{_slug(event.actor)}", resource_id, "accesses")
                edges[key] = edges.get(key, 0) + 1
        event_nodes[event.event_id] = tuple(nodes)

    severity_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    for finding in findings:
        for event_id in finding.evidence_event_ids:
            for node_id in event_nodes.get(event_id, ()):
                flags.setdefault(node_id, set()).add(finding.rule_id)
    for node_id, node_flags in flags.items():
        weights[node_id] = weights.get(node_id, 1) if node_flags else weights.get(node_id, 1)

    caps = {"agent": max_agents, "tool": max_tools, "resource": max_resources}
    by_kind: dict[str, list[str]] = {"agent": [], "tool": [], "resource": []}
    for node_id in weights:
        kind = node_id.split(":", 1)[0]
        if kind in by_kind:
            by_kind[kind].append(node_id)
    kept: list[str] = []
    truncated = 0
    for kind, node_ids in by_kind.items():
        ordered = sorted(node_ids, key=lambda item: (-weights[item], labels.get(item, item)))
        kept.extend(ordered[: caps[kind]])
        truncated += max(0, len(ordered) - caps[kind])
    keep_set = set(kept)

    nodes: list[dict[str, Any]] = []
    for kind, node_ids in by_kind.items():
        ordered = sorted((node_id for node_id in node_ids if node_id in keep_set),
                         key=lambda item: (-weights[item], labels.get(item, item)))
        count = len(ordered)
        for index, node_id in enumerate(ordered):
            angle = -math.pi / 2 + (2 * math.pi * index / max(count, 1))
            if count == 1:
                angle = -math.pi / 2 + _hash_unit(node_id) * 0.4
            radius = _KIND_RADIUS[kind] + (_hash_unit(node_id + "r") - 0.5) * 0.1
            label = labels.get(node_id, node_id.split(":", 1)[1])
            node_flags = flags.get(node_id, set())
            criticality = "critical" if len(node_flags) >= 2 else ("high" if node_flags else "medium")
            nodes.append(
                _node(
                    node_id,
                    label,
                    kind,
                    x=math.cos(angle) * radius,
                    y=math.sin(angle) * radius,
                    weight=weights.get(node_id, 1),
                    criticality=criticality,
                    zone="observed",
                    flags=node_flags,
                )
            )

    payload_edges: list[dict[str, Any]] = []
    for number, ((source, target, kind), weight) in enumerate(
        sorted(edges.items(), key=lambda item: item[0]), 1
    ):
        if source not in keep_set or target not in keep_set:
            continue
        payload_edges.append(
            {
                "id": f"obs-e{number}",
                "source": source,
                "target": target,
                "kind": kind,
                "label": f"{kind} · {weight}",
                "weight": weight,
                "status": "observed",
            }
        )
    flagged = sorted({flag for values in flags.values() for flag in values})
    return {
        "mode": "structure",
        "title": "Observed telemetry structure",
        "subtitle": f"{bundle.source_name} · {len(bundle.events)} events · derived from actor, tool and resource fields",
        "simulated": False,
        "nodes": nodes,
        "edges": payload_edges,
        "route_edge_ids": [],
        "flagged_rules": flagged,
        "meta": {
            "node_count": len(nodes),
            "edge_count": len(payload_edges),
            "truncated_nodes": truncated,
            "event_count": len(bundle.events),
            "format": bundle.format_label,
        },
    }


def attack_graph(
    scenario_id: str,
    controls: Mapping[str, bool],
    exposure: Mapping[str, Any],
    *,
    evidence_event_id: str | None = None,
    evidence_label: str | None = None,
    path_edge_ids: Iterable[str] = (),
    path_node_ids: Iterable[str] = (),
) -> dict[str, Any]:
    """Build the simulated attack graph annotated with computed exposure."""

    scenario = scenario_definition(scenario_id)
    graph = scenario.graph
    blocked = set(exposure.get("blocked_edge_ids", ()))
    on_route = set(exposure.get("route_node_ids", ()))
    reachable = set(exposure.get("reachable_node_ids", ()))
    route_edges = set(path_edge_ids)
    depth: dict[str, int] = {graph.entry_node_id: 0}
    frontier = [graph.entry_node_id]
    while frontier:
        following: list[str] = []
        for node_id in frontier:
            for edge in graph.edges:
                if edge.source_node_id == node_id and edge.target_node_id not in depth:
                    depth[edge.target_node_id] = depth[node_id] + 1
                    following.append(edge.target_node_id)
        frontier = following
    for node in graph.nodes:
        depth.setdefault(node.node_id, max(depth.values(), default=0) + 1)
    max_depth = max(depth.values()) if depth else 1
    by_depth: dict[int, list[str]] = {}
    for node in graph.nodes:
        by_depth.setdefault(depth[node.node_id], []).append(node.node_id)

    nodes: list[dict[str, Any]] = []
    for level, node_ids in sorted(by_depth.items()):
        ordered = sorted(node_ids)
        for index, node_id in enumerate(ordered):
            node = next(item for item in graph.nodes if item.node_id == node_id)
            spread = (index - (len(ordered) - 1) / 2) * 0.46
            status = "on_route" if node_id in on_route else "decoy"
            if node_id == graph.entry_node_id:
                status = "entry"
            elif node_id == graph.target_node_id:
                status = "target"
            elif node_id in reachable:
                status = "reachable"
            nodes.append(
                _node(
                    node_id,
                    node.display_name,
                    node.asset_type,
                    x=(level / max(max_depth, 1)) * 1.7 - 0.85,
                    y=spread,
                    weight=3 if node.criticality == "critical" else 2,
                    criticality=node.criticality,
                    zone=node.trust_zone,
                    flags=(),
                    status=status,
                    subtitle=node.description,
                )
            )
    payload_edges: list[dict[str, Any]] = []
    for edge in graph.edges:
        payload_edges.append(
            {
                "id": edge.edge_id,
                "source": edge.source_node_id,
                "target": edge.target_node_id,
                "kind": edge.relationship,
                "label": edge.relationship.replace("_", " "),
                "weight": 1,
                "status": "blocked" if edge.edge_id in blocked else "open",
                "on_path": edge.edge_id in route_edges,
            }
        )
    control_active = bool(controls.get(scenario.control_id, False))
    return {
        "mode": "attack",
        "title": f"Simulated attack path · {scenario_id.replace('_', ' ')}",
        "subtitle": (
            "In-memory simulation only — no infrastructure is contacted. "
            f"Control '{scenario.control_id}' is {'active' if control_active else 'inactive'}."
        ),
        "simulated": True,
        "scenario_id": scenario_id,
        "control_id": scenario.control_id,
        "control_active": control_active,
        "target_reachable": bool(exposure.get("target_reachable")),
        "nodes": nodes,
        "edges": payload_edges,
        "route_edge_ids": sorted(route_edges),
        "path_node_ids": sorted(set(path_node_ids)),
        "evidence": {
            "event_id": evidence_event_id,
            "label": evidence_label,
        },
        "meta": {
            "node_count": len(nodes),
            "edge_count": len(payload_edges),
            "blocked_edges": len(blocked),
            "open_edges": len(payload_edges) - len(blocked),
            "decoy_nodes": len(exposure.get("decoy_node_ids", ())),
            "route_nodes": len(on_route),
        },
    }


def graph_summary(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Tabular companion for a graph payload."""

    by_kind: dict[str, int] = {}
    for node in payload.get("nodes", []):
        by_kind[node["kind_label"]] = by_kind.get(node["kind_label"], 0) + 1
    return [{"kind": kind, "nodes": count} for kind, count in sorted(by_kind.items())]
