import {
  Activity, AudioLines, BrainCircuit, ChevronLeft, ChevronRight, Gauge, HardDrive,
  KeyRound, LayoutDashboard, ListTree, Menu, Settings, TrendingUp,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router'
import type { Telemetry } from '../hooks/useTelemetry'
import { CollectorNote, Connection } from './Status'

export const pages = [
  { path: '/', title: 'Overview', icon: LayoutDashboard },
  { path: '/performance', title: 'Performance', icon: Gauge },
  { path: '/processes', title: 'Processes', icon: ListTree },
  { path: '/intelligence', title: 'Intelligence', icon: BrainCircuit },
  { path: '/predictions', title: 'Predictions', icon: TrendingUp },
  { path: '/assistant', title: 'AI Assistant', icon: AudioLines },
  { path: '/memory', title: 'System Memory', icon: HardDrive },
  { path: '/api-manager', title: 'API Manager', icon: KeyRound },
  { path: '/settings', title: 'Settings', icon: Settings },
]

export function DashboardLayout({ telemetry }: { telemetry: Telemetry }) {
  const [compact, setCompact] = useState(false)
  const [open, setOpen] = useState(false)
  const { pathname } = useLocation()
  const main = useRef<HTMLElement>(null)
  const previousPath = useRef(pathname)
  const mobileButton = useRef<HTMLButtonElement>(null)
  const routePath = pathname.replace(/\/+$/, '') || '/'
  const pageTitle = routePath === '/live' ? 'TRION Live' :
    pages.find(item => item.path === routePath)?.title ?? 'Page not found'

  useEffect(() => {
    document.title = pageTitle + ' | TRION AI'
    if (previousPath.current !== pathname) {
      previousPath.current = pathname
      main.current?.focus()
      window.scrollTo(0, 0)
    }
  }, [pageTitle, pathname])

  return (
    <div className={'dashboard-shell' + (compact ? ' compact' : '')}>
      <a className="skip-link" href="#main-content">Skip to content</a>
      <aside className={'sidebar' + (open ? ' sidebar-open' : '')} id="dashboard-sidebar"
        onKeyDown={event => {
          if (event.key === 'Escape' && open) {
            setOpen(false)
            mobileButton.current?.focus()
          }
        }}>
        <div className="sidebar-brand">
          <div className="brand-mark" aria-hidden="true"><Activity /></div>
          <div className="sidebar-copy"><strong>TRION <span>AI</span></strong><p>Monitor. Learn. Predict. Resolve.</p></div>
        </div>
        <nav className="nav-links" aria-label="Main navigation">
          {pages.map(({ path, title, icon: Icon }) => (
            <NavLink end key={path} to={path} title={title} onClick={() => {
              setOpen(false)
              if (path === pathname && open) main.current?.focus()
            }}>
              <Icon aria-hidden="true" size={18} />
              <span className="nav-text">{title}</span>
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-end">
          <button type="button" className="collapse-button" aria-label={compact ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-controls="dashboard-sidebar" aria-expanded={!compact} onClick={() => setCompact(!compact)}>
            {compact ? <ChevronRight aria-hidden="true" /> : <ChevronLeft aria-hidden="true" />}
            <span className="sidebar-copy">Collapse sidebar</span>
          </button>
        </div>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <div className="topbar-title">
            <button ref={mobileButton} type="button" className="mobile-menu" aria-label={open ? 'Close navigation' : 'Open navigation'}
              aria-controls="dashboard-sidebar" aria-expanded={open} onClick={() => {
                setOpen(!open)
                if (!open) requestAnimationFrame(() => {
                  document.querySelector<HTMLElement>('#dashboard-sidebar [aria-current="page"]')?.focus()
                })
              }}><Menu aria-hidden="true" /></button>
            <span className="mobile-brand">TRION <span>AI</span></span>
            <span className="topbar-context"><span>Local workstation</span><ChevronRight aria-hidden="true" />{pageTitle}</span>
          </div>
          <div role="status"><Connection health={telemetry.health} /></div>
        </header>
        <main id="main-content" tabIndex={-1} ref={main} className="main-content">
          <CollectorNote health={telemetry.health} />
          <Outlet />
        </main>
      </div>
    </div>
  )
}
