/**
 * Elegir varias máquinas para acotar una vista (p. ej. comparar operarios en
 * un grupo de máquinas). Sin ninguna marcada = todas. Los cambios se aplican al
 * cerrar el panel (botón Aplicar o clic afuera); Escape descarta.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { ChevronDown, Cpu, Search, X } from 'lucide-react'

export interface OpcionMaquina {
  id: number
  nombre: string
  detalle?: string
}

const porNombre = (a: OpcionMaquina, b: OpcionMaquina) =>
  a.nombre.localeCompare(b.nombre, 'es', { numeric: true, sensitivity: 'base' })

export default function SelectorMaquinas({ opciones, seleccion, onChange, cargando }: {
  opciones: OpcionMaquina[]
  seleccion: OpcionMaquina[]
  onChange: (maquinas: OpcionMaquina[]) => void
  cargando?: boolean
}) {
  const [abierto, setAbierto] = useState(false)
  const [borrador, setBorrador] = useState<Map<number, OpcionMaquina>>(new Map())
  const [busqueda, setBusqueda] = useState('')
  const ref = useRef<HTMLDivElement>(null)

  // Las elegidas que no tienen producción en el período siguen en la lista.
  const lista = useMemo(() => {
    const ids = new Set(opciones.map(o => o.id))
    const fuera = seleccion
      .filter(s => !ids.has(s.id))
      .map(s => ({ ...s, detalle: 'sin producción en el período' }))
    return [...opciones, ...fuera].sort(porNombre)
  }, [opciones, seleccion])

  const q = busqueda.trim().toLowerCase()
  const visibles = q ? lista.filter(o => o.nombre.toLowerCase().includes(q)) : lista

  const abrir = () => {
    setBorrador(new Map(seleccion.map(s => [s.id, s])))
    setBusqueda('')
    setAbierto(true)
  }

  useEffect(() => {
    if (!abierto) return
    const aplicar = () => {
      const nuevo = [...borrador.values()].sort(porNombre)
      const igual = nuevo.length === seleccion.length && nuevo.every(n => seleccion.some(s => s.id === n.id))
      if (!igual) onChange(nuevo)
      setAbierto(false)
    }
    const clic = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) aplicar()
    }
    const tecla = (e: KeyboardEvent) => { if (e.key === 'Escape') setAbierto(false) }
    document.addEventListener('mousedown', clic)
    document.addEventListener('keydown', tecla)
    return () => {
      document.removeEventListener('mousedown', clic)
      document.removeEventListener('keydown', tecla)
    }
  }, [abierto, borrador, seleccion, onChange])

  const alternar = (o: OpcionMaquina) => setBorrador(prev => {
    const m = new Map(prev)
    if (m.has(o.id)) m.delete(o.id)
    else m.set(o.id, { id: o.id, nombre: o.nombre })
    return m
  })

  const aplicarYCerrar = () => {
    onChange([...borrador.values()].sort(porNombre))
    setAbierto(false)
  }

  const etiqueta = seleccion.length === 0 ? 'Todas las máquinas'
    : seleccion.length <= 2 ? seleccion.map(s => s.nombre).join(', ')
    : `${seleccion.length} máquinas`

  return (
    <div ref={ref} className="relative inline-flex items-center">
      <button
        type="button"
        onClick={() => (abierto ? aplicarYCerrar() : abrir())}
        aria-expanded={abierto}
        aria-haspopup="dialog"
        className={`inline-flex items-center gap-2 pl-3 pr-2 py-1.5 text-xs font-medium rounded-lg border transition-colors max-w-[18rem] ${
          seleccion.length > 0
            ? 'border-blue-300 bg-blue-50 text-blue-700'
            : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
        }`}
        title={seleccion.length > 0 ? seleccion.map(s => s.nombre).join(', ') : 'Elegir máquinas'}
      >
        <Cpu size={14} className="flex-shrink-0" />
        <span className="truncate">{etiqueta}</span>
        <ChevronDown size={14} className={`flex-shrink-0 transition-transform ${abierto ? 'rotate-180' : ''}`} />
      </button>
      {seleccion.length > 0 && !abierto && (
        <button
          type="button"
          onClick={() => onChange([])}
          className="ml-1 p-1 rounded-md text-slate-400 hover:text-slate-600 hover:bg-slate-100"
          title="Quitar el filtro de máquinas"
          aria-label="Quitar el filtro de máquinas"
        >
          <X size={14} />
        </button>
      )}

      {abierto && (
        <div
          role="dialog"
          aria-label="Elegir máquinas"
          className="absolute right-0 top-full mt-1 z-30 w-80 bg-white rounded-xl border border-slate-200 shadow-lg"
        >
          <div className="p-2 border-b border-slate-100">
            <div className="flex items-center gap-2 px-2 py-1.5 rounded-lg bg-slate-50 border border-slate-100">
              <Search size={14} className="text-slate-400" />
              <input
                autoFocus
                value={busqueda}
                onChange={e => setBusqueda(e.target.value)}
                placeholder="Buscar máquina…"
                className="flex-1 bg-transparent text-sm outline-none text-slate-700 placeholder:text-slate-400"
              />
            </div>
            <div className="flex items-center justify-between mt-2 px-1 text-xs">
              <button
                type="button"
                onClick={() => setBorrador(prev => {
                  const m = new Map(prev)
                  visibles.forEach(o => m.set(o.id, { id: o.id, nombre: o.nombre }))
                  return m
                })}
                className="text-blue-600 hover:underline"
              >
                Marcar {q ? 'las encontradas' : 'todas'}
              </button>
              <button type="button" onClick={() => setBorrador(new Map())} className="text-slate-500 hover:underline">
                Limpiar
              </button>
            </div>
          </div>
          <ul className="max-h-72 overflow-y-auto py-1">
            {cargando && lista.length === 0 && <li className="px-3 py-3 text-xs text-slate-400">Cargando máquinas…</li>}
            {!cargando && visibles.length === 0 && <li className="px-3 py-3 text-xs text-slate-400">Ninguna máquina coincide.</li>}
            {visibles.map(o => (
              <li key={o.id}>
                <label className="flex items-center gap-2 px-3 py-1.5 text-sm cursor-pointer hover:bg-slate-50">
                  <input
                    type="checkbox"
                    checked={borrador.has(o.id)}
                    onChange={() => alternar(o)}
                    className="rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                  />
                  <span className="flex-1 truncate text-slate-700">{o.nombre}</span>
                  {o.detalle && <span className="text-xs text-slate-400 tabular-nums whitespace-nowrap">{o.detalle}</span>}
                </label>
              </li>
            ))}
          </ul>
          <div className="flex items-center justify-between gap-2 p-2 border-t border-slate-100">
            <span className="text-xs text-slate-400">
              {borrador.size === 0 ? 'Sin marcar = todas' : `${borrador.size} marcada${borrador.size === 1 ? '' : 's'}`}
            </span>
            <button
              type="button"
              onClick={aplicarYCerrar}
              className="px-3 py-1.5 text-xs font-semibold rounded-lg bg-slate-700 text-white hover:bg-slate-800"
            >
              Aplicar
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
