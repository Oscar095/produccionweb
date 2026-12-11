import { useState } from 'react'
import { NavLink, useNavigate } from 'react-router-dom'
import { useAuthStore } from '../store/auth'
import {
  LayoutDashboard, GitBranch,
  Wrench, FileText, LogOut, Users, PackageSearch,
  Menu, X, ChevronUp, ChevronDown, ChevronLeft, ChevronRight, Settings, Bot, BarChart3,
} from 'lucide-react'
import PlanningLogo from './PlanningLogo'
import { useOpsLiveWatcher } from '../hooks/useOpsLive'
import { KOSKI_IA } from '../config/features'

const NAV_TODOS = [
  { to: '/dashboard',      label: 'Dashboard',               Icon: LayoutDashboard, modulo: 'dashboard' },
  { to: '/gantt',          label: 'Gantt',                   Icon: GitBranch,       modulo: 'gantt' },
  { to: '/orders',         label: 'Registros de Producción', Icon: PackageSearch,   modulo: 'ordenes' },
  { to: '/maintenance',    label: 'Mantenimiento',           Icon: Wrench,          modulo: 'mantenimiento' },
  { to: '/planning',       label: 'Planeación',              Icon: PlanningLogo,    modulo: 'planeacion' },
  { to: '/reports',        label: 'Reportes',                Icon: FileText,        modulo: 'reportes' },
  { to: '/indicadores',    label: 'Indicadores',             Icon: BarChart3,       modulo: 'indicadores' },
  { to: '/chat',           label: 'Koski IA',                Icon: Bot,             modulo: 'koski_ia' },
  { to: '/usuarios',       label: 'Usuarios',                Icon: Users,           modulo: 'usuarios' },
  { to: '/configuracion',  label: 'Configuración',           Icon: Settings,        modulo: 'configuracion' },
]

const NAV = NAV_TODOS.filter(({ modulo }) => KOSKI_IA || modulo !== 'koski_ia')

function getInitialBanner(): boolean {
  try {
    return localStorage.getItem('kos-banner-visible') !== '0'
  } catch {
    return true
  }
}

function getInitialSidebarCollapsed(): boolean {
  try {
    return localStorage.getItem('kos-sidebar-collapsed') === '1'
  } catch {
    return false
  }
}

