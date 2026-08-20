import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Table } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { Activity, FolderKanban, ListChecks } from 'lucide-react'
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

      <div className="kpi-row">
        <KpiCard label="项目" value={projects.length} icon={FolderKanban} onClick={() => navigate('/projects')} />
        <KpiCard label="运行中批次" value={runningBatches} icon={ListChecks} />
        <KpiCard label="运行中样例" value={runningRuns} icon={Activity} />
      </div>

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
