import { useEffect, useState } from 'react'

/** 实时已运行时长：每秒刷新，显示「已运行 X 分 Y 秒」 */
export default function Elapsed({ since }: { since: string }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  const secs = Math.max(0, Math.floor((now - new Date(since).getTime()) / 1000))
  const m = Math.floor(secs / 60)
  const s = secs % 60
  return (
    <span className="running-text">
      <span className="spinner" style={{ marginRight: 4 }} />
      {m > 0 ? `已运行 ${m} 分 ${s} 秒` : `已运行 ${s} 秒`}
    </span>
  )
}
