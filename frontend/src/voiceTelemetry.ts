export type BrowserTurn = {
  turn?: string
  started: number
  submitted?: number
  firstAudio?: number
  fromMicrophone: boolean
  frameDelaySum: number
  frameCount: number
  serverMetrics: boolean
  published: boolean
  metrics: Record<string, number>
}

export function browserTurn(started: number, fromMicrophone: boolean, turn?: string): BrowserTurn {
  return { turn, started, fromMicrophone, frameDelaySum: 0, frameCount: 0, serverMetrics: false, published: false, metrics: {} }
}

export function duration(turn: BrowserTurn, metric: string, from: number | undefined, to: number) {
  if (from != null && to >= from) turn.metrics[metric] = Math.round((to - from) * 10) / 10
}

const stageLabels: Record<string, string> = {
  browser_capture_ms: 'Browser capture window',
  browser_frame_delivery_ms: 'Mean worklet frame delivery',
  browser_endpoint_ack_ms: 'Submit to endpoint acknowledgement',
  browser_first_audio_receive_ms: 'Submit or endpoint to first audio payload',
  browser_wav_decode_ms: 'First WAV decode and resample',
  browser_playback_scheduled_ms: 'Payload to playback scheduling',
  browser_playback_startup_ms: 'Payload to first browser render',
  browser_first_playback_ms: 'Submit or endpoint to first browser render',
  first_audio_ms: 'Server first audio',
  stt_ms: 'Speech recognition',
  rag_ms: 'Retrieval',
  llm_first_token_ms: 'Model first token',
  llm_prompt_eval_ms: 'Model prompt processing',
  llm_model_load_ms: 'Chat model load',
  llm_tool_ms: 'Tool execution',
  embedding_inference_ms: 'Embedding inference',
  embedding_model_load_ms: 'Embedding model load',
  endpoint_silence_ms: 'Silence before endpoint',
  capture_audio_ms: 'Captured PCM duration',
  tts_first_chunk_ms: 'Synthesis first chunk',
  tts_ms: 'Speech synthesis',
  llm_tokens_per_second: 'Model tokens per second',
}

export function timingLabel(key: string, fallback: (key: string) => string): string {
  return stageLabels[key] ?? fallback(key.replace(/_ms$/, ''))
}
