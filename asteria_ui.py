"""Presentation helpers for the Streamlit console.

All figures passed here come from the run journal or the run's own computed
objects.  The module only formats; it never invents a number or a status.
"""

from __future__ import annotations

import html
from typing import Any, Iterable, Mapping, Sequence

import streamlit as st

CSS = """
<style>
:root{
  --bg:#04090A; --panel:#081213; --panel2:#0A1719; --line:#15302E; --line2:#1E423C;
  --text:#E6F4F0; --muted:#7E9A94; --dim:#5C7A74;
  --teal:#3FE7C2; --teal-dim:#1FA98E; --gold:#F2C14E; --red:#FF6B6B;
  --green:#4BE08C; --blue:#63A8FF; --violet:#B58CFF; --orange:#F5A25D;
  --mono: ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace;
}
html, body, [data-testid="stAppViewContainer"], .stApp{
  background:
    radial-gradient(110% 70% at 84% -18%, rgba(35,124,106,.22) 0%, rgba(4,9,10,0) 58%),
    radial-gradient(70% 55% at -5% 108%, rgba(28,96,86,.16) 0%, rgba(4,9,10,0) 62%),
    #04090A;
  background-color:#04090A;
  color: var(--text);
}
/* The header holds the only control that reopens a collapsed sidebar, so it
   stays visible (transparent, no menu) instead of being removed from the page. */
header[data-testid="stHeader"]{
  display:flex; background:transparent; border:none; box-shadow:none;
  height:3rem; min-height:3rem; padding:0;
}
header[data-testid="stHeader"] [data-testid="stToolbar"]{
  height:3rem; min-height:3rem; padding:0; background:transparent;
}
header[data-testid="stHeader"] [data-testid="stExpandSidebarButton"]{
  display:inline-flex; align-items:center; justify-content:center;
  width:34px; height:34px; margin:6px 0 0 10px; padding:0; border-radius:8px;
  border:1px solid var(--line2); background:rgba(8,18,19,.92);
  box-shadow:0 6px 18px rgba(0,0,0,.35);
}
header[data-testid="stHeader"] [data-testid="stExpandSidebarButton"]:hover{
  border-color:var(--teal-dim); background:rgba(14,34,32,.95);
}
header[data-testid="stHeader"] [data-testid="stExpandSidebarButton"] span{
  color:var(--teal) !important; font-size:18px;
}
#MainMenu, [data-testid="stMainMenu"], [data-testid="stAppDeployButton"], footer{ display:none; }
.block-container{ padding:3.35rem 2.1rem 3rem; max-width:100%; }

/* ---------------- sidebar ---------------- */
[data-testid="stSidebar"]{
  background:linear-gradient(180deg,#060E0F 0%,#04090A 62%);
  border-right:1px solid var(--line);
  width:236px !important; min-width:236px !important;
  position:relative; overflow:hidden;
}
[data-testid="stSidebar"]::after{
  content:""; position:absolute; left:0; right:0; bottom:0; height:min(52vh,470px);
  background-image:url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 236 470' preserveAspectRatio='none'><g fill='none' stroke='%2338d9bd' stroke-width='0.7' opacity='0.55'><path d='M-20 470 C 40 400, 96 372, 236 322'/><path d='M-20 440 C 46 372, 108 344, 236 292'/><path d='M-20 410 C 52 348, 118 318, 236 262'/><path d='M-20 380 C 58 322, 128 292, 236 232'/><path d='M-20 350 C 62 296, 138 266, 236 202'/><path d='M-20 320 C 66 270, 148 240, 236 172'/><path d='M-20 290 C 70 244, 158 214, 236 142'/><path d='M6 470 C 66 404, 132 372, 236 330' stroke-dasharray='2 5' opacity='0.5'/><path d='M18 470 C 80 410, 150 380, 236 342' stroke-dasharray='2 7' opacity='0.35'/></g><g fill='%2338d9bd' opacity='0.7'><circle cx='92' cy='404' r='1.6'/><circle cx='128' cy='352' r='1.4'/><circle cx='168' cy='300' r='1.8'/><circle cx='62' cy='430' r='1.2'/><circle cx='204' cy='250' r='1.4'/><circle cx='160' cy='388' r='1.1'/></g><g fill='none' stroke='%2338d9bd' stroke-width='0.5' opacity='0.28'><circle cx='196' cy='384' r='46'/><circle cx='196' cy='384' r='78'/><circle cx='196' cy='384' r='112'/></g></svg>");
  background-size:100% 100%; background-repeat:no-repeat; pointer-events:none; z-index:0;
}
[data-testid="stSidebar"] > div, [data-testid="stSidebar"] .block-container{ position:relative; z-index:1; background:transparent; }
[data-testid="stSidebar"] .block-container{ padding:1.15rem 1rem 1rem; }
[data-testid="stSidebar"] div[role="radiogroup"]{ gap:1px; }
[data-testid="stSidebar"] div[role="radiogroup"] label{
  position:relative; padding:8px 10px 8px 14px; border-radius:7px; border:1px solid transparent;
  cursor:pointer; transition: background .12s ease, color .12s ease;
}
[data-testid="stSidebar"] div[role="radiogroup"] label:hover{ background:rgba(26,58,54,.35); }
[data-testid="stSidebar"] label[data-testid="stRadioOption"] > div > div:first-child{ display:none; }
[data-testid="stSidebar"] div[role="radiogroup"] label p{ font-size:12.5px; color:#B7CCC6; letter-spacing:.01em; }
div[role="radiogroup"] label{ user-select:none; }
div[role="radiogroup"] label:focus-within{ outline:1px solid rgba(63,231,194,.35); outline-offset:2px; }
[data-testid="stSidebar"] label[data-testid="stRadioOption"][data-selected="true"]{
  background:linear-gradient(90deg, rgba(63,231,194,.16), rgba(63,231,194,.02) 85%);
  border-color:rgba(63,231,194,.14);
}
[data-testid="stSidebar"] label[data-testid="stRadioOption"][data-selected="true"] p{ color:#DFFBF3; font-weight:550; }
[data-testid="stSidebar"] label[data-testid="stRadioOption"][data-selected="true"]::before{
  content:""; position:absolute; left:3px; top:50%; transform:translateY(-50%);
  width:2px; height:16px; border-radius:2px; background:var(--teal);
  box-shadow:0 0 10px rgba(63,231,194,.7);
}

/* ---------------- widgets ---------------- */
.stButton > button{
  border-radius:8px; border:1px solid var(--line2); background:rgba(8,18,19,.9); color:#CFE7E0;
  font-size:12.5px; padding:.42rem .85rem; transition:border-color .12s ease,color .12s ease;
}
.stButton > button:hover{ border-color:var(--teal-dim); color:#fff; background:rgba(14,34,32,.9); }
.stButton > button[kind="primary"]{
  background:linear-gradient(180deg,#4FEFCB,#2FC6A5); color:#04120E; border-color:#57F2CF; font-weight:600;
  box-shadow:0 0 24px rgba(63,231,194,.14);
}
.stButton > button[kind="primary"]:hover{ background:linear-gradient(180deg,#63F6D6,#38D6B4); color:#04120E; }
.stDownloadButton > button{ border-radius:8px; border:1px solid var(--line2); background:rgba(8,18,19,.9); color:#CFE7E0; font-size:12px; }
.stDownloadButton > button:hover{ border-color:var(--teal-dim); color:#fff; }
[data-testid="stFileUploader"]{ background:#071011; border:1px dashed var(--line2); border-radius:10px; padding:10px; }
[data-testid="stFileUploaderDropzone"]{ background:transparent !important; border:0 !important; }
[data-testid="stFileUploaderDropzone"] button{ border:1px solid var(--teal-dim) !important; background:rgba(63,231,194,.08) !important; color:#CFF7EC !important; }
[data-testid="stFileUploaderDropzoneInstructions"] div{ color:#A9C6BF !important; font-size:12px; }
[data-testid="stFileUploaderDropzoneInstructions"] span{ color:#6F8B85 !important; font-size:10.5px; }
[data-testid="stDataFrame"], [data-testid="stTable"]{ border-radius:10px; overflow:hidden; border:1px solid var(--line); }
[data-testid="stMetric"]{ background:var(--panel); border:1px solid var(--line); border-radius:10px; padding:10px 12px; }
[data-testid="stTextInput"] input, [data-testid="stTextArea"] textarea{
  background:#050D0E !important; color:var(--text) !important; border:1px solid var(--line2) !important; border-radius:8px !important;
}
[data-testid="stTextInput"] input:focus, [data-testid="stTextArea"] textarea:focus{
  border-color:var(--teal-dim) !important; box-shadow:0 0 0 3px rgba(63,231,194,.10) !important;
}
[data-testid="stWidgetLabel"] p{ font-size:11px; letter-spacing:.08em; text-transform:uppercase; color:var(--muted); }
.stTabs [data-baseweb="tab-list"]{ gap:2px; border-bottom:1px solid var(--line); }
.stTabs [data-baseweb="tab"]{ background:transparent; color:#93AEA8; font-size:12px; letter-spacing:.02em; padding:6px 10px; }
.stTabs [aria-selected="true"]{ color:var(--teal) !important; }
.stTabs [data-baseweb="tab-highlight"]{ background-color:var(--teal) !important; }
.stTabs [data-baseweb="tab-border"]{ background-color:var(--line) !important; }
h1,h2,h3,h4{ letter-spacing:-.01em; }

/* gate panel: a keyed container rendered by the Blue Response screen */
div[class*="st-key-gate"]{
  border:1px solid var(--line2); border-radius:12px; padding:14px 16px 16px;
  background:
    radial-gradient(90% 120% at 100% 0%, rgba(63,231,194,.07) 0%, rgba(4,9,10,0) 60%),
    linear-gradient(180deg,#081415,#060E0F);
}

/* ---------------- top bar ---------------- */
.ax-top{
  display:flex; align-items:center; justify-content:space-between; gap:16px;
  padding:6px 2px 14px; border-bottom:1px solid var(--line); margin-bottom:18px;
}
.ax-brandwrap{ display:flex; align-items:baseline; gap:10px; }
.ax-brand{ font-size:14px; letter-spacing:.26em; font-weight:700; color:#F2FCF9; }
.ax-brand span{ color:var(--teal); }
.ax-crumb{ font-size:12px; color:var(--muted); letter-spacing:.02em; }
.ax-crumb i{ color:#33544F; font-style:normal; margin-right:7px; }
.ax-topright{ display:flex; align-items:center; gap:7px; flex-wrap:wrap; justify-content:flex-end; }
.ax-mono{ font-family:var(--mono); font-size:11px; }

/* ---------------- panels ---------------- */
.ax-card{
  position:relative; background:linear-gradient(180deg,#081416 0%,#060E10 100%);
  border:1px solid var(--line); border-radius:11px; padding:14px 16px;
}
.ax-card::after{
  content:""; position:absolute; top:11px; right:13px; width:26px; height:9px; border-radius:2px;
  background:repeating-linear-gradient(120deg, rgba(63,231,194,.32) 0 2px, transparent 2px 6px);
  opacity:.45; pointer-events:none;
}
.ax-card + .ax-card{ margin-top:10px; }
.ax-card-title{
  font-size:10px; letter-spacing:.15em; text-transform:uppercase; color:#8FB0A9;
  margin:0 0 12px; font-weight:600;
}
.ax-sect{
  font-size:10px; letter-spacing:.15em; text-transform:uppercase; color:#8FB0A9;
  font-weight:600; margin:4px 0 8px;
}

.ax-kpi{ position:relative; padding:14px 14px 13px 17px; overflow:hidden; }
.ax-kpi::before{
  content:""; position:absolute; left:0; top:13px; bottom:13px; width:2px; border-radius:2px;
  background:var(--teal); box-shadow:0 0 10px rgba(63,231,194,.35);
}
.ax-kpi.gold::before{ background:var(--gold); box-shadow:0 0 10px rgba(242,193,78,.35); }
.ax-kpi.red::before{ background:var(--red); box-shadow:0 0 10px rgba(255,107,107,.35); }
.ax-kpi.green::before{ background:var(--green); }
.ax-kpi.blue::before{ background:var(--blue); }
.ax-kpi .l{ font-size:9.5px; letter-spacing:.14em; text-transform:uppercase; color:var(--muted); }
.ax-kpi .v{
  font-size:25px; font-weight:600; letter-spacing:-.02em; margin-top:5px; line-height:1.12;
  white-space:nowrap; overflow:hidden; text-overflow:ellipsis; color:#EAFBF6;
}
.ax-kpi .v.gold{ color:var(--gold); } .ax-kpi .v.red{ color:var(--red); }
.ax-kpi .v.green{ color:var(--green); } .ax-kpi .v.cyan{ color:var(--teal); }
.ax-kpi .v.sm{ font-size:17px; line-height:1.32; letter-spacing:0; white-space:normal; overflow-wrap:anywhere; }
.ax-kpi .n{ font-size:10.5px; color:var(--muted); margin-top:4px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }

/* ---------------- chips ---------------- */
.ax-chip{
  display:inline-flex; align-items:center; gap:5px; font-size:9.5px; letter-spacing:.1em;
  text-transform:uppercase; padding:3px 9px; border-radius:999px; border:1px solid var(--line2);
  color:#A9C6BF; background:rgba(8,18,19,.85); white-space:nowrap;
}
.ax-chip.critical{ color:#FFD7D7; border-color:#6B2A2A; background:#260F0F; }
.ax-chip.high{ color:#FFDDBB; border-color:#6B4520; background:#221607; }
.ax-chip.medium{ color:#F6E9C8; border-color:#5C4A22; background:#1D1809; }
.ax-chip.low{ color:#CFF3E8; border-color:#215648; background:#0B1D19; }
.ax-chip.gold{ color:#161006; border-color:#F2C14E; background:#F2C14E; }
.ax-chip.green{ color:#04150E; border-color:#4BE08C; background:#4BE08C; }
.ax-chip.teal{ color:#04150F; border-color:var(--teal); background:var(--teal); }
.ax-chip.red{ color:#FFD9DB; border-color:#6B2529; background:#261013; }
.ax-chip.blue{ color:#D6E6FF; border-color:#264269; background:#0C1728; }
.ax-chip.plain{ color:#9FBBB4; }

/* ---------------- workflow ladder ---------------- */
.ax-steps{ display:flex; flex-direction:column; }
.ax-step{
  display:grid; grid-template-columns:14px 1fr auto; gap:11px; align-items:center;
  padding:7px 0; border-bottom:1px dashed rgba(33,66,62,.5);
}
.ax-step:last-child{ border-bottom:0; }
.ax-dot{ width:7px; height:7px; border-radius:50%; background:#26433F; }
.ax-dot.done{ background:var(--teal); box-shadow:0 0 0 3px rgba(63,231,194,.12), 0 0 10px rgba(63,231,194,.5); }
.ax-dot.action{ background:var(--gold); box-shadow:0 0 0 4px rgba(242,193,78,.14); }
.ax-dot.gated{ background:#314F4A; }
.ax-dot.skipped{ background:#455E59; }
.ax-step .lbl{ font-size:12.5px; color:#D9EDE7; }
.ax-step .det{ font-size:10.5px; color:var(--muted); margin-top:1px; }
.ax-step .seq{ font-size:10px; color:#5E7C76; font-family:var(--mono); }

/* ---------------- findings ---------------- */
.ax-finding{
  background:rgba(8,17,18,.7); border:1px solid var(--line); border-left:2px solid var(--dim);
  border-radius:9px; padding:10px 12px; margin-bottom:8px;
}
.ax-finding.critical{ border-left-color:var(--red); }
.ax-finding.high{ border-left-color:var(--orange); }
.ax-finding.medium{ border-left-color:var(--gold); }
.ax-finding.low{ border-left-color:var(--green); }
.ax-finding .h{ display:flex; gap:8px; align-items:center; justify-content:space-between; }
.ax-finding .t{ font-size:12.5px; font-weight:600; color:#EDF7F4; }
.ax-finding .d{ font-size:11.5px; color:#9DB8B2; line-height:1.55; margin-top:5px; }
.ax-finding .ev{ font-size:10.5px; color:#6F8B85; margin-top:6px; font-family:var(--mono); word-break:break-word; }

/* ---------------- recommendation / gate ---------------- */
.ax-rec{
  position:relative; border:1px solid var(--line2); border-radius:13px; padding:20px 22px;
  background:
    radial-gradient(80% 140% at 100% 0%, rgba(63,231,194,.10) 0%, rgba(4,9,10,0) 62%),
    linear-gradient(180deg,#081516,#060E0F);
  overflow:hidden;
}
.ax-rec::before{
  content:""; position:absolute; left:0; top:18px; bottom:18px; width:2px; background:var(--gold);
  box-shadow:0 0 12px rgba(242,193,78,.45);
}
.ax-rec .ax-tag{ font-size:9.5px; letter-spacing:.16em; text-transform:uppercase; color:var(--teal); margin-bottom:9px; }
.ax-rec h3{ margin:0 0 8px; font-size:20px; line-height:1.28; color:#F4FBF9; font-weight:600; letter-spacing:-.015em; }
.ax-rec p{ margin:0 0 10px; font-size:12px; color:#A7C0BA; line-height:1.65; max-width:70ch; }
.ax-rec .ax-note{ color:#7E9A94; }
.ax-rec-grid{ display:grid; grid-template-columns:1fr 1fr; gap:1px; margin:14px 0 12px; border:1px solid var(--line); border-radius:9px; overflow:hidden; background:var(--line); }
.ax-rec-grid > div{ background:#071112; padding:10px 12px; }
.ax-rec-grid .k{ font-size:9px; letter-spacing:.13em; text-transform:uppercase; color:#6F8B85; }
.ax-rec-grid .v{ font-size:12px; color:#E0F1EC; margin-top:3px; line-height:1.5; word-break:break-word; }
.ax-rec-grid .v code{ font-family:var(--mono); font-size:11px; color:var(--teal); }

.ax-gate{
  border:1px solid #4A3C18; border-radius:12px; padding:14px 16px;
  background:linear-gradient(180deg, rgba(242,193,78,.07), rgba(4,9,10,0) 80%), #081213;
}
.ax-gate .t{ display:flex; align-items:center; gap:8px; font-size:11px; letter-spacing:.13em; text-transform:uppercase; color:var(--gold); font-weight:600; }
.ax-gate p{ margin:8px 0 0; font-size:11.5px; color:#B9CEC7; line-height:1.6; }

/* ---------------- attack path ---------------- */
.ax-path{ display:flex; flex-direction:column; gap:0; }
.ax-pathstep{ display:grid; grid-template-columns:24px 1fr auto; gap:9px; align-items:center; padding:7px 0; border-bottom:1px dashed rgba(33,66,62,.5); }
.ax-pathstep:last-child{ border-bottom:0; }
.ax-pathstep .n{ font-family:var(--mono); font-size:10px; color:#6C8A84; }
.ax-pathstep .t{ font-size:12px; color:#DCEDE8; }
.ax-pathstep .m{ font-size:10px; color:var(--muted); margin-top:1px; text-transform:capitalize; }
.ax-pathstep.entry .n{ color:var(--red); }
.ax-pathstep.target .n{ color:var(--gold); }

/* ---------------- tables ---------------- */
.ax-table-wrap{ border:1px solid var(--line); border-radius:10px; overflow:hidden; background:rgba(6,14,16,.6); }
.ax-table{ width:100%; border-collapse:collapse; font-size:11.5px; }
.ax-table th{
  text-align:left; padding:8px 11px; font-size:9px; letter-spacing:.13em; text-transform:uppercase;
  color:#7B978F; font-weight:600; border-bottom:1px solid var(--line); background:rgba(11,24,25,.75);
  white-space:nowrap;
}
.ax-table td{ padding:8px 11px; border-bottom:1px solid rgba(21,48,46,.45); color:#CFE2DD; vertical-align:top; }
.ax-table tbody tr:last-child td{ border-bottom:0; }
.ax-table tbody tr:hover td{ background:rgba(63,231,194,.035); }
.ax-table td.mono{ font-family:var(--mono); font-size:10.5px; color:#9FBDB6; }
.ax-table td.num{ text-align:right; font-variant-numeric:tabular-nums; }
.ax-table td .ax-chip{ margin:0; }
.ax-table-empty{ padding:14px; font-size:11.5px; color:var(--muted); }

/* ---------------- callout ---------------- */
.ax-callout{ border:1px solid var(--line); border-radius:10px; padding:12px 14px 12px 44px; position:relative; background:rgba(8,18,19,.6); }
.ax-callout::before{
  content:"i"; position:absolute; left:14px; top:13px; width:16px; height:16px; border-radius:50%;
  border:1px solid var(--teal-dim); color:var(--teal); font-size:10px; font-weight:700; font-style:italic;
  display:flex; align-items:center; justify-content:center; font-family:Georgia,serif;
}
.ax-callout .h{ font-size:10px; letter-spacing:.13em; text-transform:uppercase; color:#9FBDB6; font-weight:600; margin-bottom:6px; }
.ax-callout ul{ margin:0; padding-left:15px; }
.ax-callout li{ font-size:11.5px; color:#A9C3BD; line-height:1.7; }

/* ---------------- hero ---------------- */
.ax-hero{
  position:relative; border:1px solid var(--line); border-radius:14px; padding:34px 34px 30px; overflow:hidden;
  background:
    radial-gradient(70% 120% at 92% 6%, rgba(63,231,194,.13) 0%, rgba(4,9,10,0) 58%),
    radial-gradient(60% 100% at 4% 100%, rgba(63,231,194,.06) 0%, rgba(4,9,10,0) 55%),
    linear-gradient(180deg,#081416,#050C0D);
}
.ax-hero::after{
  content:""; position:absolute; right:-90px; top:-70px; width:420px; height:420px; border-radius:50%;
  border:1px solid rgba(63,231,194,.12); box-shadow:0 0 0 42px rgba(63,231,194,.045), 0 0 0 96px rgba(63,231,194,.022);
  pointer-events:none;
}
.ax-hero > *{ position:relative; z-index:1; }
.ax-hero h1{ font-size:28px; margin:0 0 10px; letter-spacing:-.025em; font-weight:600; color:#F2FBF8; max-width:38ch; line-height:1.22; }
.ax-hero p{ color:#A7C0BA; font-size:12.5px; max-width:74ch; line-height:1.7; margin:0 0 10px; }
.ax-tag{ font-size:9.5px; letter-spacing:.17em; text-transform:uppercase; color:var(--teal); margin-bottom:12px; }

/* ---------------- banner ---------------- */
.ax-banner{
  display:flex; gap:14px; align-items:center; justify-content:space-between; border-radius:11px;
  padding:13px 16px; border:1px solid #4A3C18; margin-bottom:14px;
  background:linear-gradient(90deg, rgba(242,193,78,.08), rgba(4,9,10,0) 70%), #070F10;
}
.ax-banner.green{ border-color:#1F4A3D; background:linear-gradient(90deg, rgba(75,224,140,.08), rgba(4,9,10,0) 70%), #070F10; }
.ax-banner.red{ border-color:#5A2226; background:linear-gradient(90deg, rgba(255,107,107,.08), rgba(4,9,10,0) 70%), #070F10; }
.ax-banner .bt{ font-size:13px; font-weight:600; color:#EDF7F4; }
.ax-banner .bd{ font-size:11px; color:var(--muted); margin-top:3px; }

/* ---------------- misc ---------------- */
.ax-kv{ display:grid; grid-template-columns:132px 1fr; gap:5px 10px; font-size:11.5px; }
.ax-kv dt{ color:#6F8B85; } .ax-kv dd{ margin:0; color:#D8EAE5; word-break:break-word; font-family:var(--mono); font-size:11px; }
.ax-note{ font-size:11px; color:#7E9A94; line-height:1.65; }
.ax-note b{ color:#CBE2DC; }
.ax-divider{ height:1px; background:var(--line); margin:14px 0; }
.ax-brandbar{ padding:2px 2px 14px; border-bottom:1px solid var(--line); margin-bottom:12px; }
.ax-brandbar .n{ font-size:13px; letter-spacing:.24em; font-weight:700; color:#F2FCF9; }
.ax-brandbar .n span{ color:var(--teal); }
.ax-brandbar .s{ font-size:10px; color:var(--muted); margin-top:3px; letter-spacing:.02em; }
.ax-sidecard{ margin-top:12px; border-top:1px solid var(--line); padding-top:12px; font-size:10.5px; color:#88A49D; line-height:1.6; }
.ax-sidecard b{ color:#DCEFE9; font-family:var(--mono); font-size:10.5px; font-weight:500; text-decoration:none; }
</style>
"""


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def brandbar() -> str:
    return (
        '<div class="ax-brandbar"><div class="n">ASTERIA<span>.</span></div>'
        '<div class="s">Telemetry security console</div></div>'
    )


