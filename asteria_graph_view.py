"""Interactive canvas renderer for the structure and attack graphs.

The payload is computed in :mod:`asteria_graph`; this module only draws it.  The
renderer supports hover inspection, click-to-pin detail, node dragging, wheel
zoom, background pan, path focus, zoom controls and a graph reset, all without
a third-party JavaScript dependency.

The attack view adds directional edges, an animated route, pulsing entry and
target markers and a status HUD; the structure view keeps the same renderer so
both graphs read as one system.
"""

from __future__ import annotations

import json
from typing import Any, Mapping

_TEMPLATE = (
    """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<style>
  * { box-sizing: border-box; }
  html, body { margin: 0; height: 100%; background: transparent; overflow: hidden; }
  body { font-family: ui-sans-serif, -apple-system, "Segoe UI", Roboto, sans-serif; color: #E6F4F0; }
  #wrap {
    position: relative; width: 100%; height: %%HEIGHT%%px; border-radius: 12px;
    background:
      radial-gradient(90% 80% at 50% -5%, rgba(35,124,106,.16) 0%, rgba(4,9,10,0) 60%),
      linear-gradient(180deg, #071213 0%, #050C0D 100%);
    border: 1px solid #15302E; overflow: hidden;
  }
  canvas { display: block; width: 100%; height: 100%; touch-action: none; cursor: grab; }
  canvas.dragging { cursor: grabbing; }
  .badge {
    position: absolute; top: 12px; left: 12px; display: flex; gap: 6px; align-items: center;
    font-size: 9.5px; letter-spacing: .13em; text-transform: uppercase;
    color: #F2C14E; background: rgba(20, 16, 6, .78); border: 1px solid #4A3C18;
    padding: 5px 10px; border-radius: 999px; pointer-events: none; backdrop-filter: blur(6px);
  }
  .badge.live { color: #3FE7C2; background: rgba(6, 22, 20, .8); border-color: #1E4A44; }
  .badge .dot { width: 5px; height: 5px; border-radius: 50%; background: currentColor; box-shadow: 0 0 8px currentColor; }
  .tools { position: absolute; top: 12px; right: 12px; display: flex; gap: 6px; }
  .tools button {
    font: inherit; font-size: 10.5px; letter-spacing: .02em; color: #A9C6BF; background: rgba(7,17,18,.9);
    border: 1px solid #1D403B; border-radius: 7px; padding: 5px 9px; cursor: pointer;
    transition: color .12s ease, border-color .12s ease;
  }
  .tools button:hover { color: #EAFBF6; border-color: #2C635B; }
  .tools button.on { color: #04150F; background: #3FE7C2; border-color: #3FE7C2; }
  .tools button.icon { width: 27px; padding: 5px 0; text-align: center; }
  #tip {
    position: absolute; pointer-events: none; z-index: 6; min-width: 150px; max-width: 260px;
    background: rgba(6,15,16,.96); border: 1px solid #23524B; border-radius: 9px; padding: 8px 10px;
    font-size: 11.5px; line-height: 1.45; box-shadow: 0 14px 34px rgba(0,0,0,.55);
    opacity: 0; transition: opacity .1s ease;
  }
  #tip b { font-size: 12px; color: #F3FBF8; }
  #tip .muted { color: #7E9A94; }
  #detail {
    position: absolute; top: 52px; right: 12px; width: 216px; z-index: 5;
    background: rgba(6,15,16,.96); border: 1px solid #23524B; border-radius: 10px;
    padding: 11px 12px; font-size: 11.5px; line-height: 1.5; display: none;
    box-shadow: 0 14px 34px rgba(0,0,0,.55);
  }
  #detail h4 { margin: 0 0 5px; font-size: 12.5px; color: #F3FBF8; padding-right: 14px; }
  #detail .close { position: absolute; top: 7px; right: 9px; cursor: pointer; color: #6F8B85; font-size: 14px; }
  #detail dl { margin: 6px 0 0; display: grid; grid-template-columns: 62px 1fr; gap: 2px 6px; }
  #detail dt { color: #6F8B85; }
  #detail dd { margin: 0; color: #D8EAE5; word-break: break-word; }
  #legend {
    position: absolute; left: 12px; bottom: 11px; display: flex; flex-wrap: wrap; gap: 4px 10px;
    font-size: 9.5px; letter-spacing: .06em; text-transform: uppercase; color: #7E9A94;
    pointer-events: none; max-width: 74%;
  }
  #legend span { display: inline-flex; align-items: center; gap: 5px; }
  #legend i { width: 7px; height: 7px; border-radius: 50%; display: inline-block; }
  #legend i.sq { border-radius: 1px; width: 9px; height: 2px; }
  #hud {
    position: absolute; right: 12px; bottom: 10px; display: flex; gap: 6px; align-items: center;
    font-size: 9.5px; letter-spacing: .08em; text-transform: uppercase; pointer-events: none;
  }
  #hud .pill {
    border: 1px solid #1D403B; border-radius: 999px; padding: 4px 9px; color: #9FBBB4;
    background: rgba(6,15,16,.85);
  }
  #hud .pill.bad { color: #FFB3B3; border-color: #5C2626; background: rgba(32,10,10,.85); }
  #hud .pill.good { color: #9BF0D5; border-color: #1F5A4E; background: rgba(6,26,22,.85); }
</style>
</head>
<body>
<div id="wrap">
  <canvas id="c"></canvas>
  <div class="badge %%BADGE_CLASS%%"><span class="dot"></span>%%BADGE%%</div>
  <div class="tools">
    <button id="focus" style="display:none">Path focus</button>
    <button id="zoomout" class="icon" title="Zoom out">−</button>
    <button id="zoomin" class="icon" title="Zoom in">+</button>
    <button id="reset">Reset</button>
  </div>
  <div id="tip"></div>
  <div id="detail"><span class="close">×</span><h4></h4><div class="body"></div></div>
  <div id="legend"></div>
  <div id="hud">%%HUD%%</div>
</div>
<script>
const payload = %%PAYLOAD%%;
const wrap = document.getElementById('wrap');
const canvas = document.getElementById('c');
const ctx = canvas.getContext('2d');
const tip = document.getElementById('tip');
const detail = document.getElementById('detail');
const focusButton = document.getElementById('focus');
const attack = payload.mode === 'attack';

const PALETTE = {
  agent: '#6FA8FF', tool: '#3FE7C2', resource: '#F2C14E',
  external_entity: '#FF6B6B', api_gateway: '#F5A25D', application: '#6FA8FF',
  identity: '#B58CFF', data_store: '#F2C14E', proxy: '#4BE08C',
  host: '#8AA8A2', service: '#3FE7C2', gateway: '#4BE08C'
};
const STATUS = {
  entry: '#FF6B6B', target: '#F2C14E', on_route: '#F2C14E', reachable: '#3FE7C2',
  decoy: '#5C7A74', observed: '#F2C14E', open: '#63A8FF', blocked: '#FF6B6B'
};
const nodes = payload.nodes.map(n => Object.assign({}, n));
const edges = payload.edges.map(e => Object.assign({}, e));
let width = 0, height = 0, base = 1, dpr = 1, clock = 0;
let camera = { x: 0, y: 0, k: 1 };
let hovered = null, selected = null, dragging = null, panning = null, moved = 0;
let focusPath = false;

function kindColor(kind) {
  if (PALETTE[kind]) return PALETTE[kind];
  let hash = 0;
  for (let i = 0; i < kind.length; i++) hash = (hash * 31 + kind.charCodeAt(i)) % 360;
  return `hsl(${hash} 60% 62%)`;
}
function nodeById(id) { return nodes.find(n => n.id === id); }
function routeSet() { return new Set(payload.path_node_ids || []); }
function isOnPath(id) { return !focusPath || routeSet().has(id); }
function screenOf(n) {
  return { x: (n.x * base - camera.x) * camera.k + width / 2,
           y: (n.y * base - camera.y) * camera.k + height / 2 };
}
function radiusOf(n) {
  const r = 8 + Math.min(13, Math.sqrt(Math.max(1, n.weight)) * 3.2);
  const grow = hovered === n.id ? 1.22 : (selected === n.id ? 1.12 : 1);
  return r * grow * Math.max(0.55, Math.min(1.6, camera.k));
}
function shade(hex, amount) {
  const value = hex.replace('#', '');
  const number = parseInt(value.length === 3 ? value.split('').map(c => c + c).join('') : value, 16);
  const r = Math.max(0, Math.min(255, (number >> 16) + amount * 255));
  const g = Math.max(0, Math.min(255, ((number >> 8) & 255) + amount * 255));
  const b = Math.max(0, Math.min(255, (number & 255) + amount * 255));
  return `rgb(${r | 0}, ${g | 0}, ${b | 0})`;
}
function resize() {
  const rect = wrap.getBoundingClientRect();
  dpr = window.devicePixelRatio || 1;
  width = rect.width; height = rect.height;
  canvas.width = Math.max(1, Math.floor(width * dpr));
  canvas.height = Math.max(1, Math.floor(height * dpr));
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  let maxX = 0.6, maxY = 0.5;
  nodes.forEach(n => { maxX = Math.max(maxX, Math.abs(n.x)); maxY = Math.max(maxY, Math.abs(n.y)); });
  base = Math.min((width * 0.40) / maxX, (height * 0.40) / maxY);
  draw();
}
function roundRect(x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}
function drawBackground() {
  const cx = width / 2, cy = height / 2;
  ctx.save();
  ctx.strokeStyle = 'rgba(45,94,88,.16)'; ctx.lineWidth = 1;
  for (let r = 90; r < Math.max(width, height); r += 86) {
    ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.stroke();
  }
  const step = 54 * camera.k;
  const ox = ((-camera.x * camera.k + width / 2) % step + step) % step;
  const oy = ((-camera.y * camera.k + height / 2) % step + step) % step;
  ctx.strokeStyle = 'rgba(45,94,88,.075)';
  for (let x = ox; x < width; x += step) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, height); ctx.stroke(); }
  for (let y = oy; y < height; y += step) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(width, y); ctx.stroke(); }
  const vignette = ctx.createRadialGradient(cx, cy, Math.min(width, height) * 0.2, cx, cy, Math.max(width, height) * 0.75);
  vignette.addColorStop(0, 'rgba(4,9,10,0)');
  vignette.addColorStop(1, 'rgba(3,7,8,.55)');
  ctx.fillStyle = vignette; ctx.fillRect(0, 0, width, height);
  ctx.restore();
}
function edgeEndpoints(a, b) {
  const pa = screenOf(a), pb = screenOf(b);
  const dx = pb.x - pa.x, dy = pb.y - pa.y;
  const length = Math.max(1, Math.hypot(dx, dy));
  const ux = dx / length, uy = dy / length;
  const ra = radiusOf(a) + 2, rb = radiusOf(b) + (attack ? 9 : 4);
  return {
    x1: pa.x + ux * ra, y1: pa.y + uy * ra,
    x2: pb.x - ux * rb, y2: pb.y - uy * rb,
    ux, uy, length: Math.max(1, length - ra - rb)
  };
}
function arrow(x, y, ux, uy, color) {
  const size = 7;
  ctx.beginPath();
  ctx.moveTo(x, y);
  ctx.lineTo(x - ux * size - uy * size * 0.45, y - uy * size + ux * size * 0.45);
  ctx.lineTo(x - ux * size + uy * size * 0.45, y - uy * size - ux * size * 0.45);
  ctx.closePath();
  ctx.fillStyle = color; ctx.fill();
}
function drawEdges() {
  const routeEdges = new Set(payload.route_edge_ids || []);
  const pulse = (clock % 2200) / 2200;
  edges.forEach(edge => {
    const a = nodeById(edge.source), b = nodeById(edge.target);
    if (!a || !b) return;
    const path = routeEdges.has(edge.id) || (edge.on_path && attack);
    const dim = focusPath && !(path || (isOnPath(edge.source) && isOnPath(edge.target)));
    const active = path && edge.status !== 'blocked';
    const { x1, y1, x2, y2, ux, uy } = edgeEndpoints(a, b);
    ctx.save();
    ctx.globalAlpha = dim ? 0.13 : 1;
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2);
    if (edge.status === 'blocked') {
      ctx.setLineDash([5, 5]); ctx.strokeStyle = 'rgba(255,107,107,.75)'; ctx.lineWidth = 1.5;
    } else if (path) {
      ctx.strokeStyle = 'rgba(242,193,78,.95)'; ctx.lineWidth = 2.2;
      ctx.shadowColor = 'rgba(242,193,78,.55)'; ctx.shadowBlur = 12;
      ctx.setLineDash([9, 7]); ctx.lineDashOffset = -pulse * 64;
    } else if (attack) {
      ctx.strokeStyle = 'rgba(96,150,142,.38)'; ctx.lineWidth = 1.15;
    } else {
      ctx.strokeStyle = 'rgba(86,140,134,.34)'; ctx.lineWidth = 1;
    }
    ctx.stroke();
    ctx.restore();

    if (attack) {
      ctx.save();
      ctx.globalAlpha = dim ? 0.16 : 1;
      const color = edge.status === 'blocked' ? '#FF6B6B' : (path ? '#F2C14E' : 'rgba(120,175,166,.6)');
      arrow(x2, y2, ux, uy, color);
      if (edge.status === 'blocked') {
        const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
        ctx.strokeStyle = '#FF6B6B'; ctx.lineWidth = 1.8;
        ctx.beginPath(); ctx.moveTo(mx - 4, my - 4); ctx.lineTo(mx + 4, my + 4);
        ctx.moveTo(mx + 4, my - 4); ctx.lineTo(mx - 4, my + 4); ctx.stroke();
      }
      if (active) {
        const t = pulse;
        const px = x1 + (x2 - x1) * t, py = y1 + (y2 - y1) * t;
        ctx.beginPath(); ctx.arc(px, py, 2.6, 0, Math.PI * 2);
        ctx.fillStyle = '#FFF3D0'; ctx.shadowColor = '#F2C14E'; ctx.shadowBlur = 12; ctx.fill();
      }
      ctx.restore();
    }
  });
}
function drawNodes() {
  const routeNodes = routeSet();
  nodes.forEach(n => {
    const p = screenOf(n);
    const r = radiusOf(n);
    const dim = focusPath && !routeNodes.has(n.id);
    const color = kindColor(n.kind);
    const statusColor = STATUS[n.status] || color;
    const selectedHere = selected === n.id;
    const pulse = 1 + Math.sin(clock / 420 + (n.id.length % 7)) * 0.06;

    ctx.save();
    ctx.globalAlpha = dim ? 0.2 : 1;

    if (n.status === 'entry' || n.status === 'target') {
      const ringR = r + (attack ? 8 : 6) * pulse;
      ctx.beginPath(); ctx.arc(p.x, p.y, ringR, 0, Math.PI * 2);
      ctx.strokeStyle = n.status === 'entry' ? 'rgba(255,107,107,.55)' : 'rgba(242,193,78,.6)';
      ctx.lineWidth = 1.1; ctx.setLineDash([3, 4]); ctx.stroke(); ctx.setLineDash([]);
    }
    if (n.flags && n.flags.length) {
      ctx.beginPath(); ctx.arc(p.x, p.y, r + 5, 0, Math.PI * 2);
      ctx.strokeStyle = 'rgba(255,107,107,.5)'; ctx.lineWidth = 1; ctx.stroke();
    }
    if (selectedHere) {
      ctx.beginPath(); ctx.arc(p.x, p.y, r + 11, 0, Math.PI * 2);
      ctx.strokeStyle = 'rgba(63,231,194,.5)'; ctx.lineWidth = 1;
      ctx.setLineDash([2, 5]); ctx.stroke(); ctx.setLineDash([]);
    }
    const glow = ctx.createRadialGradient(p.x, p.y, r * 0.6, p.x, p.y, r + 16);
    glow.addColorStop(0, hexAlpha(color, .30));
    glow.addColorStop(1, hexAlpha(color, 0));
    ctx.beginPath(); ctx.arc(p.x, p.y, r + 16, 0, Math.PI * 2);
    ctx.fillStyle = glow; ctx.fill();

    const gradient = ctx.createRadialGradient(p.x - r * 0.35, p.y - r * 0.4, r * 0.15, p.x, p.y, r);
    gradient.addColorStop(0, shade(color, 0.18)); gradient.addColorStop(1, shade(color, -0.42));
    ctx.beginPath(); ctx.arc(p.x, p.y, r, 0, Math.PI * 2);
    ctx.fillStyle = gradient; ctx.fill();
    ctx.lineWidth = selectedHere ? 2 : 1.3;
    ctx.strokeStyle = selectedHere ? '#DFFFF8' : statusColor;
    ctx.stroke();

    ctx.beginPath(); ctx.arc(p.x, p.y, Math.max(1.6, r * 0.2), 0, Math.PI * 2);
    ctx.fillStyle = hexAlpha('#FFFFFF', selectedHere ? .9 : .55); ctx.fill();

    const showLabel = nodes.length <= 14 || hovered === n.id || selectedHere
      || attack || n.weight >= 5 || (n.flags && n.flags.length);
    if (showLabel) {
      ctx.font = '11px ui-sans-serif, -apple-system, "Segoe UI", Roboto, sans-serif';
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      const text = n.label;
      const textWidth = Math.min(150, ctx.measureText(text).width);
      const lx = p.x, ly = p.y + r + 13;
      ctx.globalAlpha = dim ? 0.25 : 1;
      ctx.fillStyle = 'rgba(4,10,11,.72)';
      roundRect(lx - textWidth / 2 - 5, ly - 8, textWidth + 10, 16, 4);
      ctx.fill();
      ctx.fillStyle = dim ? '#7E9A94' : '#CFE7E0';
      ctx.fillText(text, lx, ly, 150);
    }
    ctx.restore();
  });
}
function hexAlpha(hex, alpha) {
  const value = hex.replace('#', '');
  const number = parseInt(value, 16);
  return `rgba(${(number >> 16) & 255}, ${(number >> 8) & 255}, ${number & 255}, ${alpha})`;
}
function draw() {
  if (!width || !height) return;
  ctx.clearRect(0, 0, width, height);
  drawBackground();
  drawEdges();
  drawNodes();
}
function tick() {
  clock = performance.now();
  draw();
  requestAnimationFrame(tick);
}
function hitTest(px, py) {
  for (let i = nodes.length - 1; i >= 0; i--) {
    const n = nodes[i];
    const p = screenOf(n);
    if (Math.hypot(px - p.x, py - p.y) <= radiusOf(n) + 4) return n;
  }
  return null;
}
function pointer(event) {
  const rect = canvas.getBoundingClientRect();
  return { x: event.clientX - rect.left, y: event.clientY - rect.top };
}
function showTooltip(node, point) {
  if (!node) { tip.style.opacity = 0; return; }
  const flags = (node.flags && node.flags.length) ? `<div class="muted">${node.flags.length} structural flag(s)</div>` : '';
  tip.innerHTML = `<b>${escapeHtml(node.full_label || node.label)}</b>
    <div class="muted">${escapeHtml(node.kind_label || node.kind)} · ${escapeHtml(node.zone || '')}</div>
    <div class="muted">${escapeHtml(node.status || '')} · ${node.weight} event(s)</div>${flags}`;
  tip.style.left = Math.min(point.x + 14, width - 244) + 'px';
  tip.style.top = Math.min(point.y + 14, height - 96) + 'px';
  tip.style.opacity = 1;
}
function escapeHtml(text) {
  return String(text == null ? '' : text).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function selectNode(node) {
  selected = node ? node.id : null;
  if (!node) { detail.style.display = 'none'; draw(); return; }
  detail.querySelector('h4').textContent = node.full_label || node.label;
  const rows = [
    ['kind', node.kind_label || node.kind],
    ['zone', node.zone || '—'],
    ['status', node.status || '—'],
    ['criticality', node.criticality || '—'],
    ['events', String(node.weight)],
    ['flags', (node.flags || []).join(', ') || 'none'],
    ['detail', node.subtitle || '—']
  ];
  detail.querySelector('.body').innerHTML = '<dl>' + rows.map(([k, v]) =>
    `<dt>${escapeHtml(k)}</dt><dd>${escapeHtml(v)}</dd>`).join('') + '</dl>';
  detail.style.display = 'block';
  draw();
}
canvas.addEventListener('pointerdown', event => {
  const point = pointer(event);
  const node = hitTest(point.x, point.y);
  moved = 0;
  if (node) { dragging = { node, start: point, origin: { x: node.x, y: node.y } }; }
  else { panning = { start: point, camera: { x: camera.x, y: camera.y } }; }
  canvas.setPointerCapture(event.pointerId);
  canvas.classList.add('dragging');
});
canvas.addEventListener('pointermove', event => {
  const point = pointer(event);
  if (dragging) {
    const dx = (point.x - dragging.start.x) / (base * camera.k);
    const dy = (point.y - dragging.start.y) / (base * camera.k);
    moved = Math.max(moved, Math.hypot(point.x - dragging.start.x, point.y - dragging.start.y));
    dragging.node.x = dragging.origin.x + dx;
    dragging.node.y = dragging.origin.y + dy;
    draw();
    return;
  }
  if (panning) {
    moved = Math.max(moved, Math.hypot(point.x - panning.start.x, point.y - panning.start.y));
    camera.x = panning.camera.x - (point.x - panning.start.x) / camera.k;
    camera.y = panning.camera.y - (point.y - panning.start.y) / camera.k;
    draw();
    return;
  }
  const node = hitTest(point.x, point.y);
  hovered = node ? node.id : null;
  canvas.style.cursor = node ? 'pointer' : 'grab';
  showTooltip(node, point);
});
canvas.addEventListener('pointerup', event => {
  const point = pointer(event);
  const wasDragging = dragging;
  canvas.classList.remove('dragging');
  dragging = null; panning = null;
  if (moved < 4) selectNode(hitTest(point.x, point.y));
  else if (wasDragging) selectNode(wasDragging.node);
});
canvas.addEventListener('pointerleave', () => { tip.style.opacity = 0; hovered = null; });
canvas.addEventListener('wheel', event => {
  event.preventDefault();
  const point = pointer(event);
  const before = {
    x: (point.x - width / 2) / camera.k + camera.x,
    y: (point.y - height / 2) / camera.k + camera.y
  };
  const factor = Math.exp(-event.deltaY * 0.0016);
  camera.k = Math.max(0.45, Math.min(2.8, camera.k * factor));
  camera.x = before.x - (point.x - width / 2) / camera.k;
  camera.y = before.y - (point.y - height / 2) / camera.k;
  draw();
}, { passive: false });
function zoom(factor) {
  camera.k = Math.max(0.45, Math.min(2.8, camera.k * factor));
  draw();
}
document.getElementById('zoomin').addEventListener('click', () => zoom(1.22));
document.getElementById('zoomout').addEventListener('click', () => zoom(1 / 1.22));
document.getElementById('reset').addEventListener('click', () => {
  nodes.forEach(n => {
    if (n.original_x !== undefined) { n.x = n.original_x; n.y = n.original_y; }
  });
  camera = { x: 0, y: 0, k: 1 };
  selectNode(null);
});
nodes.forEach(n => { n.original_x = n.x; n.original_y = n.y; });
focusButton.addEventListener('click', () => {
  focusPath = !focusPath;
  focusButton.classList.toggle('on', focusPath);
  draw();
});
detail.querySelector('.close').addEventListener('click', () => selectNode(null));
function buildLegend() {
  const kinds = [...new Set(nodes.map(n => n.kind))];
  const statuses = attack ? ['entry', 'target', 'on_route', 'reachable'] : [];
  const items = kinds.map(kind => `<span><i style="background:${kindColor(kind)}"></i>${escapeHtml(kind.replace(/_/g, ' '))}</span>`);
  statuses.forEach(status => items.push(`<span><i class="sq" style="background:${STATUS[status]}"></i>${escapeHtml(status.replace(/_/g, ' '))}</span>`));
  if (attack) items.push('<span><i class="sq" style="background:#F2C14E"></i>route</span>');
  if (attack) items.push('<span><i class="sq" style="background:#FF6B6B"></i>blocked</span>');
  if ((payload.flagged_rules || []).length) items.push('<span><i class="sq" style="background:#FF6B6B"></i>flagged</span>');
  document.getElementById('legend').innerHTML = items.join('');
}
buildLegend();
new ResizeObserver(resize).observe(wrap);
resize();
requestAnimationFrame(tick);
</script>
</body>
</html>"""
)


