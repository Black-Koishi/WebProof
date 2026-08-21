import { useEffect, useMemo, useState } from 'react'
import { Input, Modal } from 'antd'
import { Check, Pencil, RotateCcw, Square, X } from 'lucide-react'
import { useNavigate, useParams } from 'react-router-dom'
import { AgentResult, api, Run, TestCaseDetail } from '../api'
import { BackButton, Breadcrumbs, ErrorBanner } from '../components/Page'
import RunTaskDialog from '../components/RunTaskDialog'
import Shot from '../components/Shot'
import StatusBadge from '../components/StatusBadge'
import TestCaseForm from '../components/TestCaseForm'
import { ASSERTION_LABEL, formatDuration, PHASE_LABEL } from '../utils'

export default function RunDetailPage({ context }: { context: 'project' | 'center' }) {
  const navigate = useNavigate()
  const params = useParams()
  const runId = Number(params.runId)
  const [run, setRun] = useState<Run | null>(null)
  const [currentTest, setCurrentTest] = useState<TestCaseDetail | null>(null)
  const [selectedStep, setSelectedStep] = useState<number | null>(null)
  const [editing, setEditing] = useState(false)
  const [rerunning, setRerunning] = useState(false)
  const [reviewNote, setReviewNote] = useState('')
  const [reviewing, setReviewing] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let stopped = false
    let timer: number | undefined
    const load = async () => {
      try {
        const result = await api.getRun(runId)
        if (stopped) return
        setRun(result)
        setError('')
        if (selectedStep == null && result.steps.length) setSelectedStep(result.steps[result.steps.length - 1].seq)
        if (result.status === 'running' || result.status === 'queued') {
          timer = window.setTimeout(load, 1800)
        }
      } catch (e) {
        if (!stopped) {
          setError(e instanceof Error ? e.message : String(e))
          timer = window.setTimeout(load, 3000)
        }
      }
    }
    load()
    return () => { stopped = true; window.clearTimeout(timer) }
  }, [runId])

  useEffect(() => {
    if (!run?.test_case_id) return
    api.getTestCase(run.test_case_id).then(setCurrentTest).catch(() => setCurrentTest(null))
  }, [run?.test_case_id])

  useEffect(() => {
    if (run?.status === 'running' && run.steps.length) setSelectedStep(run.steps[run.steps.length - 1].seq)
  }, [run?.steps.length, run?.status])

  const step = useMemo(() => run?.steps.find((item) => item.seq === selectedStep) ?? (run?.steps.length ? run.steps[run.steps.length - 1] : null), [run, selectedStep])
  const screenshot = step?.screenshot_path || (run?.screenshots.length ? run.screenshots[run.screenshots.length - 1] : null)
  const agent: Partial<AgentResult> = run?.assertions?.agent ?? {}
  const projectId = run?.project_id ?? Number(params.projectId)
  const taskRef = run?.task_ref ?? params.taskRef ?? `run-${runId}`
  const fallback = context === 'project' ? `/projects/${projectId}/tasks/${taskRef}` : `/run-center/${taskRef}`
  const childTaskPath = context === 'project' ? `/projects/${projectId}/tasks/${taskRef}` : `/run-center/${taskRef}`

  const cancel = () => run && Modal.confirm({
    title: `取消“${run.test_case_name}”？`,
    content: '当前执行会停止，已经产生的步骤和证据仍会保留。',
    okText: '取消运行', cancelText: '继续运行', okButtonProps: { danger: true },
    onOk: async () => { await api.cancelRunTask(run.task_ref); setRun(await api.getRun(run.id)) },
  })

  const resolveReview = async (verdict: 'passed' | 'failed') => {
    if (!run) return
    setReviewing(true)
    try { setRun(await api.reviewRun(run.id, verdict, reviewNote)); setReviewNote('') }
    catch (e) { setError(e instanceof Error ? e.message : String(e)) }
    finally { setReviewing(false) }
  }

  if (!run && !error) return <div className="panel loading-panel">加载中…</div>
  const isActive = run?.status === 'running' || run?.status === 'queued'
  const assertionSource = run?.tc_snapshot?.assertions ?? []
  const completedSteps = run?.steps.filter((item) => item.status === 'ok').length ?? 0

  return (
    <div className="page run-detail-page">
      <Breadcrumbs items={context === 'project' ? [
        { label: '项目管理', to: '/projects' },
        { label: run?.project_name ?? '项目', to: projectId ? `/projects/${projectId}` : undefined },
        { label: run?.test_case_name ?? '测试', to: currentTest ? `/projects/${projectId}/tests/${currentTest.id}` : undefined },
        { label: `运行 #${runId}` },
      ] : [{ label: '运行中心', to: '/run-center' }, { label: run?.task_ref ?? '运行任务', to: childTaskPath }, { label: `运行 #${runId}` }]} />
      <BackButton fallback={fallback} />
      {error && <ErrorBanner message={error} />}
      {run && (
        <>
          <header className="run-header panel">
            <div className="run-heading-block">
              <div className="title-row"><h1>{run.test_case_name ?? `测试 #${run.test_case_id}`}</h1><StatusBadge status={run.status} /></div>
              <p>{run.goal || run.tc_snapshot?.goal}</p>
            </div>
            <div className="run-inline-progress">
              <span>步骤</span>
              <strong>{completedSteps}/{run.tc_snapshot?.max_steps ?? '—'}</strong>
              <div className="mini-track"><i style={{ width: `${Math.min(100, completedSteps / Math.max(1, run.tc_snapshot?.max_steps ?? 1) * 100)}%` }} /></div>
              <span className={`phase-pill ${run.phase}`}>{PHASE_LABEL[run.phase] ?? run.phase}</span>
            </div>
            <div className="run-header-metrics"><span>耗时<strong>{formatDuration(run.duration)}</strong></span><span>模型调用<strong>{run.metrics.llm_calls ?? 0}</strong></span><span>视觉<strong>{run.metrics.visual_calls ?? 0}</strong></span><span>恢复<strong>{run.metrics.retries ?? 0}</strong></span></div>
            <div className="header-actions">
              {!isActive && currentTest && !currentTest.archived_at && <button type="button" className="button secondary" onClick={() => setEditing(true)}><Pencil size={14} /> 编辑测试</button>}
              {isActive ? <button type="button" className="button solid-danger" onClick={cancel}><Square size={13} /> 取消运行</button>
                : currentTest && !currentTest.archived_at && <button type="button" className="button solid-action" onClick={() => setRerunning(true)}><RotateCcw size={14} /> 重新运行</button>}
            </div>
          </header>

          <section className="run-workspace">
            <div className="run-column panel steps-column">
              <div className="column-title">执行步骤</div>
              <div className="step-list">
                {run.steps.length ? run.steps.map((item) => (
                  <button type="button" key={item.seq} className={`step-row ${item.seq === step?.seq ? 'active' : ''} ${item.status}`} onClick={() => setSelectedStep(item.seq)}>
                    <span className="step-mark">{item.status === 'ok' ? <Check size={13} /> : item.status === 'retried' ? '↻' : '!'}</span>
                    <span><strong>{actionLabel(item.action)}</strong><small>{item.reason || item.semantic?.state_summary || `步骤 ${item.seq}`}</small></span>
                    <b>{item.seq}</b>
                  </button>
                )) : <div className="column-empty">等待第一个执行步骤…</div>}
              </div>
            </div>

            <div className="run-column panel evidence-column">
              <div className="column-title">页面证据</div>
              <div className="browser-frame">
                <div className="browser-bar"><span>● ● ●</span><code>{step?.url || run.tc_snapshot?.base_url || '等待页面'}</code></div>
                <div className="browser-shot">{screenshot ? <Shot src={screenshot} alt={`运行 ${run.id} 页面证据`} size={640} /> : <div className="shot-placeholder">等待页面截图</div>}</div>
              </div>
              <div className="evidence-caption">{step?.reason || step?.semantic?.state_summary || run.fail_reason || '执行证据会随步骤更新'}</div>
            </div>

            <div className="run-column panel judgment-column">
              <div className="column-title">{isActive ? 'AI 当前判断' : run.status === 'review' ? '人工复核' : '最终判断'} <span className={`phase-pill ${run.phase}`}>{isActive ? PHASE_LABEL[run.phase] : statusTitle(run.status, run.manual_review)}</span></div>
              {isActive ? (
                <div className="judgment-body">
                  <div className="judgment-summary">{step?.semantic?.state_summary || step?.reason || (run.phase === 'queued' ? '等待执行资源' : '正在分析当前页面')}</div>
                  <div className="judgment-section"><span className="judgment-label">确定性校验</span>{assertionSource.length ? assertionSource.map((item, index) => <div className="signal-row" key={index}><span>○</span><span>{ASSERTION_LABEL[item.kind]} {item.target}</span></div>) : <div className="signal-row muted">无</div>}</div>
                  <div className="judgment-section"><span className="judgment-label">最新证据</span><div className="latest-evidence">{step?.screenshot_path ? `截图 · 步骤 ${step.seq}` : step?.url || '等待新证据'}</div></div>
                </div>
              ) : run.status === 'review' ? (
                <div className="judgment-body review-body">
                  <span className="judgment-label">需要复核的原因</span>
                  <div className="judgment-summary">{run.fail_reason || 'AI 无法给出确定结论。'}</div>
                  {run.failure_code && <code className="failure-code">{run.failure_code}</code>}
                  <SignalRows run={run} agent={agent} />
                  <label className="field"><span>复核备注</span><Input.TextArea value={reviewNote} onChange={(event) => setReviewNote(event.target.value)} rows={3} placeholder="记录判断依据（可选）" /></label>
                  <div className="review-actions"><button type="button" className="button review-pass" disabled={reviewing} onClick={() => resolveReview('passed')}><Check size={14} /> 确认通过</button><button type="button" className="button review-fail" disabled={reviewing} onClick={() => resolveReview('failed')}><X size={14} /> 判定失败</button></div>
                </div>
              ) : (
                <div className="judgment-body final-body">
                  <span className="judgment-label">{run.status === 'failed' || run.status === 'error' ? '失败原因' : run.status === 'cancelled' ? '运行说明' : '结果说明'}</span>
                  <div className="judgment-summary">{run.fail_reason || (run.status === 'passed' ? '测试目标与确定性校验已通过。' : '运行已取消。')}</div>
                  {run.failure_code && <code className="failure-code">{run.failure_code}</code>}
                  <SignalRows run={run} agent={agent} />
                  {run.manual_review && <div className="manual-review-note"><strong>人工复核</strong><span>{run.manual_review.verdict === 'passed' ? '确认通过' : '判定失败'} · {run.manual_review.note || '无备注'}</span></div>}
                  {run.tc_snapshot && <div className="snapshot-note">运行快照 · 测试 v{run.tc_snapshot.revision} · {run.tc_snapshot.max_steps} 步 · {Math.round(run.tc_snapshot.timeout / 60)} 分钟</div>}
                </div>
              )}
            </div>
          </section>

          {editing && currentTest && <TestCaseForm projectId={currentTest.project_id} baseUrl={currentTest.base_url} existing={currentTest} onCancel={() => setEditing(false)} onSaved={(test) => { setEditing(false); setCurrentTest(test) }} onArchived={() => { setEditing(false); setCurrentTest(null) }} />}
          {rerunning && currentTest && <RunTaskDialog projectId={currentTest.project_id} tests={[{ id: currentTest.id, name: currentTest.name, max_steps: currentTest.max_steps, timeout: currentTest.timeout }]} onCancel={() => setRerunning(false)} onCreated={(ref) => navigate(context === 'project' ? `/projects/${currentTest.project_id}/tasks/${ref}` : `/run-center/${ref}`)} />}
        </>
      )}
    </div>
  )
}

