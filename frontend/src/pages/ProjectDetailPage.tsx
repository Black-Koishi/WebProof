import { useEffect, useMemo, useRef, useState } from 'react'
import { Dropdown, Input, InputNumber, Modal, Pagination, Segmented } from 'antd'
import { ArchiveRestore, Copy, ExternalLink, MoreHorizontal, Play, Plus, Search } from 'lucide-react'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, ProjectOverview, ProjectTestCase, TestCaseDetail } from '../api'
import { BackButton, Breadcrumbs, EmptyState, ErrorBanner } from '../components/Page'
import Elapsed from '../components/Elapsed'
import ProjectFormModal from '../components/ProjectFormModal'
import RunTaskDialog, { RunnableTest } from '../components/RunTaskDialog'
import StatusIndicator from '../components/StatusIndicator'
import TestDetailModal from '../components/TestDetailModal'
import TestCaseForm from '../components/TestCaseForm'
import { useAdaptivePageSize } from '../useAdaptivePageSize'
import { relativeTime } from '../utils'

type TestScope = 'active' | 'archived'
type StatusFilter = 'all' | 'failed' | 'review' | 'error'

function relativeTestPath(startUrl: string, baseUrl: string) {
  try {
    const url = new URL(startUrl || '/', baseUrl.endsWith('/') ? baseUrl : `${baseUrl}/`)
    return `${url.pathname}${url.search}${url.hash}` || '/'
  } catch {
    return startUrl || '/'
  }
}

function fullTestUrl(startUrl: string, baseUrl: string) {
  try {
    return new URL(startUrl || '/', baseUrl.endsWith('/') ? baseUrl : `${baseUrl}/`).toString()
  } catch {
    return startUrl || baseUrl
  }
}

