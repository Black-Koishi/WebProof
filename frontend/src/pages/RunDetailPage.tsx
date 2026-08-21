import { useEffect, useMemo, useState } from 'react'
import { Input, Modal } from 'antd'
import { ArrowLeft, ArrowRight, Check, ExternalLink, FileText, RotateCcw, Square, X } from 'lucide-react'
import { useNavigate, useParams } from 'react-router-dom'
import { AgentResult, api, PlanStep, Run, TestCaseDetail } from '../api'
import { BackButton, Breadcrumbs, ErrorBanner } from '../components/Page'
import Elapsed from '../components/Elapsed'
import RunTaskDialog from '../components/RunTaskDialog'
import Shot from '../components/Shot'
import StatusIndicator from '../components/StatusIndicator'
import { ASSERTION_LABEL, formatDuration, PHASE_LABEL } from '../utils'

export default function RunDetailPage({ context }: { context: 'project' | 'center' }) {
  const navigate = useNavigate()
  const params = useParams()
  const runId = Number(params.runId)
  const [run, setRun] = useState<Run | null>(null)
  const [currentTest, setCurrentTest] = useState<TestCaseDetail | null>(null)
  const [selectedStep, setSelectedStep] = useState<number | null>(null)
  const [showTestDetail, setShowTestDetail] = useState(false)
  const [leftView, setLeftView] = useState<'plan' | 'steps'>('plan')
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
  const latestStepPlan = useMemo(() => {
    if (!run) return []
    for (let index = run.steps.length - 1; index >= 0; index -= 1) {
      const plan = run.steps[index].semantic?.plan_progress
      if (plan?.length) return plan
    }
    return []
  }, [run])
  const executionPlan = agent.plan_progress?.length ? agent.plan_progress : latestStepPlan
  const projectId = run?.project_id ?? Number(params.projectId)
  const taskRef = run?.task_ref ?? params.taskRef ?? `run-${runId}`
  const fallback = context === 'project' ? `/projects/${projectId}/tasks/${taskRef}` : `/run-center/${taskRef}`
  const childTaskPath = context === 'project' ? `/projects/${projectId}/tasks/${taskRef}` : `/run-center/${taskRef}`
  const failureCategory = failureCodeLabel(run?.failure_code)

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

  // 判定完成后的底部操作：直接回测试用例列表，层级不加深
  const backToList = () => {
    navigate(context === 'project' ? `/projects/${projectId}` : `/run-center/${taskRef}`)
  }

  // 继续复核：跳到下一个待复核的运行详情页
  const goNextReview = async () => {
    try {
      const reviews = await api.listRuns(undefined, 'review')
      const next = reviews.find((item) => item.id < runId)
      if (!next) {
        Modal.info({ title: '没有更多待复核', content: '所有待复核的运行都已处理完成。' })
        return
      }
      const ref = next.batch_id ? `task-${next.batch_id}` : `run-${next.id}`
      navigate(context === 'project'
        ? `/projects/${next.project_id}/tasks/${ref}/runs/${next.id}`
        : `/run-center/${ref}/runs/${next.id}`)
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  if (!run && !error) return <div className="panel loading-panel">加载中…</div>
  const isActive = run?.status === 'running' || run?.status === 'queued'
  const assertionSource = run?.tc_snapshot?.assertions ?? []
  const headerMaxSteps = run?.tc_snapshot?.max_steps ?? currentTest?.max_steps
  const headerTimeout = run?.tc_snapshot?.timeout ?? currentTest?.timeout
  const startPath = run?.tc_snapshot?.start_url || currentTest?.start_url || '/'
  const startTarget = safeHttpUrl(resolveStartUrl(run?.tc_snapshot?.base_url || currentTest?.base_url || '', startPath))
  const browserUrl = step?.url || run?.tc_snapshot?.base_url || ''
  const browserTarget = safeHttpUrl(resolveStartUrl(run?.tc_snapshot?.base_url || currentTest?.base_url || '', browserUrl))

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
              <div className="run-heading-title"><span className="run-primary-status"><StatusIndicator status={run.status} runningLabel={run.status === 'running' ? <Elapsed since={run.started_at ?? run.created_at} /> : undefined} /></span><h1>{run.test_case_name ?? `测试 #${run.test_case_id}`}</h1></div>
              <p>{run.goal || run.tc_snapshot?.goal}</p>
              <div className="run-test-meta">
                <span>{run.project_name || '未知项目'}</span><i />
                <span>测试 v{run.tc_snapshot?.revision ?? currentTest?.revision ?? '—'}</span><i />
                {startTarget ? <a className="run-meta-link" href={startTarget} target="_blank" rel="noopener noreferrer" title={`在新标签页打开 ${startTarget}`}>{startPath}<ExternalLink size={11} aria-hidden="true" /></a> : <span>{startPath}</span>}<i />
                <span>{headerMaxSteps == null ? '—' : `${headerMaxSteps} 步上限`} · {headerTimeout == null ? '—' : `${Math.round(headerTimeout / 60)} 分钟`}</span>
              </div>
            </div>
            <div className="run-header-metrics"><span>耗时<strong>{formatDuration(run.duration)}</strong></span><span>模型调用<strong>{run.metrics.llm_calls ?? 0}</strong></span><span>视觉<strong>{run.metrics.visual_calls ?? 0}</strong></span><span>恢复<strong>{run.metrics.retries ?? 0}</strong></span></div>
            <div className="header-actions">
              {(run.tc_snapshot || currentTest) && <button type="button" className="button secondary" onClick={() => setShowTestDetail(true)}><FileText size={14} /> 测试详情</button>}
              {isActive ? <button type="button" className="button solid-danger" onClick={cancel}><Square size={13} /> 取消运行</button>
                : currentTest && !currentTest.archived_at && <button type="button" className="button solid-action" onClick={() => setRerunning(true)}><RotateCcw size={14} /> 重新运行</button>}
            </div>
          </header>

          <section className="run-workspace">
            <div className="run-column panel steps-column">
              <div className="column-title run-left-tabs">
                <button type="button" className={leftView === 'plan' ? 'active' : ''} onClick={() => setLeftView('plan')}>执行计划</button>
                <button type="button" className={leftView === 'steps' ? 'active' : ''} onClick={() => setLeftView('steps')}>实际步骤 <span>{run.steps.length}</span></button>
              </div>
              {leftView === 'plan' ? (
                <PlanList plan={executionPlan} active={isActive} />
              ) : <div className="step-list">
                {run.steps.length ? run.steps.map((item) => (
                  <button type="button" key={item.seq} className={`step-row ${item.seq === step?.seq ? 'active' : ''} ${item.status}`} onClick={() => setSelectedStep(item.seq)}>
                    <span className="step-mark">{item.status === 'ok' ? <Check size={13} /> : item.status === 'retried' ? '↻' : '!'}</span>
                    <span><strong>{actionLabel(item.action)}</strong><small>{item.reason || item.semantic?.state_summary || `步骤 ${item.seq}`}</small></span>
                    <b>{item.seq}</b>
                  </button>
                )) : <div className="column-empty">等待第一个执行步骤…</div>}
              </div>}
            </div>

            <div className="run-column panel evidence-column">
              <div className="column-title">页面证据</div>
              <div className="browser-frame">
                <div className="browser-bar"><span>● ● ●</span>{browserTarget ? <a className="browser-url-link" href={browserTarget} target="_blank" rel="noopener noreferrer" title={`在新标签页打开 ${browserTarget}`}><code>{browserUrl}</code><ExternalLink size={12} aria-hidden="true" /></a> : <code>等待页面</code>}</div>
                <div className="browser-shot">{screenshot ? <Shot src={screenshot} alt={`运行 ${run.id} 页面证据`} size={640} /> : <div className="shot-placeholder">等待页面截图</div>}</div>
              </div>
              <div className="evidence-caption">{step?.reason || step?.semantic?.state_summary || run.fail_reason || '执行证据会随步骤更新'}</div>
            </div>

            <div className="run-column panel judgment-column">
              <div className="column-title">{isActive ? 'AI 当前判断' : run.status === 'review' ? '人工复核' : '最终判断'} <JudgmentStatus run={run} active={isActive} /></div>
              {isActive ? (
                <div className="judgment-body">
                  <div className="judgment-summary is-running">{step?.semantic?.state_summary || step?.reason || (run.phase === 'queued' ? '等待执行资源' : '正在分析当前页面')}</div>
                  <div className="judgment-section"><span className="judgment-label">确定性校验</span>{assertionSource.length ? assertionSource.map((item, index) => <div className="signal-row" key={index}><span>○</span><span>{ASSERTION_LABEL[item.kind]} {item.target}</span></div>) : <div className="signal-row muted">无</div>}</div>
                  <div className="judgment-section"><span className="judgment-label">最新证据</span><div className="latest-evidence">{step?.screenshot_path ? `截图 · 步骤 ${step.seq}` : step?.url || '等待新证据'}</div></div>
                </div>
              ) : run.status === 'review' ? (
                <div className="judgment-body review-body">
                  <ReviewExplanation run={run} agent={agent} />
                  <SignalRows run={run} agent={agent} />
                  <label className="field"><span>复核备注</span><Input.TextArea value={reviewNote} onChange={(event) => setReviewNote(event.target.value)} rows={3} placeholder="记录判断依据（可选）" /></label>
                  <div className="review-actions"><button type="button" className="button review-pass" disabled={reviewing} onClick={() => resolveReview('passed')}><Check size={14} /> 确认通过</button><button type="button" className="button review-fail" disabled={reviewing} onClick={() => resolveReview('failed')}><X size={14} /> 判定失败</button></div>
                </div>
              ) : (
                <div className="judgment-body final-body">
                  <span className="judgment-label">{run.status === 'failed' || run.status === 'error' ? '失败原因' : run.status === 'cancelled' ? '运行说明' : '结果说明'}</span>
                  <div className={`judgment-summary is-${run.status}`}>{run.fail_reason || (run.status === 'passed' ? '测试目标与确定性校验已通过。' : '运行已取消。')}</div>
                  {failureCategory && <div className="failure-category"><span>失败分类</span><strong>{failureCategory}</strong></div>}
                  <SignalRows run={run} agent={agent} />
                  {run.manual_review && <div className="manual-review-note"><strong>人工复核</strong><span>{run.manual_review.verdict === 'passed' ? '确认通过' : '判定失败'} · {run.manual_review.note || '无备注'}</span></div>}
                  {run.tc_snapshot && <div className="snapshot-note">运行快照 · 测试 v{run.tc_snapshot.revision} · {run.tc_snapshot.max_steps} 步 · {Math.round(run.tc_snapshot.timeout / 60)} 分钟</div>}
                  {run.manual_review && (
                    <div className="review-actions">
                      <button type="button" className="button review-back" onClick={backToList}><ArrowLeft size={14} /> 返回测试列表</button>
                      <button type="button" className="button review-next" onClick={goNextReview}>继续复核下一个 <ArrowRight size={14} /></button>
                    </div>
                  )}
                </div>
              )}
            </div>
          </section>

          {showTestDetail && <RunTestDetailModal run={run} currentTest={currentTest} onClose={() => setShowTestDetail(false)} />}
          {rerunning && currentTest && <RunTaskDialog projectId={currentTest.project_id} tests={[{ id: currentTest.id, name: currentTest.name, max_steps: currentTest.max_steps, timeout: currentTest.timeout }]} onCancel={() => setRerunning(false)} onCreated={(ref) => navigate(context === 'project' ? `/projects/${currentTest.project_id}/tasks/${ref}` : `/run-center/${ref}`)} />}
        </>
      )}
    </div>
  )
}

