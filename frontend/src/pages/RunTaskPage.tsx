import { useEffect, useMemo, useState } from 'react'
import { Dropdown, Modal } from 'antd'
import { MoreHorizontal, RotateCcw, Square } from 'lucide-react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, RunTaskDetail } from '../api'
import { BackButton, Breadcrumbs, EmptyState, ErrorBanner } from '../components/Page'
import Elapsed from '../components/Elapsed'
import RunTaskDialog, { RunnableTest } from '../components/RunTaskDialog'
import StatusIndicator from '../components/StatusIndicator'
import { ASSERTION_LABEL, formatDuration } from '../utils'

type Context = 'project' | 'center'
type ResultFilter = 'all' | 'running' | 'queued' | 'passed' | 'failed' | 'review' | 'error'

const RESULT_FILTERS: ResultFilter[] = ['all', 'running', 'queued', 'passed', 'failed', 'review', 'error']

export default function RunTaskPage({ context }: { context: Context }) {
  const navigate = useNavigate()
  const params = useParams()
  const rawRef = params.taskRef ?? ''
  const taskRef = /^\d+$/.test(rawRef) ? `task-${rawRef}` : rawRef
  // 测试用例状态筛选同步到 URL：返回/刷新时保持
  const [searchParams, setSearchParams] = useSearchParams()
  const filter = (RESULT_FILTERS.includes(searchParams.get('status') as ResultFilter) ? searchParams.get('status') : 'all') as ResultFilter
  const setFilter = (value: ResultFilter) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      if (value === 'all') next.delete('status')
      else next.set('status', value)
      return next
    }, { replace: true })
  }
  const [task, setTask] = useState<RunTaskDetail | null>(null)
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
  const resultTotal = (counts?.passed ?? 0) + (counts?.failed ?? 0) + (counts?.review ?? 0) + (counts?.error ?? 0)
  const passRate = resultTotal ? Math.round((counts?.passed ?? 0) / resultTotal * 100) : null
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
            <div><div className="title-row"><StatusIndicator status={task.status} runningLabel={task.status === 'running' ? <Elapsed since={task.created_at} /> : undefined} /><h1>{task.name}</h1></div><p>{task.display_id} · {task.test_count} 个测试{task.status === 'running' ? '' : ` · 用时 ${formatDuration(task.duration)}`}</p></div>
            <div className="dashboard-result-card run-task-result-card" aria-label={`通过 ${counts?.passed ?? 0}，失败 ${counts?.failed ?? 0}，待复核 ${counts?.review ?? 0}，错误 ${counts?.error ?? 0}`}>
              <div className="dashboard-stat-row">
                <div className="result-stat is-passed"><i className="result-stat-dot" aria-hidden="true" /><span>通过</span><strong>{counts?.passed ?? 0}</strong><small>{passRate == null ? '—' : `${passRate}%`}</small></div>
                <div className="result-stat is-failed"><i className="result-stat-dot" aria-hidden="true" /><span>失败</span><strong>{counts?.failed ?? 0}</strong></div>
                <div className="result-stat is-review"><i className="result-stat-dot" aria-hidden="true" /><span>待复核</span><strong>{counts?.review ?? 0}</strong></div>
                <div className="result-stat is-error"><i className="result-stat-dot" aria-hidden="true" /><span>错误</span><strong>{counts?.error ?? 0}</strong></div>
              </div>
              <div className="result-stack" aria-hidden="true">
                <i className="passed" style={{ width: `${resultTotal ? (counts?.passed ?? 0) / resultTotal * 100 : 0}%` }} />
                <i className="failed" style={{ width: `${resultTotal ? (counts?.failed ?? 0) / resultTotal * 100 : 0}%` }} />
                <i className="review" style={{ width: `${resultTotal ? (counts?.review ?? 0) / resultTotal * 100 : 0}%` }} />
                <i className="error" style={{ width: `${resultTotal ? (counts?.error ?? 0) / resultTotal * 100 : 0}%` }} />
              </div>
            </div>
            <div className="header-actions">
              {task.status === 'running' ? <button type="button" className="button solid-danger" onClick={cancel}><Square size={13} /> 取消运行</button>
                : unpassed > 0 && <button type="button" className="button solid-action" onClick={() => prepareRerun(true)}><RotateCcw size={14} /> 重跑未通过 {unpassed}</button>}
            </div>
          </header>

          <section className="panel list-panel">
            <div className="list-toolbar">
              <div className="section-title">测试用例 <span>{task.test_count}</span></div>
              <div className="filter-pills">{(['all', 'running', 'queued', 'passed', 'failed', 'review', 'error'] as ResultFilter[]).map((value) => <button type="button" key={value} className={filter === value ? 'active' : ''} onClick={() => setFilter(value)}>{value === 'all' ? '全部' : value === 'running' ? '运行中' : value === 'queued' ? '等待中' : value === 'passed' ? '通过' : value === 'failed' ? '失败' : value === 'review' ? '待复核' : '错误'}</button>)}</div>
            </div>
            {visibleRuns.length ? <div className="data-table-wrap"><table className="data-table task-results-table"><thead><tr><th>测试用例</th><th>确定性校验</th><th>执行进度</th><th>结果</th><th>耗时</th><th className="align-right">操作</th></tr></thead><tbody>{visibleRuns.map((run) => (
              <tr key={run.id} onClick={() => navigate(childPath(run.id))}>
                <td><strong className="test-name">{run.test_case_name}</strong><small>#{run.test_case_id}{run.started_at ? ` · ${run.tc_snapshot?.max_steps ?? '—'} 步上限` : ' · 未开始'}</small></td>
                <td>{run.assertions.length ? <div className="assertion-summary">{run.assertions.slice(0, 2).map((item, index) => <span key={index}>{ASSERTION_LABEL[item.kind]} {item.target}</span>)}</div> : <span className="muted">—</span>}</td>
                <td><div className="progress-cell"><div className="progress-track"><span style={{ width: `${['passed', 'failed', 'review', 'error', 'cancelled'].includes(run.status) ? 100 : run.status === 'running' ? 55 : 0}%` }} /></div><small>{run.status === 'queued' ? '等待' : run.status === 'running' ? '执行中' : '完成'}</small></div></td>
                <td><StatusIndicator status={run.status} runningLabel={run.status === 'running' ? <Elapsed since={run.started_at ?? run.created_at} /> : undefined} /></td><td>{run.status === 'running' ? '—' : formatDuration(run.duration)}</td>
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