export default function ProjectDetailPage() {
  const navigate = useNavigate()
  const location = useLocation()
  const params = useParams()
  const projectId = Number(params.projectId)
  const routeTestId = params.testId ? Number(params.testId) : null
  const listPanelRef = useRef<HTMLElement>(null)
  const [project, setProject] = useState<ProjectOverview | null>(null)
  // 视图状态同步到 URL：返回/刷新时筛选、搜索、页码保持
  const [searchParams, setSearchParams] = useSearchParams()
  const scopes: TestScope[] = ['active', 'archived']
  const testScope = (scopes.includes(searchParams.get('scope') as TestScope) ? searchParams.get('scope') : 'active') as TestScope
  const filters: StatusFilter[] = ['all', 'failed', 'review', 'error']
  const filter = (filters.includes(searchParams.get('status') as StatusFilter) ? searchParams.get('status') : 'all') as StatusFilter
  const query = searchParams.get('q') ?? ''
  const page = Math.max(1, Number(searchParams.get('page')) || 1)
  const patchParams = (patch: Record<string, string | number | null>) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      for (const [key, value] of Object.entries(patch)) {
        if (value === null || value === '' || (typeof value === 'number' && value <= 1)) next.delete(key)
        else next.set(key, String(value))
      }
      return next
    }, { replace: true })
  }
  const setTestScope = (value: TestScope) => patchParams({ scope: value === 'active' ? null : value, page: null, q: null })
  const setFilter = (value: StatusFilter) => patchParams({ status: value === 'all' ? null : value, page: null })
  const setQuery = (value: string) => patchParams({ q: value.trim() || null, page: null })
  const setPage = (value: number) => patchParams({ page: value })
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [editingProject, setEditingProject] = useState(false)
  const [editingTest, setEditingTest] = useState<TestCaseDetail | null | undefined>(undefined)
  // 运行限制行内编辑：哪个用例的哪个字段正在编辑（最大步数 / 超时时间）
  const [editingLimit, setEditingLimit] = useState<{ id: number; field: 'max_steps' | 'timeout'; value: number } | null>(null)
  const [runTests, setRunTests] = useState<RunnableTest[] | null>(null)
  const [runName, setRunName] = useState<string | undefined>()
  const restoredDraft = useRef(false)
  const [error, setError] = useState('')
  const load = async () => {
    try {
      const result = await api.getProject(projectId, testScope)
      setProject(result)
      const availableIds = new Set(result.test_cases.map((test) => test.id))
      setSelected((current) => new Set([...current].filter((id) => availableIds.has(id))))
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
      return !needle || `${test.name} ${test.goal} ${test.start_url}`.toLowerCase().includes(needle)
    })
  }, [project, filter, query])

  const pageSize = useAdaptivePageSize(listPanelRef, { initialReservedHeight: 350, totalItems: tests.length })

  const pageCount = Math.max(1, Math.ceil(tests.length / pageSize))
  const currentPage = Math.min(page, pageCount)
  const pageTests = tests.slice((currentPage - 1) * pageSize, currentPage * pageSize)
  const allTestsSelected = Boolean(project?.test_cases.length) && project!.test_cases.every((test) => selected.has(test.id))

  useEffect(() => { if (page !== currentPage) setPage(currentPage) }, [currentPage, page])

  const judgedTotal = project ? project.runs_passed + project.runs_failed + project.runs_review + project.runs_error : 0
  const passRate = project && judgedTotal ? Math.round(project.runs_passed / judgedTotal * 100) : null

  const selectPage = (checked: boolean) => setSelected((current) => {
    const next = new Set(current)
    pageTests.forEach((test) => checked ? next.add(test.id) : next.delete(test.id))
    return next
  })

  const toggleAllTests = () => setSelected(allTestsSelected
    ? new Set()
    : new Set((project?.test_cases ?? []).map((test) => test.id)))

  const openEditTest = async (test: ProjectTestCase) => {
    try { setEditingTest(await api.getTestCase(test.id)) }
    catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  const startEditLimit = (test: ProjectTestCase, field: 'max_steps' | 'timeout') => {
    setEditingLimit({ id: test.id, field, value: test[field] })
  }

  const saveLimit = async () => {
    if (!editingLimit) return
    const { id, field, value } = editingLimit
    setEditingLimit(null)
    try {
      // 后端更新需要完整字段：先取当前用例再只改对应运行限制
      const full = await api.getTestCase(id)
      await api.updateTestCase(id, {
        name: full.name, start_url: full.start_url, goal: full.goal,
        assertions: full.assertions,
        max_steps: field === 'max_steps' ? value : full.max_steps,
        timeout: field === 'timeout' ? value : full.timeout,
      })
      await load()
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  // 运行限制单元格：未编辑时显示可点击文本，编辑时原地变成输入框
  const renderLimitEditor = (test: ProjectTestCase, field: 'max_steps' | 'timeout', unit: string) => {
    const editing = editingLimit != null && editingLimit.id === test.id && editingLimit.field === field
    if (editing) {
      return (
        <InputNumber
          size="small"
          min={field === 'max_steps' ? 1 : 60}
          max={field === 'max_steps' ? 100 : 3600}
          step={field === 'timeout' ? 60 : 1}
          value={editingLimit!.value}
          autoFocus
          style={{ width: 76 }}
          onFocus={(event) => event.currentTarget.select()}
          onChange={(value) => setEditingLimit((current) => current ? { ...current, value: value ?? current.value } : current)}
          onBlur={saveLimit}
          onPressEnter={saveLimit}
        />
      )
    }
    return (
      <button
        type="button"
        className="limit-edit-cell"
        title={`点击修改${field === 'max_steps' ? '最大步数' : '超时时间'}`}
        onClick={() => startEditLimit(test, field)}
      >
        {test[field]} {unit}
      </button>
    )
  }

  const copyTest = async (test: ProjectTestCase) => {
    try {
      const copy = await api.copyTestCase(test.id)
      await load()
      navigate(`/projects/${projectId}/tests/${copy.id}`, { state: { testModalFromProject: true } })
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  const openTestDetail = (testId: number) => {
    navigate(`/projects/${projectId}/tests/${testId}`, { state: { testModalFromProject: true } })
  }

  const closeTestDetail = () => {
    const state = location.state as { testModalFromProject?: boolean } | null
    if (state?.testModalFromProject) navigate(-1)
    else navigate(`/projects/${projectId}`, { replace: true })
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
              <div>
                <div className="title-row"><h1>{project.name}</h1>{project.archived_at && <span className="archive-badge">已归档</span>}</div>
                <p className={`project-description${project.description ? '' : ' is-empty'}`}>{project.description || '暂无项目说明'}</p>
              </div>
            </div>
            <div className="project-overview">
              <div className="project-base-address">
                <span>基础地址</span>
                <a className="project-base-address-link" href={project.base_url} target="_blank" rel="noopener noreferrer" title={`在新标签页打开 ${project.base_url}`}>
                  <code>{project.base_url}</code><ExternalLink size={13} aria-hidden="true" />
                </a>
              </div>
              <div className="project-meta-line"><span>{project.test_cases.length} 个测试用例</span><i /><span>最近运行 {relativeTime(project.latest_run_at)}</span></div>
            </div>
            <div className="dashboard-result-card project-result-card" aria-label={`通过 ${project.runs_passed}，失败 ${project.runs_failed}，待复核 ${project.runs_review}，错误 ${project.runs_error}`}>
              <div className="dashboard-stat-row">
                <div className="result-stat is-passed"><i className="result-stat-dot" aria-hidden="true" /><span>通过</span><strong>{project.runs_passed}</strong><small>{passRate == null ? '—' : `${passRate}%`}</small></div>
                <div className="result-stat is-failed"><i className="result-stat-dot" aria-hidden="true" /><span>失败</span><strong>{project.runs_failed}</strong></div>
                <div className="result-stat is-review"><i className="result-stat-dot" aria-hidden="true" /><span>待复核</span><strong>{project.runs_review}</strong></div>
                <div className="result-stat is-error"><i className="result-stat-dot" aria-hidden="true" /><span>错误</span><strong>{project.runs_error}</strong></div>
              </div>
              <div className="result-stack" aria-hidden="true">
                <i className="passed" style={{ width: `${judgedTotal ? project.runs_passed / judgedTotal * 100 : 0}%` }} />
                <i className="failed" style={{ width: `${judgedTotal ? project.runs_failed / judgedTotal * 100 : 0}%` }} />
                <i className="review" style={{ width: `${judgedTotal ? project.runs_review / judgedTotal * 100 : 0}%` }} />
                <i className="error" style={{ width: `${judgedTotal ? project.runs_error / judgedTotal * 100 : 0}%` }} />
              </div>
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

          <section className="panel list-panel" ref={listPanelRef}>
            <div className="list-toolbar project-tests-toolbar">
              <div className="section-title">测试用例 <span>{tests.length}</span></div>
              <div className="filter-pills">
                {(['all', 'failed', 'review', 'error'] as StatusFilter[]).map((value) => (
                  <button key={value} type="button" className={filter === value ? 'active' : ''} onClick={() => { setFilter(value); setPage(1) }}>
                    {value === 'all' ? '全部' : value === 'failed' ? '失败' : value === 'review' ? '待复核' : '错误'}
                  </button>
                ))}
              </div>
              <Segmented size="small" value={testScope} onChange={(value) => { setTestScope(value as TestScope); setSelected(new Set()); setPage(1) }} options={[{ value: 'active', label: '使用中' }, { value: 'archived', label: '已归档' }]} />
              <Input className="table-search" prefix={<Search size={14} />} value={query} onChange={(event) => { setQuery(event.target.value); setPage(1) }} placeholder="搜索名称或路径" allowClear />
              <button type="button" className="button secondary" disabled={testScope !== 'active' || Boolean(project.archived_at) || !project.test_cases.length} onClick={toggleAllTests}>{allTestsSelected ? '取消全选' : '全部选中'}</button>
              <button type="button" className="button solid-action" disabled={selected.size === 0 || testScope !== 'active' || Boolean(project.archived_at)} onClick={startSelected}><Play size={14} /> 运行选中 {selected.size}</button>
            </div>

            {tests.length ? (
              <>
                <div className="data-table-wrap">
                  <table className="data-table test-table">
                  <thead><tr><th className="check-cell"><input type="checkbox" aria-label="选择本页测试" checked={pageTests.length > 0 && pageTests.every((test) => selected.has(test.id))} onChange={(event) => selectPage(event.target.checked)} /></th><th>测试用例</th><th>相对地址</th><th>最大步数</th><th>超时时间</th><th>最近结果</th><th>最近运行</th><th className="align-right">操作</th></tr></thead>
                  <tbody>{pageTests.map((test) => (
                    <tr key={test.id} onClick={() => openTestDetail(test.id)}>
                      <td className="check-cell" onClick={(event) => event.stopPropagation()}><input type="checkbox" aria-label={`选择 ${test.name}`} checked={selected.has(test.id)} onChange={(event) => setSelected((current) => { const next = new Set(current); event.target.checked ? next.add(test.id) : next.delete(test.id); return next })} /></td>
                      <td><strong className="test-name">{test.name}</strong></td>
                      <td>
                        <a className="test-url-link" href={fullTestUrl(test.start_url, project.base_url)} target="_blank" rel="noopener noreferrer" title={`在新标签页打开 ${relativeTestPath(test.start_url, project.base_url)}`} onClick={(event) => event.stopPropagation()}>
                          <span>{relativeTestPath(test.start_url, project.base_url)}</span><ExternalLink size={12} aria-hidden="true" />
                        </a>
                      </td>
                      <td onClick={(event) => event.stopPropagation()}>{renderLimitEditor(test, 'max_steps', '步')}</td>
                      <td onClick={(event) => event.stopPropagation()}>{renderLimitEditor(test, 'timeout', '秒')}</td>
                      <td><StatusIndicator status={test.latest_status ?? 'unrun'} runningLabel={test.latest_status === 'running' && (test.latest_run_started_at ?? test.latest_run_at) ? <Elapsed since={(test.latest_run_started_at ?? test.latest_run_at)!} /> : undefined} /></td>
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
                {tests.length > pageSize && <Pagination className="table-pagination" current={currentPage} pageSize={pageSize} total={tests.length} hideOnSinglePage showSizeChanger={false} showTotal={(count, range) => `${range[0]}–${range[1]} / 共 ${count} 个测试`} onChange={setPage} />}
              </>
            ) : (
              <EmptyState icon={<Plus size={28} />} title={testScope === 'archived' ? '没有已归档测试' : query || filter !== 'all' ? '没有符合条件的测试用例' : '还没有测试用例'} description={!query && filter === 'all' && testScope === 'active' ? '使用右上角的加号创建第一个测试。' : undefined} />
            )}
          </section>

          {editingProject && <ProjectFormModal existing={project} onCancel={() => setEditingProject(false)} onSaved={() => { setEditingProject(false); load() }} onArchived={() => navigate('/projects')} />}
          {editingTest !== undefined && <TestCaseForm projectId={projectId} baseUrl={project.base_url} existing={editingTest} onCancel={() => setEditingTest(undefined)} onSaved={() => { setEditingTest(undefined); load() }} onArchived={() => { setEditingTest(undefined); load() }} />}
          {routeTestId != null && Number.isFinite(routeTestId) && <TestDetailModal projectId={projectId} testId={routeTestId} onClose={closeTestDetail} onChanged={load} onNavigateTest={(testId) => navigate(`/projects/${projectId}/tests/${testId}`, { replace: true, state: location.state })} />}
          {runTests && <RunTaskDialog projectId={projectId} tests={runTests} defaultName={runName} onCancel={() => { setRunTests(null); setRunName(undefined); sessionStorage.removeItem('pendingRunDraft') }} onCreated={(ref) => navigate(`/projects/${projectId}/tasks/${ref}`)} />}
        </>
      )}
    </div>
  )
}
