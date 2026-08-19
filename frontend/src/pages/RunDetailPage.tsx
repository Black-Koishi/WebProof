import { useEffect, useState } from 'react'
import { api, Run, screenshotUrl } from '../api'

interface Props {
  runId: number
  onBack: () => void
}

const STATUS_LABEL: Record<string, string> = {
  running: '执行中',
  passed: '通过',
  failed: '失败',
  error: '错误',
}

export default function RunDetailPage({ runId, onBack }: Props) {
  const [run, setRun] = useState<Run | null>(null)
  const [error, setError] = useState('')

  // 截图轮询：2s 拉一次 run 详情，状态非 running 后停止
  useEffect(() => {
    let stopped = false
    let timer: number | undefined

    const poll = async () => {
      try {
        const data = await api.getRun(runId)
        if (stopped) return
        setRun(data)
        if (data.status !== 'running') {
          clearInterval(timer)
        }
      } catch (e) {
        if (!stopped) setError(String(e))
      }
    }

    poll()
    timer = window.setInterval(poll, 2000)
    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [runId])

  if (error) return <div className="card" style={{ color: 'var(--red)' }}>{error}</div>
  if (!run) return <div className="card muted">加载中…</div>

  const isRunning = run.status === 'running'

  return (
    <div>
      <div className="row" style={{ marginBottom: 16 }}>
        <button className="secondary" onClick={onBack}>← 返回列表</button>
        <span className="muted">Run #{run.id}</span>
        <span className={`badge ${run.status}`}>
          {isRunning && <span className="spinner" style={{ marginRight: 4 }} />}
          {STATUS_LABEL[run.status] ?? run.status}
        </span>
        {isRunning && <span className="muted" style={{ fontSize: 12 }}>每 2s 轮询中…</span>}
      </div>

      <div className="card">
        <h2 style={{ margin: '0 0 8px' }}>Test Case #{run.test_case_id}</h2>
        <div className="muted" style={{ fontSize: 13 }}>
          耗时 {run.duration != null ? `${run.duration}s` : '…'} · LLM 调用 {run.metrics.llm_calls ?? 0} ·{' '}
          重试 {run.metrics.retries ?? 0}
        </div>
        {run.fail_reason && (
          <div className="muted" style={{ fontSize: 13, marginTop: 6 }}>
            结果说明：{run.fail_reason}
          </div>
        )}
      </div>

      {run.assertions.length > 0 && (
        <div className="card">
          <h3 style={{ margin: '0 0 8px' }}>确定性断言（final gate）</h3>
          <table>
            <tbody>
              {run.assertions.map(([kind, target, ok], i) => (
                <tr key={i}>
                  <td className="mono">{kind}</td>
                  <td className="mono">{target}</td>
                  <td style={{ color: ok ? 'var(--green)' : 'var(--red)', fontWeight: 600 }}>
                    {ok ? '✓ PASS' : '✗ FAIL'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="card">
        <h3 style={{ margin: '0 0 8px' }}>Agent 执行轨迹</h3>
        {run.steps.length === 0 && <div className="muted">尚未产生步骤…</div>}
        <ul className="timeline">
          {run.steps.map((s) => (
            <li key={s.seq} className={s.status}>
              <div className="row">
                <span className="mono muted">#{s.seq}</span>
                <span className={`badge ${s.status === 'ok' ? 'passed' : s.status === 'retried' ? 'failed' : 'error'}`}>
                  {s.status}
                </span>
                <strong>{s.action}</strong>
                {s.element_id != null && <span className="mono muted">id={s.element_id}</span>}
                {s.text && <span className="mono">{s.text}</span>}
              </div>
              <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>{s.reason}</div>
              {s.url && <div className="mono muted" style={{ fontSize: 11 }}>{s.url}</div>}
            </li>
          ))}
        </ul>
      </div>

      {run.screenshots.length > 0 && (
        <div className="card">
          <h3 style={{ margin: '0 0 8px' }}>截图（执行证据）</h3>
          <div className="shots">
            {run.screenshots.map((p) => (
              <img key={p} src={screenshotUrl(p)} alt={p} />
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
