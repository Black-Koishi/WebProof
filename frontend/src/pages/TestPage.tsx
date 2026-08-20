import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Button } from 'antd'
import { api, Run, TestCaseDetail } from '../api'
import StatusBadge from '../components/StatusBadge'
import TestCaseForm from '../components/TestCaseForm'

export default function TestPage() {
  const navigate = useNavigate()
  const { projectId, testId } = useParams()
  const pid = Number(projectId)
  const tid = Number(testId)
  const [test, setTest] = useState<TestCaseDetail | null>(null)
  const [history, setHistory] = useState<Run[]>([])
  const [error, setError] = useState('')
  const [starting, setStarting] = useState(false)
  const [editing, setEditing] = useState(false)

  const refresh = () => {
    api.getTestCase(tid).then(setTest).catch((e) => setError(String(e)))
    api.listRuns(tid).then(setHistory).catch(() => {})
  }

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, 5000)
    return () => clearInterval(timer)
  }, [tid])

  const runTest = async () => {
    setStarting(true)
    try {
      // 单次测试 = 自动创建一个含 1 条用例的批次（模型统一）
      const b = await api.createBatch({
        project_id: pid,
        name: `单测-${test?.name ?? tid}-${new Date().toLocaleTimeString('zh-CN', { hour12: false })}`,
        description: '',
        test_case_ids: [tid],
        concurrency: 1,
      })
      navigate(`/batches/${b.id}`)
    } catch (e) {
      setError(String(e))
      setStarting(false)
    }
  }

  if (!test) return <div className="card muted">加载中…</div>

  const hasRunning = history.some((r) => r.status === 'running')

  return (
    <div>
      <div className="page-head">
        <button className="secondary" onClick={() => navigate(`/projects/${pid}`)}>← 项目</button>
        <h1 style={{ margin: 0 }}>#{test.id} {test.name}</h1>
        <span className="muted" style={{ fontSize: 12 }}>v{test.revision}</span>
        <Button onClick={() => setEditing(true)}>编辑</Button>
        <button onClick={runTest} disabled={starting || hasRunning}>
          {starting ? '启动中…' : '▶ Run Test'}
        </button>
      </div>

      {editing && (
        <TestCaseForm
          projectId={pid}
          existing={test}
          onUpdated={() => { setEditing(false); refresh() }}
          onCancel={() => setEditing(false)}
        />
      )}

      {error && <div className="card" style={{ color: 'var(--red)' }}>{error}</div>}

      <div className="card">
        <h3 style={{ margin: '0 0 8px' }}>测试目标</h3>
        <div>{test.goal}</div>
        <div className="muted mono" style={{ fontSize: 12, marginTop: 8 }}>start_url: {test.start_url}</div>
      </div>

      <div className="card">
        <h3 style={{ margin: '0 0 8px' }}>成功条件（Assertions）</h3>
        {test.assertions.length === 0 && <div className="muted">未配置（结果由 AI 语义判断决定）</div>}
        <ul style={{ margin: 0, paddingLeft: 20 }}>
          {test.assertions.map((a, i) => (
            <li key={i} className="mono" style={{ marginBottom: 4 }}>
              {a.kind} : {a.target}
            </li>
          ))}
        </ul>
      </div>

      <div className="card">
        <h3 style={{ margin: '0 0 8px' }}>History</h3>
        {history.length === 0 && <div className="muted">还没有执行记录，点上方 Run Test</div>}
        <table>
          <thead>
            <tr>
              <th style={{ width: 60 }}>Run</th>
              <th style={{ width: 110 }}>状态</th>
              <th style={{ width: 90 }}>耗时</th>
              <th>开始时间</th>
            </tr>
          </thead>
          <tbody>
            {history.map((r) => (
              <tr key={r.id} className="clickable" onClick={() => navigate(`/runs/${r.id}`)}>
                <td className="mono muted">#{r.id}</td>
                <td><StatusBadge status={r.status} /></td>
                <td className="muted">{r.duration != null ? `${r.duration}s` : '…'}</td>
                <td className="muted mono" style={{ fontSize: 12 }}>{r.started_at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
