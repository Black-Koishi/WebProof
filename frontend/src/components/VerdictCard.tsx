import { AgentResult } from '../api'

/** Agent 语义结论卡片：贯穿流程的持续判断 + 视觉独立裁决 + 证据引用 */
export default function VerdictCard({ agent }: { agent: AgentResult }) {
  if (!agent.verdict) return null
  return (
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
  )
}
