import { lazy, Suspense } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import Layout from './components/Layout'

const Dashboard = lazy(() => import('./pages/Dashboard'))
const ProjectsPage = lazy(() => import('./pages/ProjectsPage'))
const ProjectDetailPage = lazy(() => import('./pages/ProjectDetailPage'))
const TestPage = lazy(() => import('./pages/TestPage'))
const RunCenterPage = lazy(() => import('./pages/RunCenterPage'))
const RunTaskPage = lazy(() => import('./pages/RunTaskPage'))
const RunDetailPage = lazy(() => import('./pages/RunDetailPage'))
const SettingsPage = lazy(() => import('./pages/SettingsPage'))

function Loading() {
  return <div className="panel loading-panel">加载中…</div>
}

export default function App() {
  return (
    <Suspense fallback={<Loading />}>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Navigate to="/dashboard" replace />} />
          <Route path="dashboard" element={<Dashboard />} />
          <Route path="projects" element={<ProjectsPage />} />
          <Route path="projects/:projectId" element={<ProjectDetailPage />} />
          <Route path="projects/:projectId/tests/:testId" element={<TestPage />} />
          <Route path="projects/:projectId/tests/:testId/runs/:runId" element={<RunDetailPage context="project" />} />
          <Route path="projects/:projectId/tasks/:taskRef" element={<RunTaskPage context="project" />} />
          <Route path="projects/:projectId/tasks/:taskRef/runs/:runId" element={<RunDetailPage context="project" />} />
          <Route path="run-center" element={<RunCenterPage />} />
          <Route path="run-center/:taskRef" element={<RunTaskPage context="center" />} />
          <Route path="run-center/:taskRef/runs/:runId" element={<RunDetailPage context="center" />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="runs/:runId" element={<RunDetailPage context="center" />} />
          <Route path="batches/:taskRef" element={<RunTaskPage context="center" />} />
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Route>
      </Routes>
    </Suspense>
  )
}
