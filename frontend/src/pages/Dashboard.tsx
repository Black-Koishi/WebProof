import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, Batch, Run } from '../api'
import Elapsed from '../components/Elapsed'

/** 仪表盘：只放实时监测内容——正在运行的批次与样例（统计归统计，不在这里） */
export default function Dashboard() {
  const navigate = useNavigate()
  const [allRuns, setAllRuns] = useState<Run[]>([])
  const [allBatches, setAllBatches] = useState<Batch[]>([])

  useEffect(() => {
    let stopped = false
    const load = async () => {
      try {
        const bs = await api.listBatches()
        const rs = await api.listRuns()
        if (!stopped) {
          setAllBatches(bs)
          setAllRuns(rs)
        }
      } catch {
        /* 忽略单次轮询失败 */
      }
    }
    load()
    const t = setInterval(load, 2000)
    return () => {
      stopped = true
      clearInterval(t)
    }
  }, [])

  const runningBatches = allBatches.filter((b) => b.status === 'running')
  const runningRuns = allRuns.filter((r) => r.status === 'running')

  return (
    <div className="page-fill">
      <div className="page-head">
        <h1 style={{ margin: 0 }}>仪表盘</h1>
      </div>

      <div className="dash-panels">
        <div className="card dash-panel">
          <h3 style={{ margin: '0 0 8px' }}>正在运行的批次</h3>
          <div className="table-wrap">
            {runningBatches.length === 0 && (
              <div className="muted" style={{ fontSize: 13 }}>当前没有正在运行的批次</div>
            )}
            {runningBatches.map((b) => (
              <div key={b.id} className="monitor-row" onClick={() => navigate(`/batches/${b.id}`)}>
                <span className="spinner" />
                <b style={{ fontSize: 13 }}>{b.name}</b>
                <span className="muted" style={{ fontSize: 12 }}>
                  {b.test_case_ids.length} 用例 · 并行 {b.concurrency} · {b.project_name}
                </span>
                <div className="grow" />
                <Elapsed since={b.created_at} />
              </div>
            ))}
          </div>
        </div>

        <div className="card dash-panel">
          <h3 style={{ margin: '0 0 8px' }}>正在运行的样例</h3>
          <div className="table-wrap">
            {runningRuns.length === 0 && (
              <div className="muted" style={{ fontSize: 13 }}>当前没有正在运行的样例</div>
            )}
            {runningRuns.map((r) => (
              <div key={r.id} className="monitor-row" onClick={() => navigate(`/runs/${r.id}`)}>
                <span className="spinner" />
                <b style={{ fontSize: 13 }}>{r.test_case_name ?? `#${r.test_case_id}`}</b>
                <span className="muted" style={{ fontSize: 12 }}>{r.project_name}</span>
                <div className="grow" />
                <Elapsed since={r.started_at} />
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
