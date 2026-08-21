import { useEffect, useState } from 'react'
import { Dropdown, Modal } from 'antd'
import { ArchiveRestore, Copy, MoreHorizontal, Play } from 'lucide-react'
import { useNavigate, useParams } from 'react-router-dom'
import { api, RunListItem, TestCaseDetail } from '../api'
import { BackButton, Breadcrumbs, EmptyState, ErrorBanner } from '../components/Page'
import RunTaskDialog from '../components/RunTaskDialog'
import StatusBadge from '../components/StatusBadge'
import TestCaseForm from '../components/TestCaseForm'
import { ASSERTION_LABEL, formatDuration, relativeTime } from '../utils'

export default function TestPage() {
  const navigate = useNavigate()
  const params = useParams()
  const projectId = Number(params.projectId)
  const testId = Number(params.testId)
  const [test, setTest] = useState<TestCaseDetail | null>(null)
  const [history, setHistory] = useState<RunListItem[]>([])
  const [editing, setEditing] = useState(false)
  const [running, setRunning] = useState(false)
  const [runDefaults, setRunDefaults] = useState<{ max_steps: number; timeout: number } | null>(null)
  const [error, setError] = useState('')

  const load = async () => {
    try {
      const [testResult, runs] = await Promise.all([api.getTestCase(testId), api.listRuns(testId)])
      setTest(testResult)
      setHistory(runs)
      setError('')
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }
  useEffect(() => {
    load()
    const timer = window.setInterval(load, 5000)
    return () => window.clearInterval(timer)
  }, [testId])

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
      navigate(`/projects/${projectId}/tests/${result.id}`)
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  const archive = () => {
    if (!test) return
    Modal.confirm({
      title: `归档“${test.name}”？`, content: '历史运行仍会保留，但之后不能继续运行这个测试。',
      okText: '确认归档', cancelText: '取消', okButtonProps: { danger: true },
      onOk: async () => { await api.archiveTestCase(test.id); navigate(`/projects/${projectId}`) },
    })
  }

  if (!test && !error) return <div className="panel loading-panel">加载中…</div>

  return (
    <div className="page test-detail-page">
      <Breadcrumbs items={[{ label: '项目管理', to: '/projects' }, { label: test?.project_name ?? '项目', to: `/projects/${projectId}` }, { label: test?.name ?? '测试详情' }]} />
      <BackButton fallback={`/projects/${projectId}`} label="返回项目" />
      {error && <ErrorBanner message={error} />}
      {test && (
        <>
          <header className="page-header test-header">
            <div><div className="title-row"><h1>{test.name}</h1><span className="version-tag">v{test.revision}</span>{test.archived_at && <span className="archive-badge">已归档</span>}</div><p>最近运行于 {relativeTime(history[0]?.finished_at ?? history[0]?.started_at)}</p></div>
            <div className="header-actions">
              {test.archived_at ? (
                <button type="button" className="button secondary" onClick={async () => { await api.restoreTestCase(test.id); await load() }}><ArchiveRestore size={15} /> 恢复测试</button>
              ) : (
                <>
                  <Dropdown trigger={['click']} menu={{ items: [
                    { key: 'copy', label: '复制测试', icon: <Copy size={14} />, onClick: copy },
                    { key: 'archive', label: '归档测试', danger: true, onClick: archive },
                  ] }}><button type="button" className="icon-button large" aria-label="更多测试操作"><MoreHorizontal size={18} /></button></Dropdown>
                  <button type="button" className="button secondary" onClick={() => setEditing(true)}>编辑</button>
                  <button type="button" className="button solid-action" onClick={() => { setRunDefaults(null); setRunning(true) }}><Play size={14} /> 运行测试</button>
                </>
              )}
            </div>
          </header>

          <div className="test-definition-grid">
            <section className="panel definition-card test-task-card">
              <div className="card-label">测试定义</div>
              <span className="definition-caption">测试任务</span>
              <div className="definition-value">{test.goal}</div>
              <div className="definition-meta"><span>起始页面</span><code>{test.start_url || '/'}</code></div>
            </section>
            <div className="test-side-stack">
              <section className="panel definition-card validation-card">
                <div className="card-label">确定性校验</div>
                {test.assertions.length ? <div className="check-list">{test.assertions.map((item, index) => <div key={index}><span>{ASSERTION_LABEL[item.kind]}</span><code>{item.target}</code></div>)}</div> : <div className="definition-value muted">无</div>}
                <div className="definition-meta"><span>运行限制</span><strong>{test.max_steps} 步 · {Math.round(test.timeout / 60)} 分钟</strong></div>
              </section>
              <section className={`latest-run panel ${history[0] ? '' : 'is-empty'}`} onClick={() => history[0] && navigate(`/projects/${projectId}/tests/${testId}/runs/${history[0].id}`)}>
                <div><span className="card-label">最近一次运行</span>{history[0] ? <div className="latest-run-title"><StatusBadge status={history[0].status} /><strong>运行 #{history[0].id}</strong></div> : <div className="definition-value muted">尚未运行</div>}</div>
                {history[0] && <div className="latest-metrics"><span>步骤<strong>{history[0].metrics.actions ?? 0}</strong></span><span>耗时<strong>{formatDuration(history[0].duration)}</strong></span><span>时间<strong>{relativeTime(history[0].finished_at)}</strong></span></div>}
              </section>
            </div>
          </div>

          <section className="panel list-panel">
            <div className="list-toolbar"><div className="section-title">最近运行 <span>{history.length}</span></div></div>
            {history.length ? (
              <div className="data-table-wrap"><table className="data-table"><thead><tr><th>运行</th><th>结果</th><th>时间</th><th>耗时</th><th className="align-right">操作</th></tr></thead><tbody>{history.map((run) => (
                <tr key={run.id} onClick={() => navigate(`/projects/${projectId}/tests/${testId}/runs/${run.id}`)}>
                  <td><strong>#{run.id}</strong></td><td><StatusBadge status={run.status} /></td><td><span className="muted">{relativeTime(run.finished_at ?? run.started_at)}</span></td><td>{formatDuration(run.duration)}</td>
                  <td className="align-right" onClick={(event) => event.stopPropagation()}><Dropdown trigger={['click']} menu={{ items: [{ key: 'open', label: '查看详情', onClick: () => navigate(`/projects/${projectId}/tests/${testId}/runs/${run.id}`) }, { key: 'rerun', label: '重新运行', onClick: () => { setRunDefaults(null); setRunning(true) } }] }}><button type="button" className="icon-button"><MoreHorizontal size={17} /></button></Dropdown></td>
                </tr>
              ))}</tbody></table></div>
            ) : <EmptyState icon={<Play size={25} />} title="还没有运行记录" />}
          </section>

          {editing && <TestCaseForm projectId={projectId} baseUrl={test.base_url} existing={test} onCancel={() => setEditing(false)} onSaved={() => { setEditing(false); load() }} onArchived={() => navigate(`/projects/${projectId}`)} />}
          {running && <RunTaskDialog projectId={projectId} tests={[{ id: test.id, name: test.name, max_steps: runDefaults?.max_steps ?? test.max_steps, timeout: runDefaults?.timeout ?? test.timeout }]} onCancel={() => { setRunning(false); sessionStorage.removeItem('pendingRunDraft') }} onCreated={(ref) => navigate(`/projects/${projectId}/tasks/${ref}`)} />}
        </>
      )}
    </div>
  )
}
