import { useState } from 'react'
import ProjectsPage from './pages/ProjectsPage'
import ProjectPage from './pages/ProjectPage'
import TestPage from './pages/TestPage'
import RunDetailPage from './pages/RunDetailPage'

type View =
  | { kind: 'projects' }
  | { kind: 'project'; projectId: number }
  | { kind: 'test'; projectId: number; testId: number }
  | { kind: 'run'; projectId: number; testId: number; runId: number }

export default function App() {
  const [view, setView] = useState<View>({ kind: 'projects' })

  return (
    <>
      <header>
        <h1>
          <a className="link" style={{ textDecoration: 'none', color: 'var(--text)' }}
             onClick={() => setView({ kind: 'projects' })}>
            AI Web QA
          </a>
        </h1>
        <span className="sub">你描述验证什么，Agent 自己决定怎么操作</span>
      </header>
      <main>
        {view.kind === 'projects' && (
          <ProjectsPage onOpenProject={(projectId) => setView({ kind: 'project', projectId })} />
        )}
        {view.kind === 'project' && (
          <ProjectPage
            projectId={view.projectId}
            onBack={() => setView({ kind: 'projects' })}
            onOpenTest={(testId) => setView({ kind: 'test', projectId: view.projectId, testId })}
          />
        )}
        {view.kind === 'test' && (
          <TestPage
            testId={view.testId}
            onBack={() => setView({ kind: 'project', projectId: view.projectId })}
            onOpenRun={(runId) =>
              setView({ kind: 'run', projectId: view.projectId, testId: view.testId, runId })
            }
          />
        )}
        {view.kind === 'run' && (
          <RunDetailPage
            runId={view.runId}
            onBack={() =>
              setView({ kind: 'test', projectId: view.projectId, testId: view.testId })
            }
          />
        )}
      </main>
    </>
  )
}
