import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Activity, ArrowRight, AudioLines, CheckCircle2, Clock3, Cpu, Gauge, MessageSquare, Mic, PhoneCall, PhoneForwarded, Volume2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Area, AreaChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api } from './api'
import type { Analytics, Health, VoicePerformance } from './contracts'
import { Empty, Header, Loading, Notice, Panel, Pill, Select, formatDate, formatDuration, formatMs, formatPct, friendly, languageLabel } from './ui'
import { timingLabel } from './voiceTelemetry'

function HealthPanel() {
  const health = useQuery({ queryKey: ['health'], queryFn: ({ signal }) => api<Health>('/health', { signal }), refetchInterval: 15000 })
  const data = health.data
  const rows = data ? [
    { icon: Cpu, title: 'Ollama', detail: data.ollama.models.includes(data.config.model) || data.ollama.chat_ready ? data.config.model : `${data.config.model} · model missing`, ready: data.ollama.available && (data.ollama.chat_ready ?? data.ollama.models.includes(data.config.model)) },
    { icon: Mic, title: 'Faster-Whisper', detail: `${data.speech.stt.model} · speech to text`, ready: data.speech.stt.available },
    { icon: Volume2, title: 'Piper', detail: `${data.speech.tts.voices.filter((voice) => voice.available).length} / ${data.speech.tts.voices.length} voices installed`, ready: data.speech.tts.available },
  ] : []
  return <Panel title="Local runtime" detail="Model and speech readiness" actions={<Link to="/settings" className="text-link">Diagnostics <ArrowRight size={14} /></Link>}>
    {health.error && <div className="panel-body"><Notice error={health.error} /></div>}
    {health.isPending && <Loading label="Checking local services" />}
    <div className="health-list">{rows.map((row) => <div className="health-row" key={row.title}><span className="feature-icon"><row.icon size={18} /></span><div><strong>{row.title}</strong><small>{row.detail}</small></div><Pill tone={row.ready ? 'good' : 'warn'}><i className="status-dot" />{row.ready ? 'Ready' : 'Setup needed'}</Pill></div>)}</div>
  </Panel>
}

