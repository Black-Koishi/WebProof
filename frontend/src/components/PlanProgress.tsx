import { PlanStep } from '../api'

const PLAN_STATUS_LABEL: Record<string, string> = {
  pending: '待开始',
  in_progress: '进行中',
  completed: '已完成',
  failed: '失败',
}

export default function PlanProgress({ plan }: { plan: PlanStep[] }) {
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
