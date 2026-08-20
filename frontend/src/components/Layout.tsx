import { NavLink, Outlet } from 'react-router-dom'
import { Bot, FolderKanban, History, LayoutDashboard, ListChecks } from 'lucide-react'

const NAV = [
  { to: '/projects', label: '项目', icon: FolderKanban, end: false },
  { to: '/dashboard', label: '仪表盘', icon: LayoutDashboard, end: true },
  { to: '/batches', label: '运行中心', icon: ListChecks, end: false },
  { to: '/runs', label: '历史记录', icon: History, end: false },
]

/** 全局布局：左侧导航 + 右侧主区（路由内容经 Outlet 渲染） */
export default function Layout() {
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-logo">
          <Bot size={20} style={{ color: 'var(--violet)' }} />
          AI Web QA
        </div>
        <nav className="sidebar-nav">
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.end}
              className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}
            >
              <n.icon size={16} />
              <span>{n.label}</span>
            </NavLink>
          ))}
        </nav>
      </aside>
      <div className="main-area">
        <Outlet />
      </div>
    </div>
  )
}
