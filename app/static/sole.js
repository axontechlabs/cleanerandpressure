// Suela paramétrica: generación, vista 3D por capas (que se pueden ocultar) y exportación.
import { Viewer } from './viewer.js';

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const LAYERS = [['traccion', 'Piso de tracción', [0.42, 0.44, 0.5]], ['pared', 'Pared lateral', [0.75, 0.75, 0.8]],
  ['anillo', 'Anillo de pegado', [0.93, 0.62, 0.32]], ['cubierta', 'Cubierta superior', [0.85, 0.85, 0.9]],
  ['lattice', 'Relleno lattice', [0.45, 0.6, 1.0]]];
const CELL = { diamond: 'Diamante', bccz: 'BCC+Z', gyroid: 'Giroide', bcc: 'BCC' };
const ZONE = { talon_medial: 'Talón medial', talon_lateral: 'Talón lateral', mediopie: 'Mediopié',
  met1: '1.ª cabeza MTT', met23: '2.ª–3.ª cabezas', met45: '4.ª–5.ª cabezas', hallux: 'Hallux', dedos: 'Dedos 2.º–5.º' };
const T = { viewer: null, side: 'derecho', reports: {}, loaded: {}, design: false };
const f1 = (v, d = 1) => (v === null || v === undefined || Number.isNaN(v)) ? '—'
  : Number(v).toLocaleString('es-ES', { minimumFractionDigits: d, maximumFractionDigits: d });

function status(text, cls) { const s = $('#status'); s.textContent = text; s.className = cls; s.title = text; }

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

function showTab(on) {
  $('#sole-tools').hidden = !on;
  $('#gl-sole').hidden = !on || T.design;
  $('#sole-design-wrap').hidden = !on || !T.design;
  if (on) { ensureViewer().requestRender(); }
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

async function loadSide(side) {
  const v = ensureViewer();
  for (const [k, , color] of LAYERS) {
    const r = await fetch(`/api/bi/sole/mesh/${side}/${k}`);
    if (!r.ok) { v.removeMesh(k); continue; }
    const buf = await r.arrayBuffer();
    const [nv, nf] = new Uint32Array(buf, 0, 3);
    v.setMesh(k, new Float32Array(buf, 12, nv * 3), new Uint32Array(buf, 12 + nv * 12, nf * 3), { color });
  }
  applyVisibility();
  T.side = side;
  $('#sole-design').src = `/api/bi/sole/export/${side}/design?t=${Date.now()}`;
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

function params() {
  const p = { resolution: $('#sole-res').value, top_mode: $('#sole-top').value };
  for (const e of $$('[data-sole]')) { const x = parseFloat(e.value); if (Number.isFinite(x)) p[e.dataset.sole] = x; }
  return p;
}

function exportsHtml(sides) {
  let h = '';
  const sn = { izquierdo: 'izquierdo', derecho: 'derecho' };
  for (const s of sides) {
    h += `<a class="btn small" href="/api/bi/sole/export/${s}/printable?fmt=stl">STL imprimible · ${sn[s]}</a>`;
    for (const [k, name] of LAYERS) h += `<a class="btn small" href="/api/bi/sole/export/${s}/${k}?fmt=stl">${name} · ${sn[s]}</a>`;
    h += `<a class="btn small" href="/api/bi/sole/export/${s}/design?download=1">Mapa de diseño (PNG) · ${sn[s]}</a>`;
    h += `<a class="btn small" href="/api/bi/sole/export/${s}/json">Informe (JSON) · ${sn[s]}</a>`;
  }
  return h;
}

function reportHtml(rep) {
  let h = '';
  for (const [s, r] of Object.entries(rep)) {
    const z = r.zones || {}, sz = r.size, rg = r.registration;
    h += `<h3>Suela · pie ${s}</h3><table>`
      + `<tr><td>Talla</td><td>EU ${f1(sz.size_eu, 1)} (horma ${f1(sz.last_length_mm, 0)} mm)</td></tr>`
      + (r.recommended_size_eu ? `<tr><td>Talla según el pie escaneado</td><td>EU ${f1(r.recommended_size_eu, 1)}</td></tr>` : '')
      + `<tr><td>Suela</td><td>${f1(sz.sole_length_mm, 0)} × ${f1(sz.sole_width_mm, 0)} mm</td></tr>`
      + `<tr><td>Pie / apoyo</td><td>${f1(rg.foot_length_loaded_mm, 0)} / ${f1(rg.footbed_length_mm, 0)} mm de largo</td></tr>`
      + `<tr><td>Material</td><td>Shore ${f1(r.material.shore_a, 0)} A → Es ${f1(r.material.Es_MPa, 2)} MPa</td></tr>`
      + `<tr><td>Pie de diseño</td><td>${r.foot_source}</td></tr>`
      + `<tr><td>Resina</td><td>${f1(r.resin_ml, 0)} ml</td></tr>`
      + `<tr><td>Malla</td><td>${(r.mesh.faces || 0).toLocaleString('es-ES')} caras · ${r.mesh.watertight ? 'estanca' : 'NO estanca'}</td></tr>`
      + `<tr><td>Vacíos cerrados rellenados</td><td>${r.cleanup.enclosed_voids_filled}</td></tr></table>`;
    h += '<table><tr><th>Zona</th><th>Celda</th><th>P (kPa)</th><th>ρ̄</th><th>E* (MPa)</th><th>ε máx</th></tr>';
    for (const [k, v] of Object.entries(z))
      h += `<tr><td>${ZONE[k] || k}</td><td>${CELL[v.cell]}</td><td>${f1(v.pressure_kPa_mean, 0)}</td><td>${f1(v.rho_mean, 2)}</td>`
        + `<td>${f1(v.E_MPa_mean, 2)}</td><td>${f1(100 * v.strain_design_max, 0)} %</td></tr>`;
    h += '</table>';
    for (const w of r.warnings || []) h += `<div class="warn">⚠ ${w}</div>`;
  }
  return h;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function generate(auto = false) {
  // si otra operación de la página está en curso (p. ej. la simulación), se espera a que termine
  for (let i = 0; i < 3000 && $('#status').className === 'busy'; i++) await sleep(200);
  let size = parseFloat($('#sole-size').value);
  if (!Number.isFinite(size)) size = parseFloat($('#person-size').value);
  if (!Number.isFinite(size)) {
    const a = window.prompt('¿Qué talla de calzado (EU) suele usar esta persona?', '');
    if (a === null) return;
    size = parseFloat(String(a).replace(',', '.'));
    if (!Number.isFinite(size)) { status('Talla no válida.', 'err'); return; }
    $('#sole-size').value = size;
  }
  $('#person-size').value = size;
  const sv = $('#sole-sides').value;
  const sides = sv === 'ambos' ? ['izquierdo', 'derecho'] : [sv];
  const btns = $$('button'); btns.forEach((b) => { b.dataset.solePrev = b.disabled; b.disabled = true; });
  status(`${auto ? 'Simulación lista. ' : ''}Generando la suela (${sides.join(' y ')}, EU ${size}) con la limpieza y el mapa de presión; puede tardar unos minutos…`, 'busy');
  let d = null;
  try {
    const r = await fetch('/api/bi/sole/generate', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ size_eu: size, sides, foot_source: $('#sole-foot').value, params: params() }) });
    d = await r.json();
    if (!r.ok) throw new Error(d.error || r.statusText);
  } catch (e) { status(e.message, 'err'); console.error(e); d = null; }
  finally { btns.forEach((b) => { b.disabled = b.dataset.solePrev === 'true'; }); }
  if (!d) return;
  Object.assign(T.reports, d.report);
  $('#sole-exports').innerHTML = exportsHtml(Object.keys(T.reports));
  $('#sole-report').innerHTML = reportHtml(T.reports);
  const show = sides.includes($('#sole-show-side').value) ? $('#sole-show-side').value : sides[0];
  $('#sole-show-side').value = show;
  document.querySelector('[data-tab="sole"]').click();
  await loadSide(show);
  const w = sides.flatMap((s) => d.report[s].warnings || []);
  status(`Suela generada (${sides.join(' y ')}): ${sides.map((s) => `${f1(d.report[s].resin_ml, 0)} ml`).join(' + ')} de resina`
    + (w.length ? ' · con avisos (ver informe)' : ''), w.length ? 'warn' : 'ok');
}

