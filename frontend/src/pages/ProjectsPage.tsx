import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Input, Modal } from 'antd'
import { api, ProjectOverview } from '../api'
import ProgressBar from '../components/ProgressBar'

export default function ProjectsPage() {
  const navigate = useNavigate()
  const [projects, setProjects] = useState<ProjectOverview[]>([])
  const [error, setError] = useState('')
  const [showForm, setShowForm] = useState(false)
  const [name, setName] = useState('')
  const [desc, setDesc] = useState('')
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
      await api.createProject(name.trim(), baseUrl.trim(), desc.trim())
      setName('')
      setDesc('')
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
        <Button type="primary" onClick={() => setShowForm(true)}>+ New Project</Button>
      </div>

      {error && <div className="card" style={{ color: 'var(--red)' }}>{error}</div>}

      <Modal
        title="新建项目（被测试的网站）"
        open={showForm}
        onOk={createProject}
        onCancel={() => setShowForm(false)}
        okText={saving ? '创建中…' : '保存'}
        cancelText="取消"
        confirmLoading={saving}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div>
            <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>项目名 *</div>
            <Input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="如：逐浪 / Demo Shop"
            />
          </div>
          <div>
            <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>描述</div>
            <Input.TextArea
              value={desc}
              onChange={(e) => setDesc(e.target.value)}
              rows={2}
              placeholder="项目用途 / 被测系统说明（可选）"
            />
          </div>
          <div>
            <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>网站地址</div>
            <Input
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="http://localhost:8000"
            />
          </div>
        </div>
      </Modal>

      <div className="card">
        {projects.length === 0 && <div className="muted">还没有项目，点上方 + New Project 创建</div>}
        <table>
          <thead>
            <tr>
              <th style={{ width: 160 }}>项目</th>
              <th>描述</th>
              <th style={{ width: 220 }}>网站地址</th>
              <th style={{ width: 70 }}>用例数</th>
              <th style={{ width: 240 }}>通过率</th>
            </tr>
          </thead>
          <tbody>
            {projects.map((p) => (
              <tr key={p.id} className="clickable" onClick={() => navigate(`/projects/${p.id}`)}>
                <td><a className="link">{p.name}</a></td>
                <td
                  className="muted"
                  style={{ fontSize: 12, maxWidth: 280, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
                >
                  {p.description || '—'}
                </td>
                <td className="muted mono" style={{ fontSize: 12 }}>{p.base_url}</td>
                <td className="muted">{p.test_cases.length}</td>
                <td>
                  <div className="row" style={{ gap: 8 }}>
                    <ProgressBar value={p.runs_passed} max={p.runs_total} />
                    <span className="muted" style={{ fontSize: 12 }}>{p.runs_passed}/{p.runs_total}</span>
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
