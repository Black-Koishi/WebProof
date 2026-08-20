import { useState } from 'react'
import { api, AssertionInput } from '../api'

const EMPTY_ASSERTION: AssertionInput = { kind: 'url_contains', target: '' }

interface Props {
  projectId: number
  onCreated: (tcId: number) => void
  onCancel: () => void
}

/** 新建 Test Case 表单：名称 / start_url / 目标 / 可选硬断言 / 护栏参数 */
export default function TestCaseForm({ projectId, onCreated, onCancel }: Props) {
  const [form, setForm] = useState({
    name: '',
    start_url: '/login.html',
    goal: '',
    max_steps: 25,
    timeout: 120,
  })
  const [assertions, setAssertions] = useState<AssertionInput[]>([
    { ...EMPTY_ASSERTION },
    { kind: 'text_visible', target: '' },
  ])
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const createTestCase = async () => {
    if (!form.name.trim() || !form.start_url.trim() || !form.goal.trim()) {
      setError('名称 / start_url / 测试目标 必填')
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
    <div className="card">
      <h3 style={{ margin: '0 0 12px' }}>新建 Test Case</h3>
      {error && <div style={{ color: 'var(--red)', marginBottom: 8 }}>{error}</div>}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
        <label className="muted" style={{ fontSize: 12 }}>
          名称
          <input
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
            placeholder="如：登录功能测试"
            style={{ display: 'block', width: '100%', marginTop: 4 }}
          />
        </label>
        <label className="muted" style={{ fontSize: 12 }}>
          start_url（相对网站地址的路径）
          <input
            value={form.start_url}
            onChange={(e) => setForm({ ...form, start_url: e.target.value })}
            placeholder="/login.html"
            style={{ display: 'block', width: '100%', marginTop: 4 }}
          />
        </label>
      </div>
      <label className="muted" style={{ fontSize: 12, display: 'block', marginTop: 10 }}>
        测试目标（自然语言，AI 据此自主决策动作）
        <textarea
          value={form.goal}
          onChange={(e) => setForm({ ...form, goal: e.target.value })}
          placeholder="如：登录网站：输入邮箱和密码，点击 Sign in，进入 dashboard"
          rows={2}
          style={{ display: 'block', width: '100%', marginTop: 4, background: 'var(--bg)', color: 'var(--text)', border: '1px solid var(--border)', borderRadius: 6, padding: 8 }}
        />
      </label>

      <div style={{ marginTop: 12 }}>
        <div className="muted" style={{ fontSize: 12, marginBottom: 6 }}>
          成功条件（可选，可以为空；硬断言由代码执行，在最终结果上拥有否决权。
          语义判断由 AI 在测试过程中持续进行，不需要在这里配置）
        </div>
        {assertions.map((a, i) => (
          <div key={i} className="row" style={{ marginBottom: 6 }}>
            <select
              value={a.kind}
              onChange={(e) => {
                const next = [...assertions]
                next[i] = { ...next[i], kind: e.target.value as AssertionInput['kind'] }
                setAssertions(next)
              }}
            >
              <option value="url_contains">URL 包含</option>
              <option value="text_visible">文本可见</option>
              <option value="element_visible">元素可见</option>
            </select>
            <input
              className="grow"
              value={a.target}
              onChange={(e) => {
                const next = [...assertions]
                next[i] = { ...next[i], target: e.target.value }
                setAssertions(next)
              }}
              placeholder={
                a.kind === 'url_contains' ? '如：dashboard.html' : '如：Welcome'
              }
            />
            <button
              className="secondary"
              onClick={() => setAssertions(assertions.filter((_, j) => j !== i))}
            >
              删除
            </button>
          </div>
        ))}
        {assertions.length === 0 && (
          <div className="muted" style={{ fontSize: 12, marginBottom: 6 }}>
            （未配置成功条件：结果完全由 AI 语义判断 + 护栏决定）
          </div>
        )}
        <button
          className="secondary"
          onClick={() => setAssertions([...assertions, { ...EMPTY_ASSERTION }])}
        >
          + 加一条断言
        </button>
      </div>

      <div className="row" style={{ marginTop: 12 }}>
        <label className="muted" style={{ fontSize: 12 }}>
          max_steps
          <input
            type="number"
            value={form.max_steps}
            onChange={(e) => setForm({ ...form, max_steps: Number(e.target.value) })}
            style={{ width: 70, marginLeft: 6 }}
          />
        </label>
        <label className="muted" style={{ fontSize: 12 }}>
          timeout(秒)
          <input
            type="number"
            value={form.timeout}
            onChange={(e) => setForm({ ...form, timeout: Number(e.target.value) })}
            style={{ width: 70, marginLeft: 6 }}
          />
        </label>
        <div className="grow" />
        <button className="secondary" onClick={onCancel} disabled={saving}>
          取消
        </button>
        <button onClick={createTestCase} disabled={saving}>
          {saving ? '创建中…' : '保存 Test Case'}
        </button>
      </div>
    </div>
  )
}
