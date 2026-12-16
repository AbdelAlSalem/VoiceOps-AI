import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AudioLines, Bot, BrainCircuit, Check, CircleStop, Headphones, MessageSquare, Mic, MicOff, PhoneOff, Play, Radio, Send, Settings2, Volume2, VolumeX, Wrench } from 'lucide-react'
import { api } from './api'
import type { Agent, Contact, Health, Language } from './contracts'
import { Empty, Header, Notice, Panel, Pill, Select, SourceList, formatMs, friendly, languageLabel, languageOptions } from './ui'
import { useVoice, type Mode } from './useVoice'
import { timingLabel } from './voiceTelemetry'

const modeOptions = [{ value: 'ptt', label: 'Push to talk' }, { value: 'handsfree', label: 'Hands-free' }]
const meterBars = 47

function Waveform({ measure, active }: { measure: ReturnType<typeof useVoice>['meter']; active: boolean }) {
  const bars = useRef<HTMLSpanElement[]>([])
  useEffect(() => {
    let frame = 0
    const draw = () => {
      const { input, playback } = measure()
      bars.current.forEach((bar, index) => {
        const center = 1 - Math.abs(index - (meterBars - 1) / 2) / (meterBars / 2)
        const base = 3 + center * (3 + Math.abs(Math.sin(index * 1.7)) * 12)
        const level = playback.length ? (playback[index % playback.length] || 0) * 140 : Math.min(64, input * (92 + 155 * Math.abs(Math.sin(index * 1.19))))
        bar.style.height = `${base + (active ? level * (0.32 + center * 0.68) : 0)}px`
      })
      frame = requestAnimationFrame(draw)
    }
    frame = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(frame)
  }, [active, measure])

  return <div className={`waveform ${active ? 'waveform-active' : ''}`} aria-hidden="true">{Array.from({ length: meterBars }, (_, index) => <span key={index} ref={(bar) => { if (bar) bars.current[index] = bar }} />)}</div>
}

