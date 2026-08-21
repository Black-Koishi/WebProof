import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ExternalLink } from 'lucide-react'
import { api, Run } from '../api'
import AgentTimeline from './AgentTimeline'
import Elapsed from './Elapsed'
import PlanProgress from './PlanProgress'
import Shot from './Shot'
import StatusBadge from './StatusBadge'

interface Props {
  runId: number
}

/** 批次内选中的 Case 面板：运行中 = Live 视图（判断/进度/时间线/截图），结束 = Result 视图 */
export default function CasePanel({ runId }: Props) {
  const [run, setRun] = useState<Run | null>(null)

  useEffect(() => {
    let stopped = false
    let timer: number | undefined
    const poll = async () => {
      try {
        const data = await api.getRun(runId)
        if (stopped) return
        setRun(data)
        if (data.status !== 'running') clearInterval(timer)
      } catch {
        /* 忽略单次轮询失败 */
      }
    }
    poll()
    timer = window.setInterval(poll, 2000)
    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [runId])

  if (!run) return <div className="muted">加载中…</div>

  const isRunning = run.status === 'running'
  const lastStep = run.steps.length > 0 ? run.steps[run.steps.length - 1] : null
  const lastShot = run.screenshots.length > 0 ? run.screenshots[run.screenshots.length - 1] : null
  // 防御：assertions 可能是数组或对象
  const assertions = (Array.isArray(run.assertions as unknown)
    ? { deterministic: [], agent: {} }
    : (run.assertions as unknown as { deterministic: { kind: string; target: string; ok: boolean }[]; agent: Record<string, unknown> }))
  const evidenceRefs = ((assertions.agent as any)?.evidence_refs ?? []) as {
    observation_id: number; source_type: string; source_id: number | null; claim: string; resolved?: string | null
  }[]

  return (
    <div className="case-panel">
      <div className="row" style={{ marginBottom: 10 }}>
        <strong style={{ fontSize: 15 }}>{run.test_case_name ?? `#${run.test_case_id}`}</strong>
        {isRunning ? <Elapsed since={run.started_at ?? run.created_at} /> : <StatusBadge status={run.status} />}
        <div className="grow" />
        <Link to={`/runs/${run.id}`} className="link" style={{ fontSize: 12, display: 'flex', alignItems: 'center', gap: 4 }}>
          打开完整报告 <ExternalLink size={11} />
        </Link>
      </div>

      <div className="muted" style={{ fontSize: 11, marginBottom: 4 }}>GOAL</div>
      <div style={{ fontSize: 13, marginBottom: 12 }}>{run.goal ?? '—'}</div>

      {isRunning ? (
        <>
          {lastStep?.semantic?.state_summary && (
            <div className="agent-now">💭 {lastStep.semantic.state_summary}</div>
          )}
          <PlanProgress plan={lastStep?.semantic?.plan_progress ?? []} />
          <div className="muted" style={{ fontSize: 11, margin: '10px 0 4px' }}>AGENT TIMELINE</div>
          <AgentTimeline steps={run.steps} />
          <div className="muted" style={{ fontSize: 11, margin: '10px 0 4px' }}>LATEST BROWSER</div>
          {lastStep?.screenshot_path ? (
            <Shot src={lastStep.screenshot_path} alt="latest" size={240} />
          ) : (
            <div className="muted" style={{ fontSize: 12 }}>尚无截图</div>
          )}
        </>
      ) : (
        <>
          <div className="muted" style={{ fontSize: 11, marginBottom: 4 }}>RESULT</div>
          {run.fail_reason && (
            <div style={{ fontSize: 13, marginBottom: 8, color: run.status === 'passed' ? 'var(--green)' : 'var(--red)' }}>
              {run.fail_reason}
            </div>
          )}
          {assertions.deterministic.length > 0 && (
            <table style={{ marginBottom: 10 }}>
              <tbody>
                {assertions.deterministic.map((a, i) => (
                  <tr key={i}>
                    <td className="mono" style={{ fontSize: 12 }}>{a.kind}: {a.target}</td>
                    <td style={{ width: 50, fontWeight: 600, color: a.ok ? 'var(--green)' : 'var(--red)' }}>
                      {a.ok ? '✓' : '✗'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {evidenceRefs.length > 0 && (
            <div className="muted" style={{ fontSize: 11, marginBottom: 4 }}>KEY EVIDENCE</div>
          )}
          {evidenceRefs.slice(0, 4).map((ref, i) => (
            <div key={i} style={{ fontSize: 12, marginBottom: 4 }}>
              <span className="mono muted" style={{ fontSize: 11 }}>
                Obs #{ref.observation_id} · {ref.source_type}{ref.source_id != null ? ` #${ref.source_id}` : ''}
              </span>
              <span className="mono" style={{ marginLeft: 6 }}>{ref.resolved ?? '—'}</span>
              {ref.claim && <span className="muted" style={{ marginLeft: 6 }}>— {ref.claim}</span>}
            </div>
          ))}
          <div className="muted" style={{ fontSize: 11, margin: '10px 0 4px' }}>FINAL SCREENSHOT</div>
          {lastShot ? <Shot src={lastShot} alt="final" size={240} /> : <div className="muted" style={{ fontSize: 12 }}>无截图</div>}
        </>
      )}
    </div>
  )
}
