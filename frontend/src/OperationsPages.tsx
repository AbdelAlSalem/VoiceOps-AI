import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Braces, ClipboardCheck, Cpu, Database, Play, Plus, Radio, ShieldCheck, Trash2, Webhook, Wrench } from 'lucide-react'
import { api } from './api'
import { toolNames, type Audit, type Health, type RuntimeSnapshot, type Settings as RuntimeSettings } from './contracts'
import { Empty, Header, Loading, Notice, Panel, Pill, Select, formatDate, friendly, languageLabel } from './ui'

type Evaluation = { id: string; name: string; language: string; description?: string; status?: 'pass' | 'fail' | 'skipped'; expected?: unknown; actual?: unknown; reason?: string; tools?: unknown[] }
type EvaluationRun = { id: string; at: number; suite: string; results: Evaluation[] }

export function Evaluations() {
  const client = useQueryClient()
  const data = useQuery({ queryKey: ['evals'], queryFn: ({ signal }) => api<{ scenarios: Evaluation[]; runs: EvaluationRun[]; running?: boolean }>('/evals', { signal }), refetchInterval: (query) => query.state.data?.running ? 1500 : false })
  const [suite, setSuite] = useState('deterministic')
  const [runId, setRunId] = useState('')
  const [language, setLanguage] = useState('')
  const run = useMutation({ mutationFn: () => api<{ id: string }>('/evals/run', { method: 'POST', body: { suite } }), onSuccess: (result) => {
    if (result?.id) setRunId(result.id)
    void client.invalidateQueries({ queryKey: ['evals'] })
  } })
  const runs = data.data?.runs || []
  const running = run.isPending || data.data?.running || Boolean(run.data?.id && !runs.some((entry) => entry.id === run.data.id))
  const selected = runs.find((entry) => entry.id === runId) ?? runs[0]
  const comparison = runs.find((entry) => entry.id !== selected?.id && entry.suite === selected?.suite && entry.at < selected.at)
  const results = (selected?.results || data.data?.scenarios || []).filter((entry) => !language || entry.language === language)
  const counts = ['pass', 'fail', 'skipped'].map((status) => selected?.results?.filter((entry) => entry.status === status).length ?? 0)
  return <>
    <Header title="Evaluations" detail="Run real scenarios and compare outcomes across recorded runs." actions={<button className="button primary" onClick={() => run.mutate()} disabled={running}><Play size={16} />{running ? 'Running scenarios…' : 'Run evaluation'}</button>} />
    <Notice error={data.error || run.error} />
    <Panel title="Evaluation controls" detail="Deterministic fixtures and live model runs are reported separately."><div className="panel-body filter-bar"><Select label="Suite to run" value={suite} onChange={setSuite} options={[{ value: 'deterministic', label: 'Deterministic' }, { value: 'live', label: 'Live models' }]} disabled={running} /><Select label="Run history" value={selected?.id || ''} onChange={setRunId} options={runs.length ? runs.map((entry) => ({ value: entry.id, label: `${friendly(entry.suite)} · ${formatDate(entry.at)}` })) : [{ value: '', label: 'No saved runs' }]} /><Select label="Result language" value={language} onChange={setLanguage} options={[{ value: '', label: 'All languages' }, ...Array.from(new Set((selected?.results || data.data?.scenarios || []).map((entry) => entry.language))).map((code) => ({ value: code, label: languageLabel(code) }))]} /></div></Panel>
    <Panel title={selected ? 'Scenario results' : 'Scenario catalog'} detail={selected ? `${friendly(selected.suite)} · ${formatDate(selected.at)}${comparison ? ` · compared with ${formatDate(comparison.at)}` : ''}` : 'Run a suite to record results.'} actions={selected ? <div className="inline-pills"><Pill tone="good">{counts[0]} passed</Pill><Pill tone="bad">{counts[1]} failed</Pill><Pill>{counts[2]} skipped</Pill></div> : undefined}>
      {data.isPending && <Loading label="Loading scenarios" />}
      {!results.length && !data.isPending && <Empty title="No matching scenarios" icon={<ClipboardCheck size={22} />} />}
      <div className="evaluation-list">{results.map((entry) => {
        const previous = comparison?.results.find((candidate) => candidate.id === entry.id)
        return <details key={entry.id}><summary><div><strong>{entry.name}</strong><small>{languageLabel(entry.language)}</small></div>{previous?.status && previous.status !== entry.status && <Pill tone={entry.status === 'fail' ? 'bad' : 'accent'}>{friendly(previous.status)} → {friendly(entry.status)}</Pill>}<Pill tone={entry.status === 'pass' ? 'good' : entry.status === 'fail' ? 'bad' : 'neutral'}>{friendly(entry.status || 'ready')}</Pill></summary><div className="evaluation-detail">{entry.description && <p>{entry.description}</p>}{entry.expected != null && <div><strong>Expected</strong><pre>{display(entry.expected)}</pre></div>}{entry.actual != null && <div><strong>Actual</strong><pre>{display(entry.actual)}</pre></div>}{entry.reason && <div><strong>Reason</strong><p>{entry.reason}</p></div>}{entry.tools?.length ? <div><strong>Tools</strong><pre>{display(entry.tools)}</pre></div> : null}</div></details>
      })}</div>
    </Panel>
  </>
}