function actionLabel(action: string): string {
  const map: Record<string, string> = { navigate: '打开页面', click: '点击元素', click_at: '点击坐标', input: '输入内容', press: '按键', hover: '悬停元素', dblclick: '双击元素', select: '选择选项', scroll: '滚动页面', wait: '等待页面', finish: '提交完成声明', drag: '拖动元素', drag_path: '沿路径拖动' }
  return map[action] ?? action
}

function statusTitle(status: Run['status'], review: Run['manual_review']): string {
  if (review) return review.verdict === 'passed' ? '人工确认通过' : '人工判定失败'
  return { passed: '通过', failed: '失败', error: '错误', cancelled: '已取消', review: '待复核', queued: '等待中', running: '执行中' }[status]
}

function SignalRows({ run, agent }: { run: Run; agent: Partial<AgentResult> }) {
  const deterministic = run.assertions?.deterministic ?? []
  const semantic = run.judgment?.semantic
  const claim = agent.completion_claim
  return (
    <div className="signals">
      <div className="signal-row"><span>行动声明</span><strong>{claim ? ({ achieved: '已完成', blocked: '受阻', uncertain: '不确定' }[claim]) : agent.verdict ?? '—'}</strong></div>
      {semantic && <div className="signal-row"><span>独立语义裁决</span><strong className={semantic.verdict.toLowerCase()}>{semantic.verdict} · {Math.round(semantic.confidence * 100)}%</strong></div>}
      {run.judgment?.visual && <div className="signal-row"><span>独立视觉裁决</span><strong className={run.judgment.visual.verdict.toLowerCase()}>{run.judgment.visual.verdict} · {Math.round(run.judgment.visual.confidence * 100)}%</strong></div>}
      {!run.judgment?.visual && agent.visual_verdict && <div className="signal-row"><span>视觉复核</span><strong className={agent.visual_verdict.verdict.toLowerCase()}>{agent.visual_verdict.verdict}</strong></div>}
      <div className="signal-row"><span>确定性校验</span><strong className={deterministic.some((item) => !item.ok) ? 'fail' : 'pass'}>{deterministic.length ? `${deterministic.filter((item) => item.ok).length}/${deterministic.length} 通过` : '无'}</strong></div>
      {(run.judgment?.facts ?? []).slice(0, 2).map((fact) => <div className="signal-row" key={fact.fact_id}><span>裁决引用</span><strong title={fact.claim}>{fact.value}</strong></div>)}
    </div>
  )
}