def topbar(source: Mapping[str, Any] | None, state: str | None, view: str) -> str:
    chips = []
    if source:
        chips.append(f'<span class="ax-chip plain">{esc(source["format_label"])}</span>')
        chips.append(f'<span class="ax-chip plain">{esc(source["name"])}</span>')
    if state:
        tone = "green" if state == "verified" else ("red" if state == "failed" else "gold")
        chips.append(f'<span class="ax-chip {tone}">{esc(state.replace("_", " "))}</span>')
    return (
        '<div class="ax-top"><div class="ax-brandwrap">'
        '<div class="ax-brand">ASTERIA<span>.</span></div>'
        f'<div class="ax-crumb"><i>/</i>{esc(view)}</div></div>'
        f'<div class="ax-topright">{"".join(chips)}</div></div>'
    )


def kpi(label: str, value: Any, note: str = "", tone: str = "", size: str = "") -> str:
    return (
        f'<div class="ax-card ax-kpi {esc(tone)}"><div class="l">{esc(label)}</div>'
        f'<div class="v {esc(tone)} {esc(size)}">{esc(value)}</div>'
        f'<div class="n">{esc(note)}</div></div>'
    )


def chip(text: Any, tone: str = "") -> str:
    return f'<span class="ax-chip {tone}">{esc(text)}</span>'


