import { Navigate, Route, Routes, useParams } from 'react-router-dom'
import Layout from './components/Layout'
import Dashboard from './pages/Dashboard'
import ProjectsPage from './pages/ProjectsPage'
import TestPage from './pages/TestPage'
import RunDetailPage from './pages/RunDetailPage'
import HistoryPage from './pages/HistoryPage'
import BatchesPage from './pages/BatchesPage'
import BatchDetailPage from './pages/BatchDetailPage'

/** 旧路由 /projects/:id 重定向到新形态 /projects?project=:id */
function ProjectRedirect() {
  const { projectId } = useParams()
  return <Navigate to={`/projects?project=${projectId}`} replace />
}

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<ProjectsPage />} />
        <Route path="/dashboard" element={<Dashboard />} />
        <Route path="/batches" element={<BatchesPage />} />
        <Route path="/batches/:batchId" element={<BatchDetailPage />} />
        <Route path="/runs" element={<HistoryPage />} />
        <Route path="/runs/:runId" element={<RunDetailPage />} />
        <Route path="/projects" element={<ProjectsPage />} />
        <Route path="/projects/:projectId/tests/:testId" element={<TestPage />} />
        <Route path="/projects/:projectId" element={<ProjectRedirect />} />
        <Route path="*" element={<ProjectsPage />} />
      </Route>
    </Routes>
  )
}
