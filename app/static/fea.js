// Simulación FEA de la suela: sube un STL (o usa la suela generada), detecta la cara de apoyo,
// simula la carga del pie y compara el lattice con la suela normal maciza.
import { Viewer } from './viewer.js';

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const CASES = { bipedestacion: 'De pie', talon: 'Marcha · apoyo de talón', despegue: 'Marcha · despegue' };
const ZONES = { talon: 'Talón', mediopie: 'Mediopié', antepie: 'Cabezas MTT', dedos: 'Dedos' };
const VERDICT = { stiffer: ['Más rígido que el diseño', 'bad'], on_target: ['Según el diseño', 'ok'], softer: ['Más blando que el diseño', 'warn'] };
const T = { viewer: null, report: null, state: null, maps: false, bounds: null, busy: false };
const f1 = (v, d = 1) => (v === null || v === undefined || Number.isNaN(v)) ? '—'
  : Number(v).toLocaleString('es-ES', { minimumFractionDigits: d, maximumFractionDigits: d });

function status(text, cls) { const s = $('#status'); s.textContent = text; s.className = cls; s.title = text; }
window.addEventListener('error', (ev) => status(`Error: ${ev.message}`, 'err'));
window.addEventListener('unhandledrejection', (ev) => status(`Error: ${(ev.reason && ev.reason.message) || ev.reason}`, 'err'));

async function api(path, opt = {}) {
  const r = await fetch(path, opt);
  const ct = r.headers.get('Content-Type') || '';
  if (!ct.includes('json')) { if (!r.ok) throw new Error(r.statusText); return r; }
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || r.statusText);
  return d;
}

// ------------------------------------------------------------------ 3D
function ensureViewer() {
  if (T.viewer) return T.viewer;
  const cv = $('#gl-fea');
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
  const t = { top: [[0, 0, 1], [0, 1, 0]], bottom: [[0, 0, -1], [0, 1, 0]], side: [[1, 0, 0.05], [0, 0, 1]],
    persp: [[1.1, -1.3, 0.8], [0, 0, 1]] }[kind];
  v.setView(...t);
  if (T.bounds) v.fit(T.bounds);
}

// paleta «turbo» (aproximación polinómica de Google)
function turbo(x) {
  x = Math.min(1, Math.max(0, x));
  const r = 34.61 + x * (1172.33 - x * (10793.56 - x * (33300.12 - x * (38394.49 - x * 14825.05))));
  const g = 23.31 + x * (557.33 + x * (1225.33 - x * (3574.96 - x * (1073.77 + x * 707.56))));
  const b = 27.2 + x * (3211.1 - x * (15327.97 - x * (27814 - x * (22569.18 - x * 6838.66))));
  return [r, g, b].map((c) => Math.max(0, Math.min(255, Math.round(c))));
}

async function showBinary(url, name, colorize) {
  const r = await fetch(url);
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).error; } catch (e) { /* */ } throw new Error(m); }
  const buf = await r.arrayBuffer();
  const [nv, nf, hasv] = new Uint32Array(buf, 0, 3);
  const v = ensureViewer();
  const verts = new Float32Array(buf, 12, nv * 3);
  for (const k of [...v.meshes.keys()]) if (k !== name) v.removeMesh(k);
  const m = v.setMesh(name, verts, new Uint32Array(buf, 12 + nv * 12, nf * 3), { color: [0.72, 0.74, 0.8] });
  T.bounds = m.bounds;
  if (hasv) {
    const vals = new Float32Array(buf, 12 + nv * 12 + nf * 12, nf);
    colorize(m, vals);
  }
  $('#sole-empty').hidden = true;
  applyCut();
  return m;
}

async function showPreview() {
  const flip = $('#fea-flip').checked ? 1 : 0;
  status('Colocando la suela sobre el suelo…', 'busy');
  await showBinary(`/api/bi/fea/preview?flip=${flip}&t=${Date.now()}`, 'preview', (m, vals) => {
    T.viewer.paintFaces('preview', (f) => (vals[f] > 0.5 ? [60, 200, 110] : [184, 188, 204]));
    m.useVC = true;
  });
  $('#fea-legend').hidden = false;
  $('#fea-legend').innerHTML = '<i style="background:rgb(60,200,110)"></i> cara de apoyo (toca el suelo)';
  setView('bottom');
  const st = await api('/api/bi/fea/state');
  T.state = st.report;
  renderSource();
  status('Suela colocada: revise la cara de apoyo (verde) y pulse «Simular»', 'ok');
}

function quantile(arr, q) {
  const a = Array.from(arr).filter(Number.isFinite).sort((x, y) => x - y);
  return a.length ? a[Math.min(a.length - 1, Math.floor(q * (a.length - 1)))] : 1;
}

