/** 通过率进度条：value/max 的占比，可带文字说明 */
export default function ProgressBar({ value, max = 1 }: { value: number; max?: number }) {
  const pct = max > 0 ? Math.min(100, Math.round((value / max) * 100)) : 0
  const tone = pct === 100 ? 'green' : pct >= 50 ? 'blue' : 'red'
  return (
    <div className="progress" title={`${value}/${max} (${pct}%)`}>
      <div className={`progress-fill ${tone}`} style={{ width: `${pct}%` }} />
    </div>
  )
}
