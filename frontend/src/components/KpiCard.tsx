import type { LucideIcon } from 'lucide-react'

/** KPI 条目：紧凑横条中的一项（图标 + 数字 + 标签），可点击跳转 */
export default function KpiCard({ label, value, icon: Icon, onClick }: {
  label: string
  value: string | number
  icon?: LucideIcon
  onClick?: () => void
}) {
  return (
    <div className={`kpi-item ${onClick ? 'clickable-card' : ''}`} onClick={onClick}>
      {Icon && <Icon size={16} style={{ color: 'var(--violet)' }} />}
      <div>
        <div className="kpi-num">{value}</div>
        <div className="kpi-lbl">{label}</div>
      </div>
    </div>
  )
}
