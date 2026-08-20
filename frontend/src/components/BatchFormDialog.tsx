import { useState } from 'react'
import { Alert, Input, InputNumber, Modal } from 'antd'
import { api } from '../api'

interface Props {
  projectId: number
  testCaseIds: number[]
  defaultName?: string
  onCreated: (batchId: number) => void
  onCancel: () => void
}

/** 批次表单弹窗：名称 + 描述 + 并行度（用例已在项目页勾选） */
export default function BatchFormDialog({ projectId, testCaseIds, defaultName, onCreated, onCancel }: Props) {
  const [name, setName] = useState(defaultName ?? `回归-${new Date().toISOString().slice(0, 10)}`)
  const [description, setDescription] = useState('')
  const [concurrency, setConcurrency] = useState(1)
  const [timeoutOverride, setTimeoutOverride] = useState<number | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const create = async () => {
    if (!name.trim()) {
      setError('批次名必填')
      return
    }
    setSaving(true)
    try {
      const b = await api.createBatch({
        project_id: projectId,
        name: name.trim(),
        description: description.trim(),
        test_case_ids: testCaseIds,
        concurrency,
        timeout_override: timeoutOverride,
      })
      onCreated(b.id)
    } catch (e) {
      setError(String(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      title="新建测试批次"
      open
      onOk={create}
      onCancel={onCancel}
      okText={saving ? '创建中…' : '运行'}
      cancelText="取消"
      confirmLoading={saving}
      width={520}
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        {error && <Alert type="error" message={error} showIcon />}
        <div>
          <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>
            批次名 *（将运行 {testCaseIds.length} 个测试用例）
          </div>
          <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="如：回归-08-20" />
        </div>
        <div>
          <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>描述</div>
          <Input.TextArea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            rows={2}
            placeholder="本次测试的具体说明（可选）"
          />
        </div>
        <div>
          <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>并行度</div>
          <InputNumber
            min={1}
            value={concurrency}
            onChange={(v) => setConcurrency(v ?? 1)}
            style={{ width: 90 }}
          />
          {concurrency > 5 && (
            <div className="muted" style={{ fontSize: 12, marginTop: 4, color: 'var(--amber)' }}>
              ⚠ 并行度大于 5 会显著占用浏览器与 LLM 资源，建议 ≤5
            </div>
          )}
        </div>
        <div>
          <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>
            Timeout 覆盖（秒，留空 = 使用各用例默认值）
          </div>
          <InputNumber
            min={1}
            value={timeoutOverride}
            onChange={(v) => setTimeoutOverride(v ?? null)}
            placeholder="默认"
            style={{ width: 90 }}
          />
          <span className="muted" style={{ fontSize: 12, marginLeft: 8 }}>
            仅本批次生效，不改测试用例默认值
          </span>
        </div>
      </div>
    </Modal>
  )
}
