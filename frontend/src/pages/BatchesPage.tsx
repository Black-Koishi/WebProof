import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, Batch } from '../api'
import Elapsed from '../components/Elapsed'
import StatusBadge from '../components/StatusBadge'

/** 运行中心：以批次为主导的列表（running 的显示实时已运行时长） */
export default function BatchesPage() {
  const navigate = useNavigate()
  const [batches, setBatches] = useState<Batch[]>([])
  const [error, setError] = useState('')

  useEffect(() => {
    let stopped = false
    const load = async () => {
      try {
        const list = await api.listBatches()
        if (!stopped) setBatches(list)
      } catch (e) {
        if (!stopped) setError(String(e))
      }
    }
    load()
    const t = setInterval(load, 3000)
    return () => {
      stopped = true
      clearInterval(t)
    }
  }, [])

  return (
    <div>
      <div className="page-head">
        <h1 style={{ margin: 0 }}>运行中心</h1>
        <span className="muted">以批次为主导（并行执行），每 3s 自动刷新</span>
      </div>

      {error && <div className="card" style={{ color: 'var(--red)' }}>{error}</div>}

      <div className="card">
        {batches.length === 0 && <div className="muted">还没有批次。去项目页勾选测试用例并「运行选中」创建。</div>}
        <table>
          <thead>
            <tr>
              <th style={{ width: 50 }}>ID</th>
              <th>名称</th>
              <th>描述</th>
              <th style={{ width: 110 }}>项目</th>
              <th style={{ width: 60 }}>用例数</th>
              <th style={{ width: 60 }}>并行度</th>
              <th style={{ width: 110 }}>状态</th>
              <th style={{ width: 160 }}>创建时间</th>
            </tr>
          </thead>
          <tbody>
            {batches.map((b) => (
              <tr key={b.id} className="clickable" onClick={() => navigate(`/batches/${b.id}`)}>
                <td className="mono muted">#{b.id}</td>
                <td><a className="link">{b.name}</a></td>
                <td
                  className="muted"
                  style={{ fontSize: 12, maxWidth: 220, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
                >
                  {b.description || '—'}
                </td>
                <td className="muted">{b.project_name ?? `#${b.project_id}`}</td>
                <td className="muted">{b.test_case_ids.length}</td>
                <td className="muted">{b.concurrency}</td>
                <td>{b.status === 'running' ? <Elapsed since={b.created_at} /> : <StatusBadge status={b.status} />}</td>
                <td className="muted mono" style={{ fontSize: 11 }}>{b.created_at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
