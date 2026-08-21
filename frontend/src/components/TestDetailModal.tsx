import { useEffect, useRef, useState } from 'react'
import { Dropdown, Modal, Pagination } from 'antd'
import { ArchiveRestore, Copy, ExternalLink, MoreHorizontal, Play } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { api, RunListItem, TestCaseDetail } from '../api'
import Elapsed from './Elapsed'
import RunTaskDialog from './RunTaskDialog'
import StatusIndicator from './StatusIndicator'
import TestCaseForm from './TestCaseForm'
import { useAdaptivePageSize } from '../useAdaptivePageSize'
import { ASSERTION_LABEL, formatDuration, relativeTime } from '../utils'

function fullStartUrl(baseUrl: string, startUrl: string) {
  try {
    return new URL(startUrl || '/', baseUrl.endsWith('/') ? baseUrl : `${baseUrl}/`).toString()
  } catch {
    return startUrl || baseUrl
  }
}

export default function TestDetailModal({ projectId, testId, onClose, onChanged, onNavigateTest }: {
  projectId: number
  testId: number
  onClose: () => void
  onChanged: () => void
  onNavigateTest: (testId: number) => void
}) {
  const navigate = useNavigate()
  const historyPanelRef = useRef<HTMLElement>(null)
  const [test, setTest] = useState<TestCaseDetail | null>(null)
  const [history, setHistory] = useState<RunListItem[]>([])
  const [historyTotal, setHistoryTotal] = useState(0)
  const [latestRun, setLatestRun] = useState<RunListItem | null>(null)
  const [page, setPage] = useState(1)
  const [editing, setEditing] = useState(false)
  const [running, setRunning] = useState(false)
  const [runDefaults, setRunDefaults] = useState<{ max_steps: number; timeout: number } | null>(null)
  const [error, setError] = useState('')
  const pageSize = useAdaptivePageSize(historyPanelRef, {
    initialReservedHeight: 260,
    rowHeight: 56,
    tableHeaderHeight: 0,
    minimum: 4,
    totalItems: historyTotal,
  })

  const load = async () => {
    try {
      const [testResult, runs] = await Promise.all([
        api.getTestCase(testId),
        api.listRunsPage({ testCaseId: testId, page, pageSize }),
      ])
      setTest(testResult)
      setHistory(runs.items)
      setHistoryTotal(runs.total)
      setLatestRun(runs.latest)
      if (runs.page !== page) setPage(runs.page)
      setError('')
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  useEffect(() => {
    load()
    const timer = window.setInterval(load, 5000)
    return () => window.clearInterval(timer)
  }, [testId, page, pageSize])
  useEffect(() => { setPage(1) }, [testId, pageSize])

  useEffect(() => {
    if (!test) return
    const raw = sessionStorage.getItem('pendingRunDraft')
    if (!raw) return
    try {
      const draft = JSON.parse(raw)
      if (draft.returnTo === window.location.pathname && draft.body.project_id === projectId) {
        const spec = draft.body.test_cases.find((item: { test_case_id: number }) => item.test_case_id === test.id)
        if (spec) setRunDefaults({ max_steps: spec.max_steps ?? test.max_steps, timeout: spec.timeout ?? test.timeout })
        setRunning(true)
      }
    } catch { sessionStorage.removeItem('pendingRunDraft') }
  }, [test, projectId])

  const copy = async () => {
    if (!test) return
    try {
      const result = await api.copyTestCase(test.id)
      onChanged()
      onNavigateTest(result.id)
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  const archive = () => {
    if (!test) return
    Modal.confirm({
      title: `归档“${test.name}”？`, content: '历史运行仍会保留，但之后不能继续运行这个测试。',
      okText: '确认归档', cancelText: '取消', okButtonProps: { danger: true },
      onOk: async () => { await api.archiveTestCase(test.id); onChanged(); onClose() },
    })
  }

  return (
    <>
      <Modal open onCancel={onClose} footer={null} width={1040} className="test-detail-modal" destroyOnHidden>
        {!test ? (
          <div className={`test-modal-loading${error ? ' is-error' : ''}`}>{error || '加载中…'}</div>
        ) : (
          <div className="test-modal-content">
            <header className="test-modal-header">
              <div>
                <div className="title-row"><h2>{test.name}</h2><span className="version-tag">v{test.revision}</span>{test.archived_at && <span className="archive-badge">已归档</span>}</div>
                <p>最近运行于 {relativeTime(latestRun?.finished_at ?? latestRun?.started_at)}</p>
              </div>
              <div className="header-actions">
                {test.archived_at ? (
                  <button type="button" className="button secondary" onClick={async () => { await api.restoreTestCase(test.id); await load(); onChanged() }}><ArchiveRestore size={15} /> 恢复测试</button>
                ) : (
                  <>
                    <Dropdown trigger={['click']} menu={{ items: [
                      { key: 'copy', label: '复制测试', icon: <Copy size={14} />, onClick: copy },
                      { key: 'archive', label: '归档测试', danger: true, onClick: archive },
                    ] }}><button type="button" className="icon-button" aria-label="更多测试操作"><MoreHorizontal size={17} /></button></Dropdown>
                    <button type="button" className="button secondary" onClick={() => setEditing(true)}>编辑</button>
                    <button type="button" className="button solid-action" onClick={() => { setRunDefaults(null); setRunning(true) }}><Play size={14} /> 运行测试</button>
                  </>
                )}
              </div>
            </header>

            {error && <div className="test-modal-error">{error}</div>}
            <div className="test-detail-workspace">
              <div className="test-detail-left">
                <section className="panel definition-card test-task-card">
                  <div className="card-label">测试定义</div>
                  <span className="definition-caption">测试任务</span>
                  <div className="definition-value test-goal-value">{test.goal}</div>
                  <div className="test-start-section">
                    <span>测试起始页面</span>
                    <a className="test-start-link" href={fullStartUrl(test.base_url, test.start_url)} target="_blank" rel="noopener noreferrer" title={`在新标签页打开 ${fullStartUrl(test.base_url, test.start_url)}`}>
                      <code>{fullStartUrl(test.base_url, test.start_url)}</code><ExternalLink size={14} aria-hidden="true" />
                    </a>
                  </div>
                </section>
                <section className="panel definition-card validation-card">
                  <div className="card-label">确定性校验</div>
                  {test.assertions.length ? <div className="check-list">{test.assertions.map((item, index) => <div key={index}><span>{ASSERTION_LABEL[item.kind]}</span><code>{item.target}</code></div>)}</div> : <div className="definition-value muted">无</div>}
                  <div className="definition-meta"><span>运行限制</span><strong>{test.max_steps} 步 · {Math.round(test.timeout / 60)} 分钟</strong></div>
                </section>
              </div>

              <section className="panel list-panel test-history-panel" ref={historyPanelRef}>
                <div className="list-toolbar"><div className="section-title">最近运行 <span>{historyTotal}</span></div></div>
                {history.length ? (
                  <div className="test-history-list">{history.map((run) => (
                    <div className="test-history-row" role="link" tabIndex={0} key={run.id} onClick={() => navigate(`/projects/${projectId}/tests/${testId}/runs/${run.id}`)} onKeyDown={(event) => { if (event.key === 'Enter') navigate(`/projects/${projectId}/tests/${testId}/runs/${run.id}`) }}>
                      <div className="test-history-main"><strong>运行 #{run.id}</strong><StatusIndicator status={run.status} runningLabel={run.status === 'running' ? <Elapsed since={run.started_at ?? run.created_at} /> : undefined} /></div>
                      <div className="test-history-meta"><span>{run.status === 'running' ? '—' : relativeTime(run.finished_at ?? run.started_at)}</span><i /><span>{run.status === 'running' ? '—' : formatDuration(run.duration)}</span></div>
                      <div className="test-history-actions" onClick={(event) => event.stopPropagation()}>
                        <Dropdown trigger={['click']} menu={{ items: [{ key: 'open', label: '查看详情', onClick: () => navigate(`/projects/${projectId}/tests/${testId}/runs/${run.id}`) }, { key: 'rerun', label: '重新运行', onClick: () => { setRunDefaults(null); setRunning(true) } }] }}><button type="button" className="icon-button" aria-label={`运行 #${run.id} 的更多操作`}><MoreHorizontal size={17} /></button></Dropdown>
                      </div>
                    </div>
                  ))}</div>
                ) : <div className="test-history-empty"><Play size={22} /><span>还没有运行记录</span></div>}
              {historyTotal > pageSize && <Pagination className="table-pagination" current={page} pageSize={pageSize} total={historyTotal} hideOnSinglePage showSizeChanger={false} onChange={setPage} />}
              </section>
            </div>
          </div>
        )}
      </Modal>

      {test && editing && <TestCaseForm projectId={projectId} baseUrl={test.base_url} existing={test} onCancel={() => setEditing(false)} onSaved={() => { setEditing(false); load(); onChanged() }} onArchived={() => { setEditing(false); onChanged(); onClose() }} />}
      {test && running && <RunTaskDialog projectId={projectId} tests={[{ id: test.id, name: test.name, max_steps: runDefaults?.max_steps ?? test.max_steps, timeout: runDefaults?.timeout ?? test.timeout }]} onCancel={() => { setRunning(false); sessionStorage.removeItem('pendingRunDraft') }} onCreated={(ref) => navigate(`/projects/${projectId}/tasks/${ref}`)} />}
    </>
  )
}
