import { useEffect, useRef, useState } from 'react'
import { Dropdown, Modal, Pagination } from 'antd'
import { MoreHorizontal, RotateCcw, Square } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { api, RunTaskChild, RunTaskDetailPage } from '../api'
import Elapsed from './Elapsed'
import { useAdaptivePageSize } from '../useAdaptivePageSize'
import { ASSERTION_LABEL, formatDuration } from '../utils'
import { EmptyState } from './Page'
import RunTaskDialog, { RunnableTest } from './RunTaskDialog'
import StatusIndicator from './StatusIndicator'

type ResultFilter = 'all' | 'passed' | 'failed' | 'review' | 'error'

export default function RunTaskDetailModal({ taskRef, onClose, onChanged, onOpenTask }: {
  taskRef: string
  onClose: () => void
  onChanged: () => void
  onOpenTask: (ref: string) => void
}) {
  const navigate = useNavigate()
  const listPanelRef = useRef<HTMLElement>(null)
  const [task, setTask] = useState<RunTaskDetailPage | null>(null)
  const [filter, setFilter] = useState<ResultFilter>('all')
  const [page, setPage] = useState(1)
  const [rerun, setRerun] = useState<RunnableTest[] | null>(null)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const pageSize = useAdaptivePageSize(listPanelRef, {
    initialReservedHeight: 330,
    rowHeight: 56,
    minimum: 4,
    totalItems: task?.runs_total,
  })

  useEffect(() => { setPage(1) }, [taskRef, filter, pageSize])

  useEffect(() => {
    let stopped = false
    const load = async () => {
      try {
        const result = await api.getRunTaskPage(taskRef, { page, pageSize, status: filter })
        if (stopped) return
        setTask(result)
        if (result.runs_page !== page) setPage(result.runs_page)
        setError('')
      } catch (e) {
        if (!stopped) setError(e instanceof Error ? e.message : String(e))
      }
    }
    load()
    const timer = window.setInterval(load, 4000)
    return () => { stopped = true; window.clearInterval(timer) }
  }, [taskRef, filter, page, pageSize, refreshKey])

  const childPath = (runId: number) => `/run-center/${taskRef}/runs/${runId}`

  const cancel = () => task && Modal.confirm({
    title: `取消“${task.name}”？`,
    content: '已完成结果会保留，正在执行的测试将停止，等待中的测试不会开始。',
    okText: '取消运行', cancelText: '继续运行', okButtonProps: { danger: true },
    onOk: async () => {
      await api.cancelRunTask(taskRef)
      setRefreshKey((value) => value + 1)
      onChanged()
    },
  })

  const prepareRerun = async (onlyUnpassed: boolean) => {
    try {
      const detail = await api.getRunTask(taskRef)
      const children = onlyUnpassed
        ? detail.runs.filter((run) => ['failed', 'review', 'error'].includes(run.status))
        : detail.runs
      const current = await Promise.all(children.map((run) => api.getTestCase(run.test_case_id)))
      setRerun(current.filter((test) => !test.archived_at).map((test) => ({
        id: test.id, name: test.name, max_steps: test.max_steps, timeout: test.timeout,
      })))
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  const rerunChild = async (run: RunTaskChild) => {
    try {
      const test = await api.getTestCase(run.test_case_id)
      if (test.archived_at) throw new Error('该测试已归档，不能重新运行')
      setRerun([{ id: test.id, name: test.name, max_steps: test.max_steps, timeout: test.timeout }])
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  const counts = task?.result_counts
  const resultTotal = (counts?.passed ?? 0) + (counts?.failed ?? 0) + (counts?.review ?? 0) + (counts?.error ?? 0)
  const passRate = resultTotal ? Math.round((counts?.passed ?? 0) / resultTotal * 100) : null
  const unpassed = (counts?.failed ?? 0) + (counts?.review ?? 0) + (counts?.error ?? 0)

  return (
    <>
      <Modal open onCancel={onClose} footer={null} width={1180} className="run-task-detail-modal" destroyOnHidden>
        {!task ? (
          <div className={`test-modal-loading${error ? ' is-error' : ''}`}>{error || '加载中…'}</div>
        ) : (
          <div className="run-task-modal-content">
            <header className="run-task-modal-header">
              <div className="run-task-modal-identity">
                <div className="title-row"><span className="kind-tag is-batch">批量</span><h2>{task.name}</h2><StatusIndicator status={task.status} runningLabel={task.status === 'running' ? <Elapsed since={task.created_at} /> : undefined} /></div>
                <p>{task.display_id} · {task.test_count} 个测试{task.status === 'running' ? '' : ` · 用时 ${formatDuration(task.duration)}`}</p>
              </div>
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
                {task.status === 'running'
                  ? <button type="button" className="button solid-danger" onClick={cancel}><Square size={13} /> 取消运行</button>
                  : unpassed > 0 && <button type="button" className="button solid-action" onClick={() => prepareRerun(true)}><RotateCcw size={14} /> 重跑未通过 {unpassed}</button>}
              </div>
            </header>

            {error && <div className="test-modal-error">{error}</div>}
            <section className="panel list-panel run-task-modal-list" ref={listPanelRef}>
              <div className="list-toolbar">
                <div className="section-title">测试用例 <span>{task.test_count}</span></div>
                {task.status !== 'running' && <div className="filter-pills">{(['all', 'passed', 'failed', 'review', 'error'] as ResultFilter[]).map((value) => (
                  <button type="button" key={value} className={filter === value ? 'active' : ''} onClick={() => { setFilter(value); setPage(1) }}>
                    {value === 'all' ? '全部' : value === 'passed' ? '通过' : value === 'failed' ? '失败' : value === 'review' ? '待复核' : '错误'}
                  </button>
                ))}</div>}
              </div>
              {task.runs.length ? <div className="data-table-wrap"><table className="data-table task-results-table"><thead><tr><th>测试用例</th><th>确定性校验</th><th>执行进度</th><th>结果</th><th>耗时</th><th className="align-right">操作</th></tr></thead><tbody>{task.runs.map((run) => (
                <tr key={run.id} onClick={() => navigate(childPath(run.id))}>
                  <td><strong className="test-name">{run.test_case_name}</strong><small>#{run.test_case_id}{run.started_at ? ` · ${run.tc_snapshot?.max_steps ?? '—'} 步上限` : ' · 未开始'}</small></td>
                  <td>{run.assertions.length ? <div className="assertion-summary">{run.assertions.slice(0, 2).map((item, index) => <span key={index}>{ASSERTION_LABEL[item.kind]} {item.target}</span>)}</div> : <span className="muted">—</span>}</td>
                  <td><div className="progress-cell"><div className="progress-track"><span style={{ width: `${['passed', 'failed', 'review', 'error', 'cancelled'].includes(run.status) ? 100 : run.status === 'running' ? 55 : 0}%` }} /></div><small>{run.status === 'queued' ? '等待' : run.status === 'running' ? '执行中' : '完成'}</small></div></td>
                  <td><StatusIndicator status={run.status} runningLabel={run.status === 'running' ? <Elapsed since={run.started_at ?? run.created_at} /> : undefined} /></td>
                  <td>{run.status === 'running' ? '—' : formatDuration(run.duration)}</td>
                  <td className="align-right" onClick={(event) => event.stopPropagation()}><Dropdown trigger={['click']} menu={{ items: [
                    { key: 'open', label: run.status === 'review' ? '查看证据' : '查看详情', onClick: () => navigate(childPath(run.id)) },
                    ...(run.status !== 'running' && run.status !== 'queued' ? [{ key: 'rerun', label: '重新运行', onClick: () => rerunChild(run) }] : []),
                  ] }}><button type="button" className="icon-button" aria-label={`${run.test_case_name}的更多操作`}><MoreHorizontal size={17} /></button></Dropdown></td>
                </tr>
              ))}</tbody></table></div> : <EmptyState icon={<RotateCcw size={25} />} title="没有符合条件的测试" />}
              {task.runs_total > pageSize && <Pagination className="table-pagination" current={task.runs_page} pageSize={pageSize} total={task.runs_total} hideOnSinglePage showSizeChanger={false} showTotal={(count, range) => `${range[0]}–${range[1]} / 共 ${count} 个测试`} onChange={setPage} />}
            </section>
          </div>
        )}
      </Modal>

      {task && rerun && rerun.length > 0 && <RunTaskDialog projectId={task.project_id} tests={rerun} defaultName={`${task.name} - 重跑`} onCancel={() => setRerun(null)} onCreated={(ref) => {
        const isBatch = rerun.length > 1
        setRerun(null)
        onChanged()
        if (isBatch) onOpenTask(ref)
        else navigate(`/run-center/${ref}`)
      }} />}
    </>
  )
}