def severity_chip(severity: str) -> str:
    return chip(severity, severity if severity in ("critical", "high", "medium", "low") else "")


def state_banner(state: str, title: str, detail: str) -> str:
    tone = "green" if state in ("verified", "done") else ("red" if state in ("failed", "declined") else "")
    return (
        f'<div class="ax-banner {tone}"><div><div class="bt">{esc(title)}</div>'
        f'<div class="bd">{esc(detail)}</div></div>'
        f'{chip(state.replace("_", " "), "green" if state == "verified" else (("red" if state == "failed" else "gold") if state not in ("done",) else "green"))}'
        "</div>"
    )


def step_ladder(progress: Iterable[Mapping[str, Any]], title: str = "Run workflow · one autonomous pass") -> str:
    rows = []
    for item in progress:
        status = str(item["status"])
        rows.append(
            '<div class="ax-step">'
            f'<span class="ax-dot {esc(status)}"></span>'
            f'<span><span class="lbl">{esc(item["label"])}</span>'
            f'<div class="det">{esc(item["detail"])}</div></span>'
            f'<span class="seq">{("#" + str(item["seq"])) if item.get("seq") else "—"}</span>'
            "</div>"
        )
    return (
        f'<div class="ax-card"><div class="ax-card-title">{esc(title)}</div>'
        f'<div class="ax-steps">{"".join(rows)}</div></div>'
    )


