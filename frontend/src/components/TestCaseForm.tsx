import { useState } from 'react'
import { Button, Input, InputNumber, Modal, Select, Space } from 'antd'
import { api, AssertionInput } from '../api'

const EMPTY_ASSERTION: AssertionInput = { kind: 'url_contains', target: '' }

interface Props {
  projectId: number
  onCreated: (tcId: number) => void
  onCancel: () => void
}

/** 新增测试用例弹窗：名称 / start_url（可留空）/ 目标 / 可选硬断言 / 护栏参数 */
export default function TestCaseForm({ projectId, onCreated, onCancel }: Props) {
  const [form, setForm] = useState({
    name: '',
    start_url: '',
    goal: '',
    max_steps: 25,
    timeout: 120,
  })
  const [assertions, setAssertions] = useState<AssertionInput[]>([])
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const createTestCase = async () => {
    if (!form.name.trim() || !form.goal.trim()) {
      setError('名称 / 测试目标 必填')
      return
    }
    setSaving(true)
    try {
      const tc = await api.createTestCase({
        project_id: projectId,
        ...form,
        assertions: assertions.filter((a) => a.target.trim() !== ''),
      })
      onCreated(tc.id)
    } catch (e) {
      setError(String(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      title="新增测试用例"
      open
      onOk={createTestCase}
      onCancel={onCancel}
      okText={saving ? '创建中…' : '保存'}
      cancelText="取消"
      confirmLoading={saving}
      width={640}
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        {error && <div style={{ color: 'var(--red)' }}>{error}</div>}

        <div>
          <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>名称 *</div>
          <Input
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
            placeholder="如：登录功能测试"
          />
        </div>

        <div>
          <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>
            start_url（相对网站地址的路径，留空 = 测试网站根地址）
          </div>
          <Input
            value={form.start_url}
            onChange={(e) => setForm({ ...form, start_url: e.target.value })}
            placeholder="如 /login.html（可留空）"
          />
        </div>

        <div>
          <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>测试目标 *（AI 据此自主决策动作）</div>
          <Input.TextArea
            value={form.goal}
            onChange={(e) => setForm({ ...form, goal: e.target.value })}
            rows={3}
            placeholder="如：登录网站：输入邮箱和密码，点击 Sign in，进入 dashboard"
          />
        </div>

        <div>
          <div className="muted" style={{ fontSize: 12, marginBottom: 6 }}>
            成功条件（可选，默认空；硬断言由代码执行，在最终结果上拥有否决权）
          </div>
          {assertions.map((a, i) => (
            <Space key={i} style={{ display: 'flex', marginBottom: 6 }}>
              <Select
                value={a.kind}
                onChange={(v) => {
                  const next = [...assertions]
                  next[i] = { ...next[i], kind: v }
                  setAssertions(next)
                }}
                options={[
                  { value: 'url_contains', label: 'URL 包含' },
                  { value: 'text_visible', label: '文本可见' },
                  { value: 'element_visible', label: '元素可见' },
                ]}
                style={{ width: 130 }}
              />
              <Input
                value={a.target}
                onChange={(e) => {
                  const next = [...assertions]
                  next[i] = { ...next[i], target: e.target.value }
                  setAssertions(next)
                }}
                placeholder={a.kind === 'url_contains' ? '如：dashboard.html' : '如：Welcome'}
                style={{ flex: 1 }}
              />
              <Button size="small" onClick={() => setAssertions(assertions.filter((_, j) => j !== i))}>
                删除
              </Button>
            </Space>
          ))}
          <Button size="small" onClick={() => setAssertions([...assertions, { ...EMPTY_ASSERTION }])}>
            + 加一条断言
          </Button>
        </div>

        <Space>
          <span className="muted" style={{ fontSize: 12 }}>max_steps</span>
          <InputNumber
            value={form.max_steps}
            onChange={(v) => setForm({ ...form, max_steps: v ?? 25 })}
            style={{ width: 80 }}
          />
          <span className="muted" style={{ fontSize: 12 }}>timeout(秒)</span>
          <InputNumber
            value={form.timeout}
            onChange={(v) => setForm({ ...form, timeout: v ?? 120 })}
            style={{ width: 90 }}
          />
        </Space>
      </div>
    </Modal>
  )
}
