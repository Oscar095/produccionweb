import type { KpiKey } from '../../api/indicadores'

/** Nombre y definición de cada indicador tal como se muestra en Indicadores. */
export const INFO_KPI: Record<KpiKey, { label: string; descripcion: string }> = {
  oee: {
    label: 'OEE',
    descripcion: 'Disponibilidad × Eficiencia × Calidad: qué parte del tiempo disponible se convirtió en producto bueno a la velocidad nominal.',
  },
  disponibilidad: {
    label: 'Disponibilidad',
    descripcion: 'Horas de los días trabajados menos las paradas de mantenimiento, sobre esas mismas horas.',
  },
  eficiencia: {
    label: 'Eficiencia',
    descripcion: 'Producción real (buenas + clase B + desecho) sobre capacidad nominal × horas operativas.',
  },
  calidad: {
    label: 'Calidad',
    descripcion: 'Buenas / (buenas + clase B + desecho), todo en unidades.',
  },
  tasa_servicio: {
    label: 'OTIF',
    descripcion: 'OPs de producto terminado con pedido (PK) que llegaron al 90 % de la cantidad a más tardar en su fecha comprometida, sobre las OPs evaluadas.',
  },
}

export const KPIS_OEE: KpiKey[] = ['oee', 'disponibilidad', 'eficiencia', 'calidad']
