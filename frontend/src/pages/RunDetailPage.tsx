import { useEffect, useState } from 'react'
import { AgentResult, api, PlanStep, Run, screenshotUrl } from '../api'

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

const PLAN_STATUS_LABEL: Record<string, string> = {
  pending: '待开始',
  in_progress: '进行中',
  completed: '已完成',
  failed: '失败',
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

function PlanProgress({ plan }: { plan: PlanStep[] }) {
  if (plan.length === 0) return null
  return (
    <div className="card">
      <h3 style={{ margin: '0 0 8px' }}>子目标进展（Agent 持续维护）</h3>
      <ul style={{ margin: 0, paddingLeft: 20 }}>
        {plan.map((p, i) => (
          <li key={i} style={{ marginBottom: 6, fontSize: 13 }}>
            <span
              className={`badge ${
                p.status === 'completed' ? 'passed'
                : p.status === 'failed' ? 'failed'
                : p.status === 'in_progress' ? 'running'
                : 'review'
              }`}
              style={{ marginRight: 6 }}
            >
              {PLAN_STATUS_LABEL[p.status]}
            </span>
            {p.step}
            {p.evidence && (
              <span className="muted" style={{ fontSize: 12 }}>
                {' '}— {p.evidence}
              </span>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}

export default function RunDetailPage({ runId, onBack }: Props) {
  const [run, setRun] = useState<Run | null>(null)
  const [error, setError] = useState('')

  // 轮询：2s 拉一次 run 详情（执行过程实时可见），状态非 running 后停止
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
  // 防御：老数据/running 状态 assertions 可能是数组或空对象，逐字段兜底
  const assertions: { deterministic: { kind: string; target: string; ok: boolean }[]; agent: Partial<AgentResult> } =
    Array.isArray(run.assertions as unknown)
      ? { deterministic: [], agent: {} }
      : (run.assertions as unknown as { deterministic: { kind: string; target: string; ok: boolean }[]; agent: Partial<AgentResult> })
  // 逐字段兜底：后端可能给空对象 {}（running 状态/旧数据），?? 只拦 null/undefined
  const agent: AgentResult = {
    verdict: assertions.agent?.verdict ?? null,
    evidence: assertions.agent?.evidence ?? [],
    evidence_refs: assertions.agent?.evidence_refs ?? [],
    visual_verdict: assertions.agent?.visual_verdict ?? null,
    plan_progress: assertions.agent?.plan_progress ?? [],
    replans: assertions.agent?.replans ?? [],
  }
  // 实时子目标进展：进行中优先用最后一步的（实时落库），结束用 run 级
  const livePlan = isRunning && lastStep?.semantic?.plan_progress?.length
    ? lastStep.semantic.plan_progress
    : agent.plan_progress

  return (
    <div>
      <div className="row" style={{ marginBottom: 16 }}>
        <button className="secondary" onClick={onBack}>← 返回</button>
        <span className="muted">Test Run #{run.id}</span>
        <span className={`badge ${run.status}`}>
          {isRunning && <span className="spinner" style={{ marginRight: 4 }} />}
          {STATUS_LABEL[run.status] ?? run.status}
        </span>
        {isRunning && <span className="muted" style={{ fontSize: 12 }}>每 2s 轮询中…（过程实时展示）</span>}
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

      {/* 失败现场 */}
      {(run.status === 'failed' || run.status === 'error') && (
        <div className="card" style={{ borderColor: 'var(--red)' }}>
          <h3 style={{ margin: '0 0 8px', color: 'var(--red)' }}>Result: {run.status.toUpperCase()}</h3>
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

      {/* 成功条件（硬断言，否决权） */}
      <div className="card">
        <h3 style={{ margin: '0 0 8px' }}>成功条件（硬断言，代码执行，最高优先级）</h3>
        {assertions.deterministic.length === 0 && (
          <div className="muted" style={{ fontSize: 13 }}>未配置（结果由 AI 语义判断决定）</div>
        )}
        <table>
          <tbody>
            {assertions.deterministic.map((a, i) => (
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
      </div>

      {/* Agent 语义结论（贯穿流程，finish 时定稿） */}
      {!isRunning && agent.verdict && (
        <div className="card">
          <h3 style={{ margin: '0 0 8px' }}>Agent 语义结论（贯穿流程的持续判断）</h3>
          <div className="row" style={{ marginBottom: 6 }}>
            <span
              className={`badge ${
                agent.verdict === 'PASS' ? 'passed' : agent.verdict === 'FAIL' ? 'failed' : 'review'
              }`}
            >
              {agent.verdict}
            </span>
            <span className="muted" style={{ fontSize: 12 }}>
              硬断言未否决 → 采用此结论
            </span>
          </div>
          {agent.visual_verdict && (
            <div style={{ marginTop: 8, padding: '8px 10px', border: '1px solid var(--border)',
                          borderRadius: 6, background: 'var(--bg)' }}>
              <div className="row">
                <span className="muted" style={{ fontSize: 12 }}>视觉独立裁决（Qwen-VL 看图判断）：</span>
                <span
                  className={`badge ${
                    agent.visual_verdict.verdict === 'PASS' ? 'passed'
                    : agent.visual_verdict.verdict === 'FAIL' ? 'failed' : 'review'
                  }`}
                >
                  {agent.visual_verdict.verdict}
                </span>
              </div>
              {agent.visual_verdict.reason && (
                <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>
                  理由：{agent.visual_verdict.reason}
                </div>
              )}
              {(agent.visual_verdict.evidence ?? []).length > 0 && (
                <ul style={{ margin: '4px 0 0', paddingLeft: 20 }}>
                  {(agent.visual_verdict.evidence ?? []).map((e, i) => (
                    <li key={i} className="mono" style={{ fontSize: 12 }}>{e}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
          {agent.evidence.length > 0 && (
            <ul style={{ margin: '4px 0 0', paddingLeft: 20 }}>
              {agent.evidence.map((e, i) => (
                <li key={i} className="mono" style={{ fontSize: 12, marginBottom: 2 }}>{e}</li>
              ))}
            </ul>
          )}
          {(agent.evidence_refs ?? []).length > 0 && (
            <div style={{ marginTop: 10 }}>
              <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>
                证据引用（Observation 原始事实，系统已核验真实性）：
              </div>
              {(agent.evidence_refs ?? []).map((ref, i) => (
                <div key={i} style={{ fontSize: 13, marginBottom: 6 }}>
                  <span className="mono muted" style={{ fontSize: 11 }}>
                    Obs #{ref.observation_id} · {ref.source_type}
                    {ref.source_id != null ? ` #${ref.source_id}` : ''}
                  </span>
                  <span className="mono" style={{ marginLeft: 6 }}>
                    {ref.resolved ?? '（引用内容）'}
                  </span>
                  {ref.claim && (
                    <span className="muted" style={{ marginLeft: 6, fontSize: 12 }}>
                      — {ref.claim}
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}
          {agent.replans.length > 0 && (
            <div style={{ marginTop: 10 }}>
              <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>计划调整（仅明确新证据时）：</div>
              {agent.replans.map((r, i) => (
                <div key={i} className="muted" style={{ fontSize: 13, marginBottom: 4 }}>
                  ↻ {r.reason}{r.added_steps.length > 0 && `（新增：${r.added_steps.join('、')}）`}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <PlanProgress plan={livePlan} />

      {/* Recovery 段落 */}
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

      {/* 执行轨迹（含每步语义状态：它看到了什么 → 为什么这么动） */}
      <div className="card">
        <h3 style={{ margin: '0 0 8px' }}>Agent 执行轨迹</h3>
        {run.steps.length === 0 && <div className="muted">{isRunning ? 'Agent 准备中…' : '尚未产生步骤'}</div>}
        <ul className="timeline">
          {run.steps.map((s) => (
            <li key={s.seq} className={s.status}>
              <div className="row">
                <span className="mono muted">#{s.seq}</span>
                {s.action === 'finish' && s.semantic?.verdict ? (
                  <span
                    className={`badge ${
                      s.semantic.verdict === 'PASS' ? 'passed' : s.semantic.verdict === 'FAIL' ? 'failed' : 'review'
                    }`}
                  >
                    结论 {s.semantic.verdict}
                  </span>
                ) : (
                  <span className={`badge ${s.status === 'ok' ? 'passed' : s.status === 'retried' ? 'failed' : 'error'}`}>
                    {s.status}
                  </span>
                )}
                <strong>{s.action}</strong>
                {s.element_id != null && <span className="mono muted">id={s.element_id}</span>}
                {s.text && <span className="mono">{s.text}</span>}
              </div>
              {s.semantic?.state_summary && (
                <div style={{ fontSize: 12, marginTop: 4, color: 'var(--blue)' }}>
                  💭 当前判断：{s.semantic.state_summary}
                </div>
              )}
              {(s.semantic as any)?.dialogs?.length > 0 && (
                <div style={{ fontSize: 12, marginTop: 4, color: 'var(--amber)' }}>
                  ⚠️ 页面弹窗：{(s.semantic as any).dialogs
                    .map((d: { type: string; message: string }) => `${d.type}: ${d.message}`)
                    .join('；')}
                </div>
              )}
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