function display(body: unknown) { return typeof body === 'string' ? body : JSON.stringify(body, null, 2) }

type Integration = { id?: string; delivery_id?: string; event?: string; event_type?: string; url?: string; status?: string; outcome?: string; attempt?: number; attempts?: number; response_code?: number; created?: number; at?: number; error?: string }
type IntegrationData = { mcp: { transport: string; command?: string | string[]; tools: string[] }; webhooks: Integration[]; deliveries: Integration[]; attempts?: Integration[]; received: Integration[]; receiver_url?: string }
const eventOptions = ['call.started', 'call.completed', 'call.escalated', 'appointment.booked'].map((event) => ({ value: event, label: event }))
const receiverUrl = 'http://127.0.0.1:8001/api/integrations/receiver'

export function Integrations() {
  const client = useQueryClient()
  const data = useQuery({ queryKey: ['integrations'], queryFn: ({ signal }) => api<IntegrationData>('/integrations', { signal }), refetchInterval: 5000 })
  const [create, setCreate] = useState(false)
  const [event, setEvent] = useState('call.completed')
  const [url, setUrl] = useState('')
  const [secret, setSecret] = useState('')
  const refresh = () => client.invalidateQueries({ queryKey: ['integrations'] })
  const save = useMutation({ mutationFn: () => api('/integrations/webhooks', { method: 'POST', body: { event, url: url || data.data?.receiver_url || receiverUrl, secret } }), onSuccess: () => { setCreate(false); setSecret(''); void refresh() } })
  const remove = useMutation({ mutationFn: (id: string) => api(`/integrations/webhooks/${id}`, { method: 'DELETE' }), onSuccess: refresh })
  const sendTest = useMutation({ mutationFn: () => api('/integrations/webhooks/test', { method: 'POST' }), onSuccess: refresh })
  const integration = data.data
  const defaultUrl = integration?.receiver_url || receiverUrl

  return <>
    <Header title="Integrations" detail="Connect a local MCP host and inspect signed webhook deliveries." actions={<button className="button primary" onClick={() => setCreate((value) => !value)}><Plus size={16} />New subscription</button>} />
    <Notice error={data.error || save.error || remove.error || sendTest.error} />
    {sendTest.isSuccess && <Notice>Test event queued. Check delivery history for the result.</Notice>}
    {create && <Panel title="Webhook subscription" detail="Deliver events to the local receiver."><form className="panel-body field-stack" onSubmit={(form) => { form.preventDefault(); save.mutate() }}><div className="mini-grid"><Select label="Event" value={event} onChange={setEvent} options={eventOptions} /><label className="field"><span>Receiver URL</span><input type="url" value={url || defaultUrl} onChange={(form) => setUrl(form.target.value)} required /></label></div><label className="field"><span>Signing secret</span><input type="password" value={secret} minLength={16} onChange={(form) => setSecret(form.target.value)} required autoComplete="new-password" /></label><div className="form-actions"><button className="button primary" type="submit" disabled={save.isPending}>Save subscription</button><button className="button" type="button" onClick={() => setCreate(false)}>Close</button></div></form></Panel>}
    <div className="dashboard-grid equal-grid">
      <Panel title="MCP server" detail="Tool discovery and execution for a local host" actions={<Braces size={18} className="muted" />}><div className="panel-body stack">{data.isPending && <Loading label="Loading local integrations" />}{integration?.mcp && <><Pill tone="accent">{integration.mcp.transport}</Pill>{integration.mcp.command && <pre>{Array.isArray(integration.mcp.command) ? integration.mcp.command.join(' ') : integration.mcp.command}</pre>}<div className="inline-pills">{(integration.mcp.tools || []).map((tool) => <Pill key={tool}>{tool}</Pill>)}</div></>}</div></Panel>
      <Panel title="Internal business tools" detail="Configure per-agent access in AI Agents" actions={<Wrench size={18} className="muted" />}><div className="panel-body inline-pills">{toolNames.map((tool) => <Pill key={tool}>{friendly(tool)}</Pill>)}</div></Panel>
    </div>
    <Panel title="Webhook subscriptions" actions={<button className="button" onClick={() => sendTest.mutate()} disabled={sendTest.isPending || !integration?.webhooks?.length}><Radio size={16} />Send local test</button>}>
      {!integration?.webhooks?.length ? <Empty title="No subscriptions" detail="Create a subscription to send local events." icon={<Webhook size={22} />} /> : <div className="table-wrap"><table><thead><tr><th>Event</th><th>Receiver</th><th>Actions</th></tr></thead><tbody>{integration.webhooks.map((hook) => <tr key={hook.id}><td>{hook.event || hook.event_type}</td><td className="mono">{hook.url}</td><td><button className="button danger icon-button" title="Delete subscription" aria-label="Delete subscription" disabled={remove.isPending || !hook.id} onClick={() => { if (hook.id && window.confirm('Delete this webhook subscription?')) remove.mutate(hook.id) }}><Trash2 size={16} /></button></td></tr>)}</tbody></table></div>}
    </Panel>
    <Panel title="Delivery history" detail="Recent outcomes and attempts"><DeliveryTable data={integration?.deliveries || []} /></Panel>
    {!!integration?.attempts?.length && <Panel title="Delivery attempts" detail="Individual responses, retry failures, and status codes"><DeliveryTable data={integration.attempts.map((attempt) => ({ ...attempt, event: integration.deliveries.find((delivery) => delivery.id === attempt.delivery_id)?.event }))} /></Panel>}
    <Panel title="Local receiver" detail="Events accepted by the local webhook receiver"><DeliveryTable data={integration?.received || []} /></Panel>
  </>
}

