import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api'
import type { Language, Source, ToolEvent } from './contracts'
import { errorMessage } from './ui'
import { browserTurn, duration, type BrowserTurn } from './voiceTelemetry'

export type Mode = 'ptt' | 'handsfree'
export type VoiceState = 'idle' | 'listening' | 'recording' | 'transcribing' | 'thinking' | 'speaking'
export type Confirmation = { id: string; action: string; label: string; expires_at?: number }
export type Message = { id: string; role: 'user' | 'assistant'; text: string; language?: Language; sources?: Source[]; interrupted?: boolean }
type Session = { id: string; token: string; language?: Language; voice?: string; memory?: { preference?: string | null; language?: Language }; greeting?: string }
type Config = { language: Language | ''; voice: string; speed: number; muted: boolean; mode: Mode }
type Incoming = {
  type: string; turn_id?: string; state?: VoiceState; text?: string; audio?: string; message?: string;
  error?: string; name?: string; result?: unknown; status?: string; sources?: Source[]; language?: Language;
  metrics?: Record<string, number>; confirmation?: Confirmation | null;
  capabilities?: string[]; format?: string; sample_rate?: number;
}

type CaptureFrame = { pcm: ArrayBuffer; contextTime: number }
type AudioPacket = { audio: string; turn?: string; format?: string; sampleRate?: number }

interface Mic {
  stream: MediaStream
  source: MediaStreamAudioSourceNode
  worklet: AudioWorkletNode
  gain: GainNode
}

const SILENCE = new Uint8Array(32).fill(128)

