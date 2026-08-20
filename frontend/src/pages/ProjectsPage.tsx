import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Button, Input, Modal, Table } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { api, ProjectOverview } from '../api'
import BatchFormDialog from '../components/BatchFormDialog'
import StatusBadge from '../components/StatusBadge'
import TestCaseForm from '../components/TestCaseForm'

type TcRow = ProjectOverview['test_cases'][number]

/** 通过率百分比颜色：高绿 / 中黄 / 低红 */
function rateColor(pct: number): string {
  if (pct >= 80) return 'var(--green)'
  if (pct >= 50) return 'var(--amber)'
  return 'var(--red)'
}

/** 项目模块：左侧项目列表（名称+通过率），右侧选中项目详情（信息+统计+用例） */
export default function ProjectsPage() {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const [projects, setProjects] = useState<ProjectOverview[]>([])
  const [error, setError] = useState('')
  const [selectedId, setSelectedId] = useState<number | null>(() => {
    const p = searchParams.get('project')
    return p ? Number(p) : null
  })
  const [showForm, setShowForm] = useState(false)
  const [name, setName] = useState('')
  const [desc, setDesc] = useState('')
  const [baseUrl, setBaseUrl] = useState('http://localhost:8000')
  const [saving, setSaving] = useState(false)
  const [showTestCaseForm, setShowTestCaseForm] = useState(false)
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [showBatchForm, setShowBatchForm] = useState(false)

  const refresh = async () => {
    try {
      const list = await api.listProjects()
      const overs = await Promise.all(list.map((p) => api.getProjectOverview(p.id).catch(() => null)))
      setProjects(overs.filter((o): o is ProjectOverview => o != null))
    } catch (e) {
      setError(String(e))
    }
  }

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, 5000)
    return () => clearInterval(timer)
  }, [])

  // 默认选中第一个项目
  useEffect(() => {
    if (selectedId == null && projects.length > 0) {
      setSelectedId(projects[0].id)
    }
  }, [projects, selectedId])

  // 复跑入口：?rerun=<batchId> → 切到该批次项目并预勾选未通过用例
  useEffect(() => {
    const rerun = searchParams.get('rerun')
    if (!rerun) return
    api.getBatch(Number(rerun)).then((b) => {
      setSelectedId(b.project_id)
      setSearchParams({ project: String(b.project_id) })
      const ids = b.runs
        .filter((r) => r.status === 'failed' || r.status === 'review')
        .map((r) => r.test_case_id)
      setSelected(new Set(ids))
      setShowBatchForm(true)
    }).catch(() => {})
  }, [searchParams])

  const selectProject = (id: number) => {
    setSelectedId(id)
    setSearchParams({ project: String(id) })
  }

  const createProject = async () => {
    if (!name.trim()) return
    setSaving(true)
    try {
      const p = await api.createProject(name.trim(), baseUrl.trim(), desc.trim())
      setName('')
      setDesc('')
      setShowForm(false)
      await refresh()
      selectProject(p.id)
    } catch (e) {
      setError(String(e))
    } finally {
      setSaving(false)
    }
  }

  const selectedProject = projects.find((p) => p.id === selectedId) ?? null
  const pct = selectedProject && selectedProject.runs_total > 0
    ? Math.round((selectedProject.runs_passed / selectedProject.runs_total) * 100)
    : 0

  const columns: ColumnsType<TcRow> = [
    {
      title: 'ID', dataIndex: 'id', width: 70,
      render: (id: number) => <span className="mono muted">#{id}</span>,
    },
    {
      title: '名称', dataIndex: 'name', width: 120, ellipsis: true,
      render: (n: string) => <span>{n}</span>,
    },
    {
      title: '目标', dataIndex: 'goal', width: 200, ellipsis: true,
      render: (g: string) => <span className="muted" style={{ fontSize: 12 }}>{g}</span>,
    },
    {
      title: 'start_url', dataIndex: 'start_url', width: 150, ellipsis: true,
      render: (u: string) => <span className="muted mono" style={{ fontSize: 12 }}>{u || '（根）'}</span>,
    },
    {
      title: '最近状态', dataIndex: 'latest_status', width: 110,
      render: (s: string | null) => (s ? <StatusBadge status={s} /> : <span className="muted">·</span>),
    },
  ]

  return (
    <div className="page-fill">
      <div className="page-head">
        <h1 style={{ margin: 0 }}>项目</h1>
        <Button type="primary" onClick={() => setShowForm(true)}>+ New Project</Button>
      </div>

      {error && <div className="card" style={{ color: 'var(--red)' }}>{error}</div>}

      <Modal
        title="新建项目（被测试的网站）"
        open={showForm}
        onOk={createProject}
        onCancel={() => setShowForm(false)}
        okText={saving ? '创建中…' : '保存'}
        cancelText="取消"
        confirmLoading={saving}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div>
            <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>项目名 *</div>
            <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="如：逐浪 / Demo Shop" />
          </div>
          <div>
            <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>描述</div>
            <Input.TextArea value={desc} onChange={(e) => setDesc(e.target.value)} rows={2} placeholder="项目用途 / 被测系统说明（可选）" />
          </div>
          <div>
            <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>网站地址</div>
            <Input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="http://localhost:8000" />
          </div>
        </div>
      </Modal>

      <div className="projects-layout">
        {/* 左侧：项目列表 */}
        <div className="card proj-list">
          <h3 style={{ margin: '0 0 8px', fontSize: 13 }}>项目（{projects.length}）</h3>
          <div className="proj-list-scroll">
            {projects.length === 0 && <div className="muted" style={{ fontSize: 12 }}>还没有项目，点上方 + New Project</div>}
            {projects.map((p) => {
              const rate = p.runs_total > 0 ? Math.round((p.runs_passed / p.runs_total) * 100) : null
              return (
                <div
                  key={p.id}
                  className={`proj-item ${p.id === selectedId ? 'active' : ''}`}
                  onClick={() => selectProject(p.id)}
                >
                  <span className="grow" style={{ fontSize: 13, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {p.name}
                  </span>
                  {rate == null ? (
                    <span className="muted" style={{ fontSize: 12 }}>—</span>
                  ) : (
                    <span style={{ fontSize: 13, fontWeight: 700, color: rateColor(rate) }}>{rate}%</span>
                  )}
                </div>
              )
            })}
          </div>
        </div>

        {/* 右侧：选中项目详情 */}
        <div className="proj-detail">
          {selectedProject ? (
            <>
              <div className="card">
                <div className="row" style={{ marginBottom: 8 }}>
                  <h2 style={{ margin: 0 }}>{selectedProject.name}</h2>
                  <span style={{ fontSize: 16, fontWeight: 700, color: rateColor(pct) }}>{pct}%</span>
                </div>
                {selectedProject.description && (
                  <div className="muted" style={{ fontSize: 13, marginBottom: 4 }}>{selectedProject.description}</div>
                )}
                <div className="muted mono" style={{ fontSize: 12, marginBottom: 8 }}>{selectedProject.base_url}</div>
                <div className="row" style={{ gap: 16, fontSize: 13 }}>
                  <span className="muted">用例 {selectedProject.test_cases.length}</span>
                  <span style={{ color: 'var(--green)' }}>通过 {selectedProject.runs_passed}</span>
                  <span style={{ color: 'var(--red)' }}>失败 {selectedProject.runs_failed}</span>
                  <span style={{ color: 'var(--amber)' }}>待复核 {selectedProject.runs_review}</span>
                </div>
              </div>

              <div className="page-head" style={{ marginBottom: 8 }}>
                <h3 style={{ margin: 0, fontSize: 14 }}>测试用例</h3>
                <div className="grow" />
                {selected.size > 0 && (
                  <Button type="primary" onClick={() => setShowBatchForm(true)}>
                    ▶ 运行选中 ({selected.size})
                  </Button>
                )}
                <Button onClick={() => setShowTestCaseForm(true)}>+ New Test</Button>
              </div>

              <div className="table-wrap">
                <Table
                  columns={columns}
                  dataSource={selectedProject.test_cases}
                  rowKey="id"
                  size="middle"
                  pagination={false}
                  sticky
                  locale={{ emptyText: '还没有测试，点上方 + New Test 创建' }}
                  rowSelection={{
                    selectedRowKeys: [...selected],
                    onChange: (keys) => setSelected(new Set(keys as number[])),
                  }}
                  onRow={(tc) => ({
                    onClick: (e) => {
                      if ((e.target as HTMLElement).closest('.ant-table-selection-column')) return
                      navigate(`/projects/${selectedProject.id}/tests/${tc.id}`)
                    },
                    style: { cursor: 'pointer' },
                  })}
                />
              </div>
            </>
          ) : (
            <div className="card muted">选择左侧项目查看详情</div>
          )}
        </div>
      </div>

      {showTestCaseForm && selectedProject && (
        <TestCaseForm
          projectId={selectedProject.id}
          onCancel={() => setShowTestCaseForm(false)}
          onCreated={(tcId) => {
            setShowTestCaseForm(false)
            refresh()
            navigate(`/projects/${selectedProject.id}/tests/${tcId}`)
          }}
        />
      )}

      {showBatchForm && selectedProject && (
        <BatchFormDialog
          projectId={selectedProject.id}
          testCases={selectedProject.test_cases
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
    </div>
  )
}
