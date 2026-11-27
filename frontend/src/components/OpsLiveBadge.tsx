import { useEffect, useState } from 'react'
import { RefreshCw } from 'lucide-react'
import { useOpsLiveEstado, useSyncOpsLive } from '../hooks/useOpsLive'

function fmtEdad(seg: number): string {
  if (seg < 60) return `${Math.max(0, Math.round(seg))} s`
  if (seg < 3600) return `${Math.round(seg / 60)} min`
  return `${Math.round(seg / 3600)} h`
}

/**
 * Indicador "En línea con Siesa · hace X" + botón para sincronizar ya.
 * `tono="oscuro"` para los encabezados con degradado; `"claro"` sobre tarjetas blancas.
 */
export default function OpsLiveBadge({ tono = 'oscuro' }: { tono?: 'oscuro' | 'claro' }) {
  const { data, dataUpdatedAt } = useOpsLiveEstado()
  const sync = useSyncOpsLive()
  const [, setTick] = useState(0)

  useEffect(() => {
    const id = setInterval(() => setTick(t => t + 1), 5000)
    return () => clearInterval(id)
  }, [])

  const edad = data?.segundos_desde_sync_ok != null
    ? data.segundos_desde_sync_ok + (Date.now() - dataUpdatedAt) / 1000
    : null
  const intervalo = data?.intervalo_seg ?? 60

  let punto = 'bg-slate-400'
  let texto = 'Conectando con Siesa…'
  if (data) {
    if (edad == null) {
      punto = 'bg-rose-500'
      texto = 'Sin sincronizar con Siesa'
    } else if (data.ok === false) {
      punto = 'bg-amber-400'
      texto = `Siesa sin respuesta · datos de hace ${fmtEdad(edad)}`
    } else if (edad > intervalo * 3) {
      punto = 'bg-amber-400'
      texto = `Actualizado hace ${fmtEdad(edad)}`
    } else {
      punto = 'bg-emerald-400'
      texto = `En línea con Siesa · hace ${fmtEdad(edad)}`
    }
  }
  if (sync.isPending) texto = 'Sincronizando con Siesa…'

  const titulo = [
    data?.error ? `Último error: ${data.error}` : null,
    data?.ops != null ? `${data.ops} OPs` : null,
    `Se sincroniza sola cada ${intervalo} s mientras la app está abierta.`,
  ].filter(Boolean).join('\n')

  const pill = tono === 'oscuro'
    ? 'bg-white/10 border-white/20 text-white'
    : 'bg-slate-50 border-slate-200 text-slate-600'
  return (
    <div className="flex items-center gap-2">
      <span
        title={titulo}
        className={`inline-flex items-center gap-2 px-3 py-2 rounded-xl border text-xs font-medium backdrop-blur-sm ${pill}`}
      >
        <span className="relative flex h-2.5 w-2.5">
          {punto === 'bg-emerald-400' && !sync.isPending && (
            <span className={`absolute inline-flex h-full w-full rounded-full opacity-60 animate-ping ${punto}`} />
          )}
          <span className={`relative inline-flex h-2.5 w-2.5 rounded-full ${punto}`} />
        </span>
        {texto}
      </span>
      <button
        onClick={() => sync.mutate()}
        disabled={sync.isPending}
        title="Traer ya el estado de las OPs desde Siesa"
        className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-medium transition-all shadow-sm disabled:opacity-70 disabled:cursor-wait bg-emerald-500 hover:bg-emerald-600 text-white"
      >
        <RefreshCw size={15} className={sync.isPending ? 'animate-spin' : ''} />
        {sync.isPending ? 'Actualizando…' : 'Actualizar'}
      </button>
      {sync.isError && (
        <span className="text-xs text-rose-300">No se pudo sincronizar</span>
      )}
    </div>
  )
}