def kv_block(pairs: Iterable[tuple[str, Any]]) -> str:
    rows = "".join(f"<dt>{esc(key)}</dt><dd>{esc(value)}</dd>" for key, value in pairs)
    return f'<dl class="ax-kv">{rows}</dl>'


def card(title: str, body_html: str) -> str:
    return (
        f'<div class="ax-card"><div class="ax-card-title">{esc(title)}</div>'
        f"{body_html}</div>"
    )


def section(title: str) -> str:
    return f'<div class="ax-sect">{esc(title)}</div>'


def table_panel(
    title: str,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    mono: Sequence[int] = (),
    num: Sequence[int] = (),
    raw: Sequence[int] = (),
    empty: str = "Nothing recorded.",
) -> str:
    """A flat, sheet-like table inside a titled panel.

    Cells in ``raw`` are trusted HTML produced by this module (chips); every
    other cell is escaped.
    """

    head = "".join(f"<th>{esc(item)}</th>" for item in headers)
    body_rows = []
    for row in rows:
        cells = []
        for index, cell in enumerate(row):
            value = cell if index in raw else esc(cell)
            classes = []
            if index in mono:
                classes.append("mono")
            if index in num:
                classes.append("num")
            attribute = f' class="{" ".join(classes)}"' if classes else ""
            cells.append(f"<td{attribute}>{value}</td>")
        body_rows.append("<tr>" + "".join(cells) + "</tr>")
    body = "".join(body_rows) or f'<tr><td class="ax-table-empty" colspan="{len(headers)}">{esc(empty)}</td></tr>'
    return (
        '<div class="ax-card" style="padding:0">'
        f'<div class="ax-card-title" style="padding:13px 16px 11px;margin:0;border-bottom:1px solid var(--line)">{esc(title)}</div>'
        '<div class="ax-table-wrap" style="border:0;border-radius:0">'
        f"<table class=\"ax-table\"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
        "</div></div>"
    )


