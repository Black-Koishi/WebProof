import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, DatePicker, InputNumber, Space, Table } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import dayjs, { Dayjs } from 'dayjs'
import { api, ProjectOverview, Run } from '../api'
import KpiCard from '../components/KpiCard'
import StatusBadge from '../components/StatusBadge'

const { RangePicker } = DatePicker

/** 运行中心（首页）：全局 KPI + 跨项目 run 表格（antd：排序/筛选/分页） */
export default function Dashboard() {
  const navigate = useNavigate()
  const [projects, setProjects] = useState<ProjectOverview[]>([])
  const [runs, setRuns] = useState<Run[]>([])
  const [error, setError] = useState('')
  const [timeRange, setTimeRange] = useState<[Dayjs, Dayjs] | null>(null)
  const [durMin, setDurMin] = useState<number | null>(null)
  const [durMax, setDurMax] = useState<number | null>(null)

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

  const columns: ColumnsType<Run> = [
    {
      title: 'Run', dataIndex: 'id', width: 70,
      render: (id: number) => <span className="mono muted">#{id}</span>,
    },
    {
      title: '测试用例', dataIndex: 'test_case_name', width: 180,
      render: (name: string | undefined, r) => name ?? `TestCase #${r.test_case_id}`,
    },
    {
      title: '目标', dataIndex: 'goal', ellipsis: true,
      render: (g: string | undefined) => <span className="muted" style={{ fontSize: 12 }}>{g ?? '—'}</span>,
    },
    { title: '项目', dataIndex: 'project_name', width: 140, render: (p: string | undefined) => p ?? '—' },
    {
      title: '开始时间', dataIndex: 'started_at', width: 200,
      sorter: (a, b) => (a.started_at ?? '').localeCompare(b.started_at ?? ''),
      filterDropdown: ({ confirm, clearFilters }) => (
        <div style={{ padding: 8, background: '#1e293b', borderRadius: 8, display: 'flex', flexDirection: 'column', gap: 8 }}>
          <RangePicker
            showTime
            value={timeRange}
            onChange={(v) => setTimeRange((v as [Dayjs, Dayjs] | null) ?? null)}
          />
          <Space>
            <Button size="small" type="primary" onClick={() => confirm()}>确定</Button>
            <Button size="small" onClick={() => { setTimeRange(null); clearFilters?.() }}>重置</Button>
          </Space>
        </div>
      ),
      onFilter: (_, record) => {
        if (!timeRange) return true
        if (!record.started_at) return false
        const t = dayjs(record.started_at)
        return t.isAfter(timeRange[0].startOf('day')) && t.isBefore(timeRange[1].endOf('day'))
      },
      render: (t: string | null) => <span className="mono" style={{ fontSize: 11 }}>{t ?? '—'}</span>,
    },
    {
      title: '耗时', dataIndex: 'duration', width: 130,
      sorter: (a, b) => (a.duration ?? 0) - (b.duration ?? 0),
      filterDropdown: ({ confirm, clearFilters }) => (
        <div style={{ padding: 8, background: '#1e293b', borderRadius: 8, display: 'flex', flexDirection: 'column', gap: 8 }}>
          <Space>
            <InputNumber placeholder="最短 s" size="small" value={durMin} onChange={(v) => setDurMin(v)} />
            <span className="muted">~</span>
            <InputNumber placeholder="最长 s" size="small" value={durMax} onChange={(v) => setDurMax(v)} />
          </Space>
          <Space>
            <Button size="small" type="primary" onClick={() => confirm()}>确定</Button>
            <Button size="small" onClick={() => { setDurMin(null); setDurMax(null); clearFilters?.() }}>重置</Button>
          </Space>
        </div>
      ),
      onFilter: (_, record) => {
        const d = record.duration ?? 0
        if (durMin != null && d < durMin) return false
        if (durMax != null && d > durMax) return false
        return true
      },
      render: (d: number | null) => <span className="muted">{d != null ? `${d}s` : '…'}</span>,
    },
    {
      title: '状态', dataIndex: 'status', width: 110,
      filters: [
        { text: '运行中', value: 'running' },
        { text: '通过', value: 'passed' },
        { text: '失败', value: 'failed' },
        { text: '待复核', value: 'review' },
        { text: '错误', value: 'error' },
      ],
      onFilter: (value, record) => record.status === value,
      render: (s: string) => <StatusBadge status={s} />,
    },
  ]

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

      <Table
        columns={columns}
        dataSource={runs}
        rowKey="id"
        size="middle"
        pagination={{ pageSize: 15, showSizeChanger: true, showTotal: (t) => `共 ${t} 条` }}
        onRow={(r) => ({ onClick: () => navigate(`/runs/${r.id}`), style: { cursor: 'pointer' } })}
      />
    </div>
  )
}
