import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, ProjectOverview, Run } from '../api'
import KpiCard from '../components/KpiCard'
import StatusBadge from '../components/StatusBadge'

const STATUS_OPTIONS = ['running', 'passed', 'failed', 'review', 'error']

/** 运行中心（首页）：全局 KPI + 跨项目 run 表格（前端过滤） */
export default function Dashboard() {
  const navigate = useNavigate()
  const [projects, setProjects] = useState<ProjectOverview[]>([])
  const [runs, setRuns] = useState<Run[]>([])
  const [error, setError] = useState('')
  const [statusFilter, setStatusFilter] = useState<Set<string>>(new Set())
  const [q, setQ] = useState('')

  useEffect(() => {
    let stopped = false
    const load = async () => {
      try {
        const list = await api.listProjects()
        const overs = await Promise.all(list.map((p) => api.getProjectOverview(p.id).catch(() => null)))
        const rs = await api.listRuns()
        if (!stopped) {
          setProjects(overs.filter((o): o is ProjectOverview => o != null))
          setRuns(rs)
        }
      } catch (e) {
        if (!stopped) setError(String(e))
      }
    }
    load()
    const t = setInterval(load, 5000)
    return () => {
      stopped = true
      clearInterval(t)
    }
  }, [])

  const totalCases = projects.reduce((s, p) => s + p.test_cases.length, 0)
  const totalRuns = projects.reduce((s, p) => s + (p.runs_total ?? 0), 0)
  const passedRuns = projects.reduce((s, p) => s + (p.runs_passed ?? 0), 0)
  const runningCount = runs.filter((r) => r.status === 'running').length
  const passRate = totalRuns > 0 ? `${Math.round((passedRuns / totalRuns) * 100)}%` : '—'

  const toggleStatus = (s: string) => {
    const next = new Set(statusFilter)
    if (next.has(s)) next.delete(s)
    else next.add(s)
    setStatusFilter(next)
  }

  const filtered = runs.filter((r) => {
    if (statusFilter.size && !statusFilter.has(r.status)) return false
    if (q && !(r.test_case_name ?? '').toLowerCase().includes(q.toLowerCase())) return false
    return true
  })

  return (
    <div>
      <div className="page-head">
        <h1 style={{ margin: 0 }}>运行中心</h1>
        <span className="muted">所有测试 run 的统一视图，每 5s 自动刷新</span>
      </div>

      {error && <div className="card" style={{ color: 'var(--red)' }}>{error}</div>}

      <div className="kpi-row">
        <KpiCard label="项目" value={projects.length} />
        <KpiCard label="测试用例" value={totalCases} />
        <KpiCard label="运行中" value={runningCount} />
        <KpiCard label="全局通过率" value={passRate} />
      </div>

      <div className="card">
        <div className="row" style={{ marginBottom: 12 }}>
          <input
            className="grow"
            placeholder="搜索用例名…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <div className="row" style={{ gap: 6 }}>
            {STATUS_OPTIONS.map((s) => (
              <button
                key={s}
                className={statusFilter.has(s) ? 'filter-chip active' : 'filter-chip'}
                onClick={() => toggleStatus(s)}
              >
                {s}
              </button>
            ))}
          </div>
          <span className="muted" style={{ fontSize: 12 }}>{filtered.length} 条</span>
        </div>

        <table>
          <thead>
            <tr>
              <th style={{ width: 60 }}>Run</th>
              <th>测试用例</th>
              <th style={{ width: 110 }}>状态</th>
              <th style={{ width: 90 }}>耗时</th>
              <th style={{ width: 170 }}>开始时间</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((r) => (
              <tr key={r.id} className="clickable" onClick={() => navigate(`/runs/${r.id}`)}>
                <td className="mono muted">#{r.id}</td>
                <td>{r.test_case_name ?? `TestCase #${r.test_case_id}`}</td>
                <td><StatusBadge status={r.status} /></td>
                <td className="muted">{r.duration != null ? `${r.duration}s` : '…'}</td>
                <td className="muted mono" style={{ fontSize: 11 }}>{r.started_at}</td>
              </tr>
            ))}
            {filtered.length === 0 && (
              <tr><td colSpan={5} className="muted" style={{ textAlign: 'center' }}>无匹配的 run</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
