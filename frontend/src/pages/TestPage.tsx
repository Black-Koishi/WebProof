import { useEffect, useState } from 'react'
import { api, Run, TestCaseDetail } from '../api'

interface Props {
  testId: number
  onBack: () => void
  onOpenRun: (runId: number) => void
}

export default function TestPage({ testId, onBack, onOpenRun }: Props) {
  const [test, setTest] = useState<TestCaseDetail | null>(null)
  const [history, setHistory] = useState<Run[]>([])
  const [error, setError] = useState('')
  const [starting, setStarting] = useState(false)

  const refresh = () => {
    api.getTestCase(testId).then(setTest).catch((e) => setError(String(e)))
    api.listRuns(testId).then(setHistory).catch(() => {})
  }

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, 5000) // History 每 5s 刷新
    return () => clearInterval(timer)
  }, [testId])

  const runTest = async () => {
    setStarting(true)
    try {
      const run = await api.startRun(testId)
      onOpenRun(run.id)
    } catch (e) {
      setError(String(e))
      setStarting(false)
    }
  }

  if (!test) return <div className="card muted">加载中…</div>

  const hasRunning = history.some((r) => r.status === 'running')

  return (
    <div>
      <div className="row" style={{ marginBottom: 16 }}>
        <button className="secondary" onClick={onBack}>← 返回项目</button>
        <h2 style={{ margin: 0 }}>#{test.id} {test.name}</h2>
        <button onClick={runTest} disabled={starting || hasRunning}>
          {starting ? '启动中…' : '▶ Run Test'}
        </button>
      </div>

      {error && <div className="card" style={{ color: 'var(--red)' }}>{error}</div>}

      <div className="card">
        <h3 style={{ margin: '0 0 8px' }}>测试目标</h3>
        <div>{test.goal}</div>
        <div className="muted mono" style={{ fontSize: 12, marginTop: 8 }}>start_url: {test.start_url}</div>
      </div>

      <div className="card">
        <h3 style={{ margin: '0 0 8px' }}>成功条件（Assertions）</h3>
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
          <tbody>
            {history.map((r) => (
              <tr key={r.id} style={{ cursor: 'pointer' }} onClick={() => onOpenRun(r.id)}>
                <td>
                  <a className="link">#{r.id}</a>
                </td>
                <td>
                  <span className={`badge ${r.status}`}>
                    {r.status === 'running' && <span className="spinner" style={{ marginRight: 4 }} />}
                    {r.status}
                  </span>
                </td>
                <td className="muted">{r.duration != null ? `${r.duration}s` : '…'}</td>
                <td className="muted">{r.started_at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