async function showResult() {
  if (!T.report) return;
  const sole = $('#v-sole').value, level = $('#v-level').value, cs = $('#v-case').value;
  const field = $('#v-field').value, scale = $('#v-scale').value;
  showMaps(T.maps);
  status('Cargando la suela deformada…', 'busy');
  try {
    await showBinary(`/api/bi/fea/mesh/${sole}/${level}/${cs}?field=${field}&scale=${scale}&t=${Date.now()}`, 'res', (m, vals) => {
      let lo = 0, hi = Math.max(1e-6, quantile(vals, 0.99));
      if (field === 'sink' || field === 'compression') lo = Math.min(0, quantile(vals, 0.01));
      T.viewer.paintFaces('res', (f) => turbo((vals[f] - lo) / (hi - lo)));
      m.useVC = true;
      const unit = field === 'strain' ? '%' : 'mm';
      const name = { compression: 'Compresión', sink: 'Hundimiento', strain: 'Deformación equivalente', disp: 'Desplazamiento' }[field];
      const stops = Array.from({ length: 11 }, (_, i) => `rgb(${turbo(i / 10).join(',')})`).join(',');
      $('#fea-legend').hidden = false;
      $('#fea-legend').innerHTML = `<b>${name}</b> <span>${f1(lo, 1)}</span><span class="bar" style="background:linear-gradient(90deg,${stops})"></span><span>${f1(hi, 1)} ${unit}</span>`
        + (field === 'strain' && level === 'quick' && sole === 'lattice' ? '<div class="hint">En la rápida el lattice es un material equivalente: la deformación de las barras se ve en la detallada.</div>' : '');
    });
    status(`${$('#v-sole').selectedOptions[0].text} · ${CASES[cs]} · ${level === 'quick' ? 'rápida' : 'detallada'}`, 'ok');
  } catch (e) { status(e.message, 'err'); }
}

function applyCut() {
  const v = T.viewer; if (!v) return;
  const on = $('#v-cut').checked && T.bounds;
  v.clip = on ? { n: [1, 0, 0], d: 0.5 * (T.bounds[0][0] + T.bounds[1][0]) } : null;
  for (const m of v.meshes.values()) m.clip = !!on;
  v.requestRender();
}

function showMaps(on) {
  T.maps = on;
  $('#v-maps').classList.toggle('active', on);
  $('#sole-canvas-wrap').hidden = on;
  $('#sole-design-wrap').hidden = !on;
  if (on && T.report) $('#fea-png').src = `/api/bi/fea/png/${$('#v-level').value}/${$('#v-case').value}?t=${Date.now()}`;
  if (!on && T.viewer) T.viewer.requestRender();
}

// ------------------------------------------------------------------ informe
function renderSource() {
  const st = T.state || {};
  const box = $('#fea-src');
  const src = st.source;
  if (src) {
    const a = src.align || {};
    box.className = 'src-box ok';
    box.innerHTML = `<b>${src.name}</b>${src.generated ? ' (suela generada: conoce la celda de cada zona)' : ''}<br>`
      + `${f1(a.length_mm, 0)} × ${f1(a.width_mm, 0)} × ${f1(a.height_mm, 0)} mm · apoyo detectado ${f1(a.support_contact_area_cm2, 0)} cm²`
      + ((a.notes || []).length ? `<div class="warn">⚠ ${a.notes.join(' ')}</div>` : '');
    if (src.side) $('#fea-side').value = src.side;
  } else {
    box.className = 'src-box warn';
    box.textContent = 'Suba el STL de la suela (de la herramienta o de cualquier CAD).';
  }
  const gen = $('#fea-gen');
  gen.innerHTML = (st.soles || []).map((s) => `<button class="btn small" data-use="${s}">Usar la suela generada (pie ${s})</button>`).join('');
  $$('[data-use]').forEach((b) => { b.onclick = () => useSole(b.dataset.use); });
  const d = st.defaults || {};
  if (d.mass_kg && !T.touchedMass) $('[data-fea="mass_kg"]').value = Math.round(d.mass_kg);
  const footSel = $('#fea-foot');
  if (!st.simulated) footSel.value = (st.csv_sides || []).length ? 'csv' : 'generico';
}

function vcell(z) {
  if (!z || z.verdict == null) return '<td>—</td>';
  const [t, c] = VERDICT[z.verdict];
  return `<td class="v-${c}">${t}</td>`;
}

