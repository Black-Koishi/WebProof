import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, DatePicker, InputNumber, Space, Table } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import dayjs, { Dayjs } from 'dayjs'
import { api, Run } from '../api'
import StatusBadge from '../components/StatusBadge'

const { RangePicker } = DatePicker

/** 历史记录：已完成的 run（不含 running），支持排序/筛选/分页 */
export default function HistoryPage() {
  const navigate = useNavigate()
  const [runs, setRuns] = useState<Run[]>([])
  const [error, setError] = useState('')
  const [timeRange, setTimeRange] = useState<[Dayjs, Dayjs] | null>(null)
  const [durMin, setDurMin] = useState<number | null>(null)
  const [durMax, setDurMax] = useState<number | null>(null)

  useEffect(() => {
    let stopped = false
    const load = async () => {
      try {
        const rs = await api.listRuns()
        if (!stopped) setRuns(rs.filter((r) => r.status !== 'running'))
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

  const columns: ColumnsType<Run> = [
    {
      title: 'Run', dataIndex: 'id', width: 60,
      render: (id: number) => <span className="mono muted">#{id}</span>,
    },
    {
      title: '测试用例', dataIndex: 'test_case_name', width: 160,
      render: (name: string | undefined, r) => name ?? `TestCase #${r.test_case_id}`,
    },
    {
      title: '目标', dataIndex: 'goal', width: 120, ellipsis: true,
      render: (g: string | undefined) => <span className="muted" style={{ fontSize: 12 }}>{g ?? '—'}</span>,
    },
    { title: '项目', dataIndex: 'project_name', width: 110, render: (p: string | undefined) => p ?? '—' },
    {
      title: '开始时间', dataIndex: 'started_at', width: 180,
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
      title: '耗时', dataIndex: 'duration', width: 110,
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
      render: (d: number | null) => <span className="muted">{d != null ? `${d}s` : '—'}</span>,
    },
    {
      title: '状态', dataIndex: 'status', width: 90,
      filters: [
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
        <h1 style={{ margin: 0 }}>历史记录</h1>
        <span className="muted">已完成的测试 run（运行中的见仪表盘 / 批次），每 5s 自动刷新</span>
      </div>

      {error && <div className="card" style={{ color: 'var(--red)' }}>{error}</div>}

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
