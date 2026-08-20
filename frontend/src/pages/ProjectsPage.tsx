import { useEffect, useState } from 'react'
import { api, ProjectOverview } from '../api'

interface Props {
  onOpenProject: (projectId: number) => void
}

export default function ProjectsPage({ onOpenProject }: Props) {
  const [projects, setProjects] = useState<ProjectOverview[]>([])
  const [error, setError] = useState('')
  const [showForm, setShowForm] = useState(false)
  const [name, setName] = useState('')
  const [baseUrl, setBaseUrl] = useState('http://localhost:8000')
  const [saving, setSaving] = useState(false)

  const refresh = async () => {
    try {
      const list = await api.listProjects()
      const overviews = await Promise.all(
        list.map((p) => api.getProjectOverview(p.id).catch(() => null)),
      )
      setProjects(overviews.filter((o): o is ProjectOverview => o != null))
    } catch (e) {
      setError(String(e))
    }
  }

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, 5000) // 实时刷新：各项目通过的 run 统计随执行推进
    return () => clearInterval(timer)
  }, [])

  const createProject = async () => {
    if (!name.trim()) return
    setSaving(true)
    try {
      const p = await api.createProject(name.trim(), baseUrl.trim())
      const ov = await api.getProjectOverview(p.id)
      setProjects((prev) => [...prev, ov])
      setName('')
      setShowForm(false)
    } catch (e) {
      setError(String(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div>
      {error && <div className="card" style={{ color: 'var(--red)' }}>{error}</div>}

      {showForm ? (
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
      ) : (
        <button onClick={() => setShowForm(true)} style={{ marginBottom: 16 }}>+ New Project</button>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))', gap: 16 }}>
        {projects.length === 0 && <div className="card muted">还没有项目，新建一个开始测试</div>}
        {projects.map((p) => (
          <div key={p.id} className="card" style={{ cursor: 'pointer' }} onClick={() => onOpenProject(p.id)}>
            <div style={{ fontSize: 16, fontWeight: 600, marginBottom: 6 }}>{p.name}</div>
            <div className="muted mono" style={{ fontSize: 12 }}>{p.base_url}</div>
            <div className="muted" style={{ fontSize: 13, marginTop: 8 }}>
              {p.test_cases.length} Test Cases
            </div>
            <div style={{ fontSize: 13, marginTop: 2, color: 'var(--green)' }}>
              Latest: {p.runs_passed} / {p.runs_total} Passed
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