function renderReport() {
  const r = T.report;
  if (!r) return;
  const cs = $('#v-case').value;
  const q = r.quick || {};
  const lat = (q.lattice || {})[cs], nor = (q.normal || {})[cs];
  const det = (r.detailed || {}).lattice;
  const detc = det && det[cs];
  let h = `<div class="hint">${CASES[cs]} · ${f1(r.forces_N[cs], 0)} N · presión ${r.load_mode === 'tissue' ? 'con tejido blando' : 'del mapa'} · pie: ${r.foot_source || '—'}</div>`;
  h += '<table class="cmp"><tr><th>Zona</th><th>ε lattice</th><th>ε diseño</th><th>Veredicto</th></tr>';
  for (const [z, name] of Object.entries(ZONES)) {
    const a = lat && lat.zones[z]; if (!a) continue;
    h += `<tr><td>${name}</td><td>${a.lattice_strain_mean_pct != null ? f1(a.lattice_strain_mean_pct, 1) + ' %' : '—'}</td>`
      + `<td>${a.design_strain_pct != null ? f1(a.design_strain_pct, 1) + ' %' : '—'}</td>${vcell(a)}</tr>`;
    if (detc && detc.zones[z] && detc.zones[z].lattice_strain_mean_pct != null) {
      const b = detc.zones[z];
      h += `<tr class="sub"><td>↳ barras reales</td><td>${f1(b.lattice_strain_mean_pct, 1)} %</td><td>${f1(b.design_strain_pct, 1)} %</td>${vcell(b)}</tr>`;
    }
  }
  h += '</table><div class="hint">ε lattice: compresión media de la capa lattice bajo el pie. ε diseño: la que pide la ley de diseño (ε = ε_ref·(P/P_ref)^β con la presión de diseño) para la presión de este caso. «Más rígido» = cede menos del 75 % de lo previsto; «más blando» = más del 133 %.</div>';
  $('#fea-verdict').innerHTML = h;
  if (lat && nor) {
    let c = '<table class="cmp"><tr><th></th><th>Lattice</th><th>Normal</th></tr>';
    const row = (n, a, b, d = 1, u = '') => `<tr><td>${n}</td><td>${f1(a, d)}${u}</td><td>${f1(b, d)}${u}</td></tr>`;
    c += row('Compresión máx. (mm)', lat.compression_max_mm, nor.compression_max_mm, 2);
    c += row('Compresión media bajo el pie (mm)', lat.compression_mean_under_foot_mm, nor.compression_mean_under_foot_mm, 2);
    for (const [z, name] of Object.entries(ZONES)) {
      const a = lat.zones[z], b = nor.zones[z]; if (!a || !b) continue;
      c += row(`${name}: compresión (mm)`, a.compression_mean_mm, b.compression_mean_mm, 2);
      c += row(`${name}: rigidez (N/mm)`, a.stiffness_N_per_mm, b.stiffness_N_per_mm, 0);
    }
    c += row('Hundimiento máx. (mm)', lat.sink_max_mm, nor.sink_max_mm, 1);
    c += row('Pico de presión (kPa)', lat.pressure_peak_kPa, nor.pressure_peak_kPa, 0);
    c += row('Área de contacto (cm²)', lat.contact_area_cm2, nor.contact_area_cm2, 0);
    c += row('Deformación del material p95 (%)', lat.strain_eq_p95_pct, nor.strain_eq_p95_pct, 1);
    c += '</table><div class="hint">Compresión: lo que pierde de espesor la suela. Hundimiento: cuánto baja la cara de apoyo (incluye la flexión de la puntera con balancín). Rigidez: fuerza de la zona / compresión media.</div>';
    if (detc) c += `<div class="hint">Detallada (${f1(r.detailed.lattice.mesh.voxel_mm, 2)} mm, ${(r.detailed.lattice.mesh.elements || 0).toLocaleString('es-ES')} elementos): compresión máx. ${f1(detc.compression_max_mm, 2)} mm, media ${f1(detc.compression_mean_under_foot_mm, 2)} mm.</div>`;
    $('#fea-compare').innerHTML = c;
  }
  $('#fea-warn').innerHTML = (r.warnings || []).map((w) => `<div class="warn">⚠ ${w}</div>`).join('');
  $('#fea-exports').innerHTML = '<a class="btn small primary" href="/api/bi/fea/export/zip">⬇ Todo (ZIP)</a>'
    + '<a class="btn small" href="/api/bi/fea/export/json">Informe (JSON)</a>'
    + '<a class="btn small" href="/api/bi/fea/export/csv">Tabla por zonas (CSV)</a>'
    + `<a class="btn small" href="/api/bi/fea/png/${$('#v-level').value}/${cs}?download=1">Mapas de este caso (PNG)</a>`;
}

function syncSelectors() {
  const r = T.report; if (!r) return;
  const cases = Object.keys((r.quick || {}).lattice || {});
  const sel = $('#v-case'); const cur = sel.value;
  sel.innerHTML = cases.map((c) => `<option value="${c}">${CASES[c]}</option>`).join('');
  if (cases.includes(cur)) sel.value = cur;
  const hasDet = r.detailed && r.detailed.lattice;
  $('#v-level').querySelector('[value="detail"]').disabled = !hasDet;
  if (!hasDet) $('#v-level').value = 'quick';
  if (hasDet && !cases.includes(r.detailed.lattice.case)) $('#v-level').value = 'quick';
}

