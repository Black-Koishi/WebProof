/** 批量任务通过率：通过数 ÷ 用例数，颜色随通过率分级（低红 / 中琥珀 / 高浅绿 / 满绿） */
export default function PassRate({ passed, total }: { passed: number; total: number }) {
  if (!total) return null
  const rate = Math.round(passed / total * 100)
  const tone = rate >= 100 ? 'is-full' : rate >= 80 ? 'is-high' : rate >= 60 ? 'is-mid' : 'is-low'
  return <span className={`status-pass-rate ${tone}`}>{rate}%</span>
}
