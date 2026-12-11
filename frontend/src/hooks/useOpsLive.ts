import { useEffect, useRef } from 'react'
import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { getOpsLiveEstado, syncOpsLive, type OpsLiveEstado } from '../api/production'

export const OPS_LIVE_KEY = ['ops-live-estado'] as const

/** Consultas que muestran datos de OPs y deben refrescarse cuando cambian en Siesa. */
const CONSULTAS_DE_OPS = [
  'orders', 'kanban', 'kanban-maquinas', 'timeline', 'gantt', 'gantt-capacidades', 'ops-abiertas', 'kpis',
  'cierre-auto',
]

export function invalidarConsultasDeOps(qc: QueryClient) {
  for (const key of CONSULTAS_DE_OPS) qc.invalidateQueries({ queryKey: [key] })
}

/**
 * Estado de la sincronización de OPs con Siesa. El backend sincroniza solo cada
 * minuto; aquí se consulta el estado y, cuando cambia la versión (`ultimo_cambio`),
 * se refrescan las pantallas que muestran OPs. Montado una vez en el Layout.
 */
export function useOpsLiveWatcher() {
  const qc = useQueryClient()
  const { data } = useOpsLiveEstado()
  const version = useRef<string | null | undefined>(undefined)

  useEffect(() => {
    if (!data) return
    if (version.current !== undefined && version.current !== data.ultimo_cambio) {
      invalidarConsultasDeOps(qc)
    }
    version.current = data.ultimo_cambio
  }, [data, qc])
}

export function useOpsLiveEstado() {
  return useQuery<OpsLiveEstado>({
    queryKey: OPS_LIVE_KEY,
    queryFn: getOpsLiveEstado,
    refetchInterval: 20_000,
    refetchIntervalInBackground: false,
    staleTime: 10_000,
  })
}

/** "Actualizar ahora": sincroniza con Siesa y refresca las pantallas de OPs. */
export function useSyncOpsLive() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: syncOpsLive,
    onSuccess: (estado) => {
      qc.setQueryData(OPS_LIVE_KEY, estado)
      invalidarConsultasDeOps(qc)
    },
  })
}
