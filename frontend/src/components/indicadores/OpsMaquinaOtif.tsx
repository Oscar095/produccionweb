/** Desglose de una máquina en el OTIF: sus OPs con pedido (PK). */
import type { ElementType } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  AlertCircle, Ban, CalendarX, CheckCircle2, Clock, Hourglass, PackageMinus, Table2,
} from 'lucide-react'
import { fetchOpsTasaServicio, type EstadoOp } from '../../api/indicadores'
import type { FiltroAnalitica } from '../../api/analitica'
import { EstadoVacio, Th } from '../analitica/ChartCard'
import { fmtNum } from '../analitica/viz'
import { Cargando } from './piezas'

const ESTADO_CFG: Record<EstadoOp, { bg: string; Icon: ElementType }> = {
  'A tiempo':   { bg: 'bg-emerald-100 text-emerald-700', Icon: CheckCircle2 },
  'Tarde':      { bg: 'bg-violet-100 text-violet-700',   Icon: Clock },
  'Incompleta': { bg: 'bg-orange-100 text-orange-700',   Icon: PackageMinus },
  'Atrasada':   { bg: 'bg-rose-100 text-rose-700',       Icon: AlertCircle },
  'En plazo':   { bg: 'bg-sky-100 text-sky-700',         Icon: Hourglass },
  'Anulada':    { bg: 'bg-slate-100 text-slate-500',     Icon: Ban },
  'Sin fecha':  { bg: 'bg-slate-100 text-slate-500',     Icon: CalendarX },
}

const FUENTE_FECHA: Record<string, string> = {
  registros: 'Registro de producción en formación con el que la OP llegó al 90 %',
  siesa: 'Fecha cumplida en Siesa (los registros de producción no llegan al 90 %)',
  ultimo_registro: 'Último registro de producción en formación (los registros no suman el 90 %)',
  kos: 'Libro de cierres de KOS',
}

function Estado({ estado }: { estado: string }) {
  const cfg = ESTADO_CFG[estado as EstadoOp] ?? { bg: 'bg-slate-100 text-slate-500', Icon: Table2 }
  const Icon = cfg.Icon
  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium whitespace-nowrap ${cfg.bg}`}>
      <Icon size={11} />
      {estado}
    </span>
  )
}

const td = 'py-1.5 px-3 text-slate-600 whitespace-nowrap'

const MESES = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic']

/** "2026-12-05" (o con hora) → "Dic - 05 - 2026". */
function fechaLegible(iso: string | null | undefined): string {
  const m = iso?.match(/^(\d{4})-(\d{2})-(\d{2})/)
  if (!m) return iso ?? '—'
  return `${MESES[Number(m[2]) - 1]} - ${m[3]} - ${m[1]}`
}

export default function OpsMaquinaOtif({ maquinaId, filtro }: { maquinaId: number; filtro: FiltroAnalitica }) {
  const q = useQuery({
    queryKey: ['ops-tasa-servicio', filtro.mes, filtro.ytd, maquinaId],
    queryFn: () => fetchOpsTasaServicio({ mes: filtro.mes, ytd: filtro.ytd, maquinaId }),
    staleTime: 60_000,
  })
  const ops = q.data ?? []
  const evaluadas = ops.filter(o => o.cuenta !== false)
  const cumplen = evaluadas.filter(o => o.estado === 'A tiempo').length

  return (
    <div className="bg-slate-50/70 border border-slate-100 rounded-xl p-3 my-1">
      <p className="text-xs text-slate-500 mb-2">
        <span className="font-semibold uppercase tracking-wide">OPK de la máquina</span>
        {ops.length > 0 && (
          <> · {ops.length} OPs · {evaluadas.length} evaluadas · {cumplen} a tiempo ·{' '}
            {evaluadas.length - cumplen} no cumplen · {ops.length - evaluadas.length} no cuentan</>
        )}
      </p>
      {q.isLoading ? <Cargando label="Cargando OPs…" />
        : q.isError ? <EstadoVacio mensaje="No se pudieron cargar las OPs." />
        : ops.length === 0 ? <EstadoVacio mensaje="Sin OPs con pedido en el período." />
        : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-200">
                  <Th>OP</Th>
                  <Th>Pedido / Cliente</Th>
                  <Th>Ítem</Th>
                  <Th align="right">Creada</Th>
                  <Th align="right">Compromiso</Th>
                  <Th align="right">Cumplida (90 %)</Th>
                  <Th align="right">Cantidad</Th>
                  <Th align="right">Cumplido</Th>
                  <Th align="right">%</Th>
                  <Th align="center">OTIF</Th>
                  <Th align="right">Atraso</Th>
                </tr>
              </thead>
              <tbody>
                {ops.map(o => (
                  <tr
                    key={o.op_docto}
                    title={o.cuenta === false ? 'No entra en el OTIF' : undefined}
                    className={`border-b border-slate-100 last:border-0 ${o.cuenta === false ? 'opacity-60' : ''}`}
                  >
                    <td className={`${td} font-mono text-xs`}>{o.op_docto}</td>
                    <td className="py-1.5 px-3 text-slate-600 max-w-[14rem]">
                      <div className="font-mono text-xs truncate" title={o.pedidos ?? undefined}>{o.pedidos ?? '—'}</div>
                      {o.clientes && <div className="text-xs text-slate-400 truncate" title={o.clientes}>{o.clientes}</div>}
                    </td>
                    <td className="py-1.5 px-3 text-slate-700 max-w-[12rem]">
                      <div className="truncate" title={o.item ?? undefined}>{o.item ?? '—'}</div>
                      {o.marca && <div className="text-xs text-slate-400 truncate">{o.marca}</div>}
                    </td>
                    <td className={`${td} text-right tabular-nums text-xs`}>{fechaLegible(o.fecha_creada)}</td>
                    <td className={`${td} text-right tabular-nums text-xs`}>{fechaLegible(o.fecha_prometida)}</td>
                    <td className={`${td} text-right tabular-nums text-xs`}>
                      {o.fecha_completada
                        ? <span title={o.fuente_fecha ? FUENTE_FECHA[o.fuente_fecha] : undefined}>
                            {fechaLegible(o.fecha_completada)}
                            {o.fuente_fecha && o.fuente_fecha !== 'registros' && <span className="text-slate-400">*</span>}
                          </span>
                        : <span className="text-slate-300">—</span>}
                    </td>
                    <td className={`${td} text-right tabular-nums`}>{fmtNum(o.cantidad)}</td>
                    <td className={`${td} text-right tabular-nums`}>{fmtNum(o.cant_consumida)}</td>
                    <td className={`${td} text-right tabular-nums`}>{o.pct_completado.toFixed(0)}%</td>
                    <td className="py-1.5 px-3 text-center"><Estado estado={o.estado} /></td>
                    <td className={`${td} text-right tabular-nums text-xs`}>
                      {o.dias_atraso != null
                        ? <span className={o.estado === 'Tarde' ? 'text-violet-600 font-semibold' : 'text-rose-600 font-semibold'}>+{o.dias_atraso}d</span>
                        : <span className="text-slate-300">—</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      <p className="text-[11px] text-slate-400 mt-2 leading-relaxed">
        Cumple OTIF si lo entregado en Siesa llega al 90 % de la cantidad a más tardar en la fecha comprometida.
        Cuentan: A tiempo, Tarde, Incompleta y Atrasada; no cuentan: En plazo, Anulada y Sin fecha (en gris).
        "Cumplida (90 %)" sale de los registros de producción en formación; con * viene de otra fuente.
      </p>
    </div>
  )
}
