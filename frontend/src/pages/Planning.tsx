import { Layers } from 'lucide-react'
import OpsLiveBadge from '../components/OpsLiveBadge'
import KanbanMaquinas from '../components/KanbanMaquinas'

// Planeación = Kanban por Máquina. El Kanban por Ruta, la Proyección de Entregas y el
// Cierre Masivo se quitaron de la interfaz (diciembre 2026); sus endpoints siguen en el backend.
export default function Planning() {
  return (
    <div className="min-h-screen bg-slate-50">
      <div className="bg-gradient-to-br from-slate-800 via-blue-900 to-blue-800 px-6 pt-6 pb-10">
        <div className="max-w-full mx-auto">
          <div className="flex items-start justify-between flex-wrap gap-4 mb-6">
            <div>
              <div className="flex items-center gap-2 mb-1">
                <Layers size={20} className="text-blue-300" />
                <span className="text-blue-300 text-sm font-medium uppercase tracking-widest">Planeación</span>
              </div>
              <h1 className="text-3xl font-bold text-white">Kanban por Máquina</h1>
            </div>

            <OpsLiveBadge />
          </div>
        </div>
      </div>

      <div className="px-6 -mt-5 pb-10 max-w-full mx-auto space-y-6">
        <KanbanMaquinas />
      </div>
    </div>
  )
}
