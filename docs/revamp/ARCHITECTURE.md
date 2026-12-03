# Asteria architecture — one entry point, one reasoning layer

Status: current · 2 Dec 2026

The console used to have two applications (`demo_app.py` and `asteria_app.py`) and two
orchestrators (`DemoOrchestrator` and `AsteriaRun`) that re-implemented the same
reasoning in different shapes. That is how the logic drifts. This document records
the contract that replaces it, and `tests/test_architecture.py` enforces it.

## 1. One app, one entry point

| Surface | File | Run |
| --- | --- | --- |
| The console (8 screens) | `asteria_app.py` | `streamlit run asteria_app.py` |
| The autonomous engine | `asteria_pipeline.py` | imported; never run directly |
| The proof scripts | `tests/check_console_app.py`, `tests/check_model_path.py` | `python tests/...` |

The legacy console (`demo_app.py`, `student2_demo_ui.py`, `student2_components.py`,
`student2_graph3d.py`, `student2_report.py`) and its tests are deleted. Nothing
should reintroduce a second Streamlit entry point, a second CSS theme, or screenshot
fixtures that assume the old chrome.

## 2. AsteriaRun vs DemoOrchestrator

`DemoOrchestrator` was the Phase-1 state machine. It is **retired**: its module is
kept only because its tests pin the reasoning contract and
`student2_demo_response_smoke.py` still drives it as an engine-only smoke test.

| | `DemoOrchestrator` (retired) | `AsteriaRun` (current) |
| --- | --- | --- |
| Input | 20 rows sampled from the testing CSV | any `TelemetryBundle` (CSV/JSON/JSONL, UNSW or generic) |
| Stages | manual calls, `WorkflowState` advanced by the caller | `launch()` runs ingest → profile → structure → detect → investigate → red → blue in one call |
| Record | per-case objects, no run-level journal | append-only `RunJournal`, every figure counted from it |
| Detection | trained models only | trained models when the features exist, otherwise structural rules with a visible note |
| Scenario | `suggest_scenario` on two fields | event fields with a recorded rationale and basis |
| Gate | `approve_recommendation` / `decline_recommendation` | `approve(operator, note)` / `decline(operator, note)` |
| Report | `export_audit_report()` dict | `report()` cites journal sequence numbers |

`AsteriaRun` is the only orchestrator a UI may call. `DemoOrchestrator` may only be
imported by tests and the engine-only smoke script.

## 3. The shared reasoning layer (the contract)

Neither orchestrator owns the reasoning. Both call the same modules. This is the table
that must not be forked:

| Capability | Module | Symbol | Called by |
| --- | --- | --- | --- |
| In-memory control holder, apply + audit | `student2_demo_environment` | `DemoEnvironment`, `ApprovalEvent` | `DemoOrchestrator.apply_simulated_remediation`, `AsteriaRun.approve` |
| Independent recomputation | `student2_demo_verifier` | `DemoVerifier().verify(...)` | both `verify_remediation` paths |
| Bounded reachability | `student2_red_agent` | `evaluate_reachability`, `graph_exposure` | both red stages |
| Scenario model + control id | `student2_red_agent` | `scenario_definition` | both red stages |
| Scenario suggestion | `student2_scenario_selector` | `suggest_scenario` | both |
| Recommendation shape | `student2_blue_agent` | `DefensiveRecommendation` | both |
| Trained-model scoring | `student2_detection_facade`, `student2_xgboost_runtime` | `Student2DetectionFacade`, `XGBoostRuntime` | both |

Rules that keep it from drifting:

1. **No second implementation.** Neither orchestrator defines its own reachability,
   verification, scenario or recommendation logic. They call the modules above.
2. **No second entry point.** Only `asteria_app.py` imports `streamlit`.
3. **Retired means unwired.** `DemoOrchestrator` must not be imported by a UI module.
4. **Deletion over duplication.** If a stage needs a new behaviour, change the shared
   module, not one orchestrator.

## 4. What was cut

- The legacy console and its private UI kit: `demo_app.py`, `student2_demo_ui.py`,
  `student2_components.py`, and the legacy CSS in `assets/`.
- Legacy renderers only the old console used: `student2_graph3d.py`, `student2_report.py`
  and their static-preview script (`scripts/preview_design.py`).
- The tests that existed only to cover those modules, plus `student2_demo_qa.py` and
  `student2_demo_smoke.py` (both were the old console's analyst/smoke helpers).

Kept on purpose: `student2_demo_orchestrator.py` and its tests (reasoning contract),
`student2_demo_response_smoke.py` (engine-only end-to-end smoke), `student2_demo_data.py`,
`student2_demo_verifier.py`, `student2_demo_environment.py`, `student2_red_agent.py`,
`student2_blue_agent.py`, `student2_scenario_selector.py`, `student2_detection_facade.py`,
`student2_xgboost_runtime.py`.

## 5. Telemetry sources and UI honesty

`asteria_sources.py` is the only place that resolves where telemetry comes from. The
Command Center offers three paths into the same `load_telemetry` → `AsteriaRun.launch`
flow:

| Source | Resolution |
| --- | --- |
| Built-in sample | `samples/agent_telemetry.jsonl`, `samples/app_audit.csv`, `default_unsw_sample` |
| Local file | bytes from the Streamlit uploader |
| Public URL / GitHub | `list_remote_telemetry` then `load_remote_telemetry` |

GitHub rules: `github.com/<owner>/<repo>/blob/<ref>/<path>` is rewritten to raw bytes
without the API; repository and folder URLs are listed through the public contents API
so the operator picks a real file. No token is used, private repositories are not
supported, and every download is capped by `MAX_BYTES`. The row cap comes from
`asteria_ingest.DEFAULT_MAX_ROWS` and truncation is recorded in the ingest notes.

UI contract: a screen may describe or explain, but any figure it shows must come from
the run, the journal, or the module that owns it. In particular:

- the stage list is `asteria_pipeline.STAGES` (the same tuple `progress()` iterates);
- the rule count is `asteria_structure.rule_count()` (the same tuple `scan()` runs);
- verification values are `student2_demo_verifier.VerificationOutcome`;
- the operator identity is typed by the approver, never prefilled;
- Workflow shows journal-derived stage rows, not a hand-written module table.

If a number cannot be traced to one of those sources, it does not belong on screen.