export default function VoiceStudio() {
  const queryClient = useQueryClient()
  const agents = useQuery({ queryKey: ['agents'], queryFn: ({ signal }) => api<Agent[]>('/agents', { signal }) })
  const contacts = useQuery({ queryKey: ['contacts'], queryFn: ({ signal }) => api<Contact[]>('/contacts', { signal }) })
  const health = useQuery({ queryKey: ['health'], queryFn: ({ signal }) => api<Health>('/health', { signal }), refetchInterval: 15000 })
  const [agentId, setAgentId] = useState('')
  const [contactId, setContactId] = useState('')
  const [language, setLanguage] = useState<Language | ''>('')
  const [voice, setVoice] = useState('')
  const [model, setModel] = useState('')
  const [mode, setMode] = useState<Mode>('ptt')
  const [speed, setSpeed] = useState(1)
  const [muted, setMuted] = useState(false)
  const [input, setInput] = useState('')
  const [completed, setCompleted] = useState(false)
  const feedRef = useRef<HTMLDivElement>(null)
  const config = useMemo(() => ({ language, voice, speed, muted, mode }), [language, voice, speed, muted, mode])
  const voiceSession = useVoice(config)
  const { session, connection, state, playing, micOn, recording, messages, partialTranscript, metrics, tools, confirmation, error, busy, start, end, toggleMic, startRecording, endRecording, sendText, confirm, reconnect, interrupt, meter } = voiceSession
  const selectedAgent = agentId || agents.data?.[0]?.id || ''
  const selectedContact = contactId || contacts.data?.[0]?.id || ''
  const activeAgent = agents.data?.find((item) => item.id === selectedAgent)
  const activeContact = contacts.data?.find((item) => item.id === selectedContact)
  const connected = connection === 'connected'
  const running = Boolean(session)
  const models = health.data?.ollama.model_details?.filter((entry) => entry.capabilities?.includes('completion')).map((entry) => entry.name) ?? health.data?.ollama.models ?? []

  useEffect(() => {
    const feed = feedRef.current
    if (feed) feed.scrollTop = feed.scrollHeight
  }, [messages, confirmation, partialTranscript])

  useEffect(() => {
    if (!connected || mode !== 'ptt') return
    const down = (event: KeyboardEvent) => {
      if (event.code !== 'Space' || event.repeat || event.target instanceof HTMLElement && (event.target.isContentEditable || ['BUTTON', 'INPUT', 'TEXTAREA', 'SELECT', 'A'].includes(event.target.tagName))) return
      event.preventDefault()
      void startRecording()
    }
    const up = (event: KeyboardEvent) => { if (event.code === 'Space') endRecording() }
    window.addEventListener('keydown', down)
    window.addEventListener('keyup', up)
    window.addEventListener('blur', endRecording)
    return () => { window.removeEventListener('keydown', down); window.removeEventListener('keyup', up); window.removeEventListener('blur', endRecording) }
  }, [connected, mode, startRecording, endRecording])

  async function onStart() {
    setCompleted(false)
    await start({ agent_id: selectedAgent, contact_id: selectedContact, language: language || undefined, model: model || undefined, voice: voice || undefined })
  }

  async function onEnd() {
    if (await end()) {
      setCompleted(true)
      void queryClient.invalidateQueries({ queryKey: ['analytics'] })
      void queryClient.invalidateQueries({ queryKey: ['conversations'] })
      void queryClient.invalidateQueries({ queryKey: ['contacts'] })
    }
  }

  const status = !running ? 'Ready to start' : !connected ? friendly(connection) : state === 'idle' ? 'Ready for input' : friendly(state)
  const micLabel = mode === 'handsfree' ? micOn ? 'Stop listening' : 'Enable microphone' : recording ? 'Finish recording' : 'Record a turn'
  const flow = [
    { icon: Mic, label: 'Listen', active: ['recording', 'listening'].includes(state) },
    { icon: AudioLines, label: 'Transcribe', active: state === 'transcribing' },
    { icon: BrainCircuit, label: 'Reason', active: state === 'thinking' },
    { icon: Headphones, label: 'Speak', active: playing },
  ]

  return <>
    <Header title="Voice Studio" detail="Test a live conversation with your local voice agent." actions={
      running ? <button className="button danger" type="button" onClick={() => void onEnd()} disabled={busy}><PhoneOff size={17} />End conversation</button>
        : <button className="button primary" type="button" onClick={() => void onStart()} disabled={busy || !selectedAgent || !selectedContact}><Play size={17} />Start conversation</button>
    } />
    <Notice error={error ? new Error(error) : agents.error || contacts.error || health.error} />
    {completed && <Notice>Conversation saved. Open Conversations to review the session.</Notice>}
    {health.data && !health.data.ollama.available && <Notice>{health.data.ollama.error || 'Ollama is unavailable. Start the local Ollama service to generate replies.'}</Notice>}
    {health.data?.ollama.available && activeAgent?.model && !health.data.ollama.models.includes(model || activeAgent.model) && <Notice>The selected model is missing. Run <code>ollama pull {model || activeAgent.model}</code> or choose an installed model.</Notice>}

    <div className="studio-layout">
      <section className="studio-stage panel">
        <div className="stage-top"><div><Radio size={16} /><strong>Conversation</strong></div><Pill tone={connected ? 'good' : 'neutral'}><i className="status-dot" />{status}</Pill></div>
        <div className="stage-main">
          <div className="mic-orbit" data-active={recording || micOn && mode === 'handsfree' || playing}>
            <div className="orbit orbit-outer" /><div className="orbit orbit-middle" /><div className="orbit orbit-inner" />
            <button type="button" className="mic-button" aria-label={micLabel} title={micLabel} disabled={!connected} onClick={toggleMic}>{recording ? <CircleStop size={34} /> : micOn && mode === 'handsfree' ? <MicOff size={34} /> : <Mic size={34} />}</button>
          </div>
          <Waveform measure={meter} active={Boolean(recording || micOn && mode === 'handsfree' || playing)} />
          <h2>{running ? status : 'Microphone idle'}</h2>
          <p>{!running ? 'Start a conversation to enable the microphone.' : mode === 'handsfree' ? micOn ? 'Speak naturally. A pause sends your turn.' : 'Enable the microphone to begin listening.' : recording ? 'Click the microphone again to send this turn.' : 'Click to record or hold Space to talk.'}</p>
          <div className="stage-controls">
            <button className={`button ${muted ? 'active-button' : ''}`} type="button" onClick={() => setMuted((value) => !value)} aria-pressed={muted}>{muted ? <VolumeX size={17} /> : <Volume2 size={17} />}{muted ? 'Unmute' : 'Mute'}</button>
            <button className="button" type="button" onClick={interrupt} disabled={!connected || !playing && !['thinking', 'transcribing', 'recording'].includes(state)}><CircleStop size={17} />Interrupt</button>
            {running && connection === 'closed' && <button className="button" type="button" onClick={reconnect}>Reconnect</button>}
          </div>
        </div>
        <div className="flow-strip" aria-label="Voice pipeline">{flow.map((item) => <span className={item.active ? 'flow-active' : ''} key={item.label}><item.icon size={16} />{item.label}</span>)}</div>
      </section>

      <Panel className="studio-config" title="Session setup" detail="Choose how this agent listens and responds." actions={<Settings2 size={18} className="muted" />}>
        <div className="panel-body field-stack">
          <Select label="Agent" value={selectedAgent} onChange={setAgentId} options={(agents.data || []).map((item) => ({ value: item.id, label: item.name }))} disabled={running} />
          <Select label="Demo contact" value={selectedContact} onChange={setContactId} options={(contacts.data || []).map((item) => ({ value: item.id, label: item.name }))} disabled={running} />
          <Select label="Language" value={language} onChange={(value) => setLanguage(value as Language | '')} options={[{ value: '', label: `Agent default${activeAgent?.language ? ` · ${languageLabel(activeAgent.language)}` : ''}` }, ...languageOptions]} />
          <Select label="Model" value={model} onChange={setModel} options={[{ value: '', label: `Agent default${activeAgent?.model ? ` · ${activeAgent.model}` : ''}` }, ...models.map((item) => ({ value: item, label: item }))]} disabled={running} />
          <Select label="Voice" value={voice} onChange={setVoice} options={[{ value: '', label: 'Agent default' }, { value: 'auto', label: 'Automatic · English / Arabic' }, ...(health.data?.speech.tts.voices || []).map((item) => ({ value: item.id, label: `${item.id}${item.available ? '' : ' · missing'}` }))]} />
          <Select label="Listening mode" value={mode} onChange={(value) => setMode(value as Mode)} options={modeOptions} />
          <label className="field"><span className="range-label">Speaking speed <strong>{speed.toFixed(1)}×</strong></span><input type="range" min="0.7" max="1.4" step="0.1" value={speed} onChange={(event) => setSpeed(Number(event.target.value))} /></label>
          {session?.memory?.preference && <Pill tone="accent">Remembered preference · {friendly(session.memory.preference)}</Pill>}
        </div>
      </Panel>

      <Panel className="transcript-panel" title="Live transcript" detail={activeContact ? `Conversation with ${activeContact.name}` : 'Recognized speech and agent replies'} actions={<MessageSquare size={18} className="muted" />}>
        <div className="transcript-feed" ref={feedRef} aria-live="polite" aria-relevant="additions">
          {messages.length === 0 && !partialTranscript && <Empty title="No turns yet" detail="Record a turn or type a message to begin." icon={<MessageSquare size={21} />} />}
          {messages.map((message) => <div className={`chat-message chat-${message.role}`} key={message.id}><div className="chat-avatar">{message.role === 'assistant' ? <Bot size={17} /> : (activeContact?.name?.[0] || 'Y').toUpperCase()}</div><div><strong>{message.role === 'assistant' ? activeAgent?.name || 'Agent' : 'You'}</strong>{message.interrupted && <span className="interrupted-tag">Interrupted</span>}<div className="message-text" dir="auto" lang={message.language === 'auto' ? undefined : message.language}>{message.text}</div>{message.sources && message.sources.length > 0 && <SourceList sources={message.sources} />}</div></div>)}
          {partialTranscript && <div className="chat-message chat-user" aria-live="off"><div className="chat-avatar">{(activeContact?.name?.[0] || 'Y').toUpperCase()}</div><div><strong>Listening</strong><span className="interrupted-tag">Draft</span><div className="message-text" dir="auto" lang={partialTranscript.language === 'auto' ? undefined : partialTranscript.language}>{partialTranscript.text}</div></div></div>}
          {confirmation && <div className="confirmation"><div><strong>Confirm {confirmation.action === 'book' ? 'booking' : confirmation.action === 'cancel' ? 'cancellation' : 'rescheduling'}</strong><p>{confirmation.label}</p></div><button type="button" className="button primary" disabled={!connected} onClick={() => confirm(confirmation.id)}><Check size={16} />Confirm</button></div>}
        </div>
        <form className="composer" onSubmit={(event) => { event.preventDefault(); if (sendText(input)) setInput('') }}>
          <input aria-label="Message to agent" placeholder="Type a message to the agent…" value={input} maxLength={1500} onChange={(event) => setInput(event.target.value)} disabled={!connected} dir="auto" />
          <button className="button primary icon-button" aria-label="Send message" type="submit" disabled={!connected || !input.trim()}><Send size={17} /></button>
        </form>
      </Panel>

      <Panel className="telemetry-panel" title="Turn telemetry" detail="Measured on this workstation" actions={<Wrench size={17} className="muted" />}>
        <div className="panel-body telemetry-body">
          {Object.entries(metrics).filter(([, value]) => typeof value === 'number').length === 0 ? <Empty title="Waiting for timing data" detail="Timings appear after the first processed turn." icon={<AudioLines size={19} />} /> : <dl className="definition-list">{Object.entries(metrics).filter(([, value]) => typeof value === 'number').map(([key, value]) => <div key={key}><dt>{timingLabel(key, friendly)}</dt><dd className="mono">{key.endsWith('_ms') ? formatMs(value) : Number(value.toFixed(2))}</dd></div>)}</dl>}
          {tools.length > 0 && <div className="tool-events"><h3>Tool activity</h3>{tools.map((tool, index) => <details key={`${tool.name}-${index}`}><summary><Wrench size={13} /><span>{friendly(tool.name)}</span>{tool.result && typeof tool.result === 'object' && 'ok' in tool.result ? <Pill tone={tool.result.ok ? 'good' : 'bad'}>{tool.result.ok ? 'OK' : 'Failed'}</Pill> : null}</summary><pre>{JSON.stringify(tool.result, null, 2)}</pre></details>)}</div>}
        </div>
      </Panel>
    </div>
  </>
}
