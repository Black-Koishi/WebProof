import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Table } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { api, Batch } from '../api'
import Elapsed from '../components/Elapsed'
import StatusBadge from '../components/StatusBadge'

/** 运行中心：以批次为主导的列表（running 的显示实时已运行时长） */
export default function BatchesPage() {
  const navigate = useNavigate()
  const [batches, setBatches] = useState<Batch[]>([])
  const [error, setError] = useState('')

  useEffect(() => {
    let stopped = false
    const load = async () => {
      try {
        const list = await api.listBatches()
        if (!stopped) setBatches(list)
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

  const columns: ColumnsType<Batch> = [
    {
      title: 'ID', dataIndex: 'id', width: 60,
      render: (id: number) => <span className="mono muted">#{id}</span>,
    },
    {
      title: '名称', dataIndex: 'name', width: 200,
      render: (n: string) => <a className="link">{n}</a>,
    },
    {
      title: '描述', dataIndex: 'description', ellipsis: true,
      render: (d: string) => <span className="muted" style={{ fontSize: 12 }}>{d || '—'}</span>,
    },
    {
      title: '项目', dataIndex: 'project_name', width: 130,
      render: (p: string | undefined, b) => <span className="muted">{p ?? `#${b.project_id}`}</span>,
    },
    {
      title: '用例数', dataIndex: 'test_case_ids', width: 80,
      render: (ids: number[]) => <span className="muted">{ids.length}</span>,
    },
    {
      title: '并行度', dataIndex: 'concurrency', width: 80,
      render: (c: number) => <span className="muted">{c}</span>,
    },
    {
      title: '状态', dataIndex: 'status', width: 160,
      render: (s: string, b) => (s === 'running' ? <Elapsed since={b.created_at} /> : <StatusBadge status={s} />),
    },
    {
      title: '创建时间', dataIndex: 'created_at', width: 170,
      render: (t: string) => <span className="mono muted" style={{ fontSize: 11 }}>{t}</span>,
    },
  ]

  return (
    <div>
      <div className="page-head">
        <h1 style={{ margin: 0 }}>运行中心</h1>
        <span className="muted">以批次为主导（并行执行），每 3s 自动刷新</span>
      </div>

      {error && <div className="card" style={{ color: 'var(--red)' }}>{error}</div>}

      <Table
        columns={columns}
        dataSource={batches}
        rowKey="id"
        size="middle"
        pagination={{ pageSize: 15, showSizeChanger: true, showTotal: (t) => `共 ${t} 条` }}
        locale={{ emptyText: '还没有批次。去项目页勾选测试用例并「运行选中」创建。' }}
        onRow={(b) => ({ onClick: () => navigate(`/batches/${b.id}`), style: { cursor: 'pointer' } })}
      />
    </div>
  )
}
