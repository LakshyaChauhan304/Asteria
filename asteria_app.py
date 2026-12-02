"""Asteria console — Streamlit 2.0 shell over the autonomous run pipeline.

Run with::

    streamlit run asteria_app.py

The console never performs analysis itself: every screen reads the journal-backed
run object produced by :mod:`asteria_pipeline`.
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

import asteria_ui as ui
from asteria_graph_view import graph_html
from asteria_ingest import (
    DEFAULT_MAX_ROWS,
    TelemetryError,
    default_unsw_sample,
    describe_columns,
    format_span,
    load_telemetry,
)
from asteria_pipeline import STAGES, AsteriaRun, ModelDetector, RunState
from asteria_sources import (
    SUPPORTED_SUFFIXES,
    RemoteFile,
    SourceError,
    list_remote_telemetry,
    load_remote_telemetry,
)
from asteria_structure import rule_count
from student2_demo_verifier import VerificationOutcome

ROOT = Path(__file__).resolve().parent
SAMPLES = ROOT / "samples"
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

st.set_page_config(
    page_title="Asteria · telemetry security console",
    page_icon="◆",
    layout="wide",
    initial_sidebar_state="expanded",
)
ui.inject_css()

if "run" not in st.session_state:
    st.session_state.run = None
if "model_error" not in st.session_state:
    st.session_state.model_error = None
if "nav" not in st.session_state:
    st.session_state.nav = VIEWS[0]
if "remote_files" not in st.session_state:
    st.session_state.remote_files = []
# Navigation is changed with a pending key: the radio widget owns "nav", so it may
# only be written before the widget is created on the next run.
if "_pending_nav" in st.session_state:
    st.session_state.nav = st.session_state.pop("_pending_nav")



@st.cache_resource(show_spinner="Loading the trained detection models and the UNSW training slice…")
def load_detector(training_rows: int = 12_000) -> ModelDetector:
    return ModelDetector(ROOT, training_rows=training_rows)


def go(view: str) -> None:
    st.session_state["_pending_nav"] = view
    st.rerun()


def start_run(bundle, *, use_models: bool | None = None) -> None:
    if use_models is None:
        use_models = bundle.format == "unsw_nb15"
    detector = None
    error = None
    if use_models:
        try:
            detector = load_detector()
        except Exception as exc:  # surfaced in the UI; the run falls back to structure rules
            error = f"{type(exc).__name__}: {exc}"
    with st.spinner("Running one autonomous pass: structure → signals → case → attack model → control…"):
        run = AsteriaRun.launch(bundle, detector=detector, root=ROOT)
    st.session_state.run = run
    st.session_state.model_error = error


def start_uploaded(upload) -> None:
    try:
        bundle = load_telemetry(upload.getvalue(), filename=upload.name, repository_root=ROOT)
    except TelemetryError as error:
        st.error(f"Could not ingest that file: {error}")
        return
    start_run(bundle)
    go("Command Center")


def start_remote(file: RemoteFile) -> None:
    try:
        bundle = load_remote_telemetry(file, repository_root=ROOT)
    except (SourceError, OSError) as error:
        st.error(f"Could not ingest {file.name}: {error}")
        return
    start_run(bundle)
    go("Command Center")


def sample_bundle(kind: str):
    if kind == "agent":
        return load_telemetry(SAMPLES / "agent_telemetry.jsonl", repository_root=ROOT)
    if kind == "app":
        return load_telemetry(SAMPLES / "app_audit.csv", repository_root=ROOT)
    if kind == "flows":
        return default_unsw_sample(ROOT, 40)
    raise TelemetryError("unknown sample")


def reset_run() -> None:
    st.session_state.run = None
    st.session_state.model_error = None
    st.session_state["_pending_nav"] = VIEWS[0]
    st.rerun()


run: AsteriaRun | None = st.session_state.run
report = run.report() if run else None
metrics = run.metrics() if run else {}
state = run.state.value if run and run.state else None

# Deep links: ?sample=agent|app|flows and ?view=<screen> run once per browser
# session.  They exist so a run can be opened directly (demo, screenshot, review)
# without clicking through the console first.
if not st.session_state.get("_bootstrapped"):
    st.session_state._bootstrapped = True
    requested_view = st.query_params.get("view")
    if isinstance(requested_view, str) and requested_view in VIEWS:
        st.session_state.nav = requested_view
    requested_sample = st.query_params.get("sample")
    if isinstance(requested_sample, str) and requested_sample in ("agent", "app", "flows"):
        try:
            start_run(sample_bundle(requested_sample), use_models=requested_sample == "flows")
        except (TelemetryError, OSError, ValueError):
            pass
    run = st.session_state.run
    report = run.report() if run else None
    metrics = run.metrics() if run else {}
    state = run.state.value if run and run.state else None

with st.sidebar:
    st.markdown(ui.brandbar(), unsafe_allow_html=True)
    view = st.radio("Navigation", VIEWS, key="nav", label_visibility="collapsed")
    if run:
        st.markdown(
            ui.side_status(
                {
                    "run_id": run.journal.run_id,
                    "state": state,
                    "metrics": metrics,
                }
            ),
            unsafe_allow_html=True,
        )
        if st.button("Start a new run", use_container_width=True):
            reset_run()
    else:
        st.markdown(
            f'<div class="ax-sidecard">Autonomy runs {len(STAGES)} recorded stages — structure, detection, '
            "case building, attack modelling and a control proposal — then waits for a named operator.</div>",
            unsafe_allow_html=True,
        )

st.markdown(
    ui.topbar(report["source"] if report else None, state, view),
    unsafe_allow_html=True,
)
if st.session_state.model_error:
    st.warning(
        "The trained-model path could not start, so this run used the structural rule path instead. "
        f"Detail: {st.session_state.model_error}",
        icon="⚠️",
    )


# --------------------------------------------------------------------------
# Command Center
# --------------------------------------------------------------------------
if view == "Command Center":
    if run is None:
        st.markdown(
            '<div class="ax-hero"><div class="ax-tag">Autonomous telemetry security analysis</div>'
            "<h1>Upload telemetry. Get an investigated, remediated and verifiable answer.</h1>"
            "<p>Asteria profiles the structure of the telemetry, finds the identity, authority, logging and "
            "exposure loopholes in it, scores the events, opens a case, models the attack path in an isolated "
            "graph, proposes one control and then stops at an operator approval gate. Nothing touches your "
            "infrastructure.</p>"
            '<p class="ax-note">Agent traces, application audit logs, network flows or any tabular telemetry. '
            "Every figure on every screen is counted from the run journal, and the report cites the journal "
            "events behind it.</p></div>",
            unsafe_allow_html=True,
        )
        st.write("")
        left, right = st.columns([1.15, 1], gap="large")
        with left:
            st.markdown(
                ui.card(
                    "Load telemetry",
                    "<div class='ax-note'>A deterministic sample, a file from this computer, a public URL, "
                    "or a file or folder in a public GitHub repository. The format and schema are detected from "
                    "the bytes, never assumed from the file name.</div>",
                ),
                unsafe_allow_html=True,
            )
            source_tabs = st.tabs(["Samples", "Upload", "GitHub / URL"])
            with source_tabs[0]:
                if st.button("Analyse agent telemetry sample", type="primary", use_container_width=True, key="cc-sample-agent"):
                    start_run(sample_bundle("agent"))
                    go("Command Center")
                if st.button("Analyse application audit log", use_container_width=True, key="cc-sample-app"):
                    start_run(sample_bundle("app"))
                    go("Command Center")
                if st.button("Analyse UNSW-NB15 flows with the trained models", use_container_width=True, key="cc-sample-flows"):
                    start_run(sample_bundle("flows"), use_models=True)
                    go("Command Center")
                st.caption(f"Samples are deterministic fixtures; the run still profiles them like any other source.")
            with source_tabs[1]:
                upload = st.file_uploader(
                    "Telemetry file",
                    type=[suffix.lstrip(".") for suffix in SUPPORTED_SUFFIXES],
                    label_visibility="collapsed",
                    key="cc-upload",
                )
                if st.button("Ingest uploaded file", type="primary", disabled=upload is None, use_container_width=True, key="cc-upload-run"):
                    start_uploaded(upload)
            with source_tabs[2]:
                remote_url = st.text_input(
                    "GitHub file, folder or public URL",
                    placeholder="https://github.com/owner/repo/blob/main/telemetry.jsonl",
                    label_visibility="collapsed",
                    key="cc-remote-url",
                )
                if st.button("Find telemetry at this URL", disabled=not remote_url.strip(), use_container_width=True, key="cc-remote-find"):
                    try:
                        found = list_remote_telemetry(remote_url)
                    except SourceError as error:
                        st.session_state.remote_files = []
                        st.error(str(error))
                    else:
                        st.session_state.remote_files = found
                        if len(found) == 1:
                            start_remote(found[0])
                candidates = st.session_state.get("remote_files") or []
                if len(candidates) > 1:
                    labels = [
                        f"{item.name} · {item.size // 1024:,} KB" if item.size else item.name
                        for item in candidates
                    ]
                    picked = st.selectbox("File", labels, key="cc-remote-pick")
                    if st.button("Analyse selected file", type="primary", use_container_width=True, key="cc-remote-run"):
                        start_remote(candidates[labels.index(picked)])
                elif len(candidates) == 1:
                    st.caption(f"Resolved {candidates[0].name} · {candidates[0].origin}")
                st.caption("Public repositories only. A folder is listed through the GitHub contents API; "
                           "a direct /blob/ URL is fetched as raw bytes.")
        with right:
            stage_lines = "<br>".join(
                f"{index:02d} · {ui.esc(label)}" for index, (_, label) in enumerate(STAGES, 1)
            )
            st.markdown(
                ui.card(
                    "The autonomous pass",
                    f"<div class='ax-note'>{stage_lines}</div>"
                    "<div class='ax-note' style='margin-top:10px'>This is the stage list the run itself "
                    "executes; every screen reads its progress from the recorded journal, not from copy.</div>",
                ),
                unsafe_allow_html=True,
            )
            st.markdown(
                ui.card(
                    "What is read from your data",
                    "<div class='ax-note'>Actor, action, resource, outcome, scope and owner fields are recognised "
                    "when they exist; every other column is still profiled for types, coverage and outliers. "
                    f"{rule_count()} structural rules run over that profile.</div>",
                ),
                unsafe_allow_html=True,
            )
    else:
        waiting = run.state is RunState.AWAITING_APPROVAL
        if run.state is RunState.VERIFIED:
            banner = ui.state_banner("verified", "Control applied in simulation and independently verified", "The target is no longer reachable and every verifier step passed. The report carries the journal digest.")
        elif run.state is RunState.DECLINED:
            banner = ui.state_banner("declined", "Operator declined the control", "Nothing was applied. The analysis and its evidence remain available in the report.")
        elif run.state is RunState.FAILED:
            banner = ui.state_banner("failed", "Run finished without a verified control", "Open the report to see exactly where it stopped; no infrastructure was touched.")
        else:
            banner = ui.state_banner("awaiting_approval", "Autonomous analysis complete · awaiting operator decision", "A control is proposed and gated. Nothing is applied until you approve it.")
        st.markdown(banner, unsafe_allow_html=True)

        columns = st.columns(5, gap="small")
        cards = [
            ui.kpi("Events ingested", f"{metrics['events']:,}", f"{metrics['columns']} columns · {format_span(run.bundle.profile)}"),
            ui.kpi("Structural findings", metrics["findings"], f"{metrics['critical']} critical · {metrics['high']} high", "red" if metrics["critical"] else "gold"),
            ui.kpi("Flagged events", metrics["flagged"], f"of {metrics['scored']} scored · threshold {run.threshold:.2f}", "gold"),
            ui.kpi("Entities", f"{metrics['actors']}/{metrics['tools']}/{metrics['resources']}", "actors / tools / resources", "cyan"),
            ui.kpi("Journal events", metrics["journal_events"], f"{metrics['checkpoints']} checkpoints", ""),
        ]
        for column, card in zip(columns, cards):
            column.markdown(card, unsafe_allow_html=True)

        st.write("")
        left, right = st.columns([1.45, 1], gap="large")
        with left:
            st.markdown(ui.step_ladder(run.progress()), unsafe_allow_html=True)
            if run.case:
                st.markdown(
                    ui.card(
                        "Case under investigation",
                        ui.kv_block(
                            [
                                ("case", run.case.case_id),
                                ("event", run.case.event_id),
                                ("score", f"{run.case.score:.2f}"),
                                ("detection path", run.case.detection_path),
                                ("scenario", run.finding.scenario_id if run.finding else "—"),
                            ]
                        ),
                    ),
                    unsafe_allow_html=True,
                )
        with right:
            facts = ui.kv_block(
                [
                    ("source", run.bundle.source_name),
                    ("format", run.bundle.format_label),
                    ("coverage", format_span(run.bundle.profile)),
                    ("detection", run.detection_path),
                    ("scenario", run.finding.scenario_id if run.finding else "—"),
                    ("control", run.recommendation.target_control_id if run.recommendation else "—"),
                    ("digest", run.journal.digest()[:26] + "…"),
                ]
            )
            st.markdown(ui.card("Run facts", facts), unsafe_allow_html=True)
            if waiting:
                st.write("")
                if st.button("Review the recommendation →", type="primary", use_container_width=True):
                    go("Blue Response")
                if st.button("Inspect the attack graph", use_container_width=True):
                    go("Attack Graph")
            elif run.state is RunState.VERIFIED:
                if st.button("Open the verified report →", type="primary", use_container_width=True):
                    go("Report")
            elif run.state is RunState.DECLINED:
                if st.button("Open the report", use_container_width=True):
                    go("Report")

        if run.structure and run.structure.findings:
            st.write("")
            st.markdown(ui.section("Highest-severity structural findings"), unsafe_allow_html=True)
            for finding in run.structure.findings[:3]:
                st.markdown(ui.finding_card(finding.to_dict()), unsafe_allow_html=True)
            if st.button("Open all structural findings", use_container_width=False):
                go("Ingest & Structure")


# --------------------------------------------------------------------------
# Ingest & Structure
# --------------------------------------------------------------------------
elif view == "Ingest & Structure":
    st.markdown(
        ui.card(
            "Ingest telemetry",
            "<div class='ax-note'>CSV, JSON or JSON Lines. Asteria detects the format, maps actor / action / "
            "resource / outcome / scope / owner fields, profiles every column and scans the structure before "
            "any detection runs.</div>",
        ),
        unsafe_allow_html=True,
    )
    upload = st.file_uploader(
        "Telemetry file",
        type=[suffix.lstrip(".") for suffix in SUPPORTED_SUFFIXES],
        label_visibility="collapsed",
    )
    if st.button("Ingest and run the autonomous pass", type="primary", disabled=upload is None):
        try:
            bundle = load_telemetry(upload.getvalue(), filename=upload.name, repository_root=ROOT)
        except TelemetryError as error:
            st.error(f"Could not ingest that file: {error}")
        else:
            start_run(bundle)
            go("Command Center")
    st.caption(
        f"Samples and remote sources live on the Command Center. Each run reads at most "
        f"{DEFAULT_MAX_ROWS} rows, and the ingest notes record any truncation."
    )

    if run is None:
        st.markdown(
            ui.card(
                "No telemetry yet",
                f"<div class='ax-note'>Start from a sample, upload a file or load a public source from the "
                f"Command Center. The scan evaluates {rule_count()} structural rules and records which ones "
                f"were skipped, so you can see exactly what could not be examined.</div>",
            ),
            unsafe_allow_html=True,
        )
    else:
        st.write("")
        info = st.columns(4, gap="small")
        info[0].markdown(ui.kpi("Format", run.bundle.format_label, run.bundle.source_name, size="sm"), unsafe_allow_html=True)
        info[1].markdown(ui.kpi("Rows", f"{run.bundle.row_count:,}", f"{run.bundle.profile.column_count} columns"), unsafe_allow_html=True)
        info[2].markdown(ui.kpi("Coverage", format_span(run.bundle.profile), f"{run.bundle.profile.start or 'no'} → {run.bundle.profile.end or 'timestamps'}"), unsafe_allow_html=True)
        info[3].markdown(ui.kpi("Rules", len(run.structure.evaluations), f"{sum(1 for item in run.structure.evaluations if item.status == 'skipped')} skipped for missing fields"), unsafe_allow_html=True)

        st.write("")
        tabs = st.tabs(["Structural findings", "Rule coverage", "Schema profile", "Ingest notes"])
        with tabs[0]:
            if not run.structure.findings:
                st.info("No structural finding fired on this telemetry.")
            for finding in run.structure.findings:
                st.markdown(ui.finding_card(finding.to_dict()), unsafe_allow_html=True)
        with tabs[1]:
            st.dataframe(
                [
                    {
                        "rule": evaluation.rule_id,
                        "status": evaluation.status,
                        "evidence": evaluation.evidence_count,
                        "detail": evaluation.detail,
                    }
                    for evaluation in run.structure.evaluations
                ],
                hide_index=True,
                use_container_width=True,
            )
        with tabs[2]:
            st.dataframe(describe_columns(run.bundle), hide_index=True, use_container_width=True)
        with tabs[3]:
            for note in run.bundle.notes:
                st.markdown(f"- {note}")
            st.markdown(
                f"- Event ID column: `{run.bundle.event_id_column or 'generated'}`  \n"
                f"- Recognised fields: `{', '.join(sorted(run.bundle.columns)) or 'none'}`  \n"
                f"- Detection path used: `{run.detection_path}`"
            )


# --------------------------------------------------------------------------
# Workflow
# --------------------------------------------------------------------------
elif view == "Workflow":
    if run is None:
        st.info("Start a run to see the workflow it executed.")
    else:
        st.markdown(ui.step_ladder(run.progress()), unsafe_allow_html=True)
        st.write("")
        st.markdown(
            ui.table_panel(
                "Stages executed",
                ["#", "stage", "status", "journal events", "last seq"],
                [
                    [
                        index,
                        item["label"],
                        ui.chip(item["status"], {"done": "green", "action": "gold"}.get(item["status"], "plain")),
                        item["events"],
                        item["seq"] or "—",
                    ]
                    for index, item in enumerate(run.progress(), 1)
                ],
                raw=(2,),
                mono=(0, 4),
                num=(3,),
            ),
            unsafe_allow_html=True,
        )
        st.write("")
        st.markdown(ui.section("Journal · append-only"), unsafe_allow_html=True)
        st.dataframe(
            [
                {
                    "seq": event.seq,
                    "stage": event.stage,
                    "kind": event.kind,
                    "event": event.title,
                    "detail": event.detail[:160],
                }
                for event in run.journal.events
            ],
            hide_index=True,
            use_container_width=True,
            height=420,
        )
        st.caption(f"Digest {run.journal.digest()}")


# --------------------------------------------------------------------------
# Investigation
# --------------------------------------------------------------------------
elif view == "Investigation":
    if run is None:
        st.info("Start a run to see its investigation.")
    elif run.case is None:
        st.markdown(
            ui.card(
                "Nothing was escalated",
                f"<div class='ax-note'>The highest event score was "
                f"{max((signal.score for signal in run.signals), default=0):.2f}, below the "
                f"{run.threshold:.2f} review threshold for the {run.detection_path.replace('_', ' ')} path. "
                "The structural findings still stand and are listed under Ingest &amp; Structure.</div>",
            ),
            unsafe_allow_html=True,
        )
        st.dataframe(
            [
                {"event": signal.event_id, "score": round(signal.score, 3), "flagged": signal.flagged}
                for signal in sorted(run.signals, key=lambda item: -item.score)[:12]
            ],
            hide_index=True,
            use_container_width=True,
        )
    else:
        case = run.case
        head = st.columns(4, gap="small")
        head[0].markdown(ui.kpi("Case", case.event_id, case.case_id, "gold"), unsafe_allow_html=True)
        head[1].markdown(ui.kpi("Score", f"{case.score:.2f}", f"threshold {run.threshold:.2f}"), unsafe_allow_html=True)
        head[2].markdown(ui.kpi("Detection path", case.detection_path.replace("_", " "), "independent signals"), unsafe_allow_html=True)
        head[3].markdown(ui.kpi("Linked findings", len(case.findings), "cite this event", "red" if case.findings else ""), unsafe_allow_html=True)

        st.write("")
        left, right = st.columns([1.5, 1], gap="large")
        with left:
            st.markdown(
                ui.card(
                    "Signals attached to the case",
                    "<div class='ax-note'>Each row is a recorded signal source; scores are summed only to "
                    "prioritise review, never to decide a verdict.</div>",
                ),
                unsafe_allow_html=True,
            )
            st.dataframe(
                [
                    {
                        "source": source.get("source"),
                        "label": source.get("label"),
                        "value": source.get("value"),
                    }
                    for source in case.signals[0].get("sources", ())
                ],
                hide_index=True,
                use_container_width=True,
            )
            st.markdown('<div class="ax-sect" style="margin-top:16px">Case timeline</div>', unsafe_allow_html=True)
            for step in case.timeline:
                st.markdown(
                    f'<div class="ax-step"><span class="ax-dot done"></span>'
                    f'<span><span class="lbl">{ui.esc(step["step"].replace("_", " "))}</span>'
                    f'<div class="det">{ui.esc(step["detail"])}</div></span><span class="seq">·</span></div>',
                    unsafe_allow_html=True,
                )
            if case.findings:
                st.markdown('<div class="ax-sect" style="margin-top:16px">Linked structural findings</div>', unsafe_allow_html=True)
                for finding in case.findings:
                    st.markdown(ui.finding_card(finding.to_dict()), unsafe_allow_html=True)
        with right:
            hypotheses = "".join(
                f'<div class="ax-finding {"low" if item["status"] == "supported" else "medium"}">'
                f'<div class="h"><span class="t">{ui.esc(item["statement"])}</span>'
                f'{ui.chip(item["status"], "green" if item["status"] == "supported" else "medium")}</div></div>'
                for item in case.hypotheses
            )
            st.markdown(ui.card("Hypotheses", hypotheses), unsafe_allow_html=True)
            st.write("")
            questions = "".join(f"<li>{ui.esc(item)}</li>" for item in case.questions)
            st.markdown(
                ui.card("Open questions", f'<ul class="ax-note" style="margin:0;padding-left:16px">{questions}</ul>'),
                unsafe_allow_html=True,
            )
            st.write("")
            limits = "".join(f"<li>{ui.esc(item)}</li>" for item in case.limitations)
            st.markdown(
                ui.card("Limitations", f'<ul class="ax-note" style="margin:0;padding-left:16px">{limits}</ul>'),
                unsafe_allow_html=True,
            )
            if run.recommendation:
                st.write("")
                if st.button("Continue to the blue response →", type="primary", use_container_width=True):
                    go("Blue Response")


# --------------------------------------------------------------------------
# Attack Graph
# --------------------------------------------------------------------------
elif view == "Attack Graph":
    if run is None:
        st.info("Start a run to render its graphs.")
    else:
        mode_label = st.radio(
            "Graph",
            ["Observed structure", "Simulated attack path"],
            horizontal=True,
            label_visibility="collapsed",
        )
        mode = "structure" if mode_label == "Observed structure" else "attack"
        if mode == "attack" and run.finding is None:
            st.markdown(
                ui.card("No attack path", "<div class='ax-note'>No case was escalated, so no scenario graph was modelled.</div>"),
                unsafe_allow_html=True,
            )
        else:
            payload = run.graph(mode)
            meta = payload["meta"]
            if mode == "structure":
                chips = [
                    ui.chip(f"{meta['node_count']} nodes"),
                    ui.chip(f"{meta['edge_count']} edges"),
                    ui.chip(f"{len(payload['flagged_rules'])} rules flagged", "red" if payload["flagged_rules"] else "plain"),
                    ui.chip("observed only", "green"),
                ]
                if meta.get("truncated_nodes"):
                    chips.append(ui.chip(f"{meta['truncated_nodes']} low-weight nodes hidden", "plain"))
            else:
                chips = [
                    ui.chip(payload["scenario_id"].replace("_", " "), "plain"),
                    ui.chip(f"control {payload['control_id']}", "red" if not payload["control_active"] else "green"),
                    ui.chip("target reachable" if payload["target_reachable"] else "target blocked", "red" if payload["target_reachable"] else "green"),
                    ui.chip(f"{meta['blocked_edges']} blocked · {meta['open_edges']} open", "plain"),
                    ui.chip(f"evidence {payload['evidence']['event_id'] or '—'}", "blue"),
                ]
            st.markdown("<div style='display:flex;gap:6px;flex-wrap:wrap;margin:0 0 12px'>" + "".join(chips) + "</div>", unsafe_allow_html=True)

            left, right = st.columns([2.6, 1], gap="large")
            graph_height = 520 if mode == "attack" else 640
            with left:
                components.html(graph_html(payload, height=graph_height), height=graph_height + 20, scrolling=False)
                st.markdown(
                    "<div class='ax-note' style='margin-top:8px'>Hover to inspect · click to pin details · drag nodes · "
                    "scroll to zoom · drag the background to pan · use <b>Path focus</b> to isolate the route.</div>",
                    unsafe_allow_html=True,
                )
            with right:
                if mode == "attack":
                    by_id = {node["id"]: node for node in payload["nodes"]}
                    route = [node_id for node_id in run.finding.candidate_path.node_ids if node_id in by_id]
                    steps = [
                        {
                            "label": by_id[node_id]["full_label"],
                            "kind": by_id[node_id]["kind_label"],
                            "zone": by_id[node_id]["zone"],
                            "status": "entry" if index == 0 else ("target" if index == len(route) - 1 else "on_route"),
                        }
                        for index, node_id in enumerate(route)
                    ]
                    st.markdown(ui.card("Attack path", ui.path_steps(steps)), unsafe_allow_html=True)
                    st.write("")
                    st.markdown(
                        ui.card(
                            "What this path claims",
                            f"<div class='ax-note'>Scenario <b>{ui.esc(payload['scenario_id'])}</b> is a fixed, "
                            "reviewable model. The route is a bounded traversal of that model under the current "
                            "simulated controls; it is not evidence of compromise.<br><br>"
                            f"<b>Evidence</b> {ui.esc(payload['evidence']['event_id'] or '—')} · "
                            f"{ui.esc(payload['evidence']['label'] or '')}<br><br>"
                            "Red dashed edges are blocked by an active simulated control; gold edges carry the "
                            "computed candidate path. No host is contacted and no packet is sent.</div>",
                        ),
                        unsafe_allow_html=True,
                    )
                else:
                    st.markdown(
                        ui.card(
                            "Graph facts",
                            ui.kv_block(
                                [
                                    ("nodes", meta["node_count"]),
                                    ("edges", meta["edge_count"]),
                                    ("rules flagged", len(payload["flagged_rules"])),
                                    ("hidden", meta.get("truncated_nodes", 0)),
                                    ("format", meta.get("format", "—")),
                                ]
                            ),
                        ),
                        unsafe_allow_html=True,
                    )
                    st.write("")
                    st.markdown(
                        ui.card(
                            "How this graph is derived",
                            "<div class='ax-note'>Nodes are the actors, tools and resources named by the ingested "
                            "events; an edge exists only when at least one event connects the two. Ring position and "
                            "radius are computed from the payload, so the same run always renders identically. Node "
                            "weight is the number of events that mention it; a red ring means at least one structural "
                            "finding cites an event on that node.</div>",
                        ),
                        unsafe_allow_html=True,
                    )


# --------------------------------------------------------------------------
# Blue Response
# --------------------------------------------------------------------------
elif view == "Blue Response":
    if run is None:
        st.info("Start a run to produce a recommendation.")
    elif run.recommendation is None:
        st.markdown(
            ui.card(
                "No control proposed",
                "<div class='ax-note'>Either no event crossed the review threshold, or the candidate path was "
                "already blocked. Asteria does not propose a control it cannot verify.</div>",
            ),
            unsafe_allow_html=True,
        )
    else:
        recommendation = report["recommendation"] or {}
        approval = report.get("approval") or {}
        awaiting = run.state is RunState.AWAITING_APPROVAL
        evidence_ids = set(recommendation.get("supporting_evidence_ids") or ())
        linked = [
            finding
            for finding in report["structure"]["findings"]
            if finding["finding_id"] in evidence_ids
        ]

        head = st.columns(4, gap="small")
        head[0].markdown(
            ui.kpi("Priority", str(recommendation.get("priority", "—")).title(), "from the linked finding severity", "gold"),
            unsafe_allow_html=True,
        )
        head[1].markdown(
            ui.kpi("Target control", recommendation.get("target_control_id", "—"), "one boolean · in-memory only", "cyan", size="sm"),
            unsafe_allow_html=True,
        )
        head[2].markdown(
            ui.kpi("Supporting evidence", len(evidence_ids), "findings cited by the blue agent", "red" if evidence_ids else ""),
            unsafe_allow_html=True,
        )
        head[3].markdown(
            ui.kpi(
                "Decision",
                (approval.get("decision") or "awaiting") if approval else "awaiting operator",
                recommendation.get("recommendation_id", "")[:34],
                "green" if run.state is RunState.VERIFIED else "gold",
            ),
            unsafe_allow_html=True,
        )

        st.write("")
        left, right = st.columns([1.6, 1], gap="large")
        with left:
            st.markdown(ui.recommendation_detail(report), unsafe_allow_html=True)
            st.write("")
            st.markdown(
                ui.table_panel(
                    "Evidence behind the recommendation",
                    ["severity", "finding", "rule", "evidence"],
                    [
                        [
                            ui.severity_chip(finding["severity"]),
                            finding["title"],
                            finding["rule_id"],
                            ", ".join(finding["evidence_event_ids"][:2]),
                        ]
                        for finding in linked
                    ],
                    raw=(0,),
                    mono=(2, 3),
                    empty="No structural finding is linked to this recommendation.",
                ),
                unsafe_allow_html=True,
            )
        with right:
            if awaiting:
                st.markdown(ui.gate_card(), unsafe_allow_html=True)
                st.write("")
                with st.container(key="gate-decision"):
                    st.markdown(ui.section("Sign the decision"), unsafe_allow_html=True)
                    operator = st.text_input(
                        "Operator",
                        value="",
                        placeholder="Name or email of the approving operator",
                        key="gate-operator",
                    )
                    note = st.text_area(
                        "Decision note",
                        value="",
                        placeholder="Why this decision is safe (optional)",
                        height=76,
                        key="gate-note",
                    )
                    approve = st.button("Approve control", type="primary", use_container_width=True)
                    decline = st.button("Decline", use_container_width=True)
                if approve:
                    try:
                        run.approve(operator, note)
                    except (ValueError, RuntimeError) as error:
                        st.error(f"Could not record approval: {error}")
                    else:
                        go("Sandbox & Verify")
                if decline:
                    try:
                        run.decline(operator, note)
                    except (ValueError, RuntimeError) as error:
                        st.error(f"Could not record decision: {error}")
                    else:
                        go("Report")
            else:
                st.markdown(
                    ui.state_banner(
                        "verified" if run.state is RunState.VERIFIED else run.state.value,
                        f"Decision recorded: {approval.get('decision', 'unknown')}",
                        f"{approval.get('operator_identity', '')} · {approval.get('timestamp', '')} · "
                        f"{approval.get('note') or 'no note'}",
                    ),
                    unsafe_allow_html=True,
                )
                if st.button("Open the sandbox result →", type="primary", use_container_width=True):
                    go("Sandbox & Verify")

            environment = report.get("environment") or {}
            control_id = recommendation.get("target_control_id")
            before = (environment.get("initial_state") or {}).get(control_id)
            after = (environment.get("current_state") or {}).get(control_id)
            verification = report.get("verification") or {}
            st.write("")
            st.markdown(
                ui.card(
                    "Simulated control state",
                    ui.kv_block(
                        [
                            ("control", control_id or "—"),
                            ("before", "on" if before else "off"),
                            ("now", "on" if after else "off"),
                            ("verification", verification.get("outcome", "not run")),
                        ]
                    )
                    + "<div class='ax-note' style='margin-top:10px'>State is held in memory for this run only. "
                    "The verifier recomputes reachability after approval instead of trusting this panel.</div>",
                ),
                unsafe_allow_html=True,
            )

        st.write("")
        st.markdown(
            ui.table_panel(
                "Decision log",
                ["seq", "event", "detail"],
                [[event.seq, event.title, event.detail] for event in run.journal.of(stage="approval")],
                mono=(0,),
                empty="No decision recorded yet.",
            ),
            unsafe_allow_html=True,
        )


# --------------------------------------------------------------------------
# Sandbox & Verify
# --------------------------------------------------------------------------
elif view == "Sandbox & Verify":
    if run is None:
        st.info("Start a run to use the sandbox.")
    elif run.state is RunState.AWAITING_APPROVAL:
        left, right = st.columns([1, 1], gap="large")
        with left:
            st.markdown(ui.gated_card(), unsafe_allow_html=True)
            st.write("")
            st.markdown(
                ui.card(
                    "What will happen on approval",
                    "<div class='ax-note'>The simulation flips exactly one boolean control inside an in-memory "
                    "environment, writes an audit record, then independently recomputes reachability from the current "
                    "controls. Every verifier step must pass for the outcome to be 'blocked'. No external "
                    "system is involved.</div>",
                ),
                unsafe_allow_html=True,
            )
            st.write("")
            if st.button("Go to the approval gate →", type="primary", use_container_width=True):
                go("Blue Response")
        with right:
            gated = [item for item in run.progress() if item["stage"] in ("remediate", "verify", "report")]
            st.markdown(ui.step_ladder(gated, "Unlocks after approval"), unsafe_allow_html=True)
    elif run.verification is None:
        st.markdown(
            ui.state_banner(
                "declined",
                "No control was applied",
                "The operator declined, so there is no audit record, no verification and no exposure change. The report documents the decision.",
            ),
            unsafe_allow_html=True,
        )
        if st.button("Open the report →"):
            go("Report")
    else:
        verification = report["verification"]
        exposure = report["exposure"]
        head = st.columns(4, gap="small")
        head[0].markdown(ui.kpi("Outcome", verification["outcome"], verification["status"], "green" if verification["outcome"] == "blocked" else "red"), unsafe_allow_html=True)
        head[1].markdown(ui.kpi("Target reachable", "No" if not verification["after_reachable"] else "Yes", "recomputed after the control", "green" if not verification["after_reachable"] else "red"), unsafe_allow_html=True)
        head[2].markdown(ui.kpi("Blocked edges", len(exposure.get("blocked_edge_ids", ())), f"in the simulated graph · path has {len(run.finding.candidate_path.edge_ids)}"), unsafe_allow_html=True)
        head[3].markdown(ui.kpi("Verifier checks", f"{sum(1 for step in verification['steps'] if step['passed'])}/{len(verification['steps'])}", "all must pass"), unsafe_allow_html=True)

        st.write("")
        left, right = st.columns([1.35, 1], gap="large")
        with left:
            st.markdown(
                ui.table_panel(
                    "Verification steps",
                    ["step", "check", "result", "detail"],
                    [
                        [
                            step["sequence"],
                            step["name"],
                            ui.chip("pass", "green") if step["passed"] else ui.chip("fail", "red"),
                            step["detail"],
                        ]
                        for step in verification["steps"]
                    ],
                    mono=(0,),
                    raw=(2,),
                ),
                unsafe_allow_html=True,
            )
        with right:
            st.markdown(
                ui.card(
                    "Simulated environment",
                    ui.kv_block(
                        [
                            ("environment", report["environment"]["environment_id"]),
                            ("control", report["audit"]["control_id"]),
                            ("before", report["audit"]["before_state"]),
                            ("after", report["audit"]["after_state"]),
                            ("audit", report["audit"]["audit_id"]),
                            ("approval", report["audit"]["approval_id"]),
                        ]
                    ),
                ),
                unsafe_allow_html=True,
            )
            st.write("")
            st.markdown(
                ui.card(
                    "Why this is trustworthy",
                    f"<div class='ax-note'>{ui.esc(verification['explanation'])} The verifier is independent of "
                    "the red agent: it re-reads the environment controls and recomputes the path instead of reusing "
                    "the original finding.</div>",
                ),
                unsafe_allow_html=True,
            )
        if st.button("Open the report →", type="primary"):
            go("Report")


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------
elif view == "Report":
    if run is None:
        st.info("Start a run to generate a report.")
    else:
        head = st.columns(4, gap="small")
        head[0].markdown(ui.kpi("State", report["state"].replace("_", " "), report["run_id"], "green" if report["state"] == "verified" else "gold"), unsafe_allow_html=True)
        head[1].markdown(ui.kpi("Journal events", report["journal"]["event_count"], "append-only"), unsafe_allow_html=True)
        head[2].markdown(ui.kpi("Structural findings", len(report["structure"]["findings"]), f"{report['structure']['counts'].get('critical', 0)} critical"), unsafe_allow_html=True)
        head[3].markdown(
            ui.kpi(
                "Verification",
                (report["verification"] or {}).get("outcome", "not run"),
                " / ".join(item.value for item in VerificationOutcome),
            ),
            unsafe_allow_html=True,
        )

        st.write("")
        st.markdown(
            ui.card(
                "Provenance",
                ui.kv_block(
                    [
                        ("digest", report["digest"]),
                        ("generated", report["generated_at"]),
                        ("source", report["source"]["name"]),
                        ("coverage", report["source"]["span"]),
                        ("detection", report["detection"]["path"]),
                        ("threshold", f"{report['detection']['threshold']:.2f}"),
                    ]
                ),
            ),
            unsafe_allow_html=True,
        )

        st.write("")
        st.markdown(
            ui.table_panel(
                "Structural findings",
                ["severity", "id", "rule", "finding", "evidence"],
                [
                    [
                        ui.severity_chip(finding["severity"]),
                        finding["finding_id"],
                        finding["rule_id"],
                        finding["title"],
                        ", ".join(finding["evidence_event_ids"][:3]),
                    ]
                    for finding in report["structure"]["findings"]
                ],
                raw=(0,),
                mono=(1, 2, 4),
                empty="No structural finding fired on this telemetry.",
            ),
            unsafe_allow_html=True,
        )

        st.write("")
        left, right = st.columns([1, 1], gap="large")
        with left:
            st.markdown(
                ui.table_panel(
                    "Report sources by stage",
                    ["stage", "journal events"],
                    [
                        [stage, ", ".join(map(str, seqs)) or "—"]
                        for stage, seqs in report["sources"].items()
                        if seqs
                    ],
                    mono=(0, 1),
                ),
                unsafe_allow_html=True,
            )
        with right:
            st.markdown('<div class="ax-card-title">Export</div>', unsafe_allow_html=True)
            st.download_button(
                "Download report (HTML)",
                ui.report_html(report).encode("utf-8"),
                file_name=f"asteria-{report['run_id']}.html",
                mime="text/html",
                use_container_width=True,
                type="primary",
            )
            st.download_button(
                "Download run journal and report (JSON)",
                run.report_json().encode("utf-8"),
                file_name=f"asteria-{report['run_id']}.json",
                mime="application/json",
                use_container_width=True,
            )
            st.caption("The JSON export includes the complete journal, so any figure can be re-derived.")

        st.write("")
        st.markdown(
            ui.callout("What this report does and does not claim", report["limitations"]),
            unsafe_allow_html=True,
        )

st.write("")
st.caption(
    "Asteria · simulation-only telemetry security console · structural findings describe the telemetry, "
    "not proven attacks · no infrastructure is contacted."
)
