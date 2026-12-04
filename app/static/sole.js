// Modo suela paramétrica: usa la limpieza y el mapa de presión de la sesión bilateral (o un CSV
// exportado, o el pie genérico), genera la suela de cada pie, la muestra por capas y la descarga.
import { Viewer } from './viewer.js';

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const LAYERS = [['traccion', 'Piso de tracción', [0.42, 0.44, 0.5]], ['pared', 'Pared lateral', [0.75, 0.75, 0.8]],
  ['anillo', 'Anillo de pegado', [0.93, 0.62, 0.32]], ['cubierta', 'Cubierta superior', [0.85, 0.85, 0.9]],
  ['lattice', 'Relleno lattice', [0.45, 0.6, 1.0]]];
const CELL = { diamond: 'Diamante', bccz: 'BCC+Z', gyroid: 'Giroide', bcc: 'BCC' };
const ZONE = { talon_medial: 'Talón medial', talon_lateral: 'Talón lateral', mediopie: 'Mediopié',
  met1: '1.ª cabeza MTT', met23: '2.ª–3.ª cabezas', met45: '4.ª–5.ª cabezas', hallux: 'Hallux', dedos: 'Dedos 2.º–5.º' };
const SIDE = { izquierdo: 'izquierdo', derecho: 'derecho' };
const T = { viewer: null, side: 'derecho', reports: {}, design: false, state: null, csv: null };
const f1 = (v, d = 1) => (v === null || v === undefined || Number.isNaN(v)) ? '—'
  : Number(v).toLocaleString('es-ES', { minimumFractionDigits: d, maximumFractionDigits: d });
const DEFAULTS = {};

function status(text, cls) { const s = $('#status'); s.textContent = text; s.className = cls; s.title = text; }
window.addEventListener('error', (ev) => status(`Error: ${ev.message}`, 'err'));
window.addEventListener('unhandledrejection', (ev) => status(`Error: ${(ev.reason && ev.reason.message) || ev.reason}`, 'err'));

async function api(path, opt = {}) {
  const r = await fetch(path, opt);
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || r.statusText);
  return d;
}

// ------------------------------------------------------------------ 3D
function ensureViewer() {
  if (T.viewer) return T.viewer;
  const cv = $('#gl-sole');
  T.viewer = new Viewer(cv);
  let drag = null;
  cv.addEventListener('contextmenu', (e) => e.preventDefault());
  cv.addEventListener('pointerdown', (e) => { drag = { x: e.clientX, y: e.clientY, pan: e.button === 2 || e.shiftKey }; cv.setPointerCapture(e.pointerId); });
  cv.addEventListener('pointermove', (e) => {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y; drag.x = e.clientX; drag.y = e.clientY;
    if (drag.pan) T.viewer.pan(dx, dy); else T.viewer.orbit(dx, dy);
  });
  cv.addEventListener('pointerup', () => { drag = null; });
  cv.addEventListener('wheel', (e) => { e.preventDefault(); T.viewer.zoom(e.deltaY); }, { passive: false });
  return T.viewer;
}

function setView(kind) {
  const v = T.viewer; if (!v) return;
  const t = { top: [[0, 0, 1], [0, 1, 0]], bottom: [[0, 0, -1], [0, 1, 0]], side: [[1, 0, 0.1], [0, 0, 1]],
    persp: [[0.9, -1.4, 1.1], [0, 0, 1]] }[kind];
  v.setView(...t);
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const [k] of LAYERS) {
    const m = v.meshes.get(k); if (!m) continue;
    for (let i = 0; i < 3; i++) { lo[i] = Math.min(lo[i], m.bounds[0][i]); hi[i] = Math.max(hi[i], m.bounds[1][i]); }
  }
  if (lo[0] < Infinity) v.fit([lo, hi]);
}

