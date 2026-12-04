// Revisión por IA en directo: arranca un trabajo en el servidor, sigue su progreso cada segundo y lo
// muestra sobre la zona central: la imagen que está mirando la IA, la nota de cada ronda (con
// subnotas y la evolución), su diagnóstico y los cambios que propone. «Detener» termina entre
// rondas y se queda con el mejor resultado obtenido.

const $ = (s, r = document) => r.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const lang = () => (window.AX_I18N ? window.AX_I18N.lang : 'es');
const num = (v, d = 1) => (v === null || v === undefined || Number.isNaN(Number(v))) ? '—'
  : Number(v).toLocaleString(window.AX_I18N ? window.AX_I18N.locale : 'es-ES', { minimumFractionDigits: d, maximumFractionDigits: d });
const READY = 9;   // nota a partir de la cual se considera listo (TARGET_GRADE en core/ai_tuner.py)

function gradeClass(g) { return g === null || g === undefined ? 'g-none' : g >= READY ? 'g-ready' : g >= 7 ? 'g-good' : g >= 5 ? 'g-mid' : 'g-low'; }
const SIDE_NAME = { izquierdo: 'Pie izquierdo', derecho: 'Pie derecho' };
const SUB_NAME = { talon: 'Talón', arco: 'Arco', antepie: 'Antepié', dedos: 'Dedos', paredes: 'Paredes', contorno: 'Contorno',
  superficie: 'Superficie', limpieza: 'Limpieza', fidelidad_dedos: 'Fidelidad dedos', reparto: 'Reparto', mediopie: 'Mediopié',
  picos: 'Picos', simetria: 'Simetría' };
const seriesName = (ev) => (ev.stage === 'pressure' ? 'Mapa de presión' : (SIDE_NAME[ev.label] || (ev.label ? `Corte · ${ev.label}` : 'Corte')));

function changesText(ch) {
  const parts = [];
  for (const grp of Object.values(ch || {})) {
    for (const [k, v] of Object.entries(grp || {})) {
      if (v && typeof v === 'object') parts.push(`${k}: ${Object.entries(v).map(([a, b]) => `${a} ${typeof b === 'number' ? num(b, 2) : b}`).join(', ')}`);
      else parts.push(`${k} → ${typeof v === 'number' ? num(v, 2) : v}`);
    }
  }
  return parts.join(' · ');
}

