const STATUS: Record<string, { label: string; tone: string }> = {
  queued: { label: '等待中', tone: 'neutral' },
  running: { label: '运行中', tone: 'running' },
  passed: { label: '通过', tone: 'passed' },
  failed: { label: '失败', tone: 'failed' },
  error: { label: '错误', tone: 'error' },
  review: { label: '待复核', tone: 'review' },
  partial: { label: '部分通过', tone: 'review' },
  cancelled: { label: '已取消', tone: 'neutral' },
  unrun: { label: '未运行', tone: 'neutral' },
  archived: { label: '已归档', tone: 'neutral' },
  attention: { label: '需关注', tone: 'review' },
  normal: { label: '正常', tone: 'passed' },
  unconfigured: { label: '未配置', tone: 'neutral' },
}

export default function StatusIndicator({ status, showDot = true }: { status: string; showDot?: boolean }) {
  const value = STATUS[status] ?? { label: status, tone: 'neutral' }
  return (
    <span className={`dashboard-status is-${value.tone}`}>
      {showDot && <i aria-hidden="true" />}
      {value.label}
    </span>
  )
}
