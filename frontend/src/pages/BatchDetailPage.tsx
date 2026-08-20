import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Button, Popconfirm } from 'antd'
import { api, BatchDetail } from '../api'
import CasePanel from '../components/CasePanel'
import Elapsed from '../components/Elapsed'
import ProgressBar from '../components/ProgressBar'
import StatusBadge from '../components/StatusBadge'

const CASE_MARK: Record<string, { icon: string; cls: string }> = {
  passed: { icon: '✓', cls: 'ok' },
  failed: { icon: '✗', cls: 'bad' },
  error: { icon: '✗', cls: 'bad' },
  review: { icon: '?', cls: 'warn' },
  running: { icon: '●', cls: 'running' },
}

/** 批次详情：左侧用例执行列表 + 右侧选中 Case 的实时/结果面板 */
export default function BatchDetailPage() {
  const navigate = useNavigate()
  const { batchId } = useParams()
  const bid = Number(batchId)
  const [batch, setBatch] = useState<BatchDetail | null>(null)
  const [error, setError] = useState('')
  const [cancelling, setCancelling] = useState(false)
  const [selectedRunId, setSelectedRunId] = useState<number | null>(null)
  const [userLocked, setUserLocked] = useState(false)

  useEffect(() => {
    let stopped = false
    let timer: number | undefined
    const poll = async () => {
      try {
        const data = await api.getBatch(bid)
        if (stopped) return
        setBatch(data)
        if (data.status !== 'running') clearInterval(timer)
      } catch (e) {
        if (!stopped) setError(String(e))
      }
    }
    poll()
    timer = window.setInterval(poll, 2000)
    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [bid])

  // 默认选中：第一个 RUNNING；没有则选最近（最后一个）。用户手动点击后锁定，不被状态变化抢焦点。
  useEffect(() => {
    if (userLocked || !batch || batch.runs.length === 0) return
    if (selectedRunId && batch.runs.some((r) => r.id === selectedRunId && r.status === 'running')) return
    const running = batch.runs.find((r) => r.status === 'running')
    const target = running ?? batch.runs[batch.runs.length - 1]
    if (target && target.id !== selectedRunId) setSelectedRunId(target.id)
  }, [batch, userLocked, selectedRunId])

  const cancel = async () => {
    setCancelling(true)
    try {
      await api.cancelBatch(bid)
    } catch (e) {
      setError(String(e))
    } finally {
      setCancelling(false)
    }
  }

  if (error) return <div className="card" style={{ color: 'var(--red)' }}>{error}</div>
  if (!batch) return <div className="card muted">加载中…</div>

  const runs = batch.runs
  const done = runs.filter((r) => r.status !== 'running').length
  const isRunning = batch.status === 'running'
  const dist = (s: string) => runs.filter((r) => r.status === s).length
  const notPassed = runs.filter((r) => r.status === 'failed' || r.status === 'review')

  return (
    <div>
      <div className="page-head" style={{ position: 'sticky', top: 0, background: 'var(--bg)', paddingTop: 12, zIndex: 10 }}>
        <button className="secondary" onClick={() => navigate('/batches')}>← 运行中心</button>
        <h1 style={{ margin: 0, fontSize: 18 }}>{batch.name}</h1>
        <StatusBadge status={batch.status} />
        <span className="dist">
          <b style={{ color: 'var(--green)' }}>{dist('passed')} PASS</b>
          {' · '}<b style={{ color: 'var(--red)' }}>{dist('failed')} FAIL</b>
          {' · '}<b style={{ color: 'var(--amber)' }}>{dist('review')} REVIEW</b>
          {' · '}<b style={{ color: 'var(--blue)' }}>{dist('running')} RUNNING</b>
        </span>
        <div className="row" style={{ flex: 1, gap: 8, minWidth: 160 }}>
          <ProgressBar value={done} max={runs.length} />
          <span className="muted" style={{ fontSize: 12, whiteSpace: 'nowrap' }}>{done} / {runs.length}</span>
        </div>
        {isRunning && (
          <Popconfirm title="确定取消该批次？正在运行的测试会立即中断。" onConfirm={cancel}>
            <Button danger loading={cancelling}>取消批次</Button>
          </Popconfirm>
        )}
        {!isRunning && notPassed.length > 0 && (
          <Button type="primary" onClick={() => navigate(`/projects?project=${batch.project_id}&rerun=${batch.id}`)}>
            ↻ 重跑未通过 ({notPassed.length})
          </Button>
        )}
      </div>

      <div className="muted" style={{ fontSize: 12, marginBottom: 12 }}>
        {batch.description && <div>描述：{batch.description}</div>}
        <div>并行度 {batch.concurrency} · {batch.project_name} · 创建 {batch.created_at}{batch.finished_at ? ` · 完成 ${batch.finished_at}` : ''}</div>
      </div>

      <div className="batch-layout">
        <div className="card batch-cases">
          <h3 style={{ margin: '0 0 8px', fontSize: 13 }}>Test Cases（{runs.length}）</h3>
          {runs.map((r) => {
            const mark = CASE_MARK[r.status] ?? { icon: '·', cls: '' }
            const active = r.id === selectedRunId
            return (
              <div
                key={r.id}
                className={`batch-case ${active ? 'active' : ''}`}
                onClick={() => { setSelectedRunId(r.id); setUserLocked(true) }}
              >
                <span className={`case-mark ${mark.cls}`}>{mark.icon}</span>
                <span className="grow" style={{ fontSize: 13, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {r.test_case_name}
                </span>
                {r.status === 'running'
                  ? <Elapsed since={r.started_at ?? batch.created_at} />
                  : <span className="muted" style={{ fontSize: 12 }}>{r.duration != null ? `${r.duration}s` : '—'}</span>}
              </div>
            )
          })}
        </div>

        <div className="card batch-detail">
          {selectedRunId != null ? (
            <CasePanel key={selectedRunId} runId={selectedRunId} />
          ) : (
            <div className="muted">选择左侧用例查看执行详情</div>
          )}
        </div>
      </div>
    </div>
  )
}