def _hud(payload: Mapping[str, Any]) -> str:
    if payload.get("mode") != "attack":
        meta = payload.get("meta") or {}
        parts = [
            f'<span class="pill">{int(meta.get("node_count", 0))} nodes</span>',
            f'<span class="pill">{int(meta.get("edge_count", 0))} edges</span>',
        ]
        if payload.get("flagged_rules"):
            parts.append(f'<span class="pill bad">{len(payload["flagged_rules"])} rules flagged</span>')
        return "".join(parts)
    control_active = bool(payload.get("control_active"))
    reachable = bool(payload.get("target_reachable"))
    return "".join(
        [
            f'<span class="pill {"good" if control_active else ""}">control '
            f'{"active" if control_active else "inactive"}</span>',
            f'<span class="pill {"bad" if reachable else "good"}">'
            f'target {"reachable" if reachable else "blocked"}</span>',
        ]
    )


def graph_html(payload: Mapping[str, Any], height: int = 560) -> str:
    """Return a self-contained HTML document for the graph component."""

    simulated = bool(payload.get("simulated"))
    return (
        _TEMPLATE.replace("%%HEIGHT%%", str(int(height)))
        .replace("%%PAYLOAD%%", json.dumps(payload, ensure_ascii=False).replace("</", "<\\/"))
        .replace("%%BADGE_CLASS%%", "" if simulated else "live")
        .replace("%%HUD%%", _hud(payload))
        .replace(
            "%%BADGE%%",
            "Simulated graph · no infrastructure touched"
            if simulated
            else "Observed telemetry · derived from ingested events",
        )
    )