function sparkline(points) {
  // points: [{round, grade}] -> SVG pequeño con la evolución de la nota (0–10)
  if (!points.length) return '';
  const W = 150, H = 34, n = Math.max(points.length, 2);
  const xy = points.map((p, i) => [4 + (W - 8) * (n === 1 ? 0.5 : i / (n - 1)), H - 3 - (H - 6) * (Math.max(0, Math.min(10, p.grade ?? 0)) / 10)]);
  const path = xy.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
  const ready = H - 3 - (H - 6) * (READY / 10);
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">
    <line x1="0" x2="${W}" y1="${ready}" y2="${ready}" class="spark-ready"/>
    <path d="${path}" class="spark-line"/>${xy.map(([x, y]) => `<circle cx="${x}" cy="${y}" r="2.6" class="spark-dot"/>`).join('')}</svg>`;
}

class LivePanel {
  constructor(host, title) {
    this.host = host;
    this.el = document.createElement('div');
    this.el.className = 'live';
    this.el.innerHTML = `
      <div class="live-head">
        <div><h3>${esc(title)}</h3><div class="live-sub"><span class="live-dot"></span><span class="live-status">Esperando a la IA…</span> · <span class="live-time">0 s</span></div></div>
        <button type="button" class="btn small live-stop">Detener y quedarme con el mejor</button>
      </div>
      <div class="live-body">
        <figure class="live-fig"><figcaption>Lo que está viendo la IA</figcaption><img class="live-img" alt=""><div class="live-noimg">—</div></figure>
        <div class="live-side"><div class="live-series"></div><ol class="live-log"></ol></div>
      </div>`;
    host.appendChild(this.el);
    this.series = new Map();   // nombre -> [{round, grade}]
    this.stopBtn = $('.live-stop', this.el);
  }

  status(t) { $('.live-status', this.el).textContent = t; }
  time(s) { $('.live-time', this.el).textContent = `${num(s, 0)} s`; }
  image(src) {
    if (!src) return;
    const img = $('.live-img', this.el);
    img.onload = () => {
      // vistas del corte (muy anchas): imagen arriba a todo el ancho e información debajo
      const wide = img.naturalWidth / Math.max(img.naturalHeight, 1) > 1.8;
      $('.live-body', this.el).classList.toggle('wide', wide);
    };
    img.src = src; img.classList.add('on'); $('.live-noimg', this.el).style.display = 'none';
  }

  log(html, cls = '') {
    const li = document.createElement('li');
    li.className = cls;
    li.innerHTML = html;
    const ol = $('.live-log', this.el);
    ol.prepend(li);
  }

  paintSeries() {
    let h = '';
    for (const [name, pts] of this.series) {
      const last = pts[pts.length - 1], best = pts.reduce((a, b) => ((b.grade ?? -1) >= (a.grade ?? -1) ? b : a), pts[0]);
      h += `<div class="series"><div class="series-name">${esc(name)}</div>${sparkline(pts)}
        <div class="series-nums"><span class="grade ${gradeClass(last.grade)}">${num(last.grade)}</span>
        <small>mejor ${num(best.grade)} · ronda ${best.round}</small></div></div>`;
    }
    $('.live-series', this.el).innerHTML = h;
  }

  event(ev) {
    if (ev.type === 'stage') {
      const who = ev.label ? `${SIDE_NAME[ev.label] || ev.label}: ` : '';
      this.status(`${who}${ev.text}`);
      this.log(`<span class="muted">${esc(who + ev.text)}</span>`, 'stage');
    } else if (ev.type === 'thinking') {
      this.image(ev.image);
      this.status(`${seriesName(ev)} · La IA está mirando la ronda ${ev.round} de ${ev.rounds}`);
    } else if (ev.type === 'round') {
      this.image(ev.image);
      const name = seriesName(ev);
      if (!this.series.has(name)) this.series.set(name, []);
      this.series.get(name).push({ round: ev.round, grade: ev.grade });
      this.paintSeries();
      const subs = Object.entries(ev.subscores || {}).map(([k, v]) =>
        `<span class="sub"><i style="width:${Math.max(0, Math.min(10, v)) * 10}%" class="${gradeClass(v)}"></i>${esc(SUB_NAME[k] || k)} ${num(v, 0)}</span>`).join('');
      const ok = ev.verdict === 'correcto';
      const ch = changesText(ev.changes);
      this.log(`<div class="round-head"><span class="grade ${gradeClass(ev.grade)}">${num(ev.grade)}</span>
          <b>${esc(name)} · Ronda ${ev.round}</b>${ok ? ' <span class="ok">dado por bueno</span>' : ''}
          <small>nota IA ${num(ev.ai_grade)}${ev.score_before !== undefined && ev.score_before !== null ? ` · cobertura ${num(100 * ev.score_before, 0)} %` : ''}</small></div>
        ${ev.diagnosis ? `<div class="diag">${esc(ev.diagnosis)}</div>` : ''}
        ${(ev.problems || []).length ? `<ul class="probs">${ev.problems.map((p) => `<li>${esc(p)}</li>`).join('')}</ul>` : ''}
        ${subs ? `<div class="subs">${subs}</div>` : ''}
        <div class="changes"><b>Cambios</b>: ${ch ? esc(ch) : 'sin cambios'}</div>`, 'round');
      this.status(`${name} · ronda ${ev.round}: nota ${num(ev.grade)}`);
    } else if (ev.type === 'reverted') {
      this.log('<span class="muted">cambio deshecho: empeoraba la cobertura</span>');
    } else if (ev.type === 'restore_best') {
      this.log(`<span class="best">${esc(seriesName(ev))}: Se recupera la ronda ${ev.round} con nota ${num(ev.grade)}</span>`, 'best');
    } else if (ev.type === 'done') {
      this.log(`<span class="muted">${esc(seriesName(ev))}: revisión terminada${ev.grade !== null && ev.grade !== undefined ? ` · nota ${num(ev.grade)}` : ''}</span>`);
    } else if (ev.type === 'stopping') {
      this.status('Deteniendo… se conserva el mejor resultado');
      this.stopBtn.disabled = true;
    }
  }

  close() { this.el.remove(); }
}

/**
 * Arranca un trabajo y lo sigue en directo. Devuelve el resultado (lo mismo que la ruta síncrona).
 * @param {string} path ruta POST que crea el trabajo ({job: id})
 * @param {object} body cuerpo JSON (se añade el idioma de la interfaz)
 * @param {{title: string, host: Element, live?: boolean}} opt
 */
export async function runJob(path, body, opt) {
  const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...(body || {}), lang: lang() }) });
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || r.statusText);
  const id = d.job;
  const panel = opt && opt.live !== false ? new LivePanel(opt.host, opt.title || 'Revisión por IA en directo') : null;
  if (panel) {
    panel.stopBtn.disabled = false;   // los botones de la página están bloqueados mientras trabaja
    panel.stopBtn.onclick = () => fetch(`/api/jobs/${id}/cancel`, { method: 'POST' });
  }
  let since = 0;
  try {
    for (;;) {
      const s = await (await fetch(`/api/jobs/${id}?since=${since}`)).json();
      if (s.error && !s.status) throw new Error(s.error);
      for (const ev of s.events || []) { if (panel) panel.event(ev); if (opt && opt.onEvent) opt.onEvent(ev); }
      since = s.next ?? since;
      if (panel) { panel.time(s.elapsed_s); panel.stopBtn.disabled = !!s.cancel_requested; }
      if (s.status === 'done') return s.result;
      if (s.status === 'error') throw new Error(s.error || 'Error');
      await new Promise((res) => setTimeout(res, 900));
    }
  } finally {
    if (panel) panel.close();
  }
}
