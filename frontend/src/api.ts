// API 客户端：类型 + 请求封装（base 由 vite define 注入）
export const API_BASE: string = (globalThis as any).__API_BASE__ ?? 'http://localhost:8010'

export interface TestCase {
  id: number
  project_id: number
  name: string
  start_url: string
  goal: string
  max_steps: number
  timeout: number
}

export interface RunStep {
  seq: number
  action: string
  element_id: number | null
  text: string | null
  url: string
  status: string
  reason: string
}

export interface Run {
  id: number
  test_case_id: number
  status: 'running' | 'passed' | 'failed' | 'error'
  started_at: string
  finished_at: string | null
  duration: number | null
  metrics: { actions?: number; llm_calls?: number; retries?: number }
  fail_reason: string
  screenshots: string[]
  assertions: [string, string, boolean][]
  steps: RunStep[]
  test_case_name?: string
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(API_BASE + path, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (!resp.ok) throw new Error(`${resp.status} ${await resp.text()}`)
  return resp.json() as Promise<T>
}

export const api = {
  listTestCases: () => request<TestCase[]>('/test-cases'),
  listRuns: () => request<Run[]>('/runs'),
  getRun: (id: number) => request<Run>(`/runs/${id}`),
  startRun: (testCaseId: number) =>
    request<{ id: number; status: string }>('/runs', {
      method: 'POST',
      body: JSON.stringify({ test_case_id: testCaseId }),
    }),
}

export function screenshotUrl(path: string): string {
  return `${API_BASE}/${path}`
}
