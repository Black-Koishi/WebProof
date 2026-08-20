import { useEffect, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Button, Table } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { api, ProjectOverview } from '../api'
import BatchFormDialog from '../components/BatchFormDialog'
import StatusBadge from '../components/StatusBadge'
import TestCaseForm from '../components/TestCaseForm'

type TcRow = ProjectOverview['test_cases'][number]

export default function ProjectPage() {
  const navigate = useNavigate()
  const { projectId } = useParams()
  const [searchParams] = useSearchParams()
  const pid = Number(projectId)
  const [project, setProject] = useState<ProjectOverview | null>(null)
  const [error, setError] = useState('')
  const [showForm, setShowForm] = useState(false)
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [showBatchForm, setShowBatchForm] = useState(false)

  const refresh = () => {
    api.getProjectOverview(pid).then(setProject).catch((e) => setError(String(e)))
  }

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, 3000)
    return () => clearInterval(timer)
  }, [pid])

  // 复跑入口：?rerun=<batchId> → 预勾选该批次中未通过（failed/review）的用例并打开批次弹窗
  useEffect(() => {
    const rerun = searchParams.get('rerun')
    if (!rerun) return
    api.getBatch(Number(rerun)).then((b) => {
      const ids = b.runs
        .filter((r) => r.status === 'failed' || r.status === 'review')
        .map((r) => r.test_case_id)
      setSelected(new Set(ids))
      setShowBatchForm(true)
    }).catch(() => {})
  }, [searchParams])

  if (!project) return <div className="card muted">加载中…</div>

  const columns: ColumnsType<TcRow> = [
    {
      title: 'ID', dataIndex: 'id', width: 70,
      render: (id: number) => <span className="mono muted">#{id}</span>,
    },
    {
      title: '名称', dataIndex: 'name', width: 180,
      render: (n: string) => <a className="link">{n}</a>,
    },
    {
      title: '目标', dataIndex: 'goal', ellipsis: true,
      render: (g: string) => <span className="muted" style={{ fontSize: 12 }}>{g}</span>,
    },
    {
      title: 'start_url', dataIndex: 'start_url', width: 170,
      render: (u: string) => <span className="muted mono" style={{ fontSize: 12 }}>{u || '（根）'}</span>,
    },
    {
      title: '最近状态', dataIndex: 'latest_status', width: 110,
      render: (s: string | null) => (s ? <StatusBadge status={s} /> : <span className="muted">·</span>),
    },
  ]

  return (
    <div>
      <div className="page-head">
        <button className="secondary" onClick={() => navigate('/projects')}>← 项目</button>
        <h1 style={{ margin: 0 }}>{project.name}</h1>
        <span className="muted mono" style={{ fontSize: 12 }}>{project.base_url}</span>
        <div className="grow" />
        <span className="muted" style={{ fontSize: 13 }}>
          通过 {project.runs_passed} / {project.runs_total}
        </span>
        {selected.size > 0 && (
          <Button type="primary" onClick={() => setShowBatchForm(true)}>
            ▶ 运行选中 ({selected.size})
          </Button>
        )}
        <Button onClick={() => setShowForm(true)}>+ New Test</Button>
      </div>

      {error && <div className="card" style={{ color: 'var(--red)' }}>{error}</div>}

      {showForm && (
        <TestCaseForm
          projectId={pid}
          onCancel={() => setShowForm(false)}
          onCreated={(tcId) => {
            setShowForm(false)
            setError('')
            refresh()
            navigate(`/projects/${pid}/tests/${tcId}`)
          }}
        />
      )}

      {showBatchForm && (
        <BatchFormDialog
          projectId={pid}
          testCases={project.test_cases
            .filter((tc) => selected.has(tc.id))
            .map((tc) => ({ id: tc.id, name: tc.name, timeout: tc.timeout, max_steps: tc.max_steps }))}
          onCreated={(bid) => {
            setShowBatchForm(false)
            setSelected(new Set())
            navigate(`/batches/${bid}`)
          }}
          onCancel={() => setShowBatchForm(false)}
        />
      )}

      <Table
        columns={columns}
        dataSource={project.test_cases}
        rowKey="id"
        size="middle"
        pagination={false}
        locale={{ emptyText: '还没有测试，点上方 + New Test 创建' }}
        rowSelection={{
          selectedRowKeys: [...selected],
          onChange: (keys) => setSelected(new Set(keys as number[])),
        }}
        onRow={(tc) => ({
          onClick: (e) => {
            // 勾选框列不触发行跳转
            if ((e.target as HTMLElement).closest('.ant-table-selection-column')) return
            navigate(`/projects/${pid}/tests/${tc.id}`)
          },
          style: { cursor: 'pointer' },
        })}
      />
    </div>
  )
}
