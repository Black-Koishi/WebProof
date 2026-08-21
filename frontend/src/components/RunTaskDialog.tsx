import { useEffect, useMemo, useState } from 'react'
import { Alert, Input, InputNumber, Modal, Pagination } from 'antd'
import { useLocation, useNavigate } from 'react-router-dom'
import { ApiError, SystemCapacity, api } from '../api'

export interface RunnableTest {
  id: number
  name: string
  max_steps: number
  timeout: number
}

export default function RunTaskDialog({ projectId, tests, defaultName, onCreated, onCancel }: {
  projectId: number
  tests: RunnableTest[]
  defaultName?: string
  onCreated: (taskRef: string) => void
  onCancel: () => void
}) {
  const navigate = useNavigate()
  const location = useLocation()
  const single = tests.length === 1
  const [name, setName] = useState(defaultName ?? (single ? tests[0]?.name ?? '' : `回归测试 ${new Date().toLocaleDateString('zh-CN')}`))
  const [description, setDescription] = useState('')
  const [concurrency, setConcurrency] = useState(Math.min(3, Math.max(1, tests.length)))
  const [showCaseOptions, setShowCaseOptions] = useState(() => tests.length === 1)
  const [casePage, setCasePage] = useState(1)
  const [limits, setLimits] = useState<Record<number, { max_steps: number; timeout: number }>>(
    () => Object.fromEntries(tests.map((test) => [test.id, { max_steps: test.max_steps, timeout: test.timeout }])),
  )
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  // 资源感知：打开弹窗时查询机器可用内存，据此限制并发度上限
  const [capacity, setCapacity] = useState<SystemCapacity | null>(null)
  useEffect(() => {
    let stopped = false
    api.getSystemCapacity().then((result) => { if (!stopped) setCapacity(result) }).catch(() => {})
    return () => { stopped = true }
  }, [])
  const concurrencyMax = capacity ? Math.max(1, Math.min(20, capacity.max_concurrency)) : 20
  useEffect(() => {
    if (capacity) setConcurrency((current) => Math.max(1, Math.min(current, capacity.max_concurrency)))
  }, [capacity])
  const casePageSize = typeof window !== 'undefined' && window.innerHeight >= 860 ? 7 : 5
  const casePageCount = Math.max(1, Math.ceil(tests.length / casePageSize))
  const currentCasePage = Math.min(casePage, casePageCount)
  const visibleTests = tests.slice((currentCasePage - 1) * casePageSize, currentCasePage * casePageSize)

  const body = useMemo(() => ({
    project_id: projectId,
    name: name.trim(),
    description: description.trim(),
    concurrency: single ? 1 : concurrency,
    test_cases: tests.map((test) => ({
      test_case_id: test.id,
      max_steps: limits[test.id]?.max_steps ?? test.max_steps,
      timeout: limits[test.id]?.timeout ?? test.timeout,
    })),
  }), [projectId, name, description, concurrency, single, tests, limits])

  const create = async () => {
    setSaving(true)
    setError('')
    try {
      const result = await api.createRunTask(body)
      sessionStorage.removeItem('pendingRunDraft')
      onCreated(result.ref)
    } catch (e) {
      if (e instanceof ApiError && e.code === 'MODEL_NOT_CONFIGURED') {
        sessionStorage.setItem('pendingRunDraft', JSON.stringify({ body, returnTo: location.pathname }))
        Modal.confirm({
          title: '需要配置 Agent 模型',
          content: '当前选择和运行限制已经保留。',
          okText: '前往设置',
          cancelText: '稍后',
          onOk: () => navigate('/settings?setup=agent'),
        })
      } else {
        setError(e instanceof Error ? e.message : String(e))
      }
    } finally {
      setSaving(false)
    }
  }

  const updateLimit = (id: number, patch: Partial<{ max_steps: number; timeout: number }>) => {
    setLimits((current) => ({ ...current, [id]: { ...current[id], ...patch } }))
  }

  return (
    <Modal
      open
      title={single ? '运行测试' : `运行 ${tests.length} 个测试`}
      width={single ? 620 : 760}
      className="run-task-dialog"
      onCancel={onCancel}
      onOk={create}
      okText={saving ? '启动中…' : '开始运行'}
      cancelText="取消"
      confirmLoading={saving}
    >
      <div className="form-stack">
        {error && <Alert type="error" message={error} showIcon />}
        {!single && (
          <div className="form-grid task-meta-grid">
            <label className="field"><span>运行名称</span><Input value={name} onChange={(event) => setName(event.target.value)} /></label>
            <label className="field concurrency-field"><span>并行度</span><InputNumber min={1} max={concurrencyMax} value={concurrency} onChange={(value) => setConcurrency(value ?? 1)} /></label>
            {capacity && (
              <div className={`capacity-hint${capacity.max_concurrency <= 3 ? ' is-tight' : ''}`}>当前可用内存约 {capacity.available_mb} MB，并行度上限 {capacity.max_concurrency}</div>
            )}
            <label className="field full"><span>描述</span><Input.TextArea value={description} autoSize={{ minRows: 2, maxRows: 4 }} onChange={(event) => setDescription(event.target.value)} /></label>
          </div>
        )}
        <div className={`run-case-options${showCaseOptions ? ' is-open' : ''}`}>
          <button type="button" className="run-case-toggle" aria-expanded={showCaseOptions} onClick={() => setShowCaseOptions((value) => !value)}>
            <span>逐项调整运行限制 <small>可选</small></span><b>{showCaseOptions ? '收起' : `展开 · ${tests.length} 个测试`}</b>
          </button>
          {showCaseOptions && <div className="run-case-list">
            <div className="run-case-head"><span>测试列表</span><span>运行限制</span></div>
            {visibleTests.map((test) => {
              const limit = limits[test.id]
              return (
                <div className="run-case-row" key={test.id}>
                  <div><strong>{test.name}</strong><small>#{test.id}</small></div>
                  <div className="inline-limits">
                    <label><InputNumber min={1} max={100} value={limit.max_steps} onChange={(value) => updateLimit(test.id, { max_steps: value ?? test.max_steps })} /><span>步</span></label>
                    <label><InputNumber min={60} max={3600} step={60} value={limit.timeout} onChange={(value) => updateLimit(test.id, { timeout: value ?? test.timeout })} /><span>秒</span></label>
                  </div>
                </div>
              )
            })}
            {tests.length > casePageSize && <Pagination className="run-case-pagination" current={currentCasePage} pageSize={casePageSize} total={tests.length} hideOnSinglePage showSizeChanger={false} onChange={setCasePage} />}
          </div>}
        </div>
      </div>
    </Modal>
  )
}
