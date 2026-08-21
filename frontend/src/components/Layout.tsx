import { NavLink, Outlet, useLocation } from 'react-router-dom'

const NAV = [
  { to: '/dashboard', label: '工作台', end: false },
  { to: '/projects', label: '项目管理', end: false },
  { to: '/run-center', label: '运行中心', end: false },
  { to: '/settings', label: '设置', end: false },
]

export default function Layout() {
  const { pathname } = useLocation()
  const isDashboard = pathname === '/' || pathname.startsWith('/dashboard')
  const isProjectsList = /^\/projects\/?$/.test(pathname)
  const isRunCenter = pathname === '/run-center'
  const isProjectDetail = /^\/projects\/\d+(?:\/tests\/\d+)?\/?$/.test(pathname)
  const isRunDetail = /\/runs\/\d+\/?$/.test(pathname)
  const isRunTask = !isRunDetail && (pathname.startsWith('/run-center/') || pathname.includes('/tasks/'))
  const section = pathname.startsWith('/projects') ? '项目管理'
    : pathname.startsWith('/run-center') ? '运行中心'
      : pathname.startsWith('/settings') ? '设置' : '工作台'
  const detail = pathname.startsWith('/projects/')
    ? pathname.includes('/runs/') ? '运行详情' : pathname.includes('/tests/') ? '测试详情' : pathname.includes('/tasks/') ? '运行任务' : '项目详情'
    : pathname.startsWith('/run-center/') ? pathname.includes('/runs/') ? '运行详情' : '运行任务' : ''

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-brand">
          <span className="brand-diamond" />
          <strong>AI Web QA</strong>
          <span className="topbar-divider" />
          <span className="topbar-context">{section}{detail && <> <i>/</i> {detail}</>}</span>
        </div>
        <div className="topbar-user">QA</div>
      </header>
      <div className="shell-body">
        <aside className="sidebar">
          <nav className="sidebar-nav">
            {NAV.map((n) => (
              <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}>
                <span>{n.label}</span>
              </NavLink>
            ))}
          </nav>
        </aside>
        <div className="app-content">
          <main className={`main-area${isDashboard ? ' dashboard-main-area' : ''}${isProjectsList ? ' projects-list-main-area' : ''}${isRunCenter ? ' run-center-main-area' : ''}${isProjectDetail ? ' project-detail-main-area' : ''}${isRunDetail ? ' run-detail-main-area' : ''}${isRunTask ? ' task-detail-main-area' : ''}`}><Outlet /></main>
        </div>
      </div>
    </div>
  )
}
