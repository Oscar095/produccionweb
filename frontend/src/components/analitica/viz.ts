/**
 * Tokens y helpers compartidos de las visualizaciones de analítica.
 *
 * La paleta de series está validada contra la superficie real de las tarjetas
 * (blanco) con el validador de la metodología de dataviz:
 *   #2a78d6 + #eb6834 → PASS en banda de luminosidad, croma, separación CVD
 *   (ΔE 24.7 protan), piso de visión normal (ΔE 33.6) y contraste ≥ 3:1.
 *
 * El semáforo (emerald/amber/rose) es el lenguaje que ya usa la app y se
 * conserva, PERO falla la separación CVD (emerald↔rose ΔE 5.6 en deuteranopía)
 * y queda por debajo de 3:1 sobre blanco. Por eso la regla en estos componentes
 * es que el color de estado NUNCA va solo: siempre lleva el número al lado o una
 * etiqueta de texto. El color refuerza, no informa.
 */

// ── Series (identidad) ──────────────────────────────────────
export const SERIE_1 = '#2a78d6'   // medida principal (barras)
export const SERIE_2 = '#eb6834'   // medida secundaria (media móvil, acumulado)

// ── Estado (bueno / atención / crítico) ─────────────────────
export const OK = '#10B981'
export const ALERTA = '#F59E0B'
export const CRITICO = '#F43F5E'
export const PERDIDA = '#d03b3b'   // rojo de estado para las pérdidas de la cascada

// ── Cromo del gráfico ───────────────────────────────────────
export const TINTA_TENUE = '#898781'   // ticks y etiquetas de eje
export const REJILLA = '#e1e0d9'       // hairline sólida
export const NEUTRO = '#f0efec'        // punto medio del ramp divergente

export const EJE_TICK = { fontSize: 11, fill: TINTA_TENUE }

export const TOOLTIP_STYLE = {
  borderRadius: '12px',
  border: '1px solid #e2e8f0',
  boxShadow: '0 4px 12px rgba(0,0,0,0.08)',
  fontSize: '12px',
} as const

/** Semáforo respecto a la meta. Mismo criterio que la tabla de Indicadores. */
export function colorPorValor(valor: number, meta: number | null | undefined): string {
  const ref = Math.min(Math.max(meta ?? 80, 1), 100)
  if (valor >= ref) return OK
  if (valor >= ref * 0.8) return ALERTA
  return CRITICO
}

/** Etiqueta textual del semáforo — obligatoria junto al color (relief rule). */
export function etiquetaPorValor(valor: number, meta: number | null | undefined): string {
  const ref = Math.min(Math.max(meta ?? 80, 1), 100)
  if (valor >= ref) return 'En meta'
  if (valor >= ref * 0.8) return 'Cerca'
  return 'Bajo'
}

/**
 * Ramp divergente para el mapa de calor, anclado en la meta.
 * Rojo (por debajo) ↔ gris neutro (en meta) ↔ azul (por encima).
 *
 * Deliberadamente NO es rojo↔verde: ese par es justo el que un lector con
 * deuteranopía no distingue. El valor numérico va impreso en cada celda, así
 * que el color nunca es el único canal.
 */
export function colorDivergente(valor: number | null, meta: number | null): string {
  if (valor == null) return '#f8fafc'
  const ref = meta ?? 80
  const d = (valor - ref) / Math.max(ref, 1)
  if (d >= 0) {
    const t = Math.min(d / 0.3, 1)
    return mezclar(NEUTRO, '#184f95', t)
  }
  const t = Math.min(-d / 0.6, 1)
  return mezclar(NEUTRO, '#8f1f1f', t)
}

/** Tinta legible sobre el color de fondo de una celda del mapa de calor. */
export function tintaSobre(valor: number | null, meta: number | null): string {
  if (valor == null) return '#cbd5e1'
  const ref = meta ?? 80
  const d = (valor - ref) / Math.max(ref, 1)
  const intensidad = d >= 0 ? Math.min(d / 0.3, 1) : Math.min(-d / 0.6, 1)
  return intensidad > 0.55 ? '#ffffff' : '#0b0b0b'
}

function mezclar(a: string, b: string, t: number): string {
  const pa = [1, 3, 5].map(i => parseInt(a.slice(i, i + 2), 16))
  const pb = [1, 3, 5].map(i => parseInt(b.slice(i, i + 2), 16))
  const m = pa.map((v, i) => Math.round(v + (pb[i] - v) * t))
  return `#${m.map(v => v.toString(16).padStart(2, '0')).join('')}`
}

// ── Formato ─────────────────────────────────────────────────

export const fmtPct = (v: number | null | undefined, dec = 1): string =>
  v == null ? '—' : `${v.toFixed(dec)}%`

export const fmtNum = (v: number | null | undefined, dec = 0): string =>
  v == null ? '—' : v.toLocaleString('es-CO', { maximumFractionDigits: dec })

export const fmtHoras = (v: number | null | undefined): string =>
  v == null ? '—' : `${v.toLocaleString('es-CO', { maximumFractionDigits: 1 })} h`

/** Delta con signo explícito, para las variaciones vs meta / mes anterior. */
export const fmtDelta = (v: number | null | undefined, sufijo = ' pts'): string =>
  v == null ? '—' : `${v >= 0 ? '+' : ''}${v.toFixed(1)}${sufijo}`