// ------------------------------------------------------------------ acciones
async function uploadFile(file) {
  status(`Subiendo ${file.name}…`, 'busy');
  try {
    await api(`/api/bi/fea/upload?name=${encodeURIComponent(file.name)}`, { method: 'POST', body: await file.arrayBuffer() });
    $('#fea-flip').checked = false;
    T.report = null;
    await showPreview();
  } catch (e) { status(e.message, 'err'); }
}

async function useSole(side) {
  status(`Usando la suela generada del pie ${side}…`, 'busy');
  try {
    await api('/api/bi/fea/use_sole', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ side }) });
    $('#fea-side').value = side;
    $('#fea-flip').checked = false;
    T.report = null;
    await showPreview();
  } catch (e) { status(e.message, 'err'); }
}

function params() {
  const p = {
    cases: $$('[data-case]').filter((c) => c.checked).map((c) => c.dataset.case).join(','),
    load_mode: $('#fea-loadmode').value, cell: $('#fea-cell').value, ref_material: $('#fea-ref').value,
    detail: $('#fea-detail').value, voxel_detail_mm: parseFloat($('#fea-vox').value), detail_case: $('#fea-dcase').value,
    flip: $('#fea-flip').checked,
  };
  for (const e of $$('[data-fea]')) { const x = parseFloat(e.value); if (Number.isFinite(x)) p[e.dataset.fea] = x; }
  return p;
}

async function poll() {
  while (T.busy) {
    await new Promise((r) => setTimeout(r, 1500));
    if (!T.busy) break;
    try {
      const d = await api('/api/bi/fea/progress');
      const last = (d.log || []).filter((x) => x.trim()).slice(-1)[0];
      if (last) status(`Simulando… ${last.trim()}`, 'busy');
      $('#fea-log').textContent = (d.log || []).join('\n');
    } catch (e) { /* */ }
  }
}

async function simulate() {
  const p = params();
  if (!p.cases) { status('Elija al menos un caso de carga.', 'err'); return; }
  const btns = $$('button'); btns.forEach((b) => { b.disabled = true; });
  T.busy = true;
  status('Simulando…', 'busy');
  poll();
  let d = null;
  try {
    d = await api('/api/bi/fea/run', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ side: $('#fea-side').value, foot_source: $('#fea-foot').value, params: p }) });
  } catch (e) { status(e.message, 'err'); }
  finally { T.busy = false; btns.forEach((b) => { b.disabled = false; }); }
  if (!d) return;
  T.report = d.report;
  $('#fea-log').textContent = (d.log || []).join('\n');
  syncSelectors();
  if (T.report.detailed && T.report.detailed.lattice) { $('#v-level').value = 'detail'; $('#v-case').value = T.report.detailed.lattice.case; }
  renderReport();
  $('#v-sole').value = 'lattice';
  await showResult();
  setView('persp');
  const w = (T.report.warnings || []).length;
  status(`Simulación lista en ${f1(T.report.seconds, 0)} s${w ? ' · con avisos (ver la derecha)' : ''}`, w ? 'warn' : 'ok');
}

function wire() {
  $('#fea-file').addEventListener('change', (e) => { if (e.target.files[0]) uploadFile(e.target.files[0]); e.target.value = ''; });
  $('#fea-flip').addEventListener('change', () => { T.report = null; showPreview().catch((e) => status(e.message, 'err')); });
  $('#fea-run').onclick = simulate;
  $('[data-fea="mass_kg"]').addEventListener('input', () => { T.touchedMass = true; });
  for (const id of ['#v-sole', '#v-level', '#v-field', '#v-scale']) $(id).addEventListener('change', showResult);
  $('#v-case').addEventListener('change', () => { renderReport(); showResult(); });
  $('#v-cut').addEventListener('change', applyCut);
  $('#v-maps').onclick = () => showMaps(!T.maps);
  $$('[data-sview]').forEach((b) => { b.onclick = () => { showMaps(false); setView(b.dataset.sview); }; });
}

async function init() {
  wire();
  ensureViewer();
  const d = await api('/api/bi/fea/state');
  T.state = d.report;
  renderSource();
  if (T.state.report) {
    T.report = T.state.report;
    syncSelectors(); renderReport(); await showResult();
    setView('persp');
  } else if (T.state.source) {
    await showPreview();
  } else {
    status('Suba el STL de la suela' + ((T.state.soles || []).length ? ' o use la suela generada' : ''), 'idle');
  }
}

init().catch((e) => status(e.message, 'err'));
