import { useEffect, useMemo, useState } from 'react'
import { Dropdown, Modal } from 'antd'
import { MoreHorizontal, RotateCcw, Square } from 'lucide-react'
import { useNavigate, useParams } from 'react-router-dom'
import { api, RunTaskDetail } from '../api'
import { BackButton, Breadcrumbs, EmptyState, ErrorBanner } from '../components/Page'
import RunTaskDialog, { RunnableTest } from '../components/RunTaskDialog'
import StatusBadge from '../components/StatusBadge'
import { ASSERTION_LABEL, formatDuration, relativeTime } from '../utils'

type Context = 'project' | 'center'
type ResultFilter = 'all' | 'passed' | 'failed' | 'review'

export default function RunTaskPage({ context }: { context: Context }) {
  const navigate = useNavigate()
  const params = useParams()
  const rawRef = params.taskRef ?? ''
  const taskRef = /^\d+$/.test(rawRef) ? `task-${rawRef}` : rawRef
  const [task, setTask] = useState<RunTaskDetail | null>(null)
  const [filter, setFilter] = useState<ResultFilter>('all')
  const [rerun, setRerun] = useState<RunnableTest[] | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let stopped = false
    let timer: number | undefined
    const load = async () => {
      try {
        const result = await api.getRunTask(taskRef)
        if (stopped) return
        setTask(result)
        setError('')
        if (result.status === 'running') timer = window.setTimeout(load, 2000)
      } catch (e) {
        if (!stopped) {
          setError(e instanceof Error ? e.message : String(e))
          timer = window.setTimeout(load, 3000)
        }
      }
    }
    load()
    return () => { stopped = true; window.clearTimeout(timer) }
  }, [taskRef])

  const childPath = (runId: number) => context === 'project'
    ? `/projects/${task?.project_id}/tasks/${taskRef}/runs/${runId}`
    : `/run-center/${taskRef}/runs/${runId}`

  // 单次任务直接进入唯一子执行详情，用户不会看到一层空壳批量页。
  useEffect(() => {
    if (task?.kind === 'single' && task.runs[0]) navigate(childPath(task.runs[0].id), { replace: true })
  }, [task?.kind, task?.runs[0]?.id])

  const cancel = () => task && Modal.confirm({
    title: `取消“${task.name}”？`,
    content: '已完成结果会保留，正在执行的测试将停止，等待中的测试不会开始。',
    okText: '取消运行', cancelText: '继续运行', okButtonProps: { danger: true },
    onOk: async () => { await api.cancelRunTask(taskRef); setTask(await api.getRunTask(taskRef)) },
  })

  const prepareRerun = async (onlyUnpassed: boolean) => {
    if (!task) return
    try {
      const children = onlyUnpassed ? task.runs.filter((run) => ['failed', 'review', 'error'].includes(run.status)) : task.runs
      const current = await Promise.all(children.map((run) => api.getTestCase(run.test_case_id)))
      setRerun(current.filter((test) => !test.archived_at).map((test) => ({ id: test.id, name: test.name, max_steps: test.max_steps, timeout: test.timeout })))
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  const visibleRuns = useMemo(() => {
    if (!task || filter === 'all') return task?.runs ?? []
    return task.runs.filter((run) => run.status === filter)
  }, [task, filter])

  if (!task && !error) return <div className="panel loading-panel">加载中…</div>
  const fallback = context === 'project' && task ? `/projects/${task.project_id}` : '/run-center'
  const counts = task?.result_counts
  const unpassed = (counts?.failed ?? 0) + (counts?.review ?? 0) + (counts?.error ?? 0)

  return (
    <div className="page task-detail-page">
      <Breadcrumbs items={context === 'project' ? [
        { label: '项目管理', to: '/projects' }, { label: task?.project_name ?? '项目', to: task ? `/projects/${task.project_id}` : undefined }, { label: task?.display_id ?? '运行任务' },
      ] : [{ label: '运行中心', to: '/run-center' }, { label: task?.display_id ?? '运行任务' }]} />
      <BackButton fallback={fallback} />
      {error && <ErrorBanner message={error} />}
      {task && task.kind !== 'single' && (
        <>
          <header className="task-header">
            <div><div className="title-row"><h1>{task.name}</h1><StatusBadge status={task.status} /></div><p>{task.display_id} · {task.test_count} 个测试 · {task.status === 'running' ? `开始于 ${relativeTime(task.created_at)}` : `用时 ${formatDuration(task.duration)}`}</p></div>
            <div className="task-inline-progress">
              <div className="distribution-head"><span>{task.status === 'running' ? '整体进度' : '运行结果'}</span><div><b className="passed">{counts?.passed ?? 0} 通过</b><b className="failed">{counts?.failed ?? 0} 失败</b><b className="review">{counts?.review ?? 0} 待复核</b></div></div>
              <div className="distribution-track"><span className="passed" style={{ width: `${(counts?.passed ?? 0) / Math.max(1, task.test_count) * 100}%` }} /><span className="failed" style={{ width: `${((counts?.failed ?? 0) + (counts?.error ?? 0)) / Math.max(1, task.test_count) * 100}%` }} /><span className="review" style={{ width: `${(counts?.review ?? 0) / Math.max(1, task.test_count) * 100}%` }} /></div>
            </div>
            <div className="header-actions">
              {task.status === 'running' ? <button type="button" className="button solid-danger" onClick={cancel}><Square size={13} /> 取消运行</button>
                : unpassed > 0 && <button type="button" className="button solid-action" onClick={() => prepareRerun(true)}><RotateCcw size={14} /> 重跑未通过 {unpassed}</button>}
            </div>
          </header>

          <section className="panel list-panel">
            <div className="list-toolbar">
              <div className="section-title">测试用例 <span>{task.test_count}</span></div>
              <div className="task-result-counts"><span className="passed">{counts?.passed ?? 0} 通过</span><span className="failed">{counts?.failed ?? 0} 失败</span><span className="review">{counts?.review ?? 0} 待复核</span></div>
              {task.status !== 'running' && <div className="filter-pills">{(['all', 'passed', 'failed', 'review'] as ResultFilter[]).map((value) => <button type="button" key={value} className={filter === value ? 'active' : ''} onClick={() => setFilter(value)}>{value === 'all' ? '全部' : value === 'passed' ? '通过' : value === 'failed' ? '失败' : '待复核'}</button>)}</div>}
            </div>
            {visibleRuns.length ? <div className="data-table-wrap"><table className="data-table task-results-table"><thead><tr><th>测试用例</th><th>确定性校验</th><th>执行进度</th><th>结果</th><th>耗时</th><th className="align-right">操作</th></tr></thead><tbody>{visibleRuns.map((run) => (
              <tr key={run.id} onClick={() => navigate(childPath(run.id))}>
                <td><strong className="test-name">{run.test_case_name}</strong><small>#{run.test_case_id}{run.started_at ? ` · ${run.tc_snapshot?.max_steps ?? '—'} 步上限` : ' · 未开始'}</small></td>
                <td>{run.assertions.length ? <div className="assertion-summary">{run.assertions.slice(0, 2).map((item, index) => <span key={index}>{ASSERTION_LABEL[item.kind]} {item.target}</span>)}</div> : <span className="muted">—</span>}</td>
                <td><div className="progress-cell"><div className="progress-track"><span style={{ width: `${['passed', 'failed', 'review', 'error', 'cancelled'].includes(run.status) ? 100 : run.status === 'running' ? 55 : 0}%` }} /></div><small>{run.status === 'queued' ? '等待' : run.status === 'running' ? '执行中' : '完成'}</small></div></td>
                <td><StatusBadge status={run.status} /></td><td>{formatDuration(run.duration)}</td>
                <td className="align-right" onClick={(event) => event.stopPropagation()}><Dropdown trigger={['click']} menu={{ items: [{ key: 'open', label: run.status === 'review' ? '查看证据' : '查看详情', onClick: () => navigate(childPath(run.id)) }, ...(run.status !== 'running' && run.status !== 'queued' ? [{ key: 'rerun', label: '重新运行', onClick: () => prepareRerun(false) }] : [])] }}><button type="button" className="icon-button"><MoreHorizontal size={17} /></button></Dropdown></td>
              </tr>
            ))}</tbody></table></div> : <EmptyState icon={<RotateCcw size={25} />} title="没有符合条件的测试" />}
          </section>
          {rerun && rerun.length > 0 && <RunTaskDialog projectId={task.project_id} tests={rerun} defaultName={`${task.name} - 重跑`} onCancel={() => setRerun(null)} onCreated={(ref) => navigate(context === 'project' ? `/projects/${task.project_id}/tasks/${ref}` : `/run-center/${ref}`)} />}
        </>
      )}
    </div>
  )
}