export function useVoice(config: Config) {
  const [session, setSession] = useState<Session | null>(null)
  const [connection, setConnection] = useState<'closed' | 'connecting' | 'connected' | 'reconnecting'>('closed')
  const [state, setState] = useState<VoiceState>('idle')
  const [playing, setPlaying] = useState(false)
  const [micOn, setMicOn] = useState(false)
  const [recording, setRecording] = useState(false)
  const [messages, setMessages] = useState<Message[]>([])
  const [partialTranscript, setPartialTranscript] = useState<{ turn: string; text: string; language?: Language } | null>(null)
  const [metrics, setMetrics] = useState<Record<string, number>>({})
  const [tools, setTools] = useState<ToolEvent[]>([])
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const sessionRef = useRef<Session | null>(null)
  const socketRef = useRef<WebSocket | null>(null)
  const configRef = useRef(config)
  const audioRef = useRef<AudioContext | null>(null)
  const micRef = useRef<Mic | null>(null)
  const micOpening = useRef<Promise<boolean> | null>(null)
  const workletContext = useRef<AudioContext | null>(null)
  const recordIntent = useRef(false)
  const recordingRef = useRef(false)
  const micEnergy = useRef(0)
  const playbackRef = useRef<AudioBufferSourceNode | null>(null)
  const analyserRef = useRef<AnalyserNode | null>(null)
  const playbackQueue = useRef<AudioPacket[]>([])
  const playingGeneration = useRef(0)
  const playbackRunning = useRef(false)
  const latestTurn = useRef<string | undefined>(undefined)
  const canceledTurns = useRef(new Set<string>())
  const retryRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const endRef = useRef(false)
  const mounted = useRef(false)
  const operation = useRef(false)
  const timing = useRef<BrowserTurn | null>(null)
  const supportsClientMetrics = useRef(false)

  const send = useCallback((value: object | ArrayBuffer) => {
    const socket = socketRef.current
    if (socket?.readyState !== WebSocket.OPEN) return false
    if (value instanceof ArrayBuffer && socket.bufferedAmount > 64 * 1024) return false
    socket.send(value instanceof ArrayBuffer ? value : JSON.stringify(value))
    return true
  }, [])

  const publishTiming = useCallback((sample: BrowserTurn) => {
    if (!supportsClientMetrics.current || !sample.turn || sample.published || !sample.serverMetrics ||
        sample.metrics.browser_first_playback_ms == null || canceledTurns.current.has(sample.turn)) return
    sample.published = send({ type: 'client_metrics', turn_id: sample.turn, metrics: sample.metrics })
  }, [send])

  const configure = useCallback(() => {
    const current = configRef.current
    send({ type: 'configure', ...current, mode: micRef.current ? current.mode : 'ptt',
      voice: current.voice || sessionRef.current?.voice || 'auto', language: current.language || sessionRef.current?.language || 'auto',
    })
  }, [send])

  const discardPlayback = useCallback(() => {
    playingGeneration.current += 1
    playbackQueue.current = []
    playbackRunning.current = false
    if (playbackRef.current) {
      playbackRef.current.stop()
      playbackRef.current.disconnect()
      playbackRef.current = null
    }
    analyserRef.current = null
    setPlaying(false)
  }, [])

  const getContext = useCallback(async () => {
    if (!audioRef.current || audioRef.current.state === 'closed') audioRef.current = new AudioContext()
    const context = audioRef.current
    if (context.state === 'suspended') await context.resume()
    return context
  }, [])

  const drainPlayback = useCallback(async () => {
    if (playbackRunning.current) return
    playbackRunning.current = true
    const generation = playingGeneration.current
    while (generation === playingGeneration.current && !configRef.current.muted && playbackQueue.current.length) {
      const next = playbackQueue.current.shift()
      if (!next || (next.turn && canceledTurns.current.has(next.turn))) continue
      try {
        const context = await getContext()
        const sample = timing.current?.turn === next.turn ? timing.current : null
        const firstDecode = performance.now()
        const bytes = Uint8Array.from(atob(next.audio), (character) => character.charCodeAt(0))
        const pcm = next.format === 'pcm16' || next.format === 'pcm_s16le'
        let buffer: AudioBuffer
        if (pcm) {
          const sampleRate = next.sampleRate
          if (!sampleRate || !Number.isInteger(sampleRate) || sampleRate < 8000 || sampleRate > 48000 || !bytes.length || bytes.length % 2)
            throw new Error('Invalid PCM from the local speech provider.')
          const frames = new DataView(bytes.buffer)
          buffer = context.createBuffer(1, bytes.length / 2, sampleRate)
          const channel = buffer.getChannelData(0)
          for (let index = 0; index < channel.length; index += 1) channel[index] = frames.getInt16(index * 2, true) / 32768
        } else {
          buffer = await context.decodeAudioData(bytes.buffer)
        }
        if (generation !== playingGeneration.current || configRef.current.muted) return
        if (!pcm && sample && sample.metrics.browser_wav_decode_ms == null)
          duration(sample, 'browser_wav_decode_ms', firstDecode, performance.now())
        const source = context.createBufferSource()
        const analyser = context.createAnalyser()
        analyser.fftSize = 32
        source.buffer = buffer
        source.connect(analyser).connect(context.destination)
        playbackRef.current = source
        analyserRef.current = analyser
        setPlaying(true)
        await new Promise<void>((resolve) => {
          source.onended = () => resolve()
          source.start()
          if (sample && sample.metrics.browser_first_playback_ms == null) {
            if (sample.metrics.browser_playback_scheduled_ms == null)
              duration(sample, 'browser_playback_scheduled_ms', sample.firstAudio, performance.now())
            const levels = new Float32Array(analyser.fftSize)
            const observeRender = () => {
              if (generation !== playingGeneration.current || source !== playbackRef.current || sample !== timing.current) return
              analyser.getFloatTimeDomainData(levels)
              if (levels.some(value => Math.abs(value) >= 0.001)) {
                const rendered = performance.now()
                duration(sample, 'browser_playback_startup_ms', sample.firstAudio, rendered)
                duration(sample, 'browser_first_playback_ms', sample.submitted, rendered)
                setMetrics(current => ({ ...current, ...sample.metrics }))
                publishTiming(sample)
              } else {
                requestAnimationFrame(observeRender)
              }
            }
            requestAnimationFrame(observeRender)
          }
        })
        source.disconnect()
        analyser.disconnect()
        if (playbackRef.current === source) playbackRef.current = null
      } catch {
        if (generation === playingGeneration.current) setError('The browser could not play the synthesized audio. You can read the transcript below.')
      }
    }
    if (generation === playingGeneration.current) {
      analyserRef.current = null
      playbackRunning.current = false
      setPlaying(false)
    }
  }, [getContext, publishTiming])

  const releaseMic = useCallback(() => {
    const mic = micRef.current
    micRef.current = null
    if (mic) {
      mic.worklet.port.onmessage = null
      mic.worklet.port.close()
      mic.source.disconnect()
      mic.worklet.disconnect()
      mic.gain.disconnect()
      mic.stream.getTracks().forEach((track) => track.stop())
    }
    recordIntent.current = false
    recordingRef.current = false
    micEnergy.current = 0
    setRecording(false)
    setMicOn(false)
  }, [])

  const processEvent = useCallback((event: Incoming) => {
    if (event.type === 'ready') {
      supportsClientMetrics.current = event.capabilities?.includes('client_metrics') ?? false
      configure()
      return
    }
    if (event.type === 'interrupted') {
      if (event.turn_id) {
        canceledTurns.current.add(event.turn_id)
        setMessages((current) => current.map((message) => message.id === `${event.turn_id}-assistant` ? { ...message, interrupted: true } : message))
      }
      setPartialTranscript(current => current?.turn === event.turn_id ? null : current)
      if (!event.turn_id || latestTurn.current === event.turn_id) discardPlayback()
      return
    }
    if (event.turn_id && canceledTurns.current.has(event.turn_id)) return
    if (event.turn_id) latestTurn.current = event.turn_id
    const id = event.turn_id ?? 'conversation'
    const now = performance.now()
    if (event.turn_id && event.type === 'state' && event.state === 'recording') {
      if (timing.current && !timing.current.turn) timing.current.turn = event.turn_id
      else timing.current = browserTurn(now, true, event.turn_id)
      setMetrics({})
      setPartialTranscript(null)
    }
    if (event.turn_id && event.type === 'state' && event.state === 'transcribing') {
      if (timing.current?.turn !== event.turn_id) timing.current = browserTurn(now, true, event.turn_id)
      const sample = timing.current
      if (sample.submitted != null) duration(sample, 'browser_endpoint_ack_ms', sample.submitted, now)
      sample.submitted ??= now
      duration(sample, 'browser_capture_ms', sample.started, sample.submitted)
      if (sample.frameCount) sample.metrics.browser_frame_delivery_ms = Math.round(sample.frameDelaySum / sample.frameCount * 10) / 10
    }
    if (event.type === 'state' && event.state) {
      setState(event.state)
      if (event.state === 'transcribing' || event.state === 'idle') {
        recordIntent.current = false
        recordingRef.current = false
        setRecording(false)
      }
      if (event.state === 'idle' || event.state === 'listening') setPartialTranscript(null)
    }
    if (event.type === 'partial_transcript' && event.text && event.turn_id) {
      setPartialTranscript({ turn: event.turn_id, text: event.text, language: event.language })
    }
    if (event.type === 'transcript' && event.text) {
      const text = event.text
      if (timing.current && !timing.current.turn && event.turn_id) timing.current.turn = event.turn_id
      setPartialTranscript(null)
      setMessages((current) => [...current.filter((message) => message.id !== `${id}-user`), { id: `${id}-user`, role: 'user', text, language: event.language }])
      setMetrics(timing.current?.turn === event.turn_id ? { ...timing.current?.metrics } : {})
    }
    if ((event.type === 'delta' || event.type === 'final') && event.text) {
      const text = event.text
      setMessages((current) => {
        const key = `${id}-assistant`
        const previous = current.find((message) => message.id === key)
        const entry: Message = {
          id: key, role: 'assistant', text: event.type === 'delta' ? (previous?.text || '') + text : text,
          language: event.language || previous?.language,
          sources: event.sources?.length ? event.sources : previous?.sources,
        }
        return previous ? current.map((message) => message.id === key ? entry : message) : [...current, entry]
      })
    }
    if (event.type === 'sources' && event.sources) {
      setMessages((current) => current.map((message) => message.id === `${id}-assistant` ? { ...message, sources: event.sources } : message))
    }
    if (event.type === 'tool') setTools((current) => [...current.slice(-39), { name: event.name, result: event.result, status: event.status }])
    if (event.type === 'metrics') {
      const sample = timing.current?.turn === event.turn_id ? timing.current : null
      if (sample) {
        sample.serverMetrics = true
        publishTiming(sample)
      }
      setMetrics((current) => ({ ...current, ...event.metrics, ...sample?.metrics }))
    }
    if (event.type === 'confirmation') setConfirmation(event.confirmation ?? null)
    if (event.type === 'error') setError(event.message || event.error || 'The voice service reported an error.')
    if (event.type === 'audio' && event.audio && !configRef.current.muted) {
      const sample = timing.current
      if (sample && sample.turn === event.turn_id && sample.firstAudio == null) {
        sample.firstAudio = now
        duration(sample, 'browser_first_audio_receive_ms', sample.submitted, now)
        setMetrics((current) => ({ ...current, ...sample.metrics }))
      }
      playbackQueue.current.push({ audio: event.audio, turn: event.turn_id, format: event.format, sampleRate: event.sample_rate })
      void drainPlayback()
    }
  }, [configure, discardPlayback, drainPlayback, publishTiming])

  const connect = useCallback(function open(current: Session, retries = 0) {
    const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws'
    const socket = new WebSocket(`${scheme}://${window.location.host}/api/voice/${encodeURIComponent(current.id)}`, ['voiceops', `token.${current.token}`])
    socketRef.current = socket
    supportsClientMetrics.current = false
    setConnection(retries ? 'reconnecting' : 'connecting')
    socket.addEventListener('open', () => {
      if (socket !== socketRef.current) return
      setConnection('connected')
      setState('idle')
      configure()
    })
    socket.addEventListener('message', (message) => {
      if (socket !== socketRef.current || typeof message.data !== 'string') return
      try { processEvent(JSON.parse(message.data) as Incoming) } catch { setError('The voice connection returned an invalid message.') }
    })
    socket.addEventListener('close', (event) => {
      if (socket !== socketRef.current) return
      recordIntent.current = false
      recordingRef.current = false
      setRecording(false)
      timing.current = null
      setPartialTranscript(null)
      discardPlayback()
      setState('idle')
      if (endRef.current || !mounted.current || sessionRef.current?.id !== current.id) {
        setConnection('closed')
        return
      }
      if (retries >= 3 || event.code === 1008 || event.code === 4401 || event.code === 4404) {
        setConnection('closed')
        setError('The voice connection closed. Use Reconnect or end this conversation.')
        return
      }
      setConnection('reconnecting')
      retryRef.current = setTimeout(() => open(current, retries + 1), 700 * 2 ** retries)
    })
  }, [configure, discardPlayback, processEvent])

  const start = useCallback(async (input: { agent_id: string; contact_id: string; language?: string; model?: string; voice?: string }) => {
    if (operation.current || sessionRef.current) return
    operation.current = true
    setBusy(true)
    setError(null)
    try {
      void getContext().catch(() => undefined)
      const created = await api<Session>('/conversations', { method: 'POST', body: input })
      if (!mounted.current) {
        await api(`/conversations/${created.id}/end`, { method: 'POST', body: { token: created.token } }).catch(() => undefined)
        return
      }
      endRef.current = false
      sessionRef.current = created
      setSession(created)
      setMessages(created.greeting ? [{ id: 'greeting', role: 'assistant', text: created.greeting }] : [])
      timing.current = null
      setPartialTranscript(null)
      setTools([])
      setMetrics({})
      setConfirmation(null)
      canceledTurns.current.clear()
      latestTurn.current = undefined
      connect(created)
    } catch (failure) { setError(errorMessage(failure)) }
    finally { operation.current = false; setBusy(false) }
  }, [connect, getContext])

  const prepareMic = useCallback(() => {
    if (micRef.current) return Promise.resolve(true)
    if (micOpening.current) return micOpening.current
    const sessionId = sessionRef.current?.id
    const pending = (async () => {
      let stream: MediaStream | undefined
      try {
        if (!navigator.mediaDevices?.getUserMedia || typeof AudioWorkletNode === 'undefined') {
          throw new Error('Microphone capture needs a supported browser on localhost or HTTPS.')
        }
        const context = await getContext()
        stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
        if (!sessionId || !mounted.current || sessionRef.current?.id !== sessionId) {
          stream.getTracks().forEach((track) => track.stop())
          return false
        }
        if (workletContext.current !== context) {
          await context.audioWorklet.addModule('/capture-worklet.js')
          workletContext.current = context
        }
        if (!mounted.current || sessionRef.current?.id !== sessionId) {
          stream.getTracks().forEach((track) => track.stop())
          return false
        }
        const source = context.createMediaStreamSource(stream)
        const worklet = new AudioWorkletNode(context, 'voiceops-capture', { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1] })
        const gain = context.createGain()
        gain.gain.value = 0
        source.connect(worklet).connect(gain).connect(context.destination)
        worklet.port.onmessage = ({ data }: MessageEvent<ArrayBuffer | CaptureFrame>) => {
          const active = configRef.current.mode === 'handsfree' || recordingRef.current
          if (!active) { micEnergy.current = 0; return }
          const pcm = data instanceof ArrayBuffer ? data : data.pcm
          const frame = new Int16Array(pcm)
          let sum = 0
          for (let index = 0; index < frame.length; index += 4) sum += (frame[index] / 32768) ** 2
          micEnergy.current = Math.sqrt(sum / (frame.length / 4))
          const sample = timing.current
          if (send(pcm) && sample?.fromMicrophone && sample.submitted == null && !(data instanceof ArrayBuffer)) {
            sample.frameDelaySum += 1000 * Math.max(0, context.currentTime - data.contextTime)
            sample.frameCount += 1
          }
        }
        micRef.current = { stream, source, worklet, gain }
        stream.getAudioTracks().forEach((track) => track.addEventListener('ended', () => {
          if (micRef.current?.stream !== stream) return
          releaseMic()
          configure()
          setError('The microphone disconnected. Connect it again or type a message.')
        }))
        setError(null)
        setMicOn(true)
        return true
      } catch (failure) {
        stream?.getTracks().forEach((track) => track.stop())
        setError(failure instanceof DOMException && failure.name === 'NotAllowedError'
          ? 'Microphone permission was denied. Allow microphone access in your browser or use text input.' : errorMessage(failure))
        return false
      }
    })()
    micOpening.current = pending
    void pending.finally(() => { if (micOpening.current === pending) micOpening.current = null })
    return pending
  }, [configure, getContext, releaseMic, send])

  const interrupt = useCallback(() => {
    const turn = latestTurn.current
    if (turn) {
      canceledTurns.current.add(turn)
      setMessages((current) => current.map((message) => message.id === `${turn}-assistant` ? { ...message, interrupted: true } : message))
    }
    recordIntent.current = false
    recordingRef.current = false
    setRecording(false)
    timing.current = null
    setPartialTranscript(null)
    discardPlayback()
    setState(configRef.current.mode === 'handsfree' && micRef.current ? 'listening' : 'idle')
    send({ type: 'interrupt' })
  }, [discardPlayback, send])

  const startRecording = useCallback(async () => {
    if (!sessionRef.current || recordingRef.current || recordIntent.current || socketRef.current?.readyState !== WebSocket.OPEN) return
    recordIntent.current = true
    if (!await prepareMic() || !recordIntent.current) { recordIntent.current = false; return }
    if (configRef.current.mode === 'handsfree') {
      configure()
      recordIntent.current = false
      return
    }
    if (latestTurn.current) canceledTurns.current.add(latestTurn.current)
    discardPlayback()
    const started = performance.now()
    if (send({ type: 'record_start' })) {
      timing.current = browserTurn(started, true)
      recordingRef.current = true
      setRecording(true)
      setError(null)
    }
  }, [configure, discardPlayback, prepareMic, send])

  const endRecording = useCallback(() => {
    recordIntent.current = false
    if (!recordingRef.current) return
    recordingRef.current = false
    setRecording(false)
    const submitted = performance.now()
    if (send({ type: 'record_end' }) && timing.current) timing.current.submitted = submitted
  }, [send])

  const toggleMic = useCallback(() => {
    if (configRef.current.mode === 'handsfree' && micRef.current) {
      releaseMic()
      configure()
      setState('idle')
      return
    }
    if (recordIntent.current || recordingRef.current) endRecording()
    else void startRecording()
  }, [configure, endRecording, releaseMic, startRecording])

  const sendText = useCallback((text: string) => {
    if (!text.trim()) return false
    if (recordingRef.current) endRecording()
    if (latestTurn.current) canceledTurns.current.add(latestTurn.current)
    discardPlayback()
    setError(null)
    const submitted = performance.now()
    if (!send({ type: 'text', text: text.trim() })) return false
    timing.current = { ...browserTurn(submitted, false), submitted }
    setPartialTranscript(null)
    return true
  }, [discardPlayback, endRecording, send])

  const confirm = useCallback((id: string) => {
    const submitted = performance.now()
    if (send({ type: 'confirm', confirmation_id: id })) {
      timing.current = { ...browserTurn(submitted, false), submitted }
      setConfirmation(null)
    }
  }, [send])

  const reconnect = useCallback(() => {
    if (sessionRef.current && connection === 'closed') { setError(null); connect(sessionRef.current) }
  }, [connect, connection])

  const end = useCallback(async () => {
    const current = sessionRef.current
    if (!current || operation.current) return false
    operation.current = true
    setBusy(true)
    try {
      await api(`/conversations/${current.id}/end`, { method: 'POST', body: { token: current.token } })
      endRef.current = true
      sessionRef.current = null
      setSession(null)
      setConfirmation(null)
      setPartialTranscript(null)
      timing.current = null
      if (retryRef.current) clearTimeout(retryRef.current)
      socketRef.current?.close(1000)
      socketRef.current = null
      discardPlayback()
      releaseMic()
      setConnection('closed')
      setState('idle')
      setError(null)
      return true
    } catch (failure) { setError(errorMessage(failure)); return false }
    finally { operation.current = false; setBusy(false) }
  }, [discardPlayback, releaseMic])

  useEffect(() => {
    const previous = configRef.current
    configRef.current = config
    if (config.muted) discardPlayback()
    if (previous.mode === 'ptt' && config.mode === 'handsfree') endRecording()
    if (previous.mode === 'handsfree' && config.mode === 'ptt') releaseMic()
    configure()
  }, [config, configure, discardPlayback, endRecording, releaseMic])

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      endRef.current = true
      if (retryRef.current) clearTimeout(retryRef.current)
      const current = sessionRef.current
      sessionRef.current = null
      socketRef.current?.close(1000)
      socketRef.current = null
      discardPlayback()
      releaseMic()
      void audioRef.current?.close().catch(() => undefined)
      if (current) void fetch(`/api/conversations/${current.id}/end`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token: current.token }), keepalive: true,
      }).catch(() => undefined)
    }
  }, [discardPlayback, releaseMic])

  const meter = useCallback(() => {
    const levels = new Uint8Array(SILENCE)
    if (analyserRef.current) {
      analyserRef.current.getByteTimeDomainData(levels)
      return { input: micEnergy.current, playback: Array.from(levels, (sample) => Math.abs(sample - 128) / 128) }
    }
    return { input: micEnergy.current, playback: [] }
  }, [])

  return { session, connection, state: playing ? 'speaking' : state === 'speaking' ? 'thinking' : state, playing, micOn, recording, messages, partialTranscript, metrics, tools, confirmation, error, busy, start, end, toggleMic, startRecording, endRecording, sendText, confirm, reconnect, interrupt, meter }
}
