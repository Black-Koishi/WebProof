import { useState } from 'react'
import { Alert, Collapse, Input, InputNumber, Modal, Select } from 'antd'
import { Plus, X } from 'lucide-react'
import { api, AssertionInput, TestCaseDetail } from '../api'

const EMPTY_ASSERTION: AssertionInput = { kind: 'url_contains', target: '' }

export default function TestCaseForm({ projectId, baseUrl, existing, onSaved, onArchived, onCancel }: {
  projectId: number
  baseUrl: string
  existing?: TestCaseDetail | null
  onSaved: (test: TestCaseDetail) => void
  onArchived?: () => void
  onCancel: () => void
}) {
  const [name, setName] = useState(existing?.name ?? '')
  const [startUrl, setStartUrl] = useState(existing?.start_url ?? '')
  const [goal, setGoal] = useState(existing?.goal ?? '')
  const [maxSteps, setMaxSteps] = useState(existing?.max_steps ?? 25)
  const [timeoutMinutes, setTimeoutMinutes] = useState(Math.max(1, Math.round((existing?.timeout ?? 120) / 60)))
  const [assertions, setAssertions] = useState<AssertionInput[]>(existing?.assertions.map((item) => ({ ...item })) ?? [])
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const save = async () => {
    if (!name.trim() || !goal.trim()) {
      setError('测试名称和测试任务不能为空')
      return
    }
    const cleanAssertions = assertions.filter((item) => item.target.trim()).map((item) => ({ ...item, target: item.target.trim() }))
    setSaving(true)
    setError('')
    try {
      const body = {
        name: name.trim(), start_url: startUrl.trim(), goal: goal.trim(), assertions: cleanAssertions,
        max_steps: maxSteps, timeout: timeoutMinutes * 60,
      }
      const result = existing
        ? await api.updateTestCase(existing.id, body)
        : await api.createTestCase({ project_id: projectId, ...body })
      onSaved(result)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }

  const archive = () => {
    if (!existing) return
    Modal.confirm({
      title: `归档“${existing.name}”？`,
      content: '历史运行仍会保留，但归档后不能继续运行该测试。',
      okText: '确认归档',
      cancelText: '取消',
      okButtonProps: { danger: true },
      onOk: async () => {
        await api.archiveTestCase(existing.id)
        onArchived?.()
      },
    })
  }

  const updateAssertion = (index: number, patch: Partial<AssertionInput>) => {
    setAssertions((current) => current.map((item, itemIndex) => itemIndex === index ? { ...item, ...patch } : item))
  }

  return (
    <Modal
      open
      title={existing ? '编辑测试' : '新建测试'}
      width={720}
      onCancel={onCancel}
      onOk={save}
      okText={existing ? '保存更改' : '创建测试'}
      cancelText="取消"
      confirmLoading={saving}
      footer={(_, { OkBtn, CancelBtn }) => (
        <div className="modal-footer-split">
          <div>{existing && <button type="button" className="danger-text" onClick={archive}>归档测试</button>}</div>
          <div className="modal-footer-actions"><CancelBtn /><OkBtn /></div>
        </div>
      )}
    >
      <div className="form-stack">
        {existing && <div className="inline-note">历史运行保留原测试定义 · 当前 v{existing.revision}</div>}
        {error && <Alert type="error" message={error} showIcon />}
        <div className="form-grid two">
          <label className="field">
            <span>测试名称 <b>*</b></span>
            <Input value={name} onChange={(event) => setName(event.target.value)} autoFocus />
          </label>
          <label className="field">
            <span>起始页面</span>
            <div className="path-input">
              <span title={baseUrl}>{baseUrl.replace(/^https?:\/\//, '')}</span>
              <Input value={startUrl} onChange={(event) => setStartUrl(event.target.value)} placeholder="/" />
            </div>
          </label>
        </div>
        <label className="field">
          <span>测试任务 <b>*</b></span>
          <Input.TextArea value={goal} onChange={(event) => setGoal(event.target.value)} rows={4} />
        </label>

        <section className="form-section">
          <div className="form-section-head">
            <div><strong>确定性校验</strong><span className="optional-tag">可选</span></div>
            <button type="button" className="text-button" onClick={() => setAssertions((current) => [...current, { ...EMPTY_ASSERTION }])}>
              <Plus size={14} /> 添加校验
            </button>
          </div>
          {assertions.length === 0 ? (
            <div className="form-empty-line">无</div>
          ) : assertions.map((assertion, index) => (
            <div className="assertion-row" key={index}>
              <Select
                value={assertion.kind}
                onChange={(kind) => updateAssertion(index, { kind })}
                options={[
                  { value: 'url_contains', label: 'URL 包含' },
                  { value: 'text_visible', label: '文本可见' },
                  { value: 'element_visible', label: '元素可见' },
                ]}
              />
              <Input
                value={assertion.target}
                onChange={(event) => updateAssertion(index, { target: event.target.value })}
                placeholder={assertion.kind === 'element_visible' ? '.todo-list .completed' : assertion.kind === 'url_contains' ? '/dashboard' : 'Welcome'}
              />
              <button type="button" className="icon-button" aria-label="删除校验" onClick={() => setAssertions((current) => current.filter((_, itemIndex) => itemIndex !== index))}>
                <X size={15} />
              </button>
            </div>
          ))}
        </section>

        <Collapse
          ghost
          className="limit-collapse"
          items={[{
            key: 'limits',
            label: <span>运行限制 <small>{maxSteps} 步 · {timeoutMinutes} 分钟</small></span>,
            children: (
              <div className="form-grid two compact">
                <label className="field"><span>最大步骤数</span><InputNumber min={1} max={100} value={maxSteps} onChange={(value) => setMaxSteps(value ?? 25)} /></label>
                <label className="field"><span>超时时间（分钟）</span><InputNumber min={1} max={60} value={timeoutMinutes} onChange={(value) => setTimeoutMinutes(value ?? 2)} /></label>
              </div>
            ),
          }]}
        />
      </div>
    </Modal>
  )
}
