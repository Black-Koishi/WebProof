const STATUS: Record<string, { label: string; className: string }> = {
  queued: { label: '等待中', className: 'queued' },
  running: { label: '运行中', className: 'running' },
  passed: { label: '通过', className: 'passed' },
  failed: { label: '失败', className: 'failed' },
  error: { label: '错误', className: 'error' },
  review: { label: '待复核', className: 'review' },
  partial: { label: '部分通过', className: 'review' },
  cancelled: { label: '已取消', className: 'cancelled' },
}

/** 统一状态徽标：running/passed/failed/error/review 五态，中文显示 */
export default function StatusBadge({ status }: { status: string }) {
  const s = STATUS[status] ?? { label: status, className: '' }
  return (
    <span className={`badge ${s.className}`}>
      {status === 'running' && <span className="spinner" style={{ marginRight: 4 }} />}
      {s.label}
    </span>
  )
}
