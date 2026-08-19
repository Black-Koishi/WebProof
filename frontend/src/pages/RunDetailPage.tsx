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
  review: '待复核',
}

/** 截图缩略图：小尺寸展示，点击弹出全屏放大（lightbox） */
function Shot({ src, alt, size = 140 }: { src: string; alt?: string; size?: number }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <img
        src={screenshotUrl(src)}
        alt={alt ?? src}
        className="thumb"
        style={{ width: size }}
        title="点击放大"
        onClick={() => setOpen(true)}
      />
      {open && (
        <div className="lightbox" onClick={() => setOpen(false)}>
          <img src={screenshotUrl(src)} alt={alt ?? src} />
          <span className="lightbox-close">✕</span>
        </div>
      )}
    </>
  )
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
        if (data.status !== 'running') clearInterval(timer)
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
  const lastStep = run.steps.length > 0 ? run.steps[run.steps.length - 1] : null
  const lastScreenshot = run.screenshots.length > 0 ? run.screenshots[run.screenshots.length - 1] : null

  return (
    <div>
      <div className="row" style={{ marginBottom: 16 }}>
        <button className="secondary" onClick={onBack}>← 返回</button>
        <span className="muted">Test Run #{run.id}</span>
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
      </div>

      {/* 失败现场（PRD §6） */}
      {(run.status === 'failed' || run.status === 'error') && (
        <div className="card" style={{ borderColor: 'var(--red)' }}>
          <h3 style={{ margin: '0 0 8px', color: 'var(--red)' }}>Result: FAIL</h3>
          <div style={{ marginBottom: 4 }}>Reason: {run.fail_reason || '—'}</div>
          {lastStep?.url && (
            <div className="mono muted" style={{ fontSize: 12 }}>Last URL: {lastStep.url}</div>
          )}
          {(run.metrics.retries ?? 0) > 0 && (
            <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>
              Agent stopped after: {run.metrics.retries} retries
            </div>
          )}
          {lastScreenshot && (
            <div style={{ marginTop: 10 }}>
              <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>Last Screenshot:</div>
              <Shot src={lastScreenshot} alt="last" size={180} />
            </div>
          )}
        </div>
      )}

      {/* 断言结果（两层：硬约束 + 语义裁决） */}
      {(run.assertions.deterministic.length > 0 || run.assertions.semantic.length > 0) && (
        <div className="card">
          <h3 style={{ margin: '0 0 8px' }}>断言结果（final gate）</h3>
          <div className="muted" style={{ fontSize: 12, marginBottom: 6 }}>
            硬约束（代码执行，最高优先级，LLM 不可推翻）
          </div>
          <table>
            <tbody>
              {run.assertions.deterministic.map((a, i) => (
                <tr key={i}>
                  <td className="mono">{a.kind}</td>
                  <td className="mono">{a.target}</td>
                  <td style={{ color: a.ok ? 'var(--green)' : 'var(--red)', fontWeight: 600 }}>
                    {a.ok ? '✓ PASS' : '✗ FAIL'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {run.assertions.semantic.length > 0 && (
            <>
              <div className="muted" style={{ fontSize: 12, margin: '12px 0 6px' }}>
                语义断言（AI 评估器独立裁决，可判 FAIL；证据不足输出 REVIEW）
              </div>
              <table>
                <tbody>
                  {run.assertions.semantic.map((s, i) => (
                    <tr key={i}>
                      <td className="mono">{s.target}</td>
                      <td>
                        <span
                          className={`badge ${
                            s.verdict === 'PASS' ? 'passed' : s.verdict === 'FAIL' ? 'failed' : 'review'
                          }`}
                        >
                          {s.verdict}
                        </span>
                        <span className="muted" style={{ fontSize: 12, marginLeft: 6 }}>
                          confidence {(s.confidence * 100).toFixed(0)}%
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {run.assertions.semantic.map((s, i) => (
                <div key={i} style={{ marginTop: 8, fontSize: 13 }}>
                  {s.reason && <div className="muted">理由：{s.reason}</div>}
                  {s.evidence.length > 0 && (
                    <ul style={{ margin: '4px 0 0', paddingLeft: 20 }}>
                      {s.evidence.map((e, j) => (
                        <li key={j} className="mono" style={{ fontSize: 12 }}>
                          页面证据：{e}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
            </>
          )}
        </div>
      )}

      {/* Recovery 段落（PRD §6：哪步失败 → 怎么恢复） */}
      {run.recovery.length > 0 && (
        <div className="card">
          <h3 style={{ margin: '0 0 8px' }}>Recovery</h3>
          {run.recovery.map((r, i) => (
            <div key={i} style={{ marginBottom: 8, fontSize: 13 }}>
              <div>Step {r.seq}: Agent failed — {r.reason}</div>
              {r.recovered_action && (
                <div style={{ color: 'var(--green)' }}>
                  ↻ Re-observed page and selected: “{r.recovered_action}”
                </div>
              )}
            </div>
          ))}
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
              {s.screenshot_path && (
                <div style={{ marginTop: 8 }}>
                  <Shot src={s.screenshot_path} alt={`step ${s.seq}`} size={130} />
                </div>
              )}
            </li>
          ))}
        </ul>
      </div>

      {/* 最终截图 */}
      {run.screenshots.length > 0 && (
        <div className="card">
          <h3 style={{ margin: '0 0 8px' }}>截图（执行证据，点击放大）</h3>
          <div className="shots">
            {run.screenshots.map((p) => (
              <Shot key={p} src={p} size={160} />
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
