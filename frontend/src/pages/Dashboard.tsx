import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, Batch, ProjectOverview, Run } from '../api'
import Elapsed from '../components/Elapsed'
import KpiCard from '../components/KpiCard'
import StatusBadge from '../components/StatusBadge'

/** 仪表盘（首页）：全局 KPI + 最近活动（批次 & run 动态） */
export default function Dashboard() {
  const navigate = useNavigate()
  const [projects, setProjects] = useState<ProjectOverview[]>([])
  const [allRuns, setAllRuns] = useState<Run[]>([])
  const [allBatches, setAllBatches] = useState<Batch[]>([])
  const [error, setError] = useState('')

  useEffect(() => {
    let stopped = false
    const load = async () => {
      try {
        const list = await api.listProjects()
        const overs = await Promise.all(list.map((p) => api.getProjectOverview(p.id).catch(() => null)))
        const rs = await api.listRuns()
        const bs = await api.listBatches()
        if (!stopped) {
          setProjects(overs.filter((o): o is ProjectOverview => o != null))
          setAllRuns(rs)
          setAllBatches(bs)
        }
      } catch (e) {
        if (!stopped) setError(String(e))
      }
    }
    load()
    const t = setInterval(load, 3000)
    return () => {
      stopped = true
      clearInterval(t)
    }
  }, [])

  const runningBatches = allBatches.filter((b) => b.status === 'running').length
  const runningRuns = allRuns.filter((r) => r.status === 'running').length
  const recentBatches = allBatches.slice(0, 6)
  const recentRuns = allRuns.slice(0, 12)

  return (
    <div>
      <div className="page-head">
        <h1 style={{ margin: 0 }}>仪表盘</h1>
        <span className="muted">全局概览，每 3s 自动刷新</span>
      </div>

      {error && <div className="card" style={{ color: 'var(--red)' }}>{error}</div>}

      <div className="kpi-row">
        <KpiCard label="项目" value={projects.length} onClick={() => navigate('/projects')} />
        <KpiCard label="运行中批次" value={runningBatches} />
        <KpiCard label="运行中样例" value={runningRuns} />
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
        <div className="card">
          <h3 style={{ margin: '0 0 8px' }}>最近批次</h3>
          {recentBatches.length === 0 && <div className="muted">还没有批次</div>}
          <table>
            <tbody>
              {recentBatches.map((b) => (
                <tr key={b.id} className="clickable" onClick={() => navigate(`/batches/${b.id}`)}>
                  <td style={{ width: 60 }} className="mono muted">#{b.id}</td>
                  <td>
                    <a className="link">{b.name}</a>
                    <div className="muted" style={{ fontSize: 11 }}>
                      {b.test_case_ids.length} 用例 · 并行 {b.concurrency} · {b.project_name}
                    </div>
                  </td>
                  <td style={{ width: 110, textAlign: 'right' }}>
                    {b.status === 'running'
                      ? <Elapsed since={b.created_at} />
                      : <StatusBadge status={b.status} />}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="card">
          <h3 style={{ margin: '0 0 8px' }}>最近运行</h3>
          {recentRuns.length === 0 && <div className="muted">还没有运行记录</div>}
          <table>
            <tbody>
              {recentRuns.map((r) => (
                <tr key={r.id} className="clickable" onClick={() => navigate(`/runs/${r.id}`)}>
                  <td style={{ width: 60 }} className="mono muted">#{r.id}</td>
                  <td>
                    <a className="link">{r.test_case_name ?? `#${r.test_case_id}`}</a>
                    <div className="muted" style={{ fontSize: 11 }}>{r.project_name} · {r.started_at}</div>
                  </td>
                  <td style={{ width: 120, textAlign: 'right' }}>
                    {r.status === 'running'
                      ? <Elapsed since={r.started_at} />
                      : <StatusBadge status={r.status} />}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
