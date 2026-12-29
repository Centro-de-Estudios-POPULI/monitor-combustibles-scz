// ===== Estado global y utilidades =====
const SANTA_CRUZ = [-17.7833, -63.1821];
const PRODUCTOS = { 134: 'Gasolina Especial', 132: 'Diésel', 200: 'Gasolina Premium', 300: 'GNV' };
const GNV_PID = 300;
const isGnv = pid => Number(pid) === GNV_PID;
// Marcas: el "shape" distingue la red en el mapa (Biopetrol círculo, Genex cuadrado).
const MARCAS = {
  biopetrol: { label: 'Biopetrol', shape: 'circle' },
  genex: { label: 'Genex', shape: 'square' },
};
const marcaLabel = m => (MARCAS[m] && MARCAS[m].label) || m || '';
// Cola de vehículos (señal de Genex): nivel 0..3.
const COLA_LABEL = ['Sin cola', 'Poca cola', 'Hay cola', 'Mucha cola'];
const COLA_VAR = ['high', 'mid', 'low', 'crit'];

const S = {
  pid: 134, marca: 'todas', view: 'resumen', selected: null,
  latest: null, metrics: null, series: null, redSeries: null, stacked: null, heatmap: null, daily: null,
};

// ---- formato ----
const fmt = n => (n == null || isNaN(n) ? '—' : Number(n).toLocaleString('es-BO'));
const fmtL = n => (n == null ? '—' : fmt(Math.round(n)) + ' L');
// Abreviado en miles/millones para ahorrar espacio: 30542 -> "30,5k", 1240000 -> "1,2M".
function fmtK(n) {
  if (n == null || isNaN(n)) return '—';
  n = Number(n);
  const a = Math.abs(n);
  if (a >= 1e6) return (n / 1e6).toLocaleString('es-BO', { maximumFractionDigits: 1 }) + 'M';
  if (a >= 1000) return (n / 1000).toLocaleString('es-BO', { maximumFractionDigits: 1 }) + 'k';
  return Math.round(n).toLocaleString('es-BO');
}
const fmtKL = n => (n == null || isNaN(n) ? '—' : fmtK(n) + ' L');
function relTime(fechaStr) {
  if (!fechaStr) return '—';
  const t = new Date(fechaStr.replace(' ', 'T') + '-04:00');   // la fecha viene en hora de Bolivia
  const min = Math.round((Date.now() - t.getTime()) / 60000);
  if (isNaN(min)) return fechaStr;
  if (min < 1) return 'hace un momento';
  if (min < 60) return `hace ${min} min`;
  const h = Math.floor(min / 60);
  if (h < 24) return `hace ${h} h ${min % 60} min`;
  return `hace ${Math.floor(h / 24)} d`;
}
const MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];
const diaHora = f => `${f.slice(8, 10)}/${f.slice(5, 7)} ${f.slice(11, 16)}`;      // 2026-12-29 05:54 -> 29/12 05:54
const diaLargo = f => `${Number(f.slice(8, 10))} de ${MESES[Number(f.slice(5, 7)) - 1]}`;

// ---- colores ----
function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue('--' + name).trim();
}
const ESTADO_VAR = { critico: 'crit', bajo: 'low', medio: 'mid', alto: 'high', seca: 'seca', sin_dato: 'seca' };
const ESTADO_LABEL = { critico: 'Crítico', bajo: 'Bajo', medio: 'Medio', alto: 'Alto', seca: 'Sin stock', sin_dato: 'Sin dato' };
function estadoColor(estado) { return cssVar(ESTADO_VAR[estado] || 'seca'); }
function etaBucket(h) {
  if (h == null) return 'seca';
  if (h < 3) return 'critico';
  if (h < 8) return 'bajo';
  if (h < 24) return 'medio';
  return 'alto';
}
function colorFor(e, mode) {
  if (isGnv(e.producto_id)) return estadoColor(e.disp ? 'alto' : 'critico');
  return mode === 'eta' ? estadoColor(etaBucket(e.eta_horas)) : estadoColor(e.estado);
}
// Etiqueta de cola (Genex). Devuelve '' si no aplica.
function colaBadge(e) {
  if (e.cola_nivel == null) return '';
  return `<span class="cola" style="background:${cssVar(COLA_VAR[e.cola_nivel])}">${COLA_LABEL[e.cola_nivel]}</span>`;
}
function marcaPill(e) {
  return `<span class="mpill m-${e.marca}">${marcaLabel(e.marca)}</span>`;
}

