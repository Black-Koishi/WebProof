import { useState } from 'react'
import { Alert, Input, InputNumber, Modal } from 'antd'
import { api } from '../api'

export interface BatchCaseConfig {
  id: number
  name: string
  timeout: number
  max_steps: number
}

interface Props {
  projectId: number
  testCases: BatchCaseConfig[]
  defaultName?: string
  onCreated: (batchId: number) => void
  onCancel: () => void
}

/** 批次表单弹窗：名称 + 描述 + 并行度 + 逐用例执行配置覆盖（留空=用例默认） */
export default function BatchFormDialog({ projectId, testCases, defaultName, onCreated, onCancel }: Props) {
  const [name, setName] = useState(defaultName ?? `回归-${new Date().toISOString().slice(0, 10)}`)
  const [description, setDescription] = useState('')
  const [concurrency, setConcurrency] = useState(1)
  const [configs, setConfigs] = useState<Record<number, { timeout: number | null; max_steps: number | null }>>({})
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const setCfg = (id: number, patch: Partial<{ timeout: number | null; max_steps: number | null }>) => {
    setConfigs((prev) => ({ ...prev, [id]: { ...(prev[id] ?? { timeout: null, max_steps: null }), ...patch } }))
  }

  const create = async () => {
    if (!name.trim()) {
      setError('批次名必填')
      return
    }
    setSaving(true)
    try {
      // 只传被修改的用例配置
      const runConfigs: Record<string, { timeout?: number; max_steps?: number }> = {}
      for (const [idStr, cfg] of Object.entries(configs)) {
        const entry: { timeout?: number; max_steps?: number } = {}
        if (cfg.timeout != null && cfg.timeout > 0) entry.timeout = cfg.timeout
        if (cfg.max_steps != null && cfg.max_steps > 0) entry.max_steps = cfg.max_steps
        if (entry.timeout != null || entry.max_steps != null) runConfigs[idStr] = entry
      }
      const b = await api.createBatch({
        project_id: projectId,
        name: name.trim(),
        description: description.trim(),
        test_case_ids: testCases.map((t) => t.id),
        concurrency,
        run_configs: runConfigs,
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
      width={640}
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        {error && <Alert type="error" message={error} showIcon />}
        <div>
          <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>
            批次名 *（将运行 {testCases.length} 个测试用例）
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
          <div className="muted" style={{ fontSize: 12, marginBottom: 6 }}>
            用例执行配置（可逐个覆盖；留空 = 用该用例当前默认值，不影响默认值本身）
          </div>
          <div style={{ border: '1px solid var(--border)', borderRadius: 8, padding: '8px 12px', maxHeight: 260, overflowY: 'auto' }}>
            <table style={{ border: 'none' }}>
              <thead>
                <tr>
                  <th style={{ borderBottom: 'none' }}>用例</th>
                  <th style={{ width: 90, borderBottom: 'none' }}>timeout(s)</th>
                  <th style={{ width: 100, borderBottom: 'none' }}>max_steps</th>
                </tr>
              </thead>
              <tbody>
                {testCases.map((tc) => {
                  const cfg = configs[tc.id] ?? { timeout: null, max_steps: null }
                  return (
                    <tr key={tc.id}>
                      <td style={{ borderBottom: 'none', fontSize: 13 }}>{tc.name}</td>
                      <td style={{ borderBottom: 'none' }}>
                        <InputNumber
                          size="small"
                          min={1}
                          placeholder={String(tc.timeout)}
                          value={cfg.timeout}
                          onChange={(v) => setCfg(tc.id, { timeout: v })}
                          style={{ width: 80 }}
                        />
                      </td>
                      <td style={{ borderBottom: 'none' }}>
                        <InputNumber
                          size="small"
                          min={1}
                          placeholder={String(tc.max_steps)}
                          value={cfg.max_steps}
                          onChange={(v) => setCfg(tc.id, { max_steps: v })}
                          style={{ width: 90 }}
                        />
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </Modal>
  )
}
