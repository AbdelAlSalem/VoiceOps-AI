import type { ReactNode } from 'react'
import { AlertCircle, CircleDashed, FileText, LoaderCircle } from 'lucide-react'

export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : 'Something went wrong.'
}

export function Notice({ error, children }: { error?: unknown; children?: ReactNode }) {
  if (!error && !children) return null
  return <div className={error ? 'notice notice-error' : 'notice'} role={error ? 'alert' : 'status'}><AlertCircle size={17} /><span>{error ? errorMessage(error) : children}</span></div>
}

export function Loading({ label = 'Loading data' }: { label?: string }) {
  return <div className="empty" role="status"><LoaderCircle className="spin" size={22} />{label}</div>
}

export function Empty({ title, detail, icon = <CircleDashed size={23} />, action }: { title: string; detail?: string; icon?: ReactNode; action?: ReactNode }) {
  return <div className="empty"><div className="empty-icon">{icon}</div><strong>{title}</strong>{detail && <span>{detail}</span>}{action}</div>
}

export function Header({ title, detail, actions }: { title: string; detail: string; actions?: ReactNode }) {
  return <header className="page-header"><div><h1>{title}</h1><p>{detail}</p></div>{actions && <div className="heading-actions">{actions}</div>}</header>
}

export function Panel({ title, detail, actions, children, className = '' }: { title: string; detail?: string; actions?: ReactNode; children: ReactNode; className?: string }) {
  return <section className={`panel ${className}`}><div className="panel-heading"><div><h2>{title}</h2>{detail && <p>{detail}</p>}</div>{actions}</div>{children}</section>
}

export function Pill({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'neutral' | 'good' | 'warn' | 'bad' | 'accent' }) {
  return <span className={`pill pill-${tone}`}>{children}</span>
}

export function Select({ label, value, onChange, options, disabled }: { label: string; value: string; onChange: (value: string) => void; options: { value: string; label: string }[]; disabled?: boolean }) {
  return <label className="field"><span>{label}</span><select value={value} onChange={(event) => onChange(event.target.value)} disabled={disabled}>{options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label>
}

export function SourceList({ sources }: { sources: import('./contracts').Source[] }) {
  return <div className="source-list">{sources.map((source, index) => <div className="source" key={`${source.id ?? source.document_id ?? index}-${index}`}>
    <FileText size={16} /><div><strong>{source.reference != null ? `[${source.reference}] ` : ''}{source.title || source.filename || source.name || source.document || `Source ${index + 1}`}{source.page ? ` · p. ${source.page}` : ''}</strong>{(source.snippet || source.text) && <p dir="auto">{source.snippet || source.text}</p>}</div>
    {typeof source.score === 'number' && <span className="mono muted">{Math.round(source.score * 100)}%</span>}
  </div>)}</div>
}

export const languageOptions = [{ value: 'auto', label: 'Auto detect' }, { value: 'en', label: 'English' }, { value: 'ar', label: 'العربية' }]
export const languageLabel = (code?: string) => languageOptions.find(({ value }) => value === code)?.label ?? code ?? '—'
export const friendly = (value?: string) => value ? value.replaceAll('_', ' ').replace(/^./, (letter) => letter.toUpperCase()) : '—'
export const formatDate = (value?: number | null) => value ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value * 1000)) : '—'
export const formatMs = (value?: number | null) => value == null ? '—' : value < 1000 ? `${Math.round(value)} ms` : `${(value / 1000).toFixed(1)} s`
export function formatDuration(value?: number | null) {
  if (value == null) return '—'
  const seconds = Math.round(value)
  return seconds < 60 ? `${seconds} s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`
}
export const formatPct = (value?: number | null) => value == null ? '—' : `${Math.round(value * 10) / 10}%`
export const initial = (value: string) => value.trim().split(/\s+/).filter(Boolean).slice(0, 2).map((part) => part[0]?.toUpperCase()).join('') || 'V'