// ---- acceso a datos ----
const theme = () => document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
// estaciones del producto seleccionado, aplicando el filtro de marca; orden por
// saldo (litros) o por disponibilidad+nombre cuando es GNV (sin litros).
const estaciones = () => {
  let list = S.latest.estaciones.filter(e => e.producto_id === S.pid);
  if (S.marca !== 'todas') list = list.filter(e => e.marca === S.marca);
  if (isGnv(S.pid)) return list.sort((a, b) => (b.disp || 0) - (a.disp || 0) || a.nombre.localeCompare(b.nombre));
  return list.sort((a, b) => (b.saldo || 0) - (a.saldo || 0));
};
const keyOf = e => `${e.un}-${e.producto_id}`;
const metricOf = key => (S.metrics && S.metrics.estaciones[key]) || {};
const indic = k => (S.metrics && S.metrics.indicadores[k]) || { nombre: k, desc: '', unidad: '' };

async function loadData() {
  const j = f => fetch(`data/${f}?t=${Math.floor(Date.now() / 60000)}`).then(r => r.json());
  const [latest, metrics, series, redSeries, stacked, heatmap, daily] = await Promise.all([
    j('latest.json'), j('metrics.json'), j('series_recent.json'),
    j('red_series.json'), j('stock_stacked.json'), j('heatmap.json'), j('daily.json'),
  ]);
  // health.json es opcional (deploys viejos no lo tienen): no debe romper la carga.
  const health = await j('health.json').catch(() => null);
  const fondo = S.fondo || await fetch('mapa_base.json?v=12').then(r => r.json()).catch(() => null);
  Object.assign(S, { latest, metrics, series, redSeries, stacked, heatmap, daily, health, fondo });
}

// ---- tooltips de los iconos (i): hover en desktop, tap en móvil ----
function initTooltips() {
  const tip = document.getElementById('tooltip');
  const show = el => {
    const d = indic(el.dataset.k);
    tip.innerHTML = `<b>${d.nombre}</b>${d.unidad ? ` · ${d.unidad}` : ''}<br>${d.desc}`;
    const r = el.getBoundingClientRect();
    tip.style.left = Math.max(10, Math.min(r.left, window.innerWidth - 300)) + 'px';
    tip.style.top = (r.bottom + 8) + 'px';
    tip.classList.add('show');
  };
  const hide = () => tip.classList.remove('show');
  document.body.addEventListener('mouseover', e => { const el = e.target.closest('.info'); if (el) show(el); });
  document.body.addEventListener('mouseout', e => { if (e.target.closest('.info')) hide(); });
  // móvil: tocar el icono lo muestra; tocar fuera lo oculta
  document.body.addEventListener('click', e => {
    const el = e.target.closest('.info');
    if (el) { e.preventDefault(); tip.classList.contains('show') ? hide() : show(el); }
    else hide();
  });
}

// ---- registro de charts ECharts (para resize/re-tema) ----
const charts = {};
function getChart(id) {
  const el = document.getElementById(id);
  if (!el) return null;
  if (!charts[id]) {
    charts[id] = echarts.init(el, null, { renderer: 'canvas' });
    // cada chart se reajusta solo al tamaño de su contenedor (móvil/rotación)
    if (window.ResizeObserver) new ResizeObserver(() => charts[id].resize()).observe(el);
  }
  return charts[id];
}
function axisTheme() {
  return { muted: cssVar('muted'), axis: cssVar('axis'), grid: cssVar('grid'), accent: cssVar('accent') };
}
// estilo premium compartido para los tooltips de ECharts
function tipStyle() {
  return {
    backgroundColor: theme() === 'dark' ? 'rgba(18,22,28,.97)' : 'rgba(13,27,42,.96)',
    borderColor: 'rgba(255,255,255,.10)', borderWidth: 1, padding: [10, 13],
    textStyle: { color: '#EAF2EF', fontFamily: 'Inter', fontSize: 12, lineHeight: 18 },
    extraCssText: 'border-radius:12px;box-shadow:0 10px 34px rgba(0,0,0,.30);backdrop-filter:blur(5px);',
  };
}
window.addEventListener('resize', () => Object.values(charts).forEach(c => c.resize()));