def callout(title: str, items: Iterable[str]) -> str:
    body = "".join(f"<li>{esc(item)}</li>" for item in items)
    return (
        f'<div class="ax-callout"><div class="h">{esc(title)}</div>'
        f'<ul>{body}</ul></div>'
    )


def finding_card(finding: Mapping[str, Any]) -> str:
    severity = str(finding.get("severity", "low"))
    evidence = ", ".join(finding.get("evidence_event_ids", ())[:5]) or "no single event"
    hint = finding.get("hint")
    return (
        f'<div class="ax-finding {esc(severity)}">'
        f'<div class="h"><span class="t">{esc(finding.get("title", ""))}</span>{severity_chip(severity)}</div>'
        f'<div class="d">{esc(finding.get("detail", ""))}</div>'
        f'<div class="ev">{esc(finding.get("finding_id", ""))} · rule {esc(finding.get("rule_id", ""))} · evidence: {esc(evidence)}</div>'
        + (f'<div class="ev">fix: {esc(hint)}</div>' if hint else "")
        + "</div>"
    )


def recommendation_detail(report: Mapping[str, Any]) -> str:
    """Structured Blue recommendation panel: title, rationale and the four
    facts an approver needs before deciding."""

    recommendation = report.get("recommendation") or {}
    scenario = report.get("scenario") or {}
    evidence = list(recommendation.get("supporting_evidence_ids", ()))
    facts = [
        ("Target control", recommendation.get("target_control_id", "—")),
        ("Expected effect", recommendation.get("expected_security_effect", "—")),
        ("Verifier condition", recommendation.get("expected_verifier_condition", "—")),
        ("Operational impact", recommendation.get("operational_impact", "—")),
    ]
    grid = "".join(
        f'<div><div class="k">{esc(key)}</div><div class="v"><code>{esc(value)}</code></div></div>'
        for key, value in facts
    )
    chips = "".join(chip(item, "plain") for item in evidence) or chip("no linked finding", "plain")
    return (
        '<div class="ax-rec">'
        '<div class="ax-tag">Blue agent · simulated control · one change, then verify</div>'
        f'<h3>{esc(recommendation.get("title", "No recommendation"))}</h3>'
        f'<p>{esc(recommendation.get("rationale", ""))}</p>'
        f'<div class="ax-rec-grid">{grid}</div>'
        f'<div class="ax-note" style="margin-bottom:8px">Supporting evidence</div>'
        f'<div style="display:flex;gap:6px;flex-wrap:wrap">{chips}</div>'
        f'<p class="ax-note" style="margin-top:12px">Why this scenario: '
        f'{esc(scenario.get("rationale", "—"))}</p>'
        "</div>"
    )