function DeliveryTable({ data }: { data: Integration[] }) {
  return data.length > 0 ? <div className="table-wrap"><table><thead><tr><th>Event</th><th>Time</th><th>Attempt</th><th>Status</th></tr></thead><tbody>{data.map((entry, index) => <tr key={entry.id || index}><td>{entry.event || entry.event_type || '—'}</td><td>{formatDate(entry.at ?? entry.created)}</td><td>{entry.attempt ?? entry.attempts ?? '—'}</td><td>{friendly(entry.status ?? entry.outcome)}{entry.response_code ? ` (${entry.response_code})` : ''}{entry.error && <small className="table-note text-danger">{entry.error}</small>}</td></tr>)}</tbody></table></div> : <Empty title="No delivery records" />
}

function RuntimeDetails({ runtime, stt }: { runtime: RuntimeSnapshot; stt?: Health['speech']['stt'] }) {
  const { gpu, cpu_percent: cpu, ram_used_mib: used, ram_total_mib: total, api_rss_mib: rss } = runtime
  const resident = runtime.ollama?.resident_models
  return <dl className="definition-list">
    {cpu != null && <div><dt>System CPU utilization</dt><dd>{cpu.toFixed(1)}%</dd></div>}
    {used != null && total != null && <div><dt>System RAM in use</dt><dd>{used} / {total} MiB</dd></div>}
    {rss != null && <div><dt>VoiceOps API memory</dt><dd>{rss} MiB</dd></div>}
    {gpu?.utilization_percent != null && <div><dt>GPU utilization</dt><dd>{gpu.utilization_percent}%</dd></div>}
    {gpu?.vram_used_mib != null && gpu.vram_total_mib != null && <div><dt>GPU memory in use</dt><dd>{gpu.vram_used_mib} / {gpu.vram_total_mib} MiB</dd></div>}
    {gpu?.driver && <div><dt>GPU driver</dt><dd>{gpu.driver}</dd></div>}
    {stt?.device && <div><dt>Faster-Whisper runtime</dt><dd>{stt.device.toUpperCase()} · {stt.compute_type || 'default'} · {stt.loaded ? 'Resident' : stt.available ? 'Loads on demand' : 'Unavailable'}</dd></div>}
    {resident && <div><dt>Ollama resident models</dt><dd>{resident.length ? resident.map(model => model.name + (model.size_vram ? ' · ' + Math.round(model.size_vram / 2 ** 20) + ' MiB VRAM' : ' · CPU')).join(', ') : 'None loaded'}</dd></div>}
  </dl>
}

