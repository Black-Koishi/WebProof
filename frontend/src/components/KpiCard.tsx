import type { LucideIcon } from 'lucide-react'

/** KPI 卡片：图标 + 标签在上，大数字在下（可点击跳转） */
export default function KpiCard({ label, value, icon: Icon, onClick }: {
  label: string
  value: string | number
  icon?: LucideIcon
  onClick?: () => void
}) {
  return (
    <div className={`kpi-card ${onClick ? 'clickable-card' : ''}`} onClick={onClick}>
      <div className="kpi-head">
        {Icon && <Icon size={14} />}
        <span>{label}</span>
      </div>
      <div className="kpi-value">{value}</div>
    </div>
  )
}
