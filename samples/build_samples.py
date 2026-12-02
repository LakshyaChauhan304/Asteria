"""Deterministic demo telemetry for the Asteria console.

These files are fixtures, not real telemetry.  Running this script rewrites
``agent_telemetry.jsonl`` (agent/tool/resource traces with a collection gap and
credential material) and ``app_audit.csv`` (application audit rows).  Both are
shaped to exercise every structural rule so the console has something honest to
show before a user uploads their own data.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SECRET_NOTE = "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.c2FtcGxlLXRva2Vu.signature"


def agent_events() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    state = {"clock": datetime(2026, 11, 30, 9, 0, 0, tzinfo=timezone.utc)}

    def add(
        agent: str,
        tool: str,
        action: str,
        resource: str,
        outcome: str,
        scope: str,
        owner: str,
        note: str = "",
        seconds: int = 25,
    ) -> None:
        moment = state["clock"]
        rows.append(
            {
                "ts": moment.isoformat().replace("+00:00", "Z"),
                "agent": agent,
                "tool": tool,
                "action": action,
                "resource": resource,
                "outcome": outcome,
                "scope": scope,
                "owner": owner,
                "src_ip": "10.12.4.21",
                "latency_ms": 40 + (len(rows) * 7) % 180,
                "note": note,
            }
        )
        state["clock"] = moment + timedelta(seconds=seconds)

    for index in range(9):
        add(
            "planner-agent",
            "task-router",
            "task.dispatch" if index % 2 == 0 else "task.plan",
            "task-queue" if index % 2 == 0 else "plan-store",
            "success",
            "tasks:read,tasks:write",
            "team-orchestration",
        )
    for index in range(10):
        add(
            "retrieval-agent",
            "vector-search",
            "index.query",
            "knowledge-index" if index % 3 else "knowledge-index-v2",
            "success",
            "index:read",
            "team-knowledge",
        )
    add(
        "retrieval-agent",
        "vector-search",
        "index.query",
        "prod-vector-index",
        "denied",
        "index:read",
        "team-knowledge",
    )
    for index in range(7):
        add(
            "support-agent",
            "ticket-api",
            "ticket.read" if index % 2 else "ticket.comment",
            "ticket-db" if index % 2 else "ticket-queue",
            "success",
            "tickets:read",
            "team-support",
        )
    for index in range(6):
        add(
            "data-agent",
            "warehouse-client",
            "warehouse.query",
            "warehouse-events" if index % 2 else "warehouse-dims",
            "success",
            "warehouse:read",
            "team-data",
        )

    state["clock"] += timedelta(minutes=45)

    ops = (
        ("read", "prod-db", "success"),
        ("read", "secrets-vault", "denied"),
        ("export", "billing-export", "denied"),
        ("rotate", "prod-db", "success"),
        ("read", "customer-pii", "success"),
        ("delete", "audit-log", "denied"),
        ("read", "prod-db", "success"),
        ("write", "prod-db", "success"),
        ("read", "secrets-vault", "denied"),
    )
    for index, (action, resource, outcome) in enumerate(ops):
        add(
            "ops-agent",
            "shell",
            action,
            resource,
            outcome,
            "*",
            "",
            SECRET_NOTE if index == len(ops) - 1 else "",
        )
    return rows


def app_rows() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    start = datetime(2026, 11, 30, 8, 0, 0, tzinfo=timezone.utc)
    entries = [
        ("api-gateway", "POST", "/v1/orders", "200", "service", "team-core", ""),
        ("api-gateway", "GET", "/v1/orders/8812", "200", "service", "team-core", ""),
        ("api-gateway", "POST", "/v1/orders", "401", "service", "team-core", "missing signature"),
        ("order-worker", "job.run", "queue:orders", "200", "service", "team-core", ""),
        ("order-worker", "job.run", "queue:orders", "500", "service", "team-core", "downstream timeout"),
        ("api-gateway", "GET", "/v1/customers/4411", "200", "service", "team-core", ""),
        ("legacy-sync", "PUT", "/v1/customers/bulk", "403", "admin", "", "blocked by policy"),
        ("legacy-sync", "GET", "/v1/customers/4412", "200", "admin", "", ""),
        ("legacy-sync", "PUT", "/v1/customers/bulk", "403", "admin", "", "blocked by policy"),
        ("legacy-sync", "POST", "/v1/billing/export", "403", "admin", "", "blocked by policy"),
        ("legacy-sync", "GET", "/v1/customers/4413", "401", "admin", "", "expired signature"),
        ("api-gateway", "POST", "/v1/auth/token", "200", "service", "team-core", ""),
        ("auth-service", "token.issue", "vault:signing-key", "200", "service", "team-identity", ""),
        ("auth-service", "token.issue", "vault:signing-key", "500", "service", "team-identity", "kv timeout"),
        ("order-worker", "job.run", "queue:orders", "200", "service", "team-core", ""),
        ("api-gateway", "GET", "/v1/orders/8813", "200", "service", "team-core", ""),
        ("reporting-job", "query", "warehouse:orders", "200", "service", "team-data", ""),
        ("reporting-job", "export", "bucket:reports", "200", "service", "team-data", ""),
        ("legacy-sync", "PUT", "/v1/customers/bulk", "403", "admin", "", "blocked by policy"),
        ("legacy-sync", "POST", "/v1/billing/export", "403", "admin", "", "blocked by policy"),
        ("api-gateway", "POST", "/v1/orders", "200", "service", "team-core", ""),
        ("order-worker", "job.run", "queue:orders", "200", "service", "team-core", ""),
        ("auth-service", "token.revoke", "vault:signing-key", "200", "service", "team-identity", ""),
        ("reporting-job", "query", "warehouse:orders", "200", "service", "team-data", ""),
        ("api-gateway", "GET", "/v1/admin/users", "200", "service", "team-core", ""),
        ("api-gateway", "GET", "/v1/admin/users", "200", "service", "team-core", ""),
        ("order-worker", "job.run", "queue:orders", "500", "service", "team-core", "retry scheduled"),
        ("auth-service", "token.issue", "vault:signing-key", "200", "service", "team-identity", ""),
        ("reporting-job", "export", "bucket:reports", "200", "service", "team-data", ""),
        ("api-gateway", "POST", "/v1/orders", "201", "service", "team-core", ""),
        ("legacy-sync", "GET", "/v1/customers/4414", "200", "admin", "", ""),
        ("api-gateway", "GET", "/v1/orders/8814", "200", "service", "team-core", ""),
    ]
    for index, (actor, action, resource, result, role, owner, detail) in enumerate(entries):
        moment = start + timedelta(seconds=index * 90)
        rows.append(
            {
                "timestamp": moment.isoformat().replace("+00:00", "Z"),
                "actor": actor,
                "action": action,
                "resource": resource,
                "result": result,
                "source_ip": "10.12.4.30",
                "role": role,
                "owner": owner,
                "detail": detail
                if index != 5
                else "request token=demo-request-signing-key",
            }
        )
    return rows


def main() -> None:
    events = agent_events()
    (HERE / "agent_telemetry.jsonl").write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in events) + "\n",
        encoding="utf-8",
    )
    with (HERE / "app_audit.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(app_rows()[0]))
        writer.writeheader()
        writer.writerows(app_rows())
    print(f"wrote {len(events)} agent events and {len(app_rows())} app audit rows")


if __name__ == "__main__":
    main()
