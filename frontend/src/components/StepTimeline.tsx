import { RunStep } from '../api'
import Shot from './Shot'

/** Agent 执行轨迹：每步动作 + 语义状态（它看到了什么 → 为什么这么动） */
export default function StepTimeline({ steps, isRunning }: { steps: RunStep[]; isRunning: boolean }) {
  return (
    <div className="card">
      <h3 style={{ margin: '0 0 8px' }}>Agent 执行轨迹</h3>
      {steps.length === 0 && <div className="muted">{isRunning ? 'Agent 准备中…' : '尚未产生步骤'}</div>}
      <ul className="timeline">
        {steps.map((s) => (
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
  )
}
