import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { AgentResult, api, Run } from '../api'
import PlanProgress from '../components/PlanProgress'
import Shot from '../components/Shot'
import StepTimeline from '../components/StepTimeline'
import VerdictCard from '../components/VerdictCard'

const STATUS_LABEL: Record<string, string> = {
  running: '执行中',
  passed: '通过',
  failed: '失败',
  error: '错误',
  review: '待复核',
}

export default function RunDetailPage() {
  const navigate = useNavigate()
  const { runId } = useParams()
  const rid = Number(runId)
  const [run, setRun] = useState<Run | null>(null)
  const [error, setError] = useState('')
  const [currentRev, setCurrentRev] = useState<number | null>(null)

  // 轮询：2s 拉一次 run 详情（执行过程实时可见），状态非 running 后停止
  useEffect(() => {
    let stopped = false
    let timer: number | undefined

    const poll = async () => {
      try {
        const data = await api.getRun(rid)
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
  }, [rid])

  // 当前测试用例版本（对比快照版本，提示配置已更新）
  useEffect(() => {
    if (!run?.test_case_id) return
    api.getTestCase(run.test_case_id).then((tc) => setCurrentRev(tc.revision)).catch(() => {})
  }, [run?.test_case_id])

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
        {run.batch_id != null ? (
          <Link to={`/batches/${run.batch_id}`} className="link" style={{ fontSize: 13 }}>
            ← 返回 Batch #{run.batch_id}
          </Link>
        ) : (
          <button className="secondary" onClick={() => navigate(-1)}>← 返回</button>
        )}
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
        {run.tc_snapshot && (
          <div style={{ marginTop: 8, fontSize: 13, borderTop: '1px dashed var(--border)', paddingTop: 8 }}>
            <span className="muted">运行配置（快照）：</span>
            <span>测试用例 v{run.tc_snapshot.revision} · Timeout {run.tc_snapshot.timeout}s · Max Steps {run.tc_snapshot.max_steps}</span>
            {currentRev != null && currentRev > run.tc_snapshot.revision && (
              <div style={{ fontSize: 12, marginTop: 4, color: 'var(--amber)' }}>
                ⚠ 当前测试用例已更新到 v{currentRev}，本次运行按 v{run.tc_snapshot.revision} 快照执行。
              </div>
            )}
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
      {!isRunning && <VerdictCard agent={agent} />}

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

      {/* 执行轨迹（含每步语义状态） */}
      <StepTimeline steps={run.steps} isRunning={isRunning} />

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
