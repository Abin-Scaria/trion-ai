import { ArrowUpRight, CalendarClock } from 'lucide-react'
import { lazy, Suspense } from 'react'
import { Link } from 'react-router'
import type { HistoryMinutes } from '../api/telemetry'
import { Metrics } from '../components/Metrics'
import { ProcessTable } from '../components/ProcessTable'
import type { Telemetry } from '../hooks/useTelemetry'

const History = lazy(() => import('../components/History'))

function PageHeading({ title, description }: { title: string; description: string }) {
  return <div className="page-heading"><h1>{title}</h1><p>{description}</p></div>
}

type HistoryProps = {
  telemetry: Telemetry
  minutes: HistoryMinutes
  setMinutes: (value: HistoryMinutes) => void
}

function HistorySection({ telemetry, minutes, setMinutes }: HistoryProps) {
  return (
    <Suspense fallback={<p className="reading-state loading" role="status">Loading performance charts…</p>}>
      <History history={telemetry.history} minutes={minutes} setMinutes={setMinutes} />
    </Suspense>
  )
}

export function OverviewPage({ telemetry, minutes, setMinutes }: HistoryProps) {
  return (
    <>
      <PageHeading title="Overview" description="Windows workstation telemetry and recent resource activity." />
      <Metrics telemetry={telemetry} />
      <HistorySection telemetry={telemetry} minutes={minutes} setMinutes={setMinutes} />
      <ProcessTable telemetry={telemetry} preview />
      <Link to="/processes" className="text-link">View all measured top processes <ArrowUpRight aria-hidden="true" size={16} /></Link>
    </>
  )
}

export function PerformancePage({ telemetry, minutes, setMinutes }: HistoryProps) {
  return (
    <>
      <PageHeading title="Performance" description="Current host utilization and recent CPU, memory and network history." />
      <Metrics telemetry={telemetry} />
      <HistorySection telemetry={telemetry} minutes={minutes} setMinutes={setMinutes} />
    </>
  )
}

export function ProcessesPage({ telemetry }: { telemetry: Telemetry }) {
  return (
    <>
      <PageHeading title="Processes" description="Up to ten processes from the latest Windows sample, ranked by CPU and resident memory." />
      <ProcessTable telemetry={telemetry} />
    </>
  )
}

export function UpcomingPage({ title }: { title: string }) {
  return (
    <>
      <PageHeading title={title} description="Upcoming feature" />
      <div className="panel upcoming-panel">
        <CalendarClock aria-hidden="true" />
        <p>{title} is planned for a later release.</p>
        <Link to="/" className="text-link">Return to overview <ArrowUpRight aria-hidden="true" size={16} /></Link>
      </div>
    </>
  )
}

export function NotFoundPage() {
  return (
    <>
      <PageHeading title="Page not found" description="This dashboard route is unavailable." />
      <Link to="/" className="text-link">Return to overview <ArrowUpRight aria-hidden="true" size={16} /></Link>
    </>
  )
}
