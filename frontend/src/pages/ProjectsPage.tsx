import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, ProjectOverview } from '../api'
import ProgressBar from '../components/ProgressBar'

export default function ProjectsPage() {
  const navigate = useNavigate()
  const [projects, setProjects] = useState<ProjectOverview[]>([])
  const [error, setError] = useState('')
  const [showForm, setShowForm] = useState(false)
  const [name, setName] = useState('')
  const [baseUrl, setBaseUrl] = useState('http://localhost:8000')
  const [saving, setSaving] = useState(false)

  const refresh = async () => {
    try {
      const list = await api.listProjects()
      const overs = await Promise.all(list.map((p) => api.getProjectOverview(p.id).catch(() => null)))
      setProjects(overs.filter((o): o is ProjectOverview => o != null))
    } catch (e) {
      setError(String(e))
    }
  }

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, 5000)
    return () => clearInterval(timer)
  }, [])

  const createProject = async () => {
    if (!name.trim()) return
    setSaving(true)
    try {
      await api.createProject(name.trim(), baseUrl.trim())
      setName('')
      setShowForm(false)
      refresh()
    } catch (e) {
      setError(String(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div>
      <div className="page-head">
        <h1 style={{ margin: 0 }}>项目</h1>
        {!showForm && <button onClick={() => setShowForm(true)}>+ New Project</button>}
      </div>

      {error && <div className="card" style={{ color: 'var(--red)' }}>{error}</div>}

      {showForm && (
        <div className="card">
          <h3 style={{ margin: '0 0 12px' }}>新建 Project（被测试的网站）</h3>
          <div className="row">
            <input
              className="grow"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="项目名，如：逐浪 / Demo Shop"
            />
            <input
              className="grow"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="网站地址，如 http://localhost:8000"
            />
            <button onClick={createProject} disabled={saving || !name.trim()}>
              {saving ? '创建中…' : '保存'}
            </button>
            <button className="secondary" onClick={() => setShowForm(false)}>取消</button>
          </div>
        </div>
      )}

      <div className="card">
        {projects.length === 0 && <div className="muted">还没有项目，点上方 + New Project 创建</div>}
        <table>
          <thead>
            <tr>
              <th>项目</th>
              <th>网站地址</th>
              <th style={{ width: 70 }}>用例数</th>
              <th style={{ width: 240 }}>通过率</th>
            </tr>
          </thead>
          <tbody>
            {projects.map((p) => (
              <tr key={p.id} className="clickable" onClick={() => navigate(`/projects/${p.id}`)}>
                <td><a className="link">{p.name}</a></td>
                <td className="muted mono" style={{ fontSize: 12 }}>{p.base_url}</td>
                <td className="muted">{p.test_cases.length}</td>
                <td>
                  <div className="row" style={{ gap: 8 }}>
                    <ProgressBar value={p.runs_passed} max={p.runs_total} />
                    <span className="muted" style={{ fontSize: 12 }}>
                      {p.runs_passed}/{p.runs_total}
                    </span>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
