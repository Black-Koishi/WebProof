import { useEffect, useState } from 'react'
import { api, ProjectOverview } from '../api'
import TestCaseForm from '../components/TestCaseForm'

interface Props {
  projectId: number
  onBack: () => void
  onOpenTest: (testId: number) => void
}

export default function ProjectPage({ projectId, onBack, onOpenTest }: Props) {
  const [project, setProject] = useState<ProjectOverview | null>(null)
  const [error, setError] = useState('')
  const [showForm, setShowForm] = useState(false)

  const refresh = () => {
    api.getProjectOverview(projectId).then(setProject).catch((e) => setError(String(e)))
  }

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, 3000) // 实时刷新：latest_status / 通过统计随 run 推进
    return () => clearInterval(timer)
  }, [projectId])

  if (!project) return <div className="card muted">加载中…</div>

  return (
    <div>
      <div className="row" style={{ marginBottom: 16 }}>
        <button className="secondary" onClick={onBack}>← 返回项目列表</button>
        <h2 style={{ margin: 0 }}>{project.name}</h2>
        <span className="muted mono" style={{ fontSize: 12 }}>{project.base_url}</span>
        <div className="grow" />
        <span className="muted" style={{ fontSize: 13 }}>
          Latest: {project.runs_passed} / {project.runs_total} Passed
        </span>
      </div>

      {error && <div className="card" style={{ color: 'var(--red)' }}>{error}</div>}

      {!showForm && (
        <button onClick={() => setShowForm(true)} style={{ marginBottom: 16 }}>+ New Test</button>
      )}

      {showForm && (
        <TestCaseForm
          projectId={projectId}
          onCancel={() => setShowForm(false)}
          onCreated={(tcId) => {
            setShowForm(false)
            setError('')
            refresh()
            onOpenTest(tcId)
          }}
        />
      )}

      <div className="card">
        <h3 style={{ margin: '0 0 8px' }}>Test Cases</h3>
        {project.test_cases.length === 0 && <div className="muted">还没有测试，点上方 + New Test 创建</div>}
        <table>
          <tbody>
            {project.test_cases.map((tc) => (
              <tr key={tc.id} style={{ cursor: 'pointer' }} onClick={() => onOpenTest(tc.id)}>
                <td style={{ width: 40 }}>
                  {tc.latest_status === 'passed' && <span style={{ color: 'var(--green)' }}>✓</span>}
                  {tc.latest_status === 'failed' && <span style={{ color: 'var(--red)' }}>✗</span>}
                  {tc.latest_status === 'error' && <span style={{ color: 'var(--red)' }}>✗</span>}
                  {tc.latest_status == null && <span className="muted">·</span>}
                </td>
                <td>
                  <a className="link" onClick={() => onOpenTest(tc.id)}>#{tc.id} {tc.name}</a>
                </td>
                <td className="muted mono" style={{ fontSize: 12 }}>{tc.start_url}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