function PlanList({ plan, active }: { plan: PlanStep[]; active: boolean }) {
  if (!plan.length) return <div className="column-empty">{active ? '等待 Agent 生成执行计划…' : '本次运行未记录执行计划'}</div>
  return (
    <div className="plan-list">
      {plan.map((item, index) => (
        <div className={`plan-row ${item.status}`} key={`${index}-${item.step}`}>
          <span className="plan-mark">{item.status === 'completed' ? <Check size={13} /> : item.status === 'failed' ? <X size={13} /> : item.status === 'in_progress' ? '…' : index + 1}</span>
          <span><strong>{humanizePlanStep(item.step)}</strong>{item.evidence && <small>{item.evidence}</small>}</span>
          <b>{planStatusLabel(item.status)}</b>
        </div>
      ))}
    </div>
  )
}

function RunTestDetailModal({ run, currentTest, onClose }: {
  run: Run
  currentTest: TestCaseDetail | null
  onClose: () => void
}) {
  const snapshot = run.tc_snapshot
  const name = snapshot?.name || currentTest?.name || run.test_case_name || `测试 #${run.test_case_id}`
  const goal = snapshot?.goal || currentTest?.goal || run.goal || '—'
  const baseUrl = snapshot?.base_url || currentTest?.base_url || ''
  const startUrl = snapshot?.start_url || currentTest?.start_url || '/'
  const fullUrl = resolveStartUrl(baseUrl, startUrl)
  const assertions = snapshot?.assertions || currentTest?.assertions || []
  const revision = snapshot?.revision ?? currentTest?.revision
  const maxSteps = snapshot?.max_steps ?? currentTest?.max_steps
  const timeout = snapshot?.timeout ?? currentTest?.timeout
  return (
    <Modal open onCancel={onClose} footer={null} width={720} className="run-test-detail-modal" destroyOnHidden>
      <div className="run-test-detail-content">
        <header>
          <div className="title-row"><h2>{name}</h2>{revision != null && <span className="version-tag">v{revision}</span>}</div>
          <p>{snapshot ? '本次运行使用的测试配置' : '当前测试配置（历史运行未保存快照）'}</p>
        </header>
        <section className="panel run-test-definition">
          <span className="card-label">测试任务</span>
          <div className="definition-value">{goal}</div>
          <div className="test-start-section">
            <span>测试起始页面</span>
            {fullUrl ? <a className="test-start-link" href={fullUrl} target="_blank" rel="noopener noreferrer"><code>{fullUrl}</code><ExternalLink size={14} aria-hidden="true" /></a> : <code>—</code>}
          </div>
        </section>
        <div className="run-test-detail-grid">
          <section className="panel run-test-info-card">
            <span className="card-label">运行配置</span>
            <div className="run-test-info-row"><span>所属项目</span><strong>{snapshot?.project_name || run.project_name || currentTest?.project_name || '—'}</strong></div>
            <div className="run-test-info-row"><span>最大步骤</span><strong>{maxSteps == null ? '—' : `${maxSteps} 步`}</strong></div>
            <div className="run-test-info-row"><span>超时时间</span><strong>{timeout == null ? '—' : `${Math.round(timeout / 60)} 分钟`}</strong></div>
          </section>
          <section className="panel run-test-info-card">
            <span className="card-label">确定性校验</span>
            {assertions.length ? <div className="check-list">{assertions.map((item, index) => <div key={index}><span>{ASSERTION_LABEL[item.kind]}</span><code>{item.target}</code></div>)}</div> : <div className="definition-value muted">无</div>}
          </section>
        </div>
      </div>
    </Modal>
  )
}

