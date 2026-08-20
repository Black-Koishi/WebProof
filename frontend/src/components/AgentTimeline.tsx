import { useEffect, useRef, useState } from 'react'
import {
  Clock, Compass, Flag, Keyboard, List, MousePointer2, MousePointerClick,
  Move, MoveVertical, RotateCcw, TriangleAlert, Upload,
} from 'lucide-react'
import { RunStep } from '../api'

const ACTION_ICON: Record<string, typeof MousePointerClick> = {
  click: MousePointerClick,
  dblclick: MousePointerClick,
  right_click: MousePointerClick,
  input: Keyboard,
  press: Keyboard,
  navigate: Compass,
  scroll: MoveVertical,
  hover: MousePointer2,
  wait: Clock,
  finish: Flag,
  select: List,
  upload: Upload,
  drag: Move,
}

/** Agent 时间线：真实事件序列（ACTION；失败=红，恢复=↻），自动滚动到底部，用户上翻后暂停 */
export default function AgentTimeline({ steps }: { steps: RunStep[] }) {
  const ref = useRef<HTMLDivElement>(null)
  const [autoScroll, setAutoScroll] = useState(true)

  useEffect(() => {
    if (autoScroll && ref.current) {
      ref.current.scrollTop = ref.current.scrollHeight
    }
  }, [steps, autoScroll])

  const onScroll = () => {
    const el = ref.current
    if (!el) return
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 48
    setAutoScroll(nearBottom)
  }

  if (steps.length === 0) {
    return <div className="muted" style={{ fontSize: 12 }}>Agent 准备中…</div>
  }

  return (
    <div className="agent-timeline" ref={ref} onScroll={onScroll}>
      {steps.map((s, i) => {
        const Icon = ACTION_ICON[s.action] ?? MousePointerClick
        const failed = s.status === 'retried'
        const prevFailed = i > 0 && steps[i - 1].status === 'retried'
        return (
          <div key={s.seq} className={`tl-step ${failed ? 'failed' : prevFailed ? 'recover' : ''}`}>
            {prevFailed && (
              <div className="tl-recover">
                <RotateCcw size={11} /> RECOVER · 重新观察并决策
              </div>
            )}
            <div className="tl-row">
              <span className={`tl-icon ${failed ? 'tl-bad' : ''}`}>
                {failed ? <TriangleAlert size={12} /> : <Icon size={12} />}
              </span>
              <span className="mono muted">#{s.seq}</span>
              <strong>{s.action}</strong>
              {s.element_id != null && <span className="mono muted">id={s.element_id}</span>}
              {s.text && <span className="mono">{s.text}</span>}
              <span className="muted" style={{ fontSize: 11 }}>{s.reason}</span>
            </div>
            {s.semantic?.state_summary && (
              <div className="tl-think">💭 {s.semantic.state_summary}</div>
            )}
          </div>
        )
      })}
    </div>
  )
}
