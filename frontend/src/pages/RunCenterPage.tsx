import { useEffect, useRef, useState } from 'react'
import { Dropdown, Input, Modal, Pagination } from 'antd'
import { MoreHorizontal, RotateCcw, Search } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { api, RunTask } from '../api'
import { Breadcrumbs, EmptyState, ErrorBanner } from '../components/Page'
import Elapsed from '../components/Elapsed'
import RunTaskDetailModal from '../components/RunTaskDetailModal'
import RunTaskDialog, { RunnableTest } from '../components/RunTaskDialog'
import StatusIndicator from '../components/StatusIndicator'
import { useAdaptivePageSize } from '../useAdaptivePageSize'
import { formatDuration, relativeTime } from '../utils'

type Filter = 'all' | 'running' | 'attention' | 'completed'
type KindFilter = 'all' | 'single' | 'batch'

export default function RunCenterPage() {
  const navigate = useNavigate()
  const listPanelRef = useRef<HTMLElement>(null)
  const [tasks, setTasks] = useState<RunTask[]>([])
  const [filter, setFilter] = useState<Filter>('all')
  const [kindFilter, setKindFilter] = useState<KindFilter>('all')
  const [query, setQuery] = useState('')
  const [debouncedQuery, setDebouncedQuery] = useState('')
  const [page, setPage] = useState(1)
  const [total, setTotal] = useState(0)
  const [summary, setSummary] = useState({ total: 0, running: 0, attention: 0, today: 0 })
  const [refreshKey, setRefreshKey] = useState(0)
  const [selectedBatchRef, setSelectedBatchRef] = useState<string | null>(null)
  const [rerun, setRerun] = useState<{ projectId: number; tests: RunnableTest[]; name: string } | null>(null)
  const [error, setError] = useState('')
  const pageSize = useAdaptivePageSize(listPanelRef, { initialReservedHeight: 310, totalItems: total })

  useEffect(() => { setPage(1) }, [pageSize])

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(query.trim()), 250)
    return () => window.clearTimeout(timer)
  }, [query])

  useEffect(() => {
    let stopped = false
    const load = async () => {
      try {
        const result = await api.listRunTasksPage({
          page,
          pageSize,
          status: filter === 'all' ? undefined : filter,
          q: debouncedQuery || undefined,
          kind: kindFilter === 'all' ? undefined : kindFilter,
        })
        if (stopped) return
        setTasks(result.items)
        setTotal(result.total)
        setSummary(result.summary)
        if (result.page !== page) setPage(result.page)
        setError('')
      } catch (e) {
        if (!stopped) setError(e instanceof Error ? e.message : String(e))
      }
    }
    load()
    const timer = window.setInterval(load, 4000)
    return () => { stopped = true; window.clearInterval(timer) }
  }, [filter, kindFilter, debouncedQuery, page, pageSize, refreshKey])

  const cancel = (task: RunTask) => Modal.confirm({
    title: `取消“${task.name}”？`,
    content: '已完成结果会保留，正在执行的测试将停止，等待中的测试不会开始。',
    okText: '取消运行', cancelText: '继续运行', okButtonProps: { danger: true },
    onOk: async () => { await api.cancelRunTask(task.ref); setRefreshKey((value) => value + 1) },
  })

  const openTask = (task: RunTask) => {
    if (task.kind === 'batch') setSelectedBatchRef(task.ref)
    else navigate(`/run-center/${task.ref}`)
  }

  const prepareRerun = async (task: RunTask) => {
    try {
      const detail = await api.getRunTask(task.ref)
      const current = await Promise.all(detail.runs.map((run) => api.getTestCase(run.test_case_id)))
      setRerun({
        projectId: task.project_id,
        name: task.kind === 'single' ? current[0].name : `${task.name} - 重跑`,
        tests: current.filter((test) => !test.archived_at).map((test) => ({ id: test.id, name: test.name, max_steps: test.max_steps, timeout: test.timeout })),
      })
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  return (
    <div className="page run-center-page">
      <Breadcrumbs items={[{ label: '运行中心' }]} />
      <header className="page-header"><div><h1>运行中心</h1><p>统一查看单次和批量测试的执行进度与结果</p></div><div className="page-inline-summary"><strong>{summary.running}</strong> 个正在运行 <i /> <strong>{summary.attention}</strong> 个待处理 <i /> 今日 <strong>{summary.today}</strong> 次</div></header>
      {error && <ErrorBanner message={error} />}
      <section className="panel list-panel" ref={listPanelRef}>
        <div className="list-toolbar">
          <div className="filter-pills">
            {(['running', 'attention', 'all', 'completed'] as Filter[]).map((value) => (
              <button type="button" key={value} className={filter === value ? 'active' : ''} onClick={() => { setFilter(value); setPage(1) }}>
                {value === 'all' ? '全部' : value === 'running' ? '运行中' : value === 'attention' ? '需关注' : '已完成'}
              </button>
            ))}
          </div>
          <div className="filter-pills" role="group" aria-label="任务类型">
            {(['all', 'batch', 'single'] as KindFilter[]).map((value) => (
              <button type="button" key={value} className={kindFilter === value ? 'active' : ''} onClick={() => { setKindFilter(value); setPage(1) }}>
                {value === 'all' ? '全部类型' : value === 'batch' ? '批量' : '单次'}
              </button>
            ))}
          </div>
          <Input className="table-search wide" prefix={<Search size={14} />} placeholder="搜索任务或项目" value={query} onChange={(event) => { setQuery(event.target.value); setPage(1) }} allowClear />
        </div>
        {tasks.length ? (
          <>
            <div className="data-table-wrap"><table className="data-table run-center-table"><thead><tr><th>运行任务</th><th>项目</th><th>进度</th><th>状态</th><th>耗时</th><th className="align-right">操作</th></tr></thead><tbody>{tasks.map((task) => (
              <tr key={task.ref} onClick={() => openTask(task)}>
                <td><div className="name-cell"><span className={`kind-tag is-${task.kind}`}>{task.kind === 'single' ? '单次' : '批量'}</span><strong>{task.name}</strong></div><small>{task.display_id} · {relativeTime(task.created_at)}</small></td>
                <td><strong>{task.project_name || '已删除项目'}</strong>{task.project_archived_at && <small>已归档</small>}</td>
                <td><div className="progress-cell"><div className="progress-track"><span style={{ width: `${task.test_count ? task.done_count / task.test_count * 100 : 0}%` }} /></div><small>{task.done_count}/{task.test_count}</small></div></td>
                <td><StatusIndicator status={task.status} runningLabel={task.status === 'running' ? <Elapsed since={task.created_at} /> : undefined} /></td>
                <td>{task.status === 'running' ? '—' : formatDuration(task.duration)}</td>
                <td className="align-right" onClick={(event) => event.stopPropagation()}>
                  <Dropdown trigger={['click']} menu={{ items: task.status === 'running' ? [
                    { key: 'open', label: '查看详情', onClick: () => openTask(task) },
                    { key: 'cancel', label: '取消运行', danger: true, onClick: () => cancel(task) },
                  ] : [
                    { key: 'open', label: '查看详情', onClick: () => openTask(task) },
                    { key: 'rerun', label: '重新运行', icon: <RotateCcw size={14} />, onClick: () => prepareRerun(task) },
                  ] }}><button type="button" className="icon-button"><MoreHorizontal size={17} /></button></Dropdown>
                </td>
              </tr>
            ))}</tbody></table></div>
            {total > pageSize && <Pagination className="table-pagination" current={page} pageSize={pageSize} total={total} hideOnSinglePage showSizeChanger={false} showTotal={(count, range) => `${range[0]}–${range[1]} / 共 ${count} 个`} onChange={setPage} />}
          </>
        ) : (
          <EmptyState icon={<RotateCcw size={26} />} title={summary.total ? '没有符合条件的运行任务' : '还没有运行记录'} description={summary.total ? undefined : '从项目或测试用例发起运行后，记录会显示在这里。'} />
        )}
      </section>
      {selectedBatchRef && <RunTaskDetailModal key={selectedBatchRef} taskRef={selectedBatchRef} onClose={() => setSelectedBatchRef(null)} onChanged={() => setRefreshKey((value) => value + 1)} onOpenTask={setSelectedBatchRef} />}
      {rerun && rerun.tests.length > 0 && <RunTaskDialog projectId={rerun.projectId} tests={rerun.tests} defaultName={rerun.name} onCancel={() => setRerun(null)} onCreated={(ref) => { const isBatch = rerun.tests.length > 1; setRerun(null); isBatch ? setSelectedBatchRef(ref) : navigate(`/run-center/${ref}`) }} />}
    </div>
  )
}