function resolveStartUrl(baseUrl: string, startUrl: string): string {
  if (!baseUrl && !startUrl) return ''
  try { return new URL(startUrl || '/', baseUrl.endsWith('/') ? baseUrl : `${baseUrl}/`).toString() }
  catch { return startUrl || baseUrl }
}

function safeHttpUrl(value: string): string {
  try {
    const url = new URL(value)
    return url.protocol === 'http:' || url.protocol === 'https:' ? url.toString() : ''
  } catch { return '' }
}

function JudgmentStatus({ run, active }: { run: Run; active: boolean }) {
  let label: string
  let tone: 'running' | 'passed' | 'failed' | 'review' | 'error' | 'neutral'
  if (active) {
    // verifying = 步骤已全部结束，正在做独立最终审核（语义/视觉判断）
    const finalGating = run.phase === 'verifying'
    label = finalGating ? '正在做最终审核…' : PHASE_LABEL[run.phase] ?? run.phase
    tone = run.phase === 'recovering' ? 'review' : run.phase === 'queued' ? 'neutral' : 'running'
  } else if (run.manual_review) {
    label = run.manual_review.verdict === 'passed' ? '人工确认通过' : '人工判定失败'
    tone = run.manual_review.verdict === 'passed' ? 'passed' : 'failed'
  } else {
    label = { passed: '通过', failed: '失败', error: '错误', cancelled: '已取消', review: '待复核', queued: '等待中', running: '执行中' }[run.status]
    tone = { passed: 'passed', failed: 'failed', error: 'error', cancelled: 'neutral', review: 'review', queued: 'neutral', running: 'running' }[run.status] as typeof tone
  }
  return <span className={`run-judgment-status is-${tone}`}>{run.phase === 'verifying' && run.status === 'running' ? <span className="spinner" /> : <i aria-hidden="true" />}{label}</span>
}

