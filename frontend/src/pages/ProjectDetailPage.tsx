import { useEffect, useMemo, useRef, useState } from 'react'
import { Dropdown, Input, Modal, Segmented } from 'antd'
import { ArchiveRestore, Copy, MoreHorizontal, Play, Plus, Search } from 'lucide-react'
import { useNavigate, useParams } from 'react-router-dom'
import { api, ProjectOverview, ProjectTestCase, TestCaseDetail } from '../api'
import { BackButton, Breadcrumbs, EmptyState, ErrorBanner } from '../components/Page'
import ProjectFormModal from '../components/ProjectFormModal'
import RunTaskDialog, { RunnableTest } from '../components/RunTaskDialog'
import StatusBadge from '../components/StatusBadge'
import TestCaseForm from '../components/TestCaseForm'
import { ASSERTION_LABEL, relativeTime } from '../utils'

type TestScope = 'active' | 'archived'
type StatusFilter = 'all' | 'failed' | 'review'

export default function ProjectDetailPage() {
  const navigate = useNavigate()
  const projectId = Number(useParams().projectId)
  const [project, setProject] = useState<ProjectOverview | null>(null)
  const [testScope, setTestScope] = useState<TestScope>('active')
  const [filter, setFilter] = useState<StatusFilter>('all')
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [editingProject, setEditingProject] = useState(false)
  const [editingTest, setEditingTest] = useState<TestCaseDetail | null | undefined>(undefined)
  const [runTests, setRunTests] = useState<RunnableTest[] | null>(null)
  const [runName, setRunName] = useState<string | undefined>()
  const restoredDraft = useRef(false)
  const [error, setError] = useState('')

  const load = async () => {
    try {
      setProject(await api.getProject(projectId, testScope))
      setError('')
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }
  useEffect(() => { setSelected(new Set()); load() }, [projectId, testScope])

  useEffect(() => {
    if (!project || restoredDraft.current) return
    const raw = sessionStorage.getItem('pendingRunDraft')
    if (!raw) return
    try {
      const draft = JSON.parse(raw)
      if (draft.returnTo !== window.location.pathname || draft.body.project_id !== projectId) return
      const specs = new Map<number, { max_steps?: number; timeout?: number }>(draft.body.test_cases.map((item: { test_case_id: number; max_steps?: number; timeout?: number }) => [item.test_case_id, item]))
      const restored = project.test_cases.filter((test) => specs.has(test.id)).map((test) => ({
        id: test.id, name: test.name,
        max_steps: specs.get(test.id)?.max_steps ?? test.max_steps,
        timeout: specs.get(test.id)?.timeout ?? test.timeout,
      }))
      if (restored.length) { setRunTests(restored); setRunName(draft.body.name) }
      restoredDraft.current = true
    } catch { sessionStorage.removeItem('pendingRunDraft') }
  }, [project, projectId])

  const tests = useMemo(() => {
    const needle = query.trim().toLowerCase()
    return (project?.test_cases ?? []).filter((test) => {
      if (filter !== 'all' && test.latest_status !== filter) return false
      return !needle || `${test.name} ${test.goal}`.toLowerCase().includes(needle)
    })
  }, [project, filter, query])

  const passRate = project?.runs_total ? Math.round(project.runs_passed / project.runs_total * 100) : null

  const openEditTest = async (test: ProjectTestCase) => {
    try { setEditingTest(await api.getTestCase(test.id)) }
    catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  const copyTest = async (test: ProjectTestCase) => {
    try {
      const copy = await api.copyTestCase(test.id)
      await load()
      navigate(`/projects/${projectId}/tests/${copy.id}`)
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  const archiveTest = (test: ProjectTestCase) => {
    Modal.confirm({
      title: `归档“${test.name}”？`,
      content: '历史运行仍会保留，但归档后不能继续运行该测试。',
      okText: '确认归档', cancelText: '取消', okButtonProps: { danger: true },
      onOk: async () => { await api.archiveTestCase(test.id); await load() },
    })
  }

  const restoreTest = async (test: ProjectTestCase) => {
    try { await api.restoreTestCase(test.id); await load() }
    catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  const startSelected = () => {
    const runnable = project?.test_cases.filter((test) => selected.has(test.id)).map((test) => ({
      id: test.id, name: test.name, max_steps: test.max_steps, timeout: test.timeout,
    })) ?? []
    if (runnable.length) setRunTests(runnable)
  }

  const startOne = (test: ProjectTestCase) => setRunTests([{
    id: test.id, name: test.name, max_steps: test.max_steps, timeout: test.timeout,
  }])

  if (!project && !error) return <div className="panel loading-panel">加载中…</div>

  return (
    <div className="page project-detail-page">
      <Breadcrumbs items={[{ label: '项目管理', to: '/projects' }, { label: project?.name ?? '项目详情' }]} />
      <BackButton fallback="/projects" label="返回项目列表" />
      {error && <ErrorBanner message={error} />}
      {project && (
        <>
          <header className="project-hero panel">
            <div className="project-identity">
              <div><div className="title-row"><h1>{project.name}</h1>{project.archived_at ? <span className="archive-badge">已归档</span> : <span className="availability-badge"><i />可访问</span>}</div><p className="project-url">{project.base_url.replace(/^https?:\/\//, '')}</p><p>最近运行 {relativeTime(project.latest_run_at)}</p></div>
            </div>
            <div className="summary-strip">
              <div><span>测试用例</span><strong>{project.test_cases.length}</strong></div>
              <div><span>通过率</span><strong className="passed">{passRate == null ? '—' : `${passRate}%`}</strong></div>
              <div><span>失败</span><strong className="failed">{project.runs_failed}</strong></div>
              <div><span>待复核</span><strong className="review">{project.runs_review}</strong></div>
            </div>
            <div className="header-actions">
              {project.archived_at ? (
                <button type="button" className="button secondary" onClick={async () => { await api.restoreProject(project.id); await load() }}><ArchiveRestore size={15} /> 恢复项目</button>
              ) : (
                <>
                  <button type="button" className="button secondary" onClick={() => setEditingProject(true)}>编辑项目</button>
                  <button type="button" className="button subdued-primary" onClick={() => setEditingTest(null)}><Plus size={15} /> 新建测试</button>
                </>
              )}
            </div>
          </header>

          <section className="panel list-panel">
            <div className="list-toolbar project-tests-toolbar">
              <div className="section-title">测试用例 <span>{tests.length}</span></div>
              <div className="filter-pills">
                {(['all', 'failed', 'review'] as StatusFilter[]).map((value) => (
                  <button key={value} type="button" className={filter === value ? 'active' : ''} onClick={() => setFilter(value)}>
                    {value === 'all' ? '全部' : value === 'failed' ? '失败' : '待复核'}
                  </button>
                ))}
              </div>
              <Segmented size="small" value={testScope} onChange={(value) => setTestScope(value as TestScope)} options={[{ value: 'active', label: '使用中' }, { value: 'archived', label: '已归档' }]} />
              <Input className="table-search" prefix={<Search size={14} />} value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索测试名称" allowClear />
              {selected.size > 0 && testScope === 'active' && !project.archived_at && <button type="button" className="button solid-action" onClick={startSelected}><Play size={14} /> 运行选中 {selected.size}</button>}
            </div>

            {tests.length ? (
              <div className="data-table-wrap">
                <table className="data-table test-table">
                  <thead><tr><th className="check-cell"><input type="checkbox" aria-label="选择全部测试" checked={tests.length > 0 && tests.every((test) => selected.has(test.id))} onChange={(event) => setSelected(event.target.checked ? new Set(tests.map((test) => test.id)) : new Set())} /></th><th>测试名称与目标</th><th>确定性校验</th><th>最近结果</th><th>最近运行</th><th className="align-right">操作</th></tr></thead>
                  <tbody>{tests.map((test) => (
                    <tr key={test.id} onClick={() => navigate(`/projects/${projectId}/tests/${test.id}`)}>
                      <td className="check-cell" onClick={(event) => event.stopPropagation()}><input type="checkbox" aria-label={`选择 ${test.name}`} checked={selected.has(test.id)} onChange={(event) => setSelected((current) => { const next = new Set(current); event.target.checked ? next.add(test.id) : next.delete(test.id); return next })} /></td>
                      <td><strong className="test-name">{test.name}</strong><small>{test.goal}</small></td>
                      <td>{test.assertions.length ? <div className="assertion-summary">{test.assertions.slice(0, 2).map((item, index) => <span key={index}>{ASSERTION_LABEL[item.kind]} {item.target}</span>)}{test.assertions.length > 2 && <small>+{test.assertions.length - 2}</small>}</div> : <span className="muted">—</span>}</td>
                      <td>{test.latest_status ? <StatusBadge status={test.latest_status} /> : <span className="muted">未运行</span>}</td>
                      <td><span className="muted">{relativeTime(test.latest_run_at)}</span></td>
                      <td className="align-right" onClick={(event) => event.stopPropagation()}>
                        <div className="row-actions">
                          {testScope === 'active' && !project.archived_at && (test.latest_status === 'running' && test.latest_run_id ? (
                            <button type="button" className="button row-run" onClick={() => navigate(`/projects/${projectId}/tests/${test.id}/runs/${test.latest_run_id}`)}>查看运行</button>
                          ) : <button type="button" className="button row-run" onClick={() => startOne(test)}><Play size={13} /> 运行</button>)}
                          <Dropdown trigger={['click']} menu={{ items: testScope === 'archived' ? [
                            { key: 'restore', label: '恢复测试', icon: <ArchiveRestore size={14} />, onClick: () => restoreTest(test) },
                          ] : [
                            { key: 'edit', label: '编辑测试', onClick: () => openEditTest(test) },
                            { key: 'copy', label: '复制测试', icon: <Copy size={14} />, onClick: () => copyTest(test) },
                            { key: 'archive', label: '归档测试', danger: true, onClick: () => archiveTest(test) },
                          ] }}><button type="button" className="icon-button" aria-label={`${test.name}的更多操作`}><MoreHorizontal size={17} /></button></Dropdown>
                        </div>
                      </td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            ) : (
              <EmptyState icon={<Plus size={28} />} title={testScope === 'archived' ? '没有已归档测试' : query || filter !== 'all' ? '没有符合条件的测试用例' : '还没有测试用例'} description={!query && filter === 'all' && testScope === 'active' ? '使用右上角的加号创建第一个测试。' : undefined} />
            )}
          </section>

          {editingProject && <ProjectFormModal existing={project} onCancel={() => setEditingProject(false)} onSaved={() => { setEditingProject(false); load() }} onArchived={() => navigate('/projects')} />}
          {editingTest !== undefined && <TestCaseForm projectId={projectId} baseUrl={project.base_url} existing={editingTest} onCancel={() => setEditingTest(undefined)} onSaved={(test) => { setEditingTest(undefined); load(); navigate(`/projects/${projectId}/tests/${test.id}`) }} onArchived={() => { setEditingTest(undefined); load() }} />}
          {runTests && <RunTaskDialog projectId={projectId} tests={runTests} defaultName={runName} onCancel={() => { setRunTests(null); setRunName(undefined); sessionStorage.removeItem('pendingRunDraft') }} onCreated={(ref) => navigate(`/projects/${projectId}/tasks/${ref}`)} />}
        </>
      )}
    </div>
  )
}
