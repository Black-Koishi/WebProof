import { useState } from 'react'
import RunsPage from './pages/RunsPage'
import RunDetailPage from './pages/RunDetailPage'

export default function App() {
  const [selectedRunId, setSelectedRunId] = useState<number | null>(null)

  return (
    <>
      <header>
        <h1>Web Test Agent</h1>
        <span className="sub">LangGraph 决策循环 · 确定性断言判定 PASS/FAIL</span>
      </header>
      <main>
        {selectedRunId == null ? (
          <RunsPage onOpenRun={setSelectedRunId} />
        ) : (
          <RunDetailPage runId={selectedRunId} onBack={() => setSelectedRunId(null)} />
        )}
      </main>
    </>
  )
}