function actionLabel(action: string): string {
  const map: Record<string, string> = { navigate: '打开页面', click: '点击元素', click_at: '点击坐标', input: '输入内容', press: '按键', hover: '悬停元素', dblclick: '双击元素', select: '选择选项', scroll: '滚动页面', wait: '等待页面', finish: '提交完成声明', drag: '拖动元素', drag_path: '沿路径拖动' }
  return map[action] ?? action
}

function ReviewExplanation({ run, agent }: { run: Run; agent: Partial<AgentResult> }) {
  const semantic = run.judgment?.semantic
  const explanation = reviewExplanation(run, agent)
  const verdict = semantic?.verdict
  return (
    <>
      <section className="review-machine-card">
        <div className="review-card-head">
          <span>机器判断</span>
          {verdict ? <strong className={verdict.toLowerCase()}>{verdict === 'PASS' ? '通过' : '失败'} · {Math.round(semantic.confidence * 100)}%</strong> : <strong className="review">未形成可靠结论</strong>}
        </div>
        <p>{machineJudgmentReason(run)}</p>
      </section>
      <section className="review-reason-card">
        <span className="judgment-label">为什么需要人工复核</span>
        <p>{explanation.summary}</p>
        {explanation.details.length > 0 && <ul>{explanation.details.map((detail) => <li key={detail}>{detail}</li>)}</ul>}
      </section>
    </>
  )
}

