import { ListChecks, User, Wrench } from 'lucide-react'
import { fmtDuracion, nombrePropio, type Ticket } from './comun'

/**
 * Lo esencial de un ticket para una tarjeta: motivo, descripción, quién lo reportó, mecánico
 * y la última actividad de la bitácora (quién, hace cuánto y qué hizo).
 */
export default function ResumenTicket({ t }: { t: Ticket }) {
  const activa = t.row_estado === 1
  const u = t.ultima_bitacora
  const reporto = nombrePropio(t.operario_nombre)
  const mecanico = nombrePropio(t.mecanico_nombre)
  const total = t.bitacora_total ?? 0

  return (
    <div className="min-w-0 space-y-1">
      {t.motivo && (
        <p className="text-xs text-slate-600">
          <span className="font-semibold text-slate-500">Motivo:</span> {t.motivo}
        </p>
      )}
      {t.descripcion_problema && (
        <p className="text-sm text-slate-700 line-clamp-2" title={t.descripcion_problema}>
          {t.descripcion_problema}
        </p>
      )}
      {(reporto || mecanico) && (
        <p className="text-xs text-slate-500 flex flex-wrap items-center gap-x-3 gap-y-0.5">
          {reporto && (
            <span className="inline-flex items-center gap-1 min-w-0">
              <User size={11} className="shrink-0" /> Reportó: <b className="font-semibold text-slate-600 truncate">{reporto}</b>
            </span>
          )}
          {mecanico && (
            <span className="inline-flex items-center gap-1 min-w-0">
              <Wrench size={11} className="shrink-0" /> Mecánico: <b className="font-semibold text-slate-600 truncate">{mecanico}</b>
            </span>
          )}
        </p>
      )}
      {u ? (
        <div className="text-xs rounded-lg bg-blue-50/70 border border-blue-100 px-2.5 py-1.5 mt-1.5">
          <span className="inline-flex items-center gap-1 font-semibold text-blue-800">
            <ListChecks size={11} className="shrink-0" />
            {nombrePropio(u.mecanico_nombre) || 'Bitácora'}
          </span>
          <span className="text-blue-700/70"> · hace {fmtDuracion(u.fecha)}</span>
          {u.Tipo && <span className="text-blue-700/70"> · {u.Tipo}</span>}
          {total > 1 && <span className="text-blue-700/70"> · {total} entradas</span>}
          <span className="block mt-0.5 text-slate-700 line-clamp-2">{u.bitacora}</span>
        </div>
      ) : activa && (
        <p className="text-xs text-amber-700 font-medium mt-1">Sin atención registrada en la bitácora</p>
      )}
    </div>
  )
}
