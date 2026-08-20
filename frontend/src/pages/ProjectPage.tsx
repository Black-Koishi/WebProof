import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api, ProjectOverview } from '../api'
import TestCaseForm from '../components/TestCaseForm'
import StatusBadge from '../components/StatusBadge'

export default function ProjectPage() {
  const navigate = useNavigate()
  const { projectId } = useParams()
  const pid = Number(projectId)
  const [project, setProject] = useState<ProjectOverview | null>(null)
  const [error, setError] = useState('')
  const [showForm, setShowForm] = useState(false)

  const refresh = () => {
    api.getProjectOverview(pid).then(setProject).catch((e) => setError(String(e)))
  }

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, 3000)
    return () => clearInterval(timer)
  }, [pid])

  if (!project) return <div className="card muted">加载中…</div>

  return (
    <div>
      <div className="page-head">
        <button className="secondary" onClick={() => navigate('/projects')}>← 项目</button>
        <h1 style={{ margin: 0 }}>{project.name}</h1>
        <span className="muted mono" style={{ fontSize: 12 }}>{project.base_url}</span>
        <div className="grow" />
        <span className="muted" style={{ fontSize: 13 }}>
          通过 {project.runs_passed} / {project.runs_total}
        </span>
        {!showForm && <button onClick={() => setShowForm(true)}>+ New Test</button>}
      </div>

      {error && <div className="card" style={{ color: 'var(--red)' }}>{error}</div>}

      {showForm && (
        <TestCaseForm
          projectId={pid}
          onCancel={() => setShowForm(false)}
          onCreated={(tcId) => {
            setShowForm(false)
            setError('')
            refresh()
            navigate(`/projects/${pid}/tests/${tcId}`)
          }}
        />
      )}

      <div className="card">
        <h3 style={{ margin: '0 0 8px' }}>Test Cases</h3>
        {project.test_cases.length === 0 && <div className="muted">还没有测试，点上方 + New Test 创建</div>}
        <table>
          <thead>
            <tr>
              <th style={{ width: 60 }}>ID</th>
              <th>名称</th>
              <th style={{ width: 150 }}>目标</th>
              <th style={{ width: 130 }}>start_url</th>
              <th style={{ width: 100 }}>最近状态</th>
            </tr>
          </thead>
          <tbody>
            {project.test_cases.map((tc) => (
              <tr key={tc.id} className="clickable" onClick={() => navigate(`/projects/${pid}/tests/${tc.id}`)}>
                <td className="mono muted">#{tc.id}</td>
                <td><a className="link">{tc.name}</a></td>
                <td className="muted" style={{ fontSize: 12, maxWidth: 200, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {tc.goal}
                </td>
                <td className="muted mono" style={{ fontSize: 12 }}>{tc.start_url}</td>
                <td>{tc.latest_status ? <StatusBadge status={tc.latest_status} /> : <span className="muted">·</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