function reviewExplanation(run: Run, agent: Partial<AgentResult>): { summary: string; details: string[] } {
  const structured = run.judgment?.review_reason
  if (structured?.summary) return { summary: structured.summary, details: structured.details ?? [] }

  const semantic = run.judgment?.semantic
  const plan = agent.plan_progress ?? []
  const incomplete = plan.filter((item) => item.status !== 'completed')
  const claim = agent.completion_claim ?? (agent.verdict === 'PASS' ? 'achieved' : agent.verdict === 'FAIL' ? 'blocked' : null)
  const oldPlanMessage = run.fail_reason?.includes('行动计划') || run.fail_reason?.includes('裁决结论冲突')

  if (run.judgment?.decision_model_error) {
    return { summary: run.judgment.decision_model_error, details: ['系统已保留本次运行的页面截图和执行步骤，可直接据此确认结果。'] }
  }

  if (semantic?.verdict === 'FAIL' && claim === 'achieved') {
    return {
      summary: `执行过程认为测试目标已经完成，但机器根据最终页面证据判断为失败。请确认哪一方符合实际结果。`,
      details: [`执行过程：目标已完成`, `机器判断：失败（${Math.round(semantic.confidence * 100)}%）`],
    }
  }
  if (semantic?.verdict === 'PASS' && incomplete.length > 0) {
    return {
      summary: '机器判断测试已经通过，但执行记录里仍有步骤没有完成。请确认这些步骤是否属于测试目标的必要部分。',
      details: incomplete.map((item) => `${item.step}（${planStatusLabel(item.status)}）`),
    }
  }
  if (oldPlanMessage && semantic?.verdict === 'FAIL' && incomplete.length === 0) {
    return {
      summary: '这条历史记录由旧版规则送入复核：执行记录中的“检查结果”步骤已经完成，但测试目标本身并未完成。两者其实不冲突，请直接根据页面证据确认最终结果。',
      details: plan.slice(0, 3).map((item) => `${humanizePlanStep(item.step)}（${planStatusLabel(item.status)}）`),
    }
  }
  if ((run.judgment?.invalid_evidence?.length ?? 0) > 0) {
    return { summary: '机器引用的页面证据无法在原始运行记录中核对，因此不能自动结案。', details: run.judgment?.invalid_evidence ?? [] }
  }
  if (run.failure_code === 'MODEL_ERROR') {
    return { summary: '机器判断过程中出现模型错误，没有形成足够可靠的最终结论。', details: [] }
  }
  if (run.failure_code === 'VISUAL_CAPABILITY_REQUIRED') {
    return { summary: '这个测试需要判断位置、颜色或拖拽结果，但本次运行没有可用的视觉检查结果。', details: [] }
  }
  if (semantic && semantic.confidence < 0.75) {
    return { summary: `机器判断的置信度为 ${Math.round(semantic.confidence * 100)}%，低于自动结案所需的 75%。`, details: [] }
  }
  if (semantic && run.judgment?.visual && semantic.verdict !== run.judgment.visual.verdict) {
    return {
      summary: '根据页面文字得到的判断与根据截图得到的判断不一致，需要人工确认。',
      details: [`页面信息判断：${semantic.verdict === 'PASS' ? '通过' : '失败'}`, `视觉检查：${run.judgment.visual.verdict === 'PASS' ? '通过' : '失败'}`],
    }
  }
  return { summary: normalizeInternalTerms(run.fail_reason || '现有证据不足以支持机器自动给出最终结果。'), details: [] }
}

