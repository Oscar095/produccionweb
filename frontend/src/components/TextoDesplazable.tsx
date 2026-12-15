import { useEffect, useRef, type ReactNode } from 'react'

// Texto de una sola línea que, si no cabe, se desplaza solo de lado a lado: lento y con
// una pausa en cada extremo, para leerlo completo sin cortarlo ni cambiar el alto de la fila.
// Si cabe, se queda quieto.
const VELOCIDAD_PX_S = 25
const PAUSA_MS = 1800

export default function TextoDesplazable({ children, className = '', title }: {
  children: ReactNode
  className?: string
  title?: string
}) {
  const cajaRef = useRef<HTMLDivElement>(null)
  const textoRef = useRef<HTMLSpanElement>(null)

  useEffect(() => {
    const caja = cajaRef.current
    const texto = textoRef.current
    if (!caja || !texto) return
    const sinMovimiento = window.matchMedia('(prefers-reduced-motion: reduce)')
    let anim: Animation | null = null
    let distanciaActual = -1

    // offsetWidth/clientWidth no cambian con el transform, así que medir no reinicia la animación.
    const preparar = () => {
      const distancia = Math.ceil(texto.offsetWidth - caja.clientWidth)
      if (distancia === distanciaActual) return
      distanciaActual = distancia
      anim?.cancel()
      anim = null
      if (distancia <= 1 || sinMovimiento.matches) return

      const mover = (distancia / VELOCIDAD_PX_S) * 1000
      const total = mover + PAUSA_MS
      // Media pausa al inicio y al final de cada pasada; con 'alternate' se juntan y dan PAUSA_MS en cada extremo.
      const borde = PAUSA_MS / 2 / total
      const fin = `translateX(-${distancia}px)`
      anim = texto.animate(
        [
          { transform: 'translateX(0)', offset: 0 },
          { transform: 'translateX(0)', offset: borde, easing: 'ease-in-out' },
          { transform: fin, offset: 1 - borde },
          { transform: fin, offset: 1 },
        ],
        { duration: total, delay: PAUSA_MS / 2, iterations: Infinity, direction: 'alternate' },
      )
    }

    preparar()
    const observador = new ResizeObserver(preparar)
    observador.observe(caja)
    observador.observe(texto)
    return () => {
      observador.disconnect()
      anim?.cancel()
    }
  }, [])

  return (
    <div ref={cajaRef} title={title} className={`overflow-hidden whitespace-nowrap ${className}`}>
      <span ref={textoRef} className="inline-block">{children}</span>
    </div>
  )
}
