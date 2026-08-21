import { AssertionInput, RunPhase } from './api'

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null) return '—'
  if (seconds < 60) return `${Math.round(seconds)}秒`
  const minutes = Math.floor(seconds / 60)
  const rest = Math.round(seconds % 60)
  return rest ? `${minutes}分${rest}秒` : `${minutes}分钟`
}

export function relativeTime(value: string | null | undefined): string {
  if (!value) return '从未运行'
  const date = new Date(value.replace(' ', 'T'))
  const diff = Date.now() - date.getTime()
  if (!Number.isFinite(diff)) return value
  const minutes = Math.floor(diff / 60000)
  if (minutes < 1) return '刚刚'
  if (minutes < 60) return `${minutes} 分钟前`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} 小时前`
  const days = Math.floor(hours / 24)
  if (days < 7) return `${days} 天前`
  return date.toLocaleDateString('zh-CN')
}

export function formatClock(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(value.replace(' ', 'T'))
  return Number.isFinite(date.getTime()) ? date.toLocaleString('zh-CN', { hour12: false }) : value
}

export const ASSERTION_LABEL: Record<AssertionInput['kind'], string> = {
  url_contains: 'URL 包含',
  text_visible: '文本可见',
  element_visible: '元素可见',
}

export const PHASE_LABEL: Record<RunPhase, string> = {
  queued: '等待中',
  opening: '打开页面',
  observing: '观察中',
  deciding: '判断中',
  acting: '执行中',
  recovering: '恢复中',
  verifying: '验证中',
  completed: '已完成',
}
