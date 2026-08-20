import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Button, Popconfirm } from 'antd'
import { api, BatchDetail } from '../api'
import ProgressBar from '../components/ProgressBar'
import StatusBadge from '../components/StatusBadge'

const BATCH_STATUS_LABEL: Record<string, string> = {
  running: '运行中',
  passed: '通过',
  partial: '部分通过',
  cancelled: '已取消',
}

/** 批次详情：sticky 进度头 + 子 run 列表 + 取消 / 重跑未通过 */
export default function BatchDetailPage() {
  const navigate = useNavigate()
  const { batchId } = useParams()
  const bid = Number(batchId)
  const [batch, setBatch] = useState<BatchDetail | null>(null)
  const [error, setError] = useState('')
  const [cancelling, setCancelling] = useState(false)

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
  const passed = runs.filter((r) => r.status === 'passed').length
  const isRunning = batch.status === 'running'
  const notPassed = runs.filter((r) => r.status === 'failed' || r.status === 'review')
  const canRerun = !isRunning && notPassed.length > 0

  return (
    <div>
      <div className="page-head" style={{ position: 'sticky', top: 0, background: 'var(--bg)', paddingTop: 12, zIndex: 10 }}>
        <button className="secondary" onClick={() => navigate('/batches')}>← 批次</button>
        <h1 style={{ margin: 0, fontSize: 18 }}>{batch.name}</h1>
        <StatusBadge status={batch.status} />
        <span className="muted" style={{ fontSize: 12 }}>
          {BATCH_STATUS_LABEL[batch.status] ?? batch.status}
        </span>
        <div className="row" style={{ flex: 1, gap: 8, minWidth: 180 }}>
          <ProgressBar value={done} max={runs.length} />
          <span className="muted" style={{ fontSize: 12, whiteSpace: 'nowrap' }}>
            {done}/{runs.length}
          </span>
        </div>
        {isRunning && (
          <Popconfirm title="确定取消该批次？正在运行的测试会立即中断。" onConfirm={cancel}>
            <Button danger loading={cancelling}>取消批次</Button>
          </Popconfirm>
        )}
        {canRerun && (
          <Button type="primary" onClick={() => navigate(`/projects/${batch.project_id}?rerun=${batch.id}`)}>
            ↻ 重跑未通过 ({notPassed.length})
          </Button>
        )}
      </div>

      <div className="muted" style={{ fontSize: 12, marginBottom: 12 }}>
        {batch.description && <div>描述：{batch.description}</div>}
        <div>
          并行度 {batch.concurrency} · 通过 {passed} · 创建 {batch.created_at}
          {batch.finished_at ? ` · 完成 ${batch.finished_at}` : ''}
        </div>
      </div>

      <div className="card">
        <h3 style={{ margin: '0 0 8px' }}>子 Run（{runs.length}）</h3>
        <table>
          <thead>
            <tr>
              <th style={{ width: 60 }}>Run</th>
              <th>测试用例</th>
              <th style={{ width: 110 }}>状态</th>
              <th style={{ width: 90 }}>耗时</th>
              <th>失败原因</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((r) => (
              <tr key={r.id} className="clickable" onClick={() => navigate(`/runs/${r.id}`)}>
                <td className="mono muted">#{r.id}</td>
                <td>{r.test_case_name}</td>
                <td><StatusBadge status={r.status} /></td>
                <td className="muted">{r.duration != null ? `${r.duration}s` : '…'}</td>
                <td className="muted" style={{ fontSize: 12 }}>{r.fail_reason || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
