import { useEffect, useState } from 'react'
import { Dropdown, Input, Modal } from 'antd'
import { ArchiveRestore, FolderKanban, MoreHorizontal, Plus, Search } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { api, ProjectSummary } from '../api'
import { Breadcrumbs, EmptyState, ErrorBanner } from '../components/Page'
import ProjectFormModal from '../components/ProjectFormModal'
import { relativeTime } from '../utils'

type View = 'all' | 'attention' | 'running' | 'archived'

export default function ProjectsPage() {
  const navigate = useNavigate()
  const [view, setView] = useState<View>('all')
  const [query, setQuery] = useState('')
  const [projects, setProjects] = useState<ProjectSummary[]>([])
  const [editing, setEditing] = useState<ProjectSummary | null | undefined>(undefined)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  const load = async () => {
    setLoading(true)
    try {
      setProjects(await api.listProjects(view === 'archived' ? 'archived' : 'active'))
      setError('')
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { load() }, [view === 'archived'])

  const visible = projects.filter((project) => {
    if (view === 'attention' && project.failed_count + project.review_count === 0) return false
    if (view === 'running' && project.running_count === 0) return false
    const needle = query.trim().toLowerCase()
    return !needle || `${project.name} ${project.base_url}`.toLowerCase().includes(needle)
  })
  const runningCount = projects.filter((project) => project.running_count > 0).length
  const attentionCount = projects.filter((project) => project.failed_count + project.review_count > 0).length

  const archive = (project: ProjectSummary) => {
    Modal.confirm({
      title: `归档“${project.name}”？`,
      content: '项目和测试会从日常列表隐藏，历史运行仍会保留。',
      okText: '确认归档', cancelText: '取消', okButtonProps: { danger: true },
      onOk: async () => { await api.archiveProject(project.id); await load() },
    })
  }

  const restore = async (project: ProjectSummary) => {
    try { await api.restoreProject(project.id); await load() }
    catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  return (
    <div className="page projects-page">
      <Breadcrumbs items={[{ label: '项目管理' }]} />
      <header className="page-header">
        <div><h1>全部项目</h1><p>{projects.length} 个项目 · {runningCount} 个运行中 · {attentionCount} 个需要关注</p></div>
        <button type="button" className="button subdued-primary" onClick={() => setEditing(null)}><Plus size={16} /> 新建项目</button>
      </header>
      {error && <ErrorBanner message={error} />}

      <section className="panel list-panel">
        <div className="list-toolbar">
          <div className="filter-pills">
            {(['all', 'attention', 'running', 'archived'] as View[]).map((value) => <button type="button" key={value} className={view === value ? 'active' : ''} onClick={() => setView(value)}>{value === 'all' ? '全部' : value === 'attention' ? `需关注 ${attentionCount}` : value === 'running' ? `运行中 ${runningCount}` : '已归档'}</button>)}
          </div>
          <Input className="table-search wide" prefix={<Search size={14} />} placeholder="搜索项目" value={query} onChange={(event) => setQuery(event.target.value)} allowClear />
        </div>
        {visible.length ? (
          <div className="data-table-wrap">
            <table className="data-table project-table">
              <thead><tr><th>项目</th><th>测试</th><th>最近结果</th><th>当前状态</th><th className="align-right">操作</th></tr></thead>
              <tbody>{visible.map((project) => (
                <tr key={project.id} onClick={() => navigate(`/projects/${project.id}`)}>
                  <td><strong>{project.name}</strong><small className="url-text" title={project.base_url}>{project.base_url.replace(/^https?:\/\//, '')}</small></td>
                  <td><strong>{project.test_count}</strong><small>个测试用例</small></td>
                  <td>
                    {project.test_count ? <><div className="result-inline"><span className="passed">{project.passed_count} 通过</span><span className="failed">{project.failed_count} 失败</span><span className="review">{project.review_count} 复核</span></div><small>{relativeTime(project.latest_run_at)}</small></> : <span className="muted">—</span>}
                  </td>
                  <td>{project.archived_at ? <span className="badge cancelled">已归档</span> : project.running_count ? <span className="badge running"><i className="spinner" />运行中</span> : project.failed_count || project.review_count ? <span className="badge review">需关注</span> : project.test_count ? <span className="badge passed">正常</span> : <span className="muted">未配置</span>}</td>
                  <td className="align-right" onClick={(event) => event.stopPropagation()}>
                    <Dropdown
                      trigger={['click']}
                      menu={{ items: view === 'archived' ? [
                        { key: 'restore', label: '恢复项目', icon: <ArchiveRestore size={14} />, onClick: () => restore(project) },
                      ] : [
                        { key: 'edit', label: '编辑项目', onClick: () => setEditing(project) },
                        { key: 'archive', label: '归档项目', danger: true, onClick: () => archive(project) },
                      ] }}
                    >
                      <button type="button" className="icon-button" aria-label={`${project.name}的更多操作`}><MoreHorizontal size={17} /></button>
                    </Dropdown>
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : !loading && (
          <EmptyState
            icon={view === 'all' ? <Plus size={28} /> : <FolderKanban size={28} />}
            title={projects.length ? '没有符合条件的项目' : view === 'archived' ? '没有已归档项目' : '还没有项目'}
          />
        )}
      </section>

      {editing !== undefined && (
        <ProjectFormModal
          existing={editing}
          onCancel={() => setEditing(undefined)}
          onSaved={(project) => { setEditing(undefined); load(); navigate(`/projects/${project.id}`) }}
          onArchived={() => { setEditing(undefined); load() }}
        />
      )}
    </div>
  )
}