def gate_card() -> str:
    return (
        '<div class="ax-gate"><div class="t">Operator approval gate</div>'
        '<p>Autonomy stopped here. Nothing is applied to any control, host or credential until a named '
        "operator approves. Declining leaves the environment untouched and still produces a report.</p></div>"
    )


def gated_card() -> str:
    return (
        '<div class="ax-card"><div class="ax-card-title">Sandbox locked</div>'
        '<div class="ax-note">Nothing has been applied. The verifier, the audit trail and the recomputed '
        "exposure only exist after an affirmative operator decision on the Blue Response screen.</div></div>"
    )


def path_steps(steps: Iterable[Mapping[str, Any]]) -> str:
    rows = []
    for index, step in enumerate(steps, 1):
        status = str(step.get("status", "on_route"))
        rows.append(
            f'<div class="ax-pathstep {esc(status)}">'
            f'<span class="n">{index:02d}</span>'
            f'<span><div class="t">{esc(step.get("label", "—"))}</div>'
            f'<div class="m">{esc(step.get("kind", ""))} · {esc(step.get("zone", ""))}</div></span>'
            f'{chip(status.replace("_", " "), {"entry": "red", "target": "gold", "on_route": "medium", "reachable": "blue", "decoy": "plain"}.get(status, "plain"))}'
            "</div>"
        )
    return f'<div class="ax-path">{"".join(rows)}</div>'


