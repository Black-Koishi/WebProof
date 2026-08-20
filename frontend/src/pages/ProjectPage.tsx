import { useEffect, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Button } from 'antd'
import { api, ProjectOverview } from '../api'
import BatchFormDialog from '../components/BatchFormDialog'
import StatusBadge from '../components/StatusBadge'
import TestCaseForm from '../components/TestCaseForm'

export default function ProjectPage() {
  const navigate = useNavigate()
  const { projectId } = useParams()
  const [searchParams] = useSearchParams()
  const pid = Number(projectId)
  const [project, setProject] = useState<ProjectOverview | null>(null)
  const [error, setError] = useState('')
  const [showForm, setShowForm] = useState(false)
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [showBatchForm, setShowBatchForm] = useState(false)

  const refresh = () => {
    api.getProjectOverview(pid).then(setProject).catch((e) => setError(String(e)))
  }

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, 3000)
    return () => clearInterval(timer)
  }, [pid])

  // 复跑入口：?rerun=<batchId> → 预勾选该批次中未通过（failed/review）的用例并打开批次弹窗
  useEffect(() => {
    const rerun = searchParams.get('rerun')
    if (!rerun) return
    api.getBatch(Number(rerun)).then((b) => {
      const ids = b.runs
        .filter((r) => r.status === 'failed' || r.status === 'review')
        .map((r) => r.test_case_id)
      setSelected(new Set(ids))
      setShowBatchForm(true)
    }).catch(() => {})
  }, [searchParams])

  const toggleSelect = (id: number) => {
    const next = new Set(selected)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    setSelected(next)
  }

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
        {selected.size > 0 && (
          <Button type="primary" onClick={() => setShowBatchForm(true)}>
            ▶ 运行选中 ({selected.size})
          </Button>
        )}
        <Button onClick={() => setShowForm(true)}>+ New Test</Button>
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

      {showBatchForm && (
        <BatchFormDialog
          projectId={pid}
          testCases={project.test_cases
            .filter((tc) => selected.has(tc.id))
            .map((tc) => ({ id: tc.id, name: tc.name, timeout: tc.timeout, max_steps: tc.max_steps }))}
          onCreated={(bid) => {
            setShowBatchForm(false)
            setSelected(new Set())
            navigate(`/batches/${bid}`)
          }}
          onCancel={() => setShowBatchForm(false)}
        />
      )}

      <div className="card">
        <h3 style={{ margin: '0 0 8px' }}>Test Cases（勾选后可批量运行）</h3>
        {project.test_cases.length === 0 && <div className="muted">还没有测试，点上方 + New Test 创建</div>}
        <table>
          <thead>
            <tr>
              <th style={{ width: 36 }}></th>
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
                <td onClick={(e) => e.stopPropagation()}>
                  <input
                    type="checkbox"
                    checked={selected.has(tc.id)}
                    onChange={() => toggleSelect(tc.id)}
                  />
                </td>
                <td className="mono muted">#{tc.id}</td>
                <td><a className="link">{tc.name}</a></td>
                <td className="muted" style={{ fontSize: 12, maxWidth: 200, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {tc.goal}
                </td>
                <td className="muted mono" style={{ fontSize: 12 }}>{tc.start_url || '（根）'}</td>
                <td>{tc.latest_status ? <StatusBadge status={tc.latest_status} /> : <span className="muted">·</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
