import { useEffect, useState } from 'react'
import { Input, Select, Switch, message } from 'antd'
import { CheckCircle2, Eye, EyeOff, PlugZap } from 'lucide-react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api, ModelSetting } from '../api'
import { BackButton, Breadcrumbs, ErrorBanner } from '../components/Page'

type Draft = { enabled: boolean; model_name: string; base_url: string; api_key: string; protocol: 'openai' | 'anthropic' }

const empty: Draft = { enabled: true, model_name: '', base_url: '', api_key: '', protocol: 'openai' }

export default function SettingsPage() {
  const navigate = useNavigate()
  const [search] = useSearchParams()
  const [original, setOriginal] = useState<{ agent: ModelSetting; vision: ModelSetting } | null>(null)
  const [agent, setAgent] = useState<Draft>(empty)
  const [vision, setVision] = useState<Draft>({ ...empty, enabled: false })
  const [showAgentKey, setShowAgentKey] = useState(false)
  const [showVisionKey, setShowVisionKey] = useState(false)
  const [testing, setTesting] = useState<'agent' | 'vision' | null>(null)
  const [testResult, setTestResult] = useState<Record<'agent' | 'vision', { ok: boolean; message: string } | null>>({ agent: null, vision: null })
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const pending = sessionStorage.getItem('pendingRunDraft')
  const returnTo = pending ? JSON.parse(pending).returnTo as string : null

  useEffect(() => {
    api.getModelSettings().then((result) => {
      setOriginal(result)
      setAgent({ enabled: true, model_name: result.agent.model_name, base_url: result.agent.base_url, api_key: '', protocol: result.agent.protocol })
      setVision({ enabled: result.vision.enabled, model_name: result.vision.model_name, base_url: result.vision.base_url, api_key: '', protocol: result.vision.protocol })
    }).catch((e) => setError(e instanceof Error ? e.message : String(e)))
  }, [])

  const test = async (kind: 'agent' | 'vision') => {
    const value = kind === 'agent' ? agent : vision
    setTesting(kind)
    setTestResult((current) => ({ ...current, [kind]: null }))
    try {
      const result = await api.testModelSetting(kind, value)
      setTestResult((current) => ({ ...current, [kind]: result }))
    } catch (e) {
      setTestResult((current) => ({ ...current, [kind]: { ok: false, message: e instanceof Error ? e.message : String(e) } }))
    } finally { setTesting(null) }
  }

  const save = async () => {
    setSaving(true)
    setError('')
    try {
      await api.saveModelSetting('agent', agent)
      await api.saveModelSetting('vision', vision)
      message.success('设置已保存')
      if (returnTo) navigate(returnTo)
      else {
        const result = await api.getModelSettings()
        setOriginal(result)
      }
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
    finally { setSaving(false) }
  }

  const agentStatus = testResult.agent?.ok ? '已连接' : testResult.agent && !testResult.agent.ok ? '连接失败' : original?.agent.api_key_configured ? (original.agent.connection_status === 'connected' ? '已连接' : '已配置') : '未配置'
  const visionStatus = !vision.enabled ? '未启用' : testResult.vision?.ok ? '已连接' : testResult.vision && !testResult.vision.ok ? '连接失败' : original?.vision.api_key_configured ? '已配置' : '未配置'

  return (
    <div className="page settings-page">
      <Breadcrumbs items={[{ label: '设置' }, { label: '模型配置' }]} />
      {returnTo && <BackButton fallback={returnTo} label="返回继续运行" />}
      <header className="page-header"><div><h1>{search.get('setup') ? '配置模型' : '设置'}</h1></div><button type="button" className="button subdued-primary" disabled={saving} onClick={save}>{pending ? '保存并返回' : '保存更改'}</button></header>
      {error && <ErrorBanner message={error} />}

      <ModelSection
        title="Agent 模型"
        status={agentStatus}
        value={agent}
        keyHint={original?.agent.api_key_hint}
        showKey={showAgentKey}
        setShowKey={setShowAgentKey}
        onChange={(patch) => { setAgent((current) => ({ ...current, ...patch })); setTestResult((current) => ({ ...current, agent: null })) }}
        onTest={() => test('agent')}
        testing={testing === 'agent'}
        result={testResult.agent}
        withProtocol
      />

      <section className="panel model-section">
        <div className="model-section-head">
          <div><h2>视觉复核模型</h2></div>
          <div className="model-toggle"><span className={`model-status ${visionStatus === '连接失败' ? 'error' : visionStatus === '已连接' ? 'connected' : ''}`}>{visionStatus}</span><Switch checked={vision.enabled} onChange={(enabled) => setVision((current) => ({ ...current, enabled }))} /></div>
        </div>
        {vision.enabled && (
          <ModelFields
            value={vision}
            keyHint={original?.vision.api_key_hint}
            showKey={showVisionKey}
            setShowKey={setShowVisionKey}
            onChange={(patch) => { setVision((current) => ({ ...current, ...patch })); setTestResult((current) => ({ ...current, vision: null })) }}
            onTest={() => test('vision')}
            testing={testing === 'vision'}
            result={testResult.vision}
            withProtocol
          />
        )}
      </section>
    </div>
  )
}

function ModelSection(props: {
  title: string; status: string; value: Draft; keyHint?: string; showKey: boolean
  setShowKey: (value: boolean) => void; onChange: (patch: Partial<Draft>) => void
  onTest: () => void; testing: boolean; result: { ok: boolean; message: string } | null
  withProtocol?: boolean
}) {
  return (
    <section className="panel model-section">
      <div className="model-section-head"><div><h2>{props.title}</h2></div><span className={`model-status ${props.status === '连接失败' ? 'error' : props.status === '已连接' ? 'connected' : ''}`}>{props.status}</span></div>
      <ModelFields {...props} />
    </section>
  )
}

function ModelFields({ value, keyHint, showKey, setShowKey, onChange, onTest, testing, result, withProtocol }: {
  value: Draft; keyHint?: string; showKey: boolean; setShowKey: (value: boolean) => void
  onChange: (patch: Partial<Draft>) => void; onTest: () => void; testing: boolean
  result: { ok: boolean; message: string } | null; withProtocol?: boolean
}) {
  return (
    <div className="model-form">
      {withProtocol && (
        <label className="field"><span>接口类型</span>
          <Select
            value={value.protocol}
            onChange={(protocol) => onChange({ protocol })}
            popupClassName="dark-popup"
            options={[
              { value: 'openai', label: 'OpenAI 兼容（DeepSeek / 硅基流动 / 中转站等）' },
              { value: 'anthropic', label: 'Anthropic 类（/v1/messages 格式的接口）' },
            ]}
          />
        </label>
      )}
      <label className="field"><span>模型名称</span><Input value={value.model_name} onChange={(event) => onChange({ model_name: event.target.value })} /></label>
      <label className="field"><span>API 地址</span><Input value={value.base_url} onChange={(event) => onChange({ base_url: event.target.value })} placeholder="如 https://api.deepseek.com 或 Anthropic 类接口地址" /></label>
      <label className="field api-key-field"><span>API 密钥</span><div className="secret-input"><Input type={showKey ? 'text' : 'password'} value={value.api_key} placeholder={keyHint || '输入 API 密钥'} onChange={(event) => onChange({ api_key: event.target.value })} status={result && !result.ok ? 'error' : undefined} /><button type="button" className="icon-button" onClick={() => setShowKey(!showKey)}>{showKey ? <EyeOff size={16} /> : <Eye size={16} />}</button></div>{result && !result.ok && <small className="field-error">{result.message}</small>}</label>
      <div className="model-test-row"><button type="button" className="button secondary" disabled={testing || !value.model_name} onClick={onTest}><PlugZap size={14} /> {testing ? '连接中…' : '测试连接'}</button>{result?.ok && <span className="test-ok"><CheckCircle2 size={14} /> {result.message}</span>}</div>
    </div>
  )
}
