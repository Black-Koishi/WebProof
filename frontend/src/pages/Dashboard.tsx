import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Table } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { FolderKanban, History, Layers, ListChecks } from 'lucide-react'
import { api, Batch, GlobalStats, Run } from '../api'
import Elapsed from '../components/Elapsed'
import KpiCard from '../components/KpiCard'
import StatusBadge from '../components/StatusBadge'

const STATUS_META: Record<string, { label: string; color: string }> = {
  passed: { label: '通过', color: 'var(--green)' },
  failed: { label: '失败', color: 'var(--red)' },
  review: { label: '待复核', color: 'var(--amber)' },
  error: { label: '错误', color: '#b91c1c' },
  untested: { label: '未跑', color: '#475569' },
}

/** 仪表盘（首页）：全局 KPI + 最近活动（批次 & run 动态） */
export default function Dashboard() {
  const navigate = useNavigate()
  const [stats, setStats] = useState<GlobalStats | null>(null)
  const [allRuns, setAllRuns] = useState<Run[]>([])
  const [allBatches, setAllBatches] = useState<Batch[]>([])
  const [error, setError] = useState('')

  useEffect(() => {
    let stopped = false
    const load = async () => {
      try {
        const s = await api.getStats()
        const bs = await api.listBatches()
        const rs = await api.listRuns()
        if (!stopped) {
          setStats(s)
          setAllBatches(bs)
          setAllRuns(rs)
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

  const recentBatches = allBatches.slice(0, 8)
  const recentRuns = allRuns.slice(0, 14)
  const caseStatus = stats?.case_status ?? {}
  const totalCases = Object.values(caseStatus).reduce((s, n) => s + n, 0)

  const batchColumns: ColumnsType<Batch> = [
    {
      title: 'ID', dataIndex: 'id', width: 48,
      render: (id: number) => <span className="mono muted">#{id}</span>,
    },
    {
      title: '名称', dataIndex: 'name', width: 130, ellipsis: true,
      render: (n: string) => <span>{n}</span>,
    },
    {
      title: '项目', dataIndex: 'project_name', width: 90,
      render: (p: string | undefined) => <span className="muted" style={{ fontSize: 12 }}>{p ?? '—'}</span>,
    },
    {
      title: '用例数', dataIndex: 'test_case_ids', width: 60,
      render: (ids: number[]) => <span className="muted">{ids.length}</span>,
    },
    {
      title: '并行度', dataIndex: 'concurrency', width: 60,
      render: (c: number) => <span className="muted">{c}</span>,
    },
    {
      title: '状态', dataIndex: 'status', width: 120, align: 'center',
      render: (s: string, b) => (s === 'running' ? <Elapsed since={b.created_at} /> : <StatusBadge status={s} />),
    },
  ]

  const runColumns: ColumnsType<Run> = [
    {
      title: 'Run', dataIndex: 'id', width: 48,
      render: (id: number) => <span className="mono muted">#{id}</span>,
    },
    {
      title: '测试用例', dataIndex: 'test_case_name', width: 130, ellipsis: true,
      render: (n: string | undefined, r) => <span>{n ?? `#${r.test_case_id}`}</span>,
    },
    {
      title: '项目', dataIndex: 'project_name', width: 90,
      render: (p: string | undefined) => <span className="muted" style={{ fontSize: 12 }}>{p ?? '—'}</span>,
    },
    {
      title: '开始时间', dataIndex: 'started_at', width: 140,
      render: (t: string | null) => <span className="mono muted" style={{ fontSize: 11 }}>{t ?? '—'}</span>,
    },
    {
      title: '状态', dataIndex: 'status', width: 120, align: 'center',
      render: (s: string, r) => (s === 'running' ? <Elapsed since={r.started_at} /> : <StatusBadge status={s} />),
    },
  ]

  return (
    <div className="page-fill">
      <div className="page-head">
        <h1 style={{ margin: 0 }}>仪表盘</h1>
      </div>

      {error && <div className="card" style={{ color: 'var(--red)' }}>{error}</div>}

      {stats && (
        <>
          <div className="running-banner">
            <span className="spinner" />
            <b>运行中</b>
            <span>{stats.running_batches} 批次 · {stats.running_runs} 样例</span>
            <span className="muted" style={{ fontSize: 12 }}>每 3s 刷新</span>
          </div>

          <div className="kpi-row">
            <KpiCard label="项目" value={stats.projects} icon={FolderKanban} onClick={() => navigate('/projects')} />
            <KpiCard label="测试用例" value={stats.test_cases} icon={Layers} />
            <KpiCard label="批次" value={stats.batches} icon={ListChecks} onClick={() => navigate('/batches')} />
            <KpiCard label="运行" value={stats.runs} icon={History} onClick={() => navigate('/runs')} />
          </div>

          <div className="dist-card">
            <div className="stacked">
              {Object.entries(STATUS_META).map(([key, meta]) => {
                const n = caseStatus[key] ?? 0
                return n > 0 && totalCases > 0
                  ? <div key={key} style={{ width: `${(n / totalCases) * 100}%`, background: meta.color }} />
                  : null
              })}
            </div>
            <div className="dist-legend">
              {Object.entries(STATUS_META).map(([key, meta]) => (
                <span key={key}>
                  <span className="dist-dot" style={{ background: meta.color }} />
                  {meta.label} {caseStatus[key] ?? 0}
                </span>
              ))}
            </div>
          </div>
        </>
      )}

      <div className="dash-panels">
        <div className="card dash-panel">
          <h3 style={{ margin: '0 0 8px' }}>最近批次</h3>
          <div className="table-wrap">
            <Table
              size="small"
              columns={batchColumns}
              dataSource={recentBatches}
              rowKey="id"
              pagination={false}
              locale={{ emptyText: '还没有批次' }}
              onRow={(b) => ({ onClick: () => navigate(`/batches/${b.id}`), style: { cursor: 'pointer' } })}
            />
          </div>
        </div>

        <div className="card dash-panel">
          <h3 style={{ margin: '0 0 8px' }}>最近运行</h3>
          <div className="table-wrap">
            <Table
              size="small"
              columns={runColumns}
              dataSource={recentRuns}
              rowKey="id"
              pagination={false}
              locale={{ emptyText: '还没有运行记录' }}
              onRow={(r) => ({ onClick: () => navigate(`/runs/${r.id}`), style: { cursor: 'pointer' } })}
            />
          </div>
        </div>
      </div>
    </div>
  )
}
