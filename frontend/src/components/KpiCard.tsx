/** KPI 卡片：一个指标数字 + 标签（可点击跳转） */
export default function KpiCard({ label, value, onClick }: {
  label: string
  value: string | number
  onClick?: () => void
}) {
  return (
    <div className={`kpi-card ${onClick ? 'clickable-card' : ''}`} onClick={onClick}>
      <div className="kpi-value">{value}</div>
      <div className="kpi-label">{label}</div>
    </div>
  )
}
