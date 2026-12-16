export type Language = 'en' | 'ar' | 'auto'
export type Voice = { id: string; language: string; available: boolean }
export type ResidentModel = { name: string; size?: number; size_vram?: number; context_length?: number }
export type RuntimeSnapshot = {
  cpu_percent?: number | null; ram_used_mib?: number; ram_total_mib?: number; api_rss_mib?: number;
  gpu?: { name: string; utilization_percent?: number | null; vram_used_mib?: number | null; vram_total_mib?: number; driver?: string } | null;
  ollama?: { resident_models?: ResidentModel[] | null };
}
export type Health = {
  ollama: { available: boolean; models: string[]; model_details?: { name: string; capabilities?: string[] }[]; chat_ready?: boolean; error?: string }
  speech: { stt: { available: boolean; model: string; error?: string; device?: string; compute_type?: string; loaded?: boolean }; tts: { available: boolean; voices: Voice[] } }
  config: { model: string; embedding_model: string }
  hardware?: Record<string, unknown>
  runtime?: RuntimeSnapshot
  mcp?: { transport: string; tools: string[] }
}
export type Agent = {
  id: string; name: string; description: string; prompt: string; language: Language; model: string; voice: string;
  temperature: number; max_tokens: number; tools: string[]; knowledge_base: string | null; memory: boolean;
}
export type Contact = { id: string; name: string; language: Language; preference: string | null; tags: string[]; last_interaction?: number }
export type Conversation = {
  id: string; contact_id: string; contact_name?: string; agent_id: string; started: number; ended: number | null;
  duration_seconds?: number | null; outcome?: string; language?: string; escalated?: boolean;
  summary?: string | null; latency_ms?: number | null;
}
export type Source = { title?: string; filename?: string; name?: string; document?: string; document_id?: string; page?: number | null; text?: string; snippet?: string; score?: number; distance?: number; id?: string; reference?: number }
export type ToolEvent = { name?: string; tool?: string; status?: string; error?: string; result?: unknown; arguments?: unknown }
export type Review = { sentiment: 'positive' | 'neutral' | 'negative' | 'mixed' | 'unknown'; quality_score: number; rationale: string; model: string; at: number }
export type ConversationDetail = Conversation & {
  messages: { role: string; text: string; at: number; meta?: unknown }[];
  metrics: unknown[]; tools: ToolEvent[]; sources: Source[]; review?: Review | null;
}
type Percentiles = { n: number; p50: number; p95: number }
export type VoicePerformance = { turn_count: number; stages: Record<string, Percentiles>; by_mode?: Record<string, Percentiles> }
export type Analytics = {
  total_conversations: number; completed_calls: number; avg_response_latency_ms: number | null;
  avg_session_seconds: number | null; task_completion_rate: number | null; escalation_rate: number | null;
  recent: Conversation[];
  series: { day: string; conversations: number; completed: number; avg_latency_ms: number | null; avg_duration_seconds: number | null; task_completion_rate: number | null; escalation_rate: number | null }[];
  languages: { language: string; count: number }[];
  sentiment: { sentiment: string; count: number }[] | null;
  quality: { average: number; count: number; series: { day: string; score: number; count: number }[] } | null;
  voice_performance?: VoicePerformance;
}
export type Settings = {
  retention_days: number; store_transcripts: boolean; model: string; embedding_model: string;
  stt_model: string; voice_en: string; voice_ar: string; [key: string]: unknown;
}
export type Audit = { id: string | number; timestamp?: number; at?: number; actor?: string; session_id?: string; action: string; resource?: string; outcome?: string; meta?: Record<string, unknown> }
export const toolNames = [
  'get_business_hours', 'get_departments', 'get_available_appointments', 'preview_booking', 'confirm_booking',
  'reschedule_appointment', 'cancel_appointment', 'escalate_to_human', 'search_knowledge_base', 'list_my_appointments',
]
