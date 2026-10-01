import { useEffect, useState } from 'react'
import { Select, Skeleton, Spin } from 'antd'
import { ArrowRight, CheckCircle2, Layers3 } from 'lucide-react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api, DashboardData } from '../api'
import { Breadcrumbs, EmptyState, ErrorBanner } from '../components/Page'
import Elapsed from '../components/Elapsed'
import PassRate from '../components/PassRate'
import StatusIndicator from '../components/StatusIndicator'
import { relativeTime } from '../utils'

type Period = '24h' | '7d' | '30d'

const PERIODS: Period[] = ['24h', '7d', '30d']

export default function Dashboard() {
  const navigate = useNavigate()
  // 统计周期同步到 URL：返回/刷新时保持
  const [searchParams, setSearchParams] = useSearchParams()
  const period = (PERIODS.includes(searchParams.get('period') as Period) ? searchParams.get('period') : '7d') as Period
  const setPeriod = (value: Period) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      if (value === '7d') next.delete('period')
      else next.set('period', value)
      return next
    }, { replace: true })
  }
  const [data, setData] = useState<DashboardData | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [slow, setSlow] = useState(false)
  const [reload, setReload] = useState(0)

  useEffect(() => {
    let stopped = false
    let pollTimer: number | undefined
    let slowTimer: number | undefined
    let timeoutTimer: number | undefined
    let controller: AbortController
    setData(null)
    setError('')
    const load = async () => {
      controller = new AbortController()
      let timedOut = false
      setLoading(true)
      setSlow(false)
      slowTimer = window.setTimeout(() => { if (!stopped) setSlow(true) }, 4000)
      timeoutTimer = window.setTimeout(() => {
        timedOut = true
        controller.abort()
      }, 15000)
      try {
        const result = await api.getDashboard(period, controller.signal)
        if (!stopped) { setData(result); setError('') }
      } catch (e) {
        if (!stopped) setError(timedOut ? '服务器响应超时，请重试。' : `工作台数据加载失败：${e instanceof Error ? e.message : String(e)}`)
      } finally {
        window.clearTimeout(slowTimer)
        window.clearTimeout(timeoutTimer)
        if (!stopped) {
          setLoading(false)
          setSlow(false)
          // 上一次请求结束后再轮询，避免慢请求重叠。
          pollTimer = window.setTimeout(load, 15000)
        }
      }
    }
    void load()
    return () => {
      stopped = true
      controller?.abort()
      window.clearTimeout(pollTimer)
      window.clearTimeout(slowTimer)
      window.clearTimeout(timeoutTimer)
    }
  }, [period, reload])

  const pending = !data && (
    <div className="dashboard-pending" role="status" aria-live="polite">
      {loading ? <>
        <Spin size="small" />
        <strong>{slow ? '连接较慢，仍在等待服务器响应' : '正在加载工作台数据'}</strong>
        <span>正在获取运行任务和测试结果，请稍候…</span>
        <Skeleton active title={false} paragraph={{ rows: 3 }} />
      </> : <><strong>数据暂时无法加载</strong><span>请点击上方“重新加载”再试一次</span></>}
    </div>
  )

  const openAttention = (run: DashboardData['attention'][number]) => {
    const ref = run.batch_id ? `task-${run.batch_id}` : `run-${run.id}`
    navigate(`/run-center/${ref}/runs/${run.id}`)
  }

  const resultTotal = (data?.results.passed ?? 0) + (data?.results.failed ?? 0) + (data?.results.review ?? 0) + (data?.results.error ?? 0)

  return (
    <div className="page dashboard-page">
      <Breadcrumbs items={[{ label: '工作台' }]} />
      <header className="dashboard-overview">
        <div className="dashboard-title-block">
          <h1>工作台</h1>
          <div className="dashboard-summary-line">
            <Select<Period>
              className="period-select"
              aria-label="统计周期"
              value={period}
              onChange={setPeriod}
              popupClassName="dark-popup"
              options={[
                { value: '24h', label: '近 24 小时' },
                { value: '7d', label: '近 7 天' },
                { value: '30d', label: '近 30 天' },
              ]}
            />
            <span aria-hidden="true">·</span>
            <span>{data ? `${data.task_count} 次运行任务 · ${data.completed_test_count} 个已完成测试` : loading ? '正在获取统计…' : '统计暂不可用'}</span>
          </div>
        </div>
        <div className="dashboard-result-card" aria-label={data ? `通过 ${data.results.passed}，失败 ${data.results.failed}，待复核 ${data.results.review}，错误 ${data.results.error}` : '统计数据尚未加载'}>
          <div className="dashboard-stat-row">
            <div className="result-stat is-passed"><i className="result-stat-dot" aria-hidden="true" /><span>通过</span><strong>{data?.results.passed ?? '—'}</strong><small>{data?.results.pass_rate == null ? '—' : `${data.results.pass_rate}%`}</small></div>
            <div className="result-stat is-failed"><i className="result-stat-dot" aria-hidden="true" /><span>失败</span><strong>{data?.results.failed ?? '—'}</strong></div>
            <div className="result-stat is-review"><i className="result-stat-dot" aria-hidden="true" /><span>待复核</span><strong>{data?.results.review ?? '—'}</strong></div>
            <div className="result-stat is-error"><i className="result-stat-dot" aria-hidden="true" /><span>错误</span><strong>{data?.results.error ?? '—'}</strong></div>
          </div>
          <div className="result-stack" aria-hidden="true">
            <i className="passed" style={{ width: `${resultTotal ? (data?.results.passed ?? 0) / resultTotal * 100 : 0}%` }} />
            <i className="failed" style={{ width: `${resultTotal ? (data?.results.failed ?? 0) / resultTotal * 100 : 0}%` }} />
            <i className="review" style={{ width: `${resultTotal ? (data?.results.review ?? 0) / resultTotal * 100 : 0}%` }} />
            <i className="error" style={{ width: `${resultTotal ? (data?.results.error ?? 0) / resultTotal * 100 : 0}%` }} />
          </div>
        </div>
      </header>
      {error && <div className="dashboard-load-error"><ErrorBanner message={data ? `更新失败，当前显示上次加载的数据。${error}` : error} /><button type="button" className="text-button" onClick={() => setReload(value => value + 1)}>重新加载</button></div>}
      {data && loading && <div className="dashboard-refresh" role="status"><Spin size="small" />{slow ? '连接较慢，正在更新数据…' : '正在更新…'}</div>}

      <div className="dashboard-grid">
        <section className="panel dashboard-panel">
          <div className="panel-heading"><div><span className="panel-title">正在运行</span><small>{data?.active_tasks.length ?? '—'}</small></div><button type="button" className="text-button" onClick={() => navigate('/run-center')}>运行中心 <ArrowRight size={13} /></button></div>
          <div className="panel-list">
            {!data ? pending : data.active_tasks.length ? data.active_tasks.map((task) => (
              <button type="button" className="activity-row" key={task.ref} onClick={() => navigate(`/run-center/${task.ref}`)}>
                <span className="activity-main"><strong>{task.name}</strong><small>{task.project_name} · {task.kind === 'single' ? '单次' : `${task.test_count} 个测试`}</small></span>
                <span className="activity-progress"><i><b style={{ width: `${task.test_count ? task.done_count / task.test_count * 100 : 0}%` }} /></i><small>{task.done_count}/{task.test_count}</small></span>
                <StatusIndicator status={task.status} runningLabel={task.status === 'running' ? <Elapsed since={task.created_at} /> : undefined} />
                <ArrowRight size={14} />
              </button>
            )) : <EmptyState icon={<Layers3 size={22} />} title="当前没有正在运行的任务" />}
          </div>
        </section>

        <section className="panel dashboard-panel attention-panel">
          <div className="panel-heading"><div><span className="panel-title">需要关注</span><small>{data?.attention.length ?? '—'}</small></div></div>
          <div className="panel-list">
            {!data ? pending : data.attention.length ? data.attention.map((run) => (
              <button type="button" className="activity-row" key={run.id} onClick={() => openAttention(run)}>
                <span className={`attention-dot is-${run.status}`} aria-hidden="true" />
                <span className="activity-main"><strong>{run.test_case_name}</strong><small>{run.project_name} · {relativeTime(run.finished_at)}</small></span>
                <StatusIndicator status={run.status} />
                <ArrowRight size={14} />
              </button>
            )) : <EmptyState icon={<CheckCircle2 size={22} />} title="没有需要处理的结果" />}
          </div>
        </section>
      </div>

      <section className="panel recent-activity">
        <div className="panel-heading">
          <div><span className="panel-title">最近活动</span></div>
          <button type="button" className="text-button" onClick={() => navigate('/run-center')}>查看全部 <ArrowRight size={13} /></button>
        </div>
        {!data ? pending : data.recent_tasks.length ? (
          <div className="data-table-wrap">
            <table className="data-table">
              <thead><tr><th>运行任务</th><th>项目</th><th>进度</th><th>结果</th><th>时间</th></tr></thead>
              <tbody>{data.recent_tasks.map((task) => (
                <tr key={task.ref} onClick={() => navigate(`/run-center/${task.ref}`)}>
                  <td><div className="name-cell"><span className={`kind-tag is-${task.kind}`}>{task.kind === 'single' ? '单次' : '批量'}</span><strong>{task.name}</strong></div></td>
                  <td>{task.project_name}</td>
                  <td><span className="muted">{task.done_count}/{task.test_count}</span></td>
                  <td><StatusIndicator status={task.status} runningLabel={task.status === 'running' ? <Elapsed since={task.created_at} /> : undefined} />{task.kind === 'batch' && <PassRate passed={task.result_counts.passed} total={task.test_count} />}</td>
                  <td><span className="muted">{task.status === 'running' ? '—' : relativeTime(task.finished_at)}</span></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : <EmptyState icon={<Layers3 size={22} />} title="还没有运行记录" />}
      </section>
    </div>
  )
}