def _table(headers: Iterable[str], rows: Iterable[Iterable[Any]]) -> str:
    head = "".join(f"<th>{esc(item)}</th>" for item in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{esc(cell)}</td>" for cell in row) + "</tr>" for row in rows
    )
    return (
        "<table><thead><tr>" + head + "</tr></thead><tbody>" + body + "</tbody></table>"
    )


_REPORT_CSS = """
body{margin:0;background:#04090A;color:#E6F4F0;font-family:ui-sans-serif,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:920px;margin:0 auto;padding:40px 28px 60px}
h1{font-size:20px;letter-spacing:.2em;margin:0 0 6px;color:#F2FBF8}
h2{font-size:11px;letter-spacing:.15em;text-transform:uppercase;color:#8FB0A9;margin:30px 0 10px}
p,li{font-size:12.5px;color:#B9CFC9;line-height:1.65}
.sub{font-size:11.5px;color:#7E9A94}
table{width:100%;border-collapse:collapse;font-size:11.5px;margin-top:8px;border:1px solid #15302E;border-radius:8px}
th,td{text-align:left;padding:7px 9px;border-bottom:1px solid #15302E;vertical-align:top}
th{color:#7E9A94;font-weight:600;font-size:10px;text-transform:uppercase;letter-spacing:.09em;background:#081213}
code{font-family:ui-monospace,Consolas,monospace;font-size:11px;color:#3FE7C2;word-break:break-all}
.finding{border-left:2px solid #FF6B6B;background:#081213;padding:8px 10px;margin:6px 0;border-radius:6px}
.finding.high{border-left-color:#F5A25D}.finding.medium{border-left-color:#F2C14E}.finding.low{border-left-color:#4BE08C}
.pass{color:#4BE08C}.fail{color:#FF6B6B}
"""