export function Settings() {
  const client = useQueryClient()
  const query = useQuery({ queryKey: ['settings'], queryFn: ({ signal }) => api<RuntimeSettings>('/settings', { signal }) })
  const health = useQuery({ queryKey: ['health'], queryFn: ({ signal }) => api<Health>('/health', { signal }), refetchInterval: 15000 })
  const audit = useQuery({ queryKey: ['audit'], queryFn: ({ signal }) => api<Audit[]>('/audit', { signal }) })
  const [privacy, setPrivacy] = useState<Pick<RuntimeSettings, 'retention_days' | 'store_transcripts'> | null>(null)
  const [modelOverride, setModelOverride] = useState('')
  const model = modelOverride || query.data?.model || ''
  const active = privacy ?? query.data
  const save = useMutation({ mutationFn: (body: Partial<RuntimeSettings>) => api('/settings', { method: 'PATCH', body }), onSuccess: (_, update) => {
    if (update.model) setModelOverride('')
    if (update.retention_days != null || update.store_transcripts != null) setPrivacy(null)
    void client.invalidateQueries({ queryKey: ['settings'] }); void client.invalidateQueries({ queryKey: ['health'] }); void client.invalidateQueries({ queryKey: ['agents'] })
  } })
  const warm = useMutation({ mutationFn: () => api<Record<string, string>>('/models/warmup', { method: 'POST' }), onSuccess: () => client.invalidateQueries({ queryKey: ['health'] }) })
  const cleanup = useMutation({ mutationFn: () => api<{ conversations: number }>('/retention/cleanup', { method: 'POST' }), onSuccess: () => {
    void client.invalidateQueries({ queryKey: ['audit'] }); void client.invalidateQueries({ queryKey: ['analytics'] }); void client.invalidateQueries({ queryKey: ['conversations'] })
  } })
  const hardware = health.data?.hardware
  const runtime = health.data?.runtime
  const warmFailures = Object.entries(warm.data || {}).filter(([, status]) => status !== 'ready')

  return <>
    <Header title="Settings & Audit" detail="Inspect local models, control data retention, and review activity." />
    <Notice error={query.error || health.error || audit.error || save.error || warm.error || cleanup.error} />
    {save.isSuccess && <Notice>Workspace settings saved.</Notice>}{warm.isSuccess && <Notice>{warmFailures.length ? warmFailures.map(([service, status]) => `${friendly(service)} · ${status}`).join(' | ') : 'Local models are warmed up.'}</Notice>}{cleanup.isSuccess && <Notice>Retention cleanup finished. Removed {cleanup.data.conversations} expired conversations.</Notice>}
    <div className="dashboard-grid equal-grid">
      <Panel title="Models & audio" detail="Defaults used by local inference services" actions={<Cpu size={18} className="muted" />}><div className="panel-body field-stack">
        {query.isPending && <Loading label="Loading settings" />}
        {query.data && <><Select label="Default chat model" value={model} onChange={setModelOverride} options={Array.from(new Set([query.data.model, ...(health.data?.ollama.model_details?.filter((entry) => entry.capabilities?.includes('completion')).map((entry) => entry.name) ?? health.data?.ollama.models ?? [])])).map((value) => ({ value, label: value }))} /><dl className="definition-list"><div><dt>Embeddings</dt><dd>{query.data.embedding_model}</dd></div><div><dt>Speech recognition</dt><dd>{query.data.stt_model}</dd></div><div><dt>English voice</dt><dd>{query.data.voice_en}</dd></div><div><dt>Arabic voice</dt><dd>{query.data.voice_ar}</dd></div></dl><div className="form-actions"><button className="button primary" disabled={!modelOverride || save.isPending} onClick={() => save.mutate({ model })}>Save model</button><button className="button" disabled={warm.isPending} onClick={() => warm.mutate()}>{warm.isPending ? 'Warming models…' : 'Warm up models'}</button></div></>}
      </div></Panel>
      <Panel title="Privacy & retention" detail="Retention applies to conversations in this workspace." actions={<ShieldCheck size={18} className="muted" />}><form className="panel-body field-stack" onSubmit={(event) => { event.preventDefault(); if (active) save.mutate({ retention_days: active.retention_days, store_transcripts: active.store_transcripts }) }}>{active && <>
        <label className="field"><span>Conversation retention (days)</span><input required type="number" min={1} max={365} value={active.retention_days} onChange={(event) => setPrivacy({ ...active, retention_days: Number(event.target.value) })} /></label><label className="check-label"><input type="checkbox" checked={active.store_transcripts} onChange={(event) => setPrivacy({ ...active, store_transcripts: event.target.checked })} />Store masked transcripts</label><div className="form-actions"><button className="button primary" type="submit" disabled={save.isPending}>Save privacy</button><button className="button" type="button" disabled={cleanup.isPending} onClick={() => { if (window.confirm('Delete conversations that exceed the configured retention period?')) cleanup.mutate() }}><Trash2 size={16} />Apply retention now</button></div>
      </>}</form></Panel>
    </div>
    <Panel title="System diagnostics" detail="Runtime availability and detected workstation resources" actions={<Database size={18} className="muted" />}><div className="panel-body stack">{health.data && <div className="inline-pills"><Pill tone={health.data.ollama.available ? 'good' : 'bad'}>Ollama {health.data.ollama.available ? 'online' : 'offline'}</Pill><Pill tone={health.data.speech.stt.available ? 'good' : 'warn'}>STT {health.data.speech.stt.available ? 'installed' : 'missing'}</Pill><Pill tone={health.data.speech.tts.available ? 'good' : 'warn'}>TTS {health.data.speech.tts.available ? 'installed' : 'missing'}</Pill></div>}{runtime && <RuntimeDetails runtime={runtime} stt={health.data?.speech.stt} />}{hardware && <dl className="definition-list">{Object.entries(hardware).filter(([, value]) => typeof value === 'string' || typeof value === 'number').map(([key, value]) => <div key={key}><dt>{friendly(key)}</dt><dd>{String(value)}</dd></div>)}</dl>}{hardware?.recommended ? <details><summary>Recommended local configuration</summary><pre>{display(hardware.recommended)}</pre></details> : null}</div></Panel>
    <Panel title="Audit log" detail="Conversation, tool, knowledge, memory, and delivery activity">
      {audit.isPending && <Loading label="Loading audit log" />}
      {audit.data?.length === 0 && <Empty title="No audit events recorded" />}
      {Boolean(audit.data?.length) && <div className="table-wrap"><table><thead><tr><th>Timestamp</th><th>Action</th><th>Actor</th><th>Session</th><th>Resource</th><th>Outcome</th></tr></thead><tbody>{audit.data?.map((entry) => <tr key={entry.id}><td>{formatDate(entry.timestamp ?? entry.at)}</td><td className="mono">{entry.action}{entry.meta && Object.keys(entry.meta).length > 0 && <details><summary>Metadata</summary><pre>{display(entry.meta)}</pre></details>}</td><td>{entry.actor || '—'}</td><td className="mono" title={entry.session_id}>{entry.session_id?.slice(0, 12) || '—'}</td><td>{entry.resource || '—'}</td><td>{friendly(entry.outcome)}</td></tr>)}</tbody></table></div>}
    </Panel>
  </>
}
