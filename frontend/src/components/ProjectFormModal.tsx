import { useMemo, useState } from 'react'
import { Alert, Input, Modal } from 'antd'
import { api, ProjectOverview, ProjectSummary } from '../api'

type ExistingProject = Pick<ProjectOverview | ProjectSummary, 'id' | 'name' | 'description' | 'base_url'>

export default function ProjectFormModal({ existing, onSaved, onArchived, onCancel }: {
  existing?: ExistingProject | null
  onSaved: (project: ProjectSummary) => void
  onArchived?: () => void
  onCancel: () => void
}) {
  const [name, setName] = useState(existing?.name ?? '')
  const [baseUrl, setBaseUrl] = useState(existing?.base_url ?? 'http://localhost:8000')
  const [description, setDescription] = useState(existing?.description ?? '')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const addressChanged = useMemo(
    () => Boolean(existing && baseUrl.trim() !== existing.base_url),
    [existing, baseUrl],
  )

  const save = async () => {
    if (!name.trim() || !baseUrl.trim()) {
      setError('项目名称和网站地址不能为空')
      return
    }
    setSaving(true)
    setError('')
    try {
      const body = { name: name.trim(), base_url: baseUrl.trim(), description: description.trim() }
      const result = existing ? await api.updateProject(existing.id, body) : await api.createProject(body)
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
      content: '项目和测试会从日常列表隐藏，历史运行仍会保留。',
      okText: '确认归档',
      cancelText: '取消',
      okButtonProps: { danger: true },
      onOk: async () => {
        await api.archiveProject(existing.id)
        onArchived?.()
      },
    })
  }

  return (
    <Modal
      open
      title={existing ? '编辑项目' : '新建项目'}
      width={560}
      onCancel={onCancel}
      onOk={save}
      confirmLoading={saving}
      okText={existing ? '保存更改' : '创建项目'}
      cancelText="取消"
      footer={(_, { OkBtn, CancelBtn }) => (
        <div className="modal-footer-split">
          <div>{existing && <button type="button" className="danger-text" onClick={archive}>归档项目</button>}</div>
          <div className="modal-footer-actions"><CancelBtn /><OkBtn /></div>
        </div>
      )}
    >
      <div className="form-stack">
        {error && <Alert type="error" message={error} showIcon />}
        <label className="field">
          <span>项目名称 <b>*</b></span>
          <Input value={name} onChange={(event) => setName(event.target.value)} autoFocus />
        </label>
        <label className="field">
          <span>网站地址 <b>*</b></span>
          <Input value={baseUrl} onChange={(event) => setBaseUrl(event.target.value)} placeholder="https://example.com" />
          {addressChanged && <small className="field-notice">地址变更只影响后续运行，历史运行仍保留原地址。</small>}
        </label>
        <label className="field">
          <span>项目描述</span>
          <Input.TextArea value={description} onChange={(event) => setDescription(event.target.value)} rows={3} />
        </label>
      </div>
    </Modal>
  )
}