def report_html(report: Mapping[str, Any]) -> str:
    """Standalone, printable report that carries its own provenance."""

    source = report.get("source") or {}
    structure = report.get("structure") or {}
    findings = structure.get("findings") or []
    verification = report.get("verification") or {}
    steps = verification.get("steps") or []
    journal = report.get("journal") or {}
    events = journal.get("events") or []
    approval = report.get("approval") or {}
    audit = report.get("audit") or {}
    recommendation = report.get("recommendation") or {}
    case = report.get("case") or {}
    exposure = report.get("exposure") or {}
    finding_rows = [
        (
            item.get("severity", ""),
            item.get("finding_id", ""),
            item.get("title", ""),
            ", ".join(item.get("evidence_event_ids", ())[:3]),
        )
        for item in findings
    ]
    step_rows = [
        (step.get("sequence"), step.get("name"), "PASS" if step.get("passed") else "FAIL", step.get("detail"))
        for step in steps
    ]
    journal_rows = [
        (event.get("seq"), event.get("stage"), event.get("kind"), event.get("title"))
        for event in events
    ]
    parts = [
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
        f"<title>Asteria run {esc(report.get('run_id'))}</title><style>{_REPORT_CSS}</style></head><body><main>",
        "<h1>ASTERIA RUN REPORT</h1>",
        f"<div class='sub'>{esc(report.get('run_id'))} · state <b>{esc(report.get('state'))}</b> · "
        f"generated {esc(report.get('generated_at'))}</div>",
        f"<p class='sub'>Journal digest <code>{esc(report.get('digest'))}</code>. Every figure below is "
        "derived from the cited journal events; the journal is appended at the end.</p>",
        "<h2>Source and structure</h2>",
        _table(
            ("field", "value"),
            [
                ("source", source.get("name")),
                ("format", source.get("format_label")),
                ("rows", source.get("rows")),
                ("columns", source.get("columns")),
                ("coverage", source.get("span")),
            ],
        ),
        "<h2>Structural findings</h2>",
        _table(("severity", "id", "finding", "evidence"), finding_rows) if finding_rows else "<p>No findings.</p>",
        "<h2>Case</h2>",
        f"<p>Event <code>{esc(case.get('event_id'))}</code> · score {esc(case.get('score'))} · path "
        f"<b>{esc(case.get('detection_path'))}</b></p>",
        "<h2>Recommendation</h2>",
        f"<p><b>{esc(recommendation.get('title'))}</b> — {esc(recommendation.get('rationale'))}</p>",
        "<h2>Decision and audit</h2>",
        _table(
            ("field", "value"),
            [
                ("operator", approval.get("operator_identity")),
                ("decision", approval.get("decision")),
                ("timestamp", approval.get("timestamp")),
                ("audit", audit.get("audit_id")),
                ("control", audit.get("control_id")),
                ("before", audit.get("before_state")),
                ("after", audit.get("after_state")),
            ],
        ),
        "<h2>Verification</h2>",
        f"<p>Outcome <b>{esc(verification.get('outcome'))}</b> — {esc(verification.get('explanation'))}</p>",
        _table(("step", "name", "result", "detail"), step_rows) if step_rows else "<p>No verification was run.</p>",
        "<h2>Exposure after the run</h2>",
        _table(
            ("field", "value"),
            [
                ("target reachable", exposure.get("target_reachable")),
                ("blocked edges", len(exposure.get("blocked_edge_ids", ()))),
                ("route nodes", len(exposure.get("route_node_ids", ()))),
                ("decoy nodes", len(exposure.get("decoy_node_ids", ()))),
            ],
        ),
        "<h2>Limitations</h2><ul>",
        "".join(f"<li>{esc(item)}</li>" for item in report.get("limitations", ())),
        "</ul>",
        "<h2>Journal</h2>",
        f"<p class='sub'>{len(events)} events, digest <code>{esc(journal.get('digest'))}</code></p>",
        _table(("seq", "stage", "kind", "event"), journal_rows),
        "<p class='sub' style='margin-top:28px'>Simulation only. Asteria contacted no infrastructure, "
        "credential or network while producing this report.</p>",
        "</main></body></html>",
    ]
    return "".join(parts)


def side_status(report: Mapping[str, Any] | None) -> str:
    if not report:
        return (
            '<div class="ax-sidecard">No run yet.<br><b>Ingest telemetry</b> to start an autonomous pass.</div>'
        )
    metrics = report.get("metrics") or {}
    return (
        '<div class="ax-sidecard">'
        f"<b>{esc(report.get('run_id'))}</b><br>"
        f"{esc(metrics.get('events', 0))} events · {esc(metrics.get('findings', 0))} findings<br>"
        f"state <b>{esc(report.get('state'))}</b></div>"
    )
