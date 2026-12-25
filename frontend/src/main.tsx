import { StrictMode, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Route, Routes, useLocation } from 'react-router'
import '@fontsource-variable/inter/wght.css'
import '@fontsource-variable/jetbrains-mono/wght.css'
import type { HistoryMinutes } from './api/telemetry'
import { DashboardLayout } from './components/DashboardLayout'
import { NativeExperience } from './components/NativeExperience'
import { useTelemetry } from './hooks/useTelemetry'
import { NotFoundPage, OverviewPage, PerformancePage, ProcessesPage } from './pages/DashboardPages'
import { IntelligencePage } from './pages/IntelligencePage'
import { PredictionsPage } from './pages/PredictionsPage'
import { AssistantPage } from './pages/AssistantPage'
import { LivePage } from './pages/LivePage'
import { MemoryPage } from './pages/MemoryPage'
import { SettingsPage } from './pages/SettingsPage'
import { ApiManagerPage } from './pages/ApiManagerPage'
import './styles.css'

function App() {
  const [minutes, setMinutes] = useState<HistoryMinutes>(15)
  const { pathname } = useLocation()
  const activePage = pathname.toLowerCase().replace(/\/+$/, '') || '/'
  const telemetry = useTelemetry(minutes, activePage === '/' || activePage === '/performance',
    activePage === '/' || activePage === '/processes')
  const history = { telemetry, minutes, setMinutes }

  return (
    <Routes>
      <Route element={<DashboardLayout telemetry={telemetry} />}>
        <Route index element={<OverviewPage {...history} />} />
        <Route path="performance" element={<PerformancePage {...history} />} />
        <Route path="processes" element={<ProcessesPage telemetry={telemetry} />} />
        <Route path="intelligence" element={<IntelligencePage />} />
        <Route path="predictions" element={<PredictionsPage />} />
        <Route path="assistant" element={<AssistantPage telemetry={telemetry} />} />
        <Route path="live" element={<LivePage />} />
        <Route path="memory" element={<MemoryPage />} />
        <Route path="api-manager" element={<ApiManagerPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  )
}

createRoot(document.getElementById('root')!).render(
  <StrictMode><BrowserRouter><NativeExperience><App /></NativeExperience></BrowserRouter></StrictMode>,
)