export function Dashboard({ full = false }: { full?: boolean }) {
  const [days, setDays] = useState('30')
  const stats = useQuery({ queryKey: ['analytics', days], queryFn: ({ signal }) => api<Analytics>(`/analytics?days=${days}`, { signal }) })
  const data = stats.data
  const hasVolume = Boolean(data?.series.some((entry) => entry.conversations || entry.completed))
  const metrics = [
    { label: 'Conversations', value: data?.total_conversations, icon: MessageSquare, tone: 'violet' },
    { label: 'Completed calls', value: data?.completed_calls, icon: PhoneCall, tone: 'cyan' },
    { label: 'Avg. response latency', value: formatMs(data?.avg_response_latency_ms), icon: Gauge, tone: 'green' },
    { label: 'Avg. session duration', value: formatDuration(data?.avg_session_seconds), icon: Clock3, tone: 'pink' },
    { label: 'Task completion', value: formatPct(data?.task_completion_rate), icon: CheckCircle2, tone: 'green' },
    { label: 'Human escalation', value: formatPct(data?.escalation_rate), icon: PhoneForwarded, tone: 'pink' },
  ]

  return <>
    <Header title={full ? 'Analytics' : 'Overview'} detail={full ? 'Explore measured conversation activity and performance.' : 'Monitor conversations and local model readiness.'} actions={
      full ? <Select label="Reporting period" value={days} onChange={setDays} options={[{ value: '7', label: 'Last 7 days' }, { value: '30', label: 'Last 30 days' }, { value: '90', label: 'Last 90 days' }]} />
        : <Link className="button primary" to="/studio"><Mic size={16} />Open Voice Studio</Link>
    } />
    <Notice error={stats.error} />
    {!full && <section className="hero"><div className="hero-copy"><span className="hero-icon"><AudioLines size={22} /></span><h2>Start a voice conversation</h2><p>Test your agent in English or Arabic with local transcription, conversation, and speech synthesis.</p><Link className="button hero-button" to="/studio">Start in Voice Studio <ArrowRight size={16} /></Link></div><div className="hero-visual" aria-hidden="true"><div className="hero-ring hero-ring-one" /><div className="hero-ring hero-ring-two" /><div className="hero-ring hero-ring-three" /><div className="hero-bars">{[9, 16, 27, 40, 29, 54, 76, 110, 76, 54, 29, 40, 27, 16, 9].map((height, index) => <span key={index} style={{ height }} />)}</div></div></section>}
    <div className="metrics-grid">{metrics.map((metric) => <article className="panel metric-card" key={metric.label}><span className={`feature-icon icon-${metric.tone}`}><metric.icon size={18} /></span><strong>{metric.value ?? '—'}</strong><span>{metric.label}</span></article>)}</div>
    <div className="dashboard-grid">
      <Panel title="Conversation volume" detail={`Daily activity over the last ${days} days, grouped by UTC`} actions={<Pill><i className="status-dot" />Recent activity</Pill>}>
        {stats.isPending ? <Loading /> : !hasVolume ? <Empty title="No conversation activity" detail="Completed and active calls will appear here." icon={<Activity size={23} />} /> : <div className="chart"><ResponsiveContainer width="100%" height={220}>
          <AreaChart data={data?.series} margin={{ left: -23, right: 12, top: 15 }}><defs><linearGradient id="callGradient" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#a48dff" stopOpacity={0.54} /><stop offset="100%" stopColor="#a48dff" stopOpacity={0.03} /></linearGradient></defs><CartesianGrid vertical={false} stroke="var(--border)" /><XAxis dataKey="day" tickFormatter={(date: string) => date.slice(5)} tickLine={false} axisLine={false} /><YAxis allowDecimals={false} tickLine={false} axisLine={false} /><Tooltip contentStyle={{ background: 'var(--panel)', borderColor: 'var(--border)', color: 'var(--text)' }} /><Area name="Conversations" type="monotone" dataKey="conversations" stroke="#a48dff" fill="url(#callGradient)" strokeWidth={2} isAnimationActive={false} /><Area name="Completed" type="monotone" dataKey="completed" stroke="#52c9a6" fill="transparent" strokeWidth={2} isAnimationActive={false} /></AreaChart>
        </ResponsiveContainer></div>}
      </Panel>
      {full ? <Panel title="Language distribution" detail="Language recorded on each session"><div className="panel-body language-chart">{(data?.languages || []).length > 0 ? data?.languages.map((entry) => <div className="language-row" key={entry.language}><div><span>{languageLabel(entry.language)}</span><strong>{entry.count}</strong></div><meter value={entry.count} max={data.total_conversations || 1} /></div>) : <Empty title="No languages recorded" detail="Languages will appear after calls are processed." />}</div></Panel> : <HealthPanel />}
    </div>
    {full && <>
      {data?.voice_performance && <VoicePerformancePanel data={data.voice_performance} />}
      <div className="dashboard-grid equal-grid">
        <Trend title="Response latency" detail="Daily mean response time in milliseconds" data={data} metric="avg_latency_ms" />
        <Trend title="Call duration" detail="Daily mean duration in seconds" data={data} metric="avg_duration_seconds" />
        <Trend title="Task completion" detail="Share of completed calls with a successful task" data={data} metric="task_completion_rate" />
        <Trend title="Human escalation" detail="Share of completed calls marked for follow-up" data={data} metric="escalation_rate" />
      </div>
      <div className="dashboard-grid equal-grid">
        <Panel title="AI-estimated sentiment" detail="Distribution across conversations with a transcript review">{data?.sentiment?.length ? <div className="panel-body language-chart">{data.sentiment.map((entry) => <div className="language-row" key={entry.sentiment}><div><span>{friendly(entry.sentiment)}</span><strong>{entry.count}</strong></div><meter aria-label={friendly(entry.sentiment)} value={entry.count} max={data.sentiment?.reduce((sum, row) => sum + row.count, 0) || 1} /></div>)}</div> : <Empty title="No sentiment estimates collected" detail="Run a local review from a completed conversation." />}</Panel>
        <Panel title="AI-estimated quality" detail={data?.quality ? `Mean ${data.quality.average.toFixed(1)} / 100 across ${data.quality.count} reviewed calls` : 'Daily means from reviewed conversations'}>{data?.quality ? <div className="chart"><ResponsiveContainer width="100%" height={185}><LineChart data={data.quality.series} margin={{ left: -10, right: 12, top: 15 }}><CartesianGrid stroke="var(--border)" vertical={false} /><XAxis dataKey="day" tickFormatter={(date: string) => date.slice(5)} tickLine={false} axisLine={false} /><YAxis domain={[0, 100]} tickLine={false} axisLine={false} /><Tooltip contentStyle={{ background: 'var(--panel)', borderColor: 'var(--border)', color: 'var(--text)' }} /><Line type="monotone" name="Quality estimate" dataKey="score" stroke="#a48dff" strokeWidth={2} /></LineChart></ResponsiveContainer></div> : <Empty title="No call quality estimates collected" detail="Run a local review from a completed conversation." action={<Link className="button" to="/conversations">View conversations <ArrowRight size={14} /></Link>} />}</Panel>
      </div>
    </>}
    {!full && <Panel title="Recent conversations" detail="Latest activity in this workspace" actions={<Link className="text-link" to="/conversations">View history <ArrowRight size={14} /></Link>}>
      {data?.recent.length ? <div className="table-wrap"><table><thead><tr><th>Contact</th><th>Started</th><th>Language</th><th>Duration</th><th>Outcome</th></tr></thead><tbody>{data.recent.map((session) => <tr key={session.id}><td><Link to={`/conversations/${session.id}`} className="text-link">{session.contact_name || session.contact_id}</Link></td><td>{formatDate(session.started)}</td><td>{languageLabel(session.language)}</td><td>{formatDuration(session.duration_seconds)}</td><td><Pill tone={session.escalated ? 'warn' : 'neutral'}>{friendly(session.outcome)}</Pill></td></tr>)}</tbody></table></div> : !stats.isPending && <Empty title="No recent conversations" detail="Start a session in Voice Studio to see it here." icon={<PhoneCall size={22} />} />}
    </Panel>}
  </>
}