export default function Layout({ children }: { children: React.ReactNode }) {
  const { user, logout } = useAuthStore()
  const navigate = useNavigate()
  const [bannerVisible, setBannerVisible] = useState<boolean>(getInitialBanner)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(getInitialSidebarCollapsed)
  // OPs en línea: refresca Kanban, Gantt, Órdenes, etc. cuando cambian en Siesa.
  useOpsLiveWatcher()

  const handleLogout = () => {
    logout()
    navigate('/login')
  }

  const toggleBanner = () => {
    setBannerVisible(prev => {
      const next = !prev
      try {
        localStorage.setItem('kos-banner-visible', next ? '1' : '0')
      } catch {
        // ignore
      }
      return next
    })
  }

  const toggleSidebar = () => {
    setSidebarCollapsed(prev => {
      const next = !prev
      try {
        localStorage.setItem('kos-sidebar-collapsed', next ? '1' : '0')
      } catch {
        // ignore
      }
      return next
    })
  }

  const handleNavClick = () => {
    setMobileOpen(false)
  }

  const sidebarContent = (
    <aside className="w-56 bg-blue-900 text-white flex flex-col h-full">
      {/* Banner + toggle */}
      <div className="border-b border-blue-800">
        {bannerVisible && (
          <div className="px-5 pt-6 pb-3">
            <div className="flex items-center gap-2 mb-2">
              <img src="/logo.png" alt="KOS Logo" className="h-14 w-auto object-contain" />
            </div>
            <p className="text-xs text-blue-300 mt-0.5">Planeación de Producción</p>
          </div>
        )}
        <button
          onClick={toggleBanner}
          className="w-full flex items-center justify-center py-1.5 text-blue-400 hover:text-white hover:bg-blue-800 transition"
          aria-label={bannerVisible ? 'Ocultar banner' : 'Mostrar banner'}
        >
          {bannerVisible
            ? <ChevronUp size={14} />
            : <ChevronDown size={14} />
          }
        </button>
      </div>

      {/* Navigation */}
      <nav className="flex-1 px-3 py-4 space-y-1 overflow-y-auto">
        {NAV.filter(({ modulo }) => user?.permisos?.[modulo]?.ver ?? false).map(({ to, label, Icon }) => (
          <NavLink
            key={to}
            to={to}
            onClick={handleNavClick}
            className={({ isActive }) =>
              `flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition
              ${isActive
                ? 'bg-blue-700 text-white'
                : 'text-blue-200 hover:bg-blue-800 hover:text-white'
              }`
            }
          >
            <Icon size={18} />
            {label}
          </NavLink>
        ))}
      </nav>

      {/* Footer */}
      <div className="px-5 py-4 border-t border-blue-800 shrink-0">
        <p className="text-xs text-blue-300 truncate">{user?.nombre}</p>
        <p className="text-xs text-blue-400 capitalize">{user?.rol}</p>
        <button
          onClick={handleLogout}
          className="mt-3 flex items-center gap-2 text-xs text-blue-300 hover:text-white transition"
        >
          <LogOut size={14} /> Cerrar sesión
        </button>
      </div>
    </aside>
  )

  return (
    <div className="flex h-screen overflow-hidden">
      {/* Desktop sidebar — always visible on md+ unless collapsed */}
      {!sidebarCollapsed && (
        <div className="hidden md:flex shrink-0 relative">
          {sidebarContent}
          <button
            onClick={toggleSidebar}
            className="hidden md:flex absolute top-3 -right-3 z-30 items-center justify-center w-6 h-6 rounded-full bg-blue-900 text-white border border-blue-700 hover:bg-blue-800 shadow transition"
            aria-label="Ocultar panel lateral"
            title="Ocultar panel lateral"
          >
            <ChevronLeft size={14} />
          </button>
        </div>
      )}

      {/* Floating expand button when collapsed (desktop only) */}
      {sidebarCollapsed && (
        <button
          onClick={toggleSidebar}
          className="hidden md:flex fixed top-3 left-3 z-30 items-center justify-center w-8 h-8 rounded-lg bg-blue-900 text-white hover:bg-blue-800 shadow-lg transition"
          aria-label="Mostrar panel lateral"
          title="Mostrar panel lateral"
        >
          <ChevronRight size={18} />
        </button>
      )}

      {/* Mobile overlay drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex md:hidden">
          {/* Backdrop */}
          <div
            className="fixed inset-0 bg-black/50"
            onClick={() => setMobileOpen(false)}
            aria-hidden="true"
          />
          {/* Drawer */}
          <div className="relative z-50 flex">
            {sidebarContent}
          </div>
        </div>
      )}

      {/* Right side: mobile top-bar + main content */}
      <div className="flex flex-col flex-1 min-w-0 overflow-hidden">
        {/* Mobile top-bar — only visible below md */}
        <header className="flex md:hidden items-center justify-between px-4 py-3 bg-blue-900 text-white shrink-0">
          <div className="flex items-center gap-2">
            <div className="text-blue-200">
              <PlanningLogo size={18} />
            </div>
            <span className="text-sm font-bold">Planeación KOS</span>
          </div>
          <button
            onClick={() => setMobileOpen(prev => !prev)}
            className="p-1.5 rounded-lg hover:bg-blue-800 transition"
            aria-label="Abrir menú"
          >
            {mobileOpen ? <X size={20} /> : <Menu size={20} />}
          </button>
        </header>

        {/* Page content */}
        <main className="flex-1 overflow-auto bg-gray-50">
          {children}
        </main>
      </div>
    </div>
  )
}