function showDesign(on) {
  T.design = on;
  $('#sole-design-btn').classList.toggle('active', on);
  $('#sole-canvas-wrap').hidden = on;
  $('#sole-design-wrap').hidden = !on;
  if (!on && T.viewer) T.viewer.requestRender();
}

async function loadSide(side) {
  const v = ensureViewer();
  status(`Cargando la suela del pie ${side}…`, 'busy');
  for (const [k, , color] of LAYERS) {
    const r = await fetch(`/api/bi/sole/mesh/${side}/${k}`);
    if (!r.ok) { v.removeMesh(k); continue; }
    const buf = await r.arrayBuffer();
    const [nv, nf] = new Uint32Array(buf, 0, 3);
    v.setMesh(k, new Float32Array(buf, 12, nv * 3), new Uint32Array(buf, 12 + nv * 12, nf * 3), { color });
  }
  T.side = side;
  $('#sole-show-side').value = side;
  $('#sole-empty').hidden = true;
  $('#sole-design').src = `/api/bi/sole/export/${side}/design?t=${Date.now()}`;
  applyVisibility();
  setView('persp');
}

function applyVisibility() {
  if (!T.viewer) return;
  for (const cb of $$('[data-layer]')) {
    const m = T.viewer.meshes.get(cb.dataset.layer);
    if (m) m.visible = cb.checked;
  }
  T.viewer.requestRender();
}

// ------------------------------------------------------------------ informe y descargas
function exportsHtml() {
  let h = '';
  const sides = Object.keys(T.reports);
  if (sides.length > 1) h += `<a class="btn small primary" href="/api/bi/sole/export/ambos/zip">⬇ Todo (ZIP, los dos pies)</a>`;
  for (const s of ['izquierdo', 'derecho'].filter((x) => T.reports[x])) {
    h += `<h3>Pie ${SIDE[s]}</h3>`;
    h += `<a class="btn small primary" href="/api/bi/sole/export/${s}/printable?fmt=stl">⬇ STL imprimible</a>`;
    h += `<a class="btn small" href="/api/bi/sole/export/${s}/zip">⬇ Todo el pie (ZIP)</a>`;
    for (const [k, name] of LAYERS) h += `<a class="btn small" href="/api/bi/sole/export/${s}/${k}?fmt=stl">${name} (STL)</a>`;
    h += `<a class="btn small" href="/api/bi/sole/export/${s}/printable?fmt=obj">Imprimible (OBJ)</a>`;
    h += `<a class="btn small" href="/api/bi/sole/export/${s}/design?download=1">Mapa de diseño (PNG)</a>`;
    h += `<a class="btn small" href="/api/bi/sole/export/${s}/json">Informe (JSON)</a>`;
  }
  return h;
}

