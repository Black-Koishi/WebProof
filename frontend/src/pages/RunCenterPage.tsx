import { useEffect, useMemo, useState } from 'react'
import { Dropdown, Input, Modal, Pagination } from 'antd'
import { MoreHorizontal, RotateCcw, Search } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { api, RunTask } from '../api'
import { Breadcrumbs, EmptyState, ErrorBanner } from '../components/Page'
import RunTaskDialog, { RunnableTest } from '../components/RunTaskDialog'
import StatusBadge from '../components/StatusBadge'
import { formatDuration, relativeTime } from '../utils'

type Filter = 'all' | 'running' | 'attention' | 'completed'

export default function RunCenterPage() {
  const navigate = useNavigate()
  const [tasks, setTasks] = useState<RunTask[]>([])
  const [filter, setFilter] = useState<Filter>('all')
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(1)
  const [rerun, setRerun] = useState<{ projectId: number; tests: RunnableTest[]; name: string } | null>(null)
  const [error, setError] = useState('')
  const pageSize = 20

  const load = async () => {
    try { setTasks(await api.listRunTasks()); setError('') }
    catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }
  useEffect(() => {
    load()
    const timer = window.setInterval(load, 4000)
    return () => window.clearInterval(timer)
  }, [])

  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase()
    return tasks.filter((task) => {
      if (filter === 'running' && task.status !== 'running') return false
      if (filter === 'attention' && !['failed', 'partial', 'review', 'error'].includes(task.status)) return false
      if (filter === 'completed' && ['running', 'queued'].includes(task.status)) return false
      return !needle || `${task.name} ${task.project_name}`.toLowerCase().includes(needle)
    })
  }, [tasks, filter, query])

  useEffect(() => { setPage(1) }, [filter, query])

  const cancel = (task: RunTask) => Modal.confirm({
    title: `取消“${task.name}”？`,
    content: '已完成结果会保留，正在执行的测试将停止，等待中的测试不会开始。',
    okText: '取消运行', cancelText: '继续运行', okButtonProps: { danger: true },
    onOk: async () => { await api.cancelRunTask(task.ref); await load() },
  })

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

  const pageTasks = visible.slice((page - 1) * pageSize, page * pageSize)
  const runningCount = tasks.filter((task) => ['running', 'queued'].includes(task.status)).length
  const attentionCount = tasks.filter((task) => ['failed', 'partial', 'review', 'error'].includes(task.status)).length
  const todayCount = tasks.filter((task) => new Date(task.created_at).toDateString() === new Date().toDateString()).length

  return (
    <div className="page run-center-page">
      <Breadcrumbs items={[{ label: '运行中心' }]} />
      <header className="page-header"><div><h1>运行中心</h1><p>统一查看单次和批量测试的执行进度与结果</p></div><div className="page-inline-summary"><strong>{runningCount}</strong> 个正在运行 <i /> <strong>{attentionCount}</strong> 个待处理 <i /> 今日 <strong>{todayCount}</strong> 次</div></header>
      {error && <ErrorBanner message={error} />}
      <section className="panel list-panel">
        <div className="list-toolbar">
          <div className="filter-pills">
            {(['running', 'attention', 'all', 'completed'] as Filter[]).map((value) => (
              <button type="button" key={value} className={filter === value ? 'active' : ''} onClick={() => setFilter(value)}>
                {value === 'all' ? '全部' : value === 'running' ? '运行中' : value === 'attention' ? '需关注' : '已完成'}
              </button>
            ))}
          </div>
          <Input className="table-search wide" prefix={<Search size={14} />} placeholder="搜索任务或项目" value={query} onChange={(event) => setQuery(event.target.value)} allowClear />
        </div>
        {pageTasks.length ? (
          <>
            <div className="data-table-wrap"><table className="data-table run-center-table"><thead><tr><th>运行任务</th><th>项目</th><th>进度</th><th>状态</th><th>耗时</th><th className="align-right">操作</th></tr></thead><tbody>{pageTasks.map((task) => (
              <tr key={task.ref} onClick={() => navigate(`/run-center/${task.ref}`)}>
                <td><div className="name-cell"><span className="kind-tag">{task.kind === 'single' ? '单次' : '批量'}</span><strong>{task.name}</strong></div><small>{task.display_id} · {relativeTime(task.created_at)}</small></td>
                <td><strong>{task.project_name || '已删除项目'}</strong>{task.project_archived_at && <small>已归档</small>}</td>
                <td><div className="progress-cell"><div className="progress-track"><span style={{ width: `${task.test_count ? task.done_count / task.test_count * 100 : 0}%` }} /></div><small>{task.done_count}/{task.test_count}</small></div></td>
                <td><StatusBadge status={task.status} /></td>
                <td>{formatDuration(task.duration)}</td>
                <td className="align-right" onClick={(event) => event.stopPropagation()}>
                  <Dropdown trigger={['click']} menu={{ items: task.status === 'running' ? [
                    { key: 'open', label: '查看详情', onClick: () => navigate(`/run-center/${task.ref}`) },
                    { key: 'cancel', label: '取消运行', danger: true, onClick: () => cancel(task) },
                  ] : [
                    { key: 'open', label: '查看详情', onClick: () => navigate(`/run-center/${task.ref}`) },
                    { key: 'rerun', label: '重新运行', icon: <RotateCcw size={14} />, onClick: () => prepareRerun(task) },
                  ] }}><button type="button" className="icon-button"><MoreHorizontal size={17} /></button></Dropdown>
                </td>
              </tr>
            ))}</tbody></table></div>
            {visible.length > pageSize && <Pagination className="table-pagination" current={page} pageSize={pageSize} total={visible.length} showSizeChanger={false} onChange={setPage} />}
          </>
        ) : (
          <EmptyState icon={<RotateCcw size={26} />} title={tasks.length ? '没有符合条件的运行任务' : '还没有运行记录'} description={tasks.length ? undefined : '从项目或测试用例发起运行后，记录会显示在这里。'} />
        )}
      </section>
      {rerun && rerun.tests.length > 0 && <RunTaskDialog projectId={rerun.projectId} tests={rerun.tests} defaultName={rerun.name} onCancel={() => setRerun(null)} onCreated={(ref) => navigate(`/run-center/${ref}`)} />}
    </div>
  )
}