function VoicePerformancePanel({ data }: { data: VoicePerformance }) {
  const stages = Object.entries(data.stages)
  const playback = data.stages.browser_first_playback_ms
  const detail = data.turn_count + ' voice turns · ' + (playback?.n ?? 0) + ' browser render measurements'
  return <Panel title="Voice latency breakdown" detail={detail}>
    {!stages.length ? <Empty title="No voice timings recorded" detail="Complete a spoken turn in Voice Studio." /> : <>
      {data.by_mode && Object.keys(data.by_mode).length > 0 && <div className="panel-body inline-pills">
        {Object.entries(data.by_mode).map(([mode, sample]) => <Pill key={mode}>{mode === 'ptt' ? 'Push to talk' : 'Hands-free'} · server p50 {formatMs(sample.p50)} · {sample.n} turns</Pill>)}
      </div>}
      <div className="table-wrap"><table>
        <thead><tr><th>Stage</th><th>p50</th><th>p95</th><th>Samples</th></tr></thead>
        <tbody>{stages.map(([key, stats]) => <tr key={key}>
          <td>{timingLabel(key, friendly)}</td>
          <td>{key.endsWith('_ms') ? formatMs(stats.p50) : stats.p50.toFixed(2)}</td>
          <td>{key.endsWith('_ms') ? formatMs(stats.p95) : stats.p95.toFixed(2)}</td>
          <td>{stats.n}</td>
        </tr>)}</tbody>
      </table></div>
    </>}
  </Panel>
}

function Trend({ title, detail, data, metric }: { title: string; detail: string; data?: Analytics; metric: 'avg_latency_ms' | 'avg_duration_seconds' | 'task_completion_rate' | 'escalation_rate' }) {
  const haveValues = data?.series.some((row) => row.completed && row[metric] != null)
  return <Panel title={title} detail={`${detail} · UTC`}>{haveValues ? <div className="chart"><ResponsiveContainer width="100%" height={185}><LineChart data={data?.series} margin={{ left: -10, right: 12, top: 15 }}><CartesianGrid stroke="var(--border)" vertical={false} /><XAxis dataKey="day" tickFormatter={(date: string) => date.slice(5)} tickLine={false} axisLine={false} /><YAxis tickLine={false} axisLine={false} /><Tooltip contentStyle={{ background: 'var(--panel)', borderColor: 'var(--border)', color: 'var(--text)' }} /><Line type="monotone" name={title} dataKey={metric} stroke="#a48dff" strokeWidth={2} connectNulls={false} /></LineChart></ResponsiveContainer></div> : <Empty title="Waiting for completed calls" />}</Panel>
}