function reportHtml() {
  let h = '';
  for (const s of ['izquierdo', 'derecho'].filter((x) => T.reports[x])) {
    const r = T.reports[s], z = r.zones || {}, sz = r.size, rg = r.registration;
    h += `<h3>Pie ${SIDE[s]}</h3><table>`
      + `<tr><td>Talla</td><td>EU ${f1(sz.size_eu, 1)} (horma ${f1(sz.last_length_mm, 0)} mm)</td></tr>`
      + (r.recommended_size_eu ? `<tr><td>Talla según el pie</td><td>EU ${f1(r.recommended_size_eu, 1)}</td></tr>` : '')
      + `<tr><td>Suela</td><td>${f1(sz.sole_length_mm, 0)} × ${f1(sz.sole_width_mm, 0)} mm</td></tr>`
      + `<tr><td>Pie (en carga) / interior</td><td>${f1(rg.foot_length_loaded_mm, 0)} / ${f1(rg.footbed_length_mm, 0)} mm</td></tr>`
      + `<tr><td>Antepié / interior</td><td>${f1(rg.foot_ball_width_mm, 0)} / ${f1(rg.footbed_ball_width_mm, 0)} mm</td></tr>`
      + `<tr><td>Material</td><td>Shore ${f1(r.material.shore_a, 0)} A → Es ${f1(r.material.Es_MPa, 2)} MPa</td></tr>`
      + `<tr><td>Pie de diseño</td><td>${r.foot_source}</td></tr>`
      + `<tr><td>Resina</td><td><b>${f1(r.resin_ml, 0)} ml</b></td></tr>`
      + `<tr><td>Malla</td><td>${(r.mesh.faces || 0).toLocaleString('es-ES')} caras · ${r.mesh.watertight ? 'estanca' : 'NO estanca'}</td></tr>`
      + `<tr><td>Vacíos cerrados rellenados</td><td>${r.cleanup.enclosed_voids_filled}</td></tr>`
      + `<tr><td>Tiempo</td><td>${f1(r.seconds, 0)} s</td></tr></table>`;
    h += '<table class="cmp"><tr><th>Zona</th><th>Celda</th><th>P kPa</th><th>ρ̄</th><th>E* MPa</th><th>ε máx</th></tr>';
    for (const [k, v] of Object.entries(z))
      h += `<tr><td>${ZONE[k] || k}</td><td>${CELL[v.cell]}</td><td>${f1(v.pressure_kPa_mean, 0)}</td><td>${f1(v.rho_mean, 2)}</td>`
        + `<td>${f1(v.E_MPa_mean, 2)}</td><td>${f1(100 * v.strain_design_max, 0)} %</td></tr>`;
    h += '</table>';
    for (const w of r.warnings || []) h += `<div class="warn">⚠ ${w}</div>`;
  }
  return h || '<div class="hint">Sin resultados todavía.</div>';
}

function renderResults() {
  $('#sole-exports').innerHTML = Object.keys(T.reports).length ? exportsHtml() : '<div class="hint">Genere primero la suela.</div>';
  $('#sole-report').innerHTML = reportHtml();
}

// ------------------------------------------------------------------ fuente del pie
function renderSource() {
  const st = T.state || {};
  const box = $('#src-state');
  if (st.simulated) {
    box.className = 'src-box ok';
    box.innerHTML = `<b>Sesión lista:</b> limpieza y mapa de presión de ${st.files ? Object.values(st.files).filter(Boolean).join(' y ') : 'los dos pies'}. La suela usará sus zonas, su presión y la expansión en carga.`;
  } else if (T.csv) {
    box.className = 'src-box ok';
    box.innerHTML = `<b>CSV cargado:</b> ${T.csv}.`;
  } else {
    box.className = 'src-box warn';
    box.innerHTML = 'No hay simulación en esta sesión. Simule en el <a href="/bilateral">modo bilateral</a>, cargue un CSV de presiones o use el pie genérico.';
  }
}

async function uploadCsv(file) {
  status('Cargando el CSV de presiones…', 'busy');
  try {
    const d = await api('/api/bi/sole/csv', { method: 'POST', body: await file.arrayBuffer(), headers: { 'Content-Type': 'text/csv' } });
    T.csv = `${file.name} (${d.report.sides.join(' y ')})`;
    $('#sole-foot').value = 'csv';
    renderSource();
    status(`CSV de presiones cargado (${d.report.sides.join(' y ')}): listo para generar la suela`, 'ok');
  } catch (e) { status(e.message, 'err'); }
}

// ------------------------------------------------------------------ generación
function params() {
  const p = { resolution: $('#sole-res').value, top_mode: $('#sole-top').value };
  for (const e of $$('[data-sole]')) { const x = parseFloat(e.value); if (Number.isFinite(x)) p[e.dataset.sole] = x; }
  return p;
}

function askSize() {
  let size = parseFloat($('#sole-size').value);
  if (Number.isFinite(size)) return size;
  const a = window.prompt('¿Qué talla de calzado (EU) suele usar esta persona?', '');
  if (a === null) return null;
  size = parseFloat(String(a).replace(',', '.'));
  if (!Number.isFinite(size)) { status('Talla no válida.', 'err'); return null; }
  $('#sole-size').value = size;
  try { localStorage.setItem('axon_sole_size', String(size)); } catch (e) { /* */ }
  return size;
}