function machineReasonFallback(run: Run): string {
  if (run.failure_code === 'MODEL_ERROR') return '模型调用失败，未能生成机器判断。'
  if (run.failure_code === 'INSUFFICIENT_EVIDENCE') return '当前证据不足，机器无法可靠判断通过或失败。'
  return normalizeInternalTerms(run.fail_reason || '未生成判断说明。')
}

function machineJudgmentReason(run: Run): string {
  const reward = run.oracle?.reward
  if (run.oracle?.available && typeof reward === 'number') {
    return reward > 0
      ? `页面记录的最终得分为 ${reward.toFixed(2)}，按照该测试的规则，任务已完成。`
      : `页面记录的最终得分为 ${reward.toFixed(2)}，按照该测试的规则，任务未完成。`
  }
  return run.judgment?.semantic?.reason || machineReasonFallback(run)
}

function normalizeInternalTerms(reason: string): string {
  return reason
    .replace(/行动计划/g, '执行步骤')
    .replace(/裁决结论/g, '机器判断')
    .replace(/语义裁决/g, '页面信息判断')
    .replace(/视觉裁决/g, '视觉检查')
}

function failureCodeLabel(code?: string): string | null {
  if (!code) return null
  return {
    GOAL_NOT_MET: '测试目标未完成',
    INSUFFICIENT_EVIDENCE: '证据不足，无法确认结果',
    VISUAL_CAPABILITY_REQUIRED: '需要视觉能力确认',
    MODEL_ERROR: '模型调用异常',
    GUARD_EXHAUSTED: '已达到运行限制',
    ACTION_UNSUPPORTED: '当前操作不受支持',
    DETERMINISTIC_CHECK_FAILED: '确定性校验未通过',
  }[code] ?? null
}

function planStatusLabel(status: string): string {
  return { pending: '未开始', in_progress: '进行中', completed: '已完成', failed: '未完成' }[status] ?? status
}

function humanizePlanStep(step: string): string {
  if (/check for the last reward value/i.test(step)) return '检查页面上的 Last reward 最终得分'
  return step
}

function SignalRows({ run, agent }: { run: Run; agent: Partial<AgentResult> }) {
  const deterministic = run.assertions?.deterministic ?? []
  const semantic = run.judgment?.semantic
  const claim = agent.completion_claim
  const verdictSettled = run.judgment?.status === 'passed' || run.judgment?.status === 'failed'
  const executionResult = claim
    ? claim === 'uncertain' && verdictSettled
      ? '无法确定（以机器最终判断为准）'
      : ({ achieved: '目标已完成', blocked: '目标未完成', uncertain: '无法确定' }[claim])
    : agent.verdict
      ? ({ PASS: '目标已完成', FAIL: '目标未完成', REVIEW: '无法确定' }[agent.verdict])
      : '—'
  const facts = (run.judgment?.facts ?? []).filter(
    (fact, index, all) => all.findIndex((candidate) => candidate.value === fact.value) === index,
  )
  return (
    <div className="signals">
      <div className="signal-row"><span>执行过程判断</span><strong>{executionResult}</strong></div>
      {semantic && <div className="signal-row"><span>机器最终判断</span><strong className={semantic.verdict.toLowerCase()}>{semantic.verdict === 'PASS' ? '通过' : '失败'} · {Math.round(semantic.confidence * 100)}%</strong></div>}
      {run.judgment?.visual && <div className="signal-row"><span>视觉检查</span><strong className={run.judgment.visual.verdict.toLowerCase()}>{run.judgment.visual.verdict === 'PASS' ? '通过' : '失败'} · {Math.round(run.judgment.visual.confidence * 100)}%</strong></div>}
      {!run.judgment?.visual && agent.visual_verdict && <div className="signal-row"><span>视觉检查</span><strong className={agent.visual_verdict.verdict.toLowerCase()}>{agent.visual_verdict.verdict === 'PASS' ? '通过' : '失败'}</strong></div>}
      <div className="signal-row"><span>确定性校验</span><strong className={deterministic.some((item) => !item.ok) ? 'fail' : 'pass'}>{deterministic.length ? `${deterministic.filter((item) => item.ok).length}/${deterministic.length} 通过` : '无'}</strong></div>
      {facts.slice(0, 2).map((fact) => <div className="signal-row" key={fact.fact_id}><span>判断依据</span><strong title={fact.claim}>{fact.value}</strong></div>)}
    </div>
  )
}
