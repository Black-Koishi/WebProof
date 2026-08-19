import { useCallback, useEffect, useState } from 'react'
import { api, Run, TestCase } from '../api'

interface Props {
  onOpenRun: (runId: number) => void
}

export default function RunsPage({ onOpenRun }: Props) {
  const [runs, setRuns] = useState<Run[]>([])
  const [testCases, setTestCases] = useState<TestCase[]>([])
  const [selectedTc, setSelectedTc] = useState<number | null>(null)
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState('')

  const refresh = useCallback(() => {
    api.listRuns().then(setRuns).catch((e) => setError(String(e)))
    api.listTestCases().then(setTestCases).catch(() => {})
  }, [])

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, 5000) // 列表每 5s 刷新状态
    return () => clearInterval(timer)
  }, [refresh])

  const startRun = async () => {
    if (selectedTc == null) return
    setStarting(true)
    try {
      const run = await api.startRun(selectedTc)
      onOpenRun(run.id)
    } catch (e) {
      setError(String(e))
      setStarting(false)
    }
  }

  return (
    <div>
      <div className="card row">
        <div className="grow">
          <div className="muted" style={{ fontSize: 12, marginBottom: 6 }}>
            选择 Test Case 发起一次测试 Run（后台线程执行，页面每 2s 轮询状态）
          </div>
          <div className="row">
            <select
              value={selectedTc ?? ''}
              onChange={(e) => setSelectedTc(Number(e.target.value))}
            >
              <option value="" disabled>
                选择 test case…
              </option>
              {testCases.map((tc) => (
                <option key={tc.id} value={tc.id}>
                  #{tc.id} {tc.name}（{tc.start_url}）
                </option>
              ))}
            </select>
            <button onClick={startRun} disabled={selectedTc == null || starting}>
              {starting ? '启动中…' : '▶ 发起 Run'}
            </button>
          </div>
        </div>
      </div>

      {error && <div className="card" style={{ color: 'var(--red)' }}>{error}</div>}

      <div className="card">
        <table>
          <thead>
            <tr>
              <th>#</th>
              <th>Test Case</th>
              <th>状态</th>
              <th>耗时</th>
              <th>Actions / LLM</th>
              <th>开始时间</th>
            </tr>
          </thead>
          <tbody>
            {runs.length === 0 && (
              <tr>
                <td colSpan={6} className="muted">暂无 Run，先发起一个</td>
              </tr>
            )}
            {runs.map((r) => (
              <tr key={r.id}>
                <td>
                  <a className="link" onClick={() => onOpenRun(r.id)}>#{r.id}</a>
                </td>
                <td>{r.test_case_name}</td>
                <td>
                  <span className={`badge ${r.status}`}>
                    {r.status === 'running' && <span className="spinner" style={{ marginRight: 4 }} />}
                    {r.status}
                  </span>
                </td>
                <td>{r.duration != null ? `${r.duration}s` : '—'}</td>
                <td className="mono">
                  {r.metrics.actions ?? 0} / {r.metrics.llm_calls ?? 0}
                </td>
                <td className="muted">{r.started_at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