async function generate() {
  const size = askSize();
  if (size === null) return;
  const sv = $('#sole-sides').value;
  const sides = sv === 'ambos' ? ['izquierdo', 'derecho'] : [sv];
  const src = $('#sole-foot').value;
  const btns = $$('button'); btns.forEach((b) => { b.disabled = true; });
  status(`Generando la suela (${sides.join(' y ')}, EU ${size}); puede tardar unos minutos…`, 'busy');
  let d = null;
  try {
    d = await api('/api/bi/sole/generate', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ size_eu: size, sides, foot_source: src, params: params() }) });
  } catch (e) { status(e.message, 'err'); d = null; }
  finally { btns.forEach((b) => { b.disabled = false; }); }
  if (!d) return;
  Object.assign(T.reports, d.report);
  renderResults();
  const show = sides.includes(T.side) ? T.side : sides[sides.length - 1];
  await loadSide(show);
  const w = sides.flatMap((s) => d.report[s].warnings || []);
  status(`Suela generada (${sides.join(' y ')}): ${sides.map((s) => `${f1(d.report[s].resin_ml, 0)} ml`).join(' + ')} de resina`
    + (w.length ? ' · con avisos (ver informe)' : ''), w.length ? 'warn' : 'ok');
}

function resetDefaults() {
  for (const e of $$('[data-sole]')) e.value = DEFAULTS[e.dataset.sole];
  $('#sole-top').value = 'perforada';
  $('#sole-res').value = 'normal';
}

// ------------------------------------------------------------------ inicio
function wire() {
  for (const e of $$('[data-sole]')) DEFAULTS[e.dataset.sole] = e.value;
  $('#sole-generate').onclick = generate;
  $('#sole-reset').onclick = resetDefaults;
  $('#sole-csv').addEventListener('change', (e) => { if (e.target.files[0]) uploadCsv(e.target.files[0]); e.target.value = ''; });
  $('#sole-size').addEventListener('input', (e) => { try { localStorage.setItem('axon_sole_size', e.target.value); } catch (x) { /* */ } });
  for (const cb of $$('[data-layer]')) cb.addEventListener('change', applyVisibility);
  $('#only-lattice').onclick = () => {
    for (const cb of $$('[data-layer]')) cb.checked = cb.dataset.layer === 'lattice' || cb.dataset.layer === 'traccion';
    showDesign(false); applyVisibility();
  };
  $$('[data-sview]').forEach((b) => { b.onclick = () => { showDesign(false); setView(b.dataset.sview); }; });
  $('#sole-show-side').addEventListener('change', (e) => { if (T.reports[e.target.value]) loadSide(e.target.value); });
  $('#sole-design-btn').onclick = () => showDesign(!T.design);
}

async function init() {
  wire();
  ensureViewer();
  try { $('#sole-size').value = localStorage.getItem('axon_sole_size') || ''; } catch (e) { /* */ }
  const d = await api('/api/bi/sole/state');
  T.state = d.state;
  T.reports = d.report.reports || {};
  if (d.report.csv_sides && d.report.csv_sides.length) T.csv = `cargado (${d.report.csv_sides.join(' y ')})`;
  if (!T.state.simulated) $('#sole-foot').value = T.csv ? 'csv' : 'generico';
  renderSource();
  renderResults();
  const have = Object.keys(T.reports);
  if (have.length) {
    await loadSide(have.includes('derecho') ? 'derecho' : have[0]);
    status('Suela de esta sesión cargada', 'ok');
  } else if (T.state.simulated) {
    status('Limpieza y mapa de presión listos: generando la suela…', 'busy');
    await generate();
  } else {
    status('Elija el pie de diseño y la talla, y pulse «Generar suela»', 'idle');
  }
}

init().catch((e) => status(e.message, 'err'));