async function uploadCsv(file) {
  status('Cargando el CSV de presiones…', 'busy');
  try {
    const r = await fetch('/api/bi/sole/csv', { method: 'POST', body: await file.arrayBuffer(),
      headers: { 'Content-Type': 'text/csv' } });
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || r.statusText);
    $('#sole-foot').value = 'csv';
    $('#sole-src').textContent = `CSV cargado: ${file.name} (${d.report.sides.join(' y ')}).`;
    status(`CSV de presiones cargado (${d.report.sides.join(' y ')}): listo para generar la suela`, 'ok');
  } catch (e) { status(e.message, 'err'); }
}

function wire() {
  $('#sole-generate').onclick = () => generate(false);
  $('#sole-csv').addEventListener('change', (e) => { if (e.target.files[0]) uploadCsv(e.target.files[0]); e.target.value = ''; });
  // sincroniza la talla de «Persona» con la de la suela
  $('#person-size').addEventListener('input', (e) => { $('#sole-size').value = e.target.value; });
  $('#sole-size').addEventListener('input', (e) => { $('#person-size').value = e.target.value; });
  // tras simular, la suela se genera con los resultados de la limpieza y del mapa de presión
  window.addEventListener('bi:simulated', () => {
    $('#sole-src').textContent = 'Simulación de esta sesión lista: la suela usará sus zonas y su mapa de presión.';
    if ($('#sole-foot').value === 'generico') $('#sole-foot').value = 'auto';
    if ($('#sole-auto').checked) generate(true);
  });
  for (const b of $$('[data-tab]')) b.addEventListener('click', () => showTab(b.dataset.tab === 'sole'));
  for (const cb of $$('[data-layer]')) cb.addEventListener('change', applyVisibility);
  $$('[data-sview]').forEach((b) => { b.onclick = () => setView(b.dataset.sview); });
  $('#sole-show-side').addEventListener('change', (e) => { if (T.reports[e.target.value]) loadSide(e.target.value); });
  $('#sole-design-btn').onclick = () => {
    T.design = !T.design;
    $('#sole-design-btn').classList.toggle('active', T.design);
    showTab(true);
  };
}

wire();
