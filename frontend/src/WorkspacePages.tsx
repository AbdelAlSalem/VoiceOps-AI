import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, AudioLines, Bot, FileText, FolderOpen, Plus, RefreshCw, Search, Sparkles, Trash2, Upload, UserRound, Wrench } from 'lucide-react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, queryString } from './api'
import { toolNames, type Agent, type Contact, type Conversation, type ConversationDetail, type Health, type Language, type Source } from './contracts'
import { Empty, Header, Loading, Notice, Panel, Pill, Select, SourceList, formatDate, formatDuration, formatMs, friendly, initial, languageLabel, languageOptions } from './ui'

const newAgent: Agent = { id: '', name: '', description: '', prompt: '', language: 'auto', model: 'qwen3:4b-instruct', voice: 'auto', temperature: 0.2, max_tokens: 256, tools: [], knowledge_base: 'clinic', memory: true }

export function Agents() {
  const client = useQueryClient()
  const list = useQuery({ queryKey: ['agents'], queryFn: ({ signal }) => api<Agent[]>('/agents', { signal }) })
  const health = useQuery({ queryKey: ['health'], queryFn: ({ signal }) => api<Health>('/health', { signal }) })
  const [draft, setDraft] = useState<Agent | null>(null)
  const save = useMutation({ mutationFn: (value: Agent) => {
    const { id, ...body } = value
    return api<Agent>(`/agents${id ? `/${id}` : ''}`, { method: id ? 'PUT' : 'POST', body })
  }, onSuccess: () => { setDraft(null); void client.invalidateQueries({ queryKey: ['agents'] }) } })
  const remove = useMutation({ mutationFn: (id: string) => api(`/agents/${id}`, { method: 'DELETE' }), onSuccess: () => {
    setDraft(null); void client.invalidateQueries({ queryKey: ['agents'] })
  } })
  const chatModels = health.data?.ollama.model_details?.filter((entry) => entry.capabilities?.includes('completion')).map((entry) => entry.name) ?? health.data?.ollama.models ?? []
  const modelOptions = Array.from(new Set([draft?.model || 'qwen3:4b', ...chatModels]))
  const change = <K extends keyof Agent>(key: K, value: Agent[K]) => setDraft((current) => current ? { ...current, [key]: value } : null)

  return <>
    <Header title="AI Agents" detail="Configure prompts, models, tools, and memory for each voice agent." actions={<button className="button primary" onClick={() => { save.reset(); remove.reset(); setDraft({ ...newAgent, model: health.data?.config.model ?? newAgent.model }) }}><Plus size={17} />New agent</button>} />
    <Notice error={list.error || save.error || remove.error} />
    <div className={`management-grid${draft ? ' has-editor' : ''}`}>
      <div className="card-list">
        {list.isPending && <Loading label="Loading agents" />}
        {list.data?.length === 0 && <Empty title="No agents configured" detail="Create an agent to start a conversation." icon={<Bot size={22} />} />}
        {list.data?.map((agent) => <section className={`panel management-card ${draft?.id === agent.id ? 'selected-card' : ''}`} key={agent.id}><span className="feature-icon icon-violet"><Bot size={21} /></span><div><h2>{agent.name}</h2><p>{agent.description || 'No description'}</p><div className="inline-pills"><Pill>{agent.model}</Pill><Pill>{languageLabel(agent.language)}</Pill><Pill>{agent.tools.length} tools</Pill></div></div><button className="button" onClick={() => { save.reset(); remove.reset(); setDraft(agent) }}>Configure</button></section>)}
      </div>
      {draft && <Panel title={draft.id ? 'Configure agent' : 'Create agent'}><form className="panel-body field-stack" onSubmit={(event) => { event.preventDefault(); save.mutate(draft) }}>
        <label className="field"><span>Agent name</span><input required maxLength={80} value={draft.name} onChange={(event) => change('name', event.target.value)} /></label>
        <label className="field"><span>Description</span><input maxLength={300} value={draft.description} onChange={(event) => change('description', event.target.value)} /></label>
        <label className="field"><span>System prompt</span><textarea required rows={5} maxLength={2800} value={draft.prompt} onChange={(event) => change('prompt', event.target.value)} dir="auto" /></label>
        <div className="mini-grid"><Select label="Default language" value={draft.language} onChange={(value) => change('language', value as Language)} options={languageOptions} /><Select label="LLM model" value={draft.model} onChange={(value) => change('model', value)} options={modelOptions.map((model) => ({ value: model, label: model }))} /></div>
        <Select label="Voice" value={draft.voice || 'auto'} onChange={(value) => change('voice', value)} options={[{ value: 'auto', label: 'Automatic' }, ...(health.data?.speech.tts.voices || []).map((voice) => ({ value: voice.id, label: voice.id }))]} />
        <div className="mini-grid"><label className="field"><span>Temperature</span><input type="number" min={0} max={1.5} step="any" value={draft.temperature} onChange={(event) => change('temperature', Number(event.target.value))} /></label><label className="field"><span>Response token limit</span><input type="number" min={32} max={1024} step={1} value={draft.max_tokens} onChange={(event) => change('max_tokens', Number(event.target.value))} /></label></div>
        <label className="field"><span>Knowledge base ID</span><input placeholder="clinic" pattern="[a-z0-9][a-z0-9_\-]{0,31}" value={draft.knowledge_base ?? ''} onChange={(event) => change('knowledge_base', event.target.value || null)} /></label>
        <fieldset><legend>Enabled tools</legend><div className="check-grid">{toolNames.map((tool) => <label key={tool}><input type="checkbox" checked={draft.tools.includes(tool)} onChange={(event) => change('tools', event.target.checked ? [...draft.tools, tool] : draft.tools.filter((item) => item !== tool))} />{friendly(tool)}</label>)}</div></fieldset>
        <label className="check-label"><input type="checkbox" checked={draft.memory} onChange={(event) => change('memory', event.target.checked)} />Use contact memory</label>
        <div className="form-actions"><button className="button primary" type="submit" disabled={save.isPending}>Save agent</button><button className="button" type="button" onClick={() => setDraft(null)}>Close</button>{draft.id && draft.id !== 'clinic-reception' && <button className="button danger icon-button" type="button" title="Delete agent" aria-label="Delete agent" onClick={() => { if (window.confirm(`Delete ${draft.name}?`)) remove.mutate(draft.id) }} disabled={remove.isPending}><Trash2 size={16} /></button>}</div>
      </form></Panel>}
    </div>
  </>
}

type Document = { id: string; filename: string; kb: string; status: string; chunk_count: number; embedding_model: string | null; error: string | null; created: number }

export function Knowledge() {
  const client = useQueryClient()
  const list = useQuery({ queryKey: ['documents'], queryFn: ({ signal }) => api<Document[]>('/knowledge/documents', { signal }) })
  const health = useQuery({ queryKey: ['health'], queryFn: ({ signal }) => api<Health>('/health', { signal }) })
  const [kb, setKb] = useState('clinic')
  const [query, setQuery] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [fileKey, setFileKey] = useState(0)
  const refresh = () => client.invalidateQueries({ queryKey: ['documents'] })
  const edit = useMutation({ mutationFn: ({ path, method, body }: { path: string; method: string; body?: FormData }) => api(`/knowledge/documents${path}`, { method, body }), onSettled: refresh })
  const search = useMutation({ mutationFn: () => api<Source[] | { sources: Source[] }>('/knowledge/search', { method: 'POST', body: { query, knowledge_base: kb } }) })
  const sources = search.data ? Array.isArray(search.data) ? search.data : search.data.sources : []

  function upload(event: FormEvent) {
    event.preventDefault()
    if (!file) return
    const body = new FormData()
    body.append('file', file)
    body.append('knowledge_base', kb)
    edit.mutate({ path: '', method: 'POST', body }, { onSuccess: () => { setFile(null); setFileKey((value) => value + 1) } })
  }

  return <>
    <Header title="Knowledge Base" detail="Index documents locally and test what your agent can retrieve." actions={<Pill tone="accent">{health.data?.config.embedding_model || 'Local embeddings'}</Pill>} />
    <Notice error={list.error || edit.error || search.error} />
    <div className="dashboard-grid equal-grid">
      <Panel title="Upload a document" detail="PDF, plain text, or Markdown" actions={<Upload size={18} className="muted" />}><form className="panel-body field-stack" onSubmit={upload}><label className="field"><span>Knowledge base ID</span><input value={kb} onChange={(event) => setKb(event.target.value)} required /></label><label className="upload-zone"><FileText size={21} /><span>{file?.name || 'Choose a file'}</span><input key={fileKey} type="file" accept=".pdf,.txt,.md,.markdown" onChange={(event) => setFile(event.target.files?.[0] || null)} /></label><button className="button primary" type="submit" disabled={!file || edit.isPending}>{edit.isPending ? 'Processing…' : 'Upload and index'}</button></form></Panel>
      <Panel title="Test retrieval" detail="Search indexed chunks by semantic similarity" actions={<Search size={18} className="muted" />}><form className="panel-body field-stack" onSubmit={(event) => { event.preventDefault(); search.mutate() }}><label className="field"><span>Query</span><textarea rows={3} value={query} required onChange={(event) => setQuery(event.target.value)} placeholder="Ask a question about your documents…" dir="auto" /></label><button className="button" type="submit" disabled={search.isPending || !query.trim()}>{search.isPending ? 'Searching…' : 'Search knowledge'}</button>{sources?.length > 0 && <SourceList sources={sources} />}{search.isSuccess && sources?.length === 0 && <p className="muted">No matching sources found.</p>}</form></Panel>
    </div>
    <Panel title="Documents" detail="Index status, embedding model, and chunk count" actions={<button className="button icon-button" title="Refresh documents" aria-label="Refresh documents" onClick={() => void refresh()}><RefreshCw size={16} /></button>}>
      {list.isPending && <Loading label="Loading documents" />}
      {list.data?.length === 0 && <Empty title="No documents indexed" detail="Upload the first PDF, TXT, or Markdown file." icon={<FolderOpen size={22} />} />}
      {Boolean(list.data?.length) && <div className="table-wrap"><table><thead><tr><th>Document</th><th>Knowledge base</th><th>Status</th><th>Chunks</th><th>Embedding model</th><th>Actions</th></tr></thead><tbody>{list.data?.map((doc) => <tr key={doc.id}><td><strong>{doc.filename}</strong>{doc.error && <small className="table-note text-danger">{doc.error}</small>}</td><td>{doc.kb}</td><td><Pill tone={doc.status === 'indexed' ? 'good' : doc.status === 'failed' ? 'bad' : 'warn'}>{friendly(doc.status)}</Pill></td><td>{doc.chunk_count}</td><td>{doc.embedding_model || '—'}</td><td><div className="row-actions"><button className="button compact" disabled={edit.isPending} onClick={() => edit.mutate({ path: `/${doc.id}/reindex`, method: 'POST' })}><RefreshCw size={14} />Re-index</button><button className="button icon-button danger" title={`Delete ${doc.filename}`} aria-label={`Delete ${doc.filename}`} disabled={edit.isPending} onClick={() => { if (window.confirm(`Delete ${doc.filename} and its indexed chunks?`)) edit.mutate({ path: `/${doc.id}`, method: 'DELETE' }) }}><Trash2 size={15} /></button></div></td></tr>)}</tbody></table></div>}
    </Panel>
  </>
}

export function Conversations() {
  const [search, setSearch] = useState('')
  const [outcome, setOutcome] = useState('')
  const [language, setLanguage] = useState('')
  const { id } = useParams()
  const navigate = useNavigate()
  const client = useQueryClient()
  const query = queryString({ search, outcome, language })
  const list = useQuery({ queryKey: ['conversations', query], queryFn: ({ signal }) => api<Conversation[]>(`/conversations${query}`, { signal }), enabled: !id })
  const detail = useQuery({ queryKey: ['conversation', id], queryFn: ({ signal }) => api<ConversationDetail>(`/conversations/${id}`, { signal }), enabled: Boolean(id) })
  const remove = useMutation({ mutationFn: () => api(`/conversations/${id}`, { method: 'DELETE' }), onSuccess: () => {
    void client.invalidateQueries({ queryKey: ['conversations'] }); void client.invalidateQueries({ queryKey: ['analytics'] }); navigate('/conversations')
  } })
  const review = useMutation({ mutationFn: () => api(`/conversations/${id}/review`, { method: 'POST' }), onSuccess: () => {
    void client.invalidateQueries({ queryKey: ['conversation', id] }); void client.invalidateQueries({ queryKey: ['analytics'] })
  } })
  if (id) {
    const entry = detail.data
    return <>
      <Header title="Conversation details" detail={entry?.contact_id ? `${entry.contact_id} · ${formatDate(entry.started)}` : id} actions={<Link className="button" to="/conversations"><ArrowLeft size={16} />History</Link>} />
      <Notice error={detail.error || remove.error || review.error} />
      {detail.isPending && <Loading label="Loading conversation" />}
      {entry && <>
        <Panel title="Session summary" actions={<button className="button danger compact" disabled={remove.isPending || !entry.ended} onClick={() => { if (window.confirm('Permanently delete this conversation and its transcript?')) remove.mutate() }}><Trash2 size={15} />Delete</button>}><div className="panel-body"><dl className="definition-list"><div><dt>Outcome</dt><dd>{friendly(entry.outcome)}</dd></div><div><dt>Language</dt><dd>{languageLabel(entry.language)}</dd></div><div><dt>Duration</dt><dd>{formatDuration(entry.duration_seconds)}</dd></div><div><dt>Response latency</dt><dd>{formatMs(entry.latency_ms)}</dd></div></dl>{entry.summary && <p className="summary-text" dir="auto">{entry.summary}</p>}</div></Panel>
        <Panel title="AI-estimated review" detail="Sentiment and quality estimates from the masked transcript" actions={entry.ended && entry.messages?.length ? <button className="button" onClick={() => review.mutate()} disabled={review.isPending}><Sparkles size={16} />{review.isPending ? 'Reviewing locally…' : entry.review ? 'Run again' : 'Estimate sentiment and quality'}</button> : undefined}>
          {entry.review ? <div className="panel-body stack"><div className="inline-pills"><Pill tone="accent">{friendly(entry.review.sentiment)} sentiment</Pill><Pill>{entry.review.quality_score} / 100 quality</Pill><Pill>{entry.review.model}</Pill></div><p dir="auto">{entry.review.rationale}</p><small className="muted">{formatDate(entry.review.at)}</small></div> : <Empty title="No AI review recorded" detail={entry.ended && entry.messages?.length ? 'Run a local review to estimate sentiment and quality.' : 'A completed call with a retained transcript is required.'} icon={<Sparkles size={22} />} />}
        </Panel>
        <div className="studio-layout"><Panel title="Masked transcript"><div className="panel-body"><div className="stack">{entry.messages?.length ? entry.messages.map((message, index) => <div className="history-message" key={`${message.at}-${index}`}><strong>{friendly(message.role)}</strong><p dir="auto">{message.text}</p></div>) : <Empty title="No retained transcript" detail="Transcript retention can be changed in Settings." />}</div></div></Panel><Panel title="Tools and sources"><div className="panel-body stack">{!entry.tools?.length && !entry.sources?.length && <Empty title="No tool or source activity" icon={<Wrench size={20} />} />}{entry.tools?.map((tool, index) => <details key={index}><summary>{friendly(tool.name || tool.tool)}</summary><pre>{JSON.stringify(tool.result ?? tool, null, 2)}</pre></details>)}{entry.sources?.length > 0 && <SourceList sources={entry.sources} />}{entry.metrics?.length > 0 && <details><summary>Raw latency measurements</summary><pre>{JSON.stringify(entry.metrics, null, 2)}</pre></details>}</div></Panel></div>
      </>}
    </>
  }

  return <>
    <Header title="Conversations" detail="Review session outcomes, transcripts, citations, and measured timings." />
    <Notice error={list.error} />
    <Panel title="Session history"><div className="panel-body filter-bar"><label className="field search-field"><span>Search</span><div><Search size={16} /><input placeholder="Search contact, summary, or transcript" value={search} onChange={(event) => setSearch(event.target.value)} /></div></label><Select label="Outcome" value={outcome} onChange={setOutcome} options={[{ value: '', label: 'All outcomes' }, { value: 'active', label: 'Active' }, { value: 'ended', label: 'Ended' }, { value: 'completed', label: 'Task completed' }, { value: 'escalated', label: 'Escalated' }]} /><Select label="Language" value={language} onChange={setLanguage} options={[{ value: '', label: 'All languages' }, ...languageOptions.filter((item) => item.value !== 'auto')]} /></div>
      {list.isPending && <Loading label="Loading history" />}
      {list.data?.length === 0 && <Empty title="No matching conversations" detail="Change the filters or start a session in Voice Studio." icon={<AudioLines size={22} />} />}
      {Boolean(list.data?.length) && <div className="table-wrap"><table><thead><tr><th>Contact</th><th>Started</th><th>Language</th><th>Duration</th><th>Latency</th><th>Outcome</th></tr></thead><tbody>{list.data?.map((entry) => <tr key={entry.id}><td><Link className="text-link" to={`/conversations/${entry.id}`}>{entry.contact_id}</Link></td><td>{formatDate(entry.started)}</td><td>{languageLabel(entry.language)}</td><td>{formatDuration(entry.duration_seconds)}</td><td>{formatMs(entry.latency_ms)}</td><td><Pill tone={entry.escalated ? 'warn' : 'neutral'}>{friendly(entry.outcome)}</Pill></td></tr>)}</tbody></table></div>}
    </Panel>
  </>
}

type ContactDraft = Contact & { tagText: string }
const newContact: ContactDraft = { id: '', name: '', language: 'en', preference: null, tags: [], tagText: '' }

export function Contacts() {
  const client = useQueryClient()
  const list = useQuery({ queryKey: ['contacts'], queryFn: ({ signal }) => api<Contact[]>('/contacts', { signal }) })
  const [draft, setDraft] = useState<ContactDraft | null>(null)
  const [search, setSearch] = useState('')
  const previous = useQuery({ queryKey: ['conversations', draft?.id], queryFn: ({ signal }) => api<Conversation[]>(`/conversations${queryString({ contact_id: draft?.id })}`, { signal }), enabled: Boolean(draft?.id && list.data?.some((contact) => contact.id === draft.id)) })
  const existing = list.data?.some((contact) => contact.id === draft?.id)
  const save = useMutation({ mutationFn: (value: ContactDraft) => {
    const { tagText, id, name, language, preference } = value
    return api<Contact>(`/contacts${existing ? `/${id}` : ''}`, { method: existing ? 'PUT' : 'POST', body: { ...(existing ? {} : { id }), name, language, preference, tags: tagText.split(',').map((entry) => entry.trim()).filter(Boolean) } })
  }, onSuccess: () => { setDraft(null); void client.invalidateQueries({ queryKey: ['contacts'] }) } })
  const clear = useMutation({ mutationFn: (id: string) => api(`/contacts/${id}/memory`, { method: 'DELETE' }), onSuccess: () => { setDraft(null); void client.invalidateQueries({ queryKey: ['contacts'] }) } })
  const results = list.data?.filter((contact) => `${contact.name} ${contact.id}`.toLowerCase().includes(search.toLowerCase())) || []
  return <>
    <Header title="Contacts & Memory" detail="Manage fictional contact profiles and the preferences an agent can recall." actions={<button className="button primary" onClick={() => setDraft({ ...newContact })}><Plus size={17} />New contact</button>} />
    <Notice error={list.error || save.error || clear.error || previous.error} />
    <div className={`management-grid${draft ? ' has-editor' : ''}`}>
      <div className="card-list"><label className="field search-field"><span>Find a contact</span><div><Search size={16} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search by name or profile ID" /></div></label>
        {list.isPending && <Loading label="Loading contacts" />}
        {!list.isPending && results.length === 0 && <Empty title="No matching contacts" icon={<UserRound size={22} />} />}
        {results.map((contact) => <section className={`panel management-card ${draft?.id === contact.id ? 'selected-card' : ''}`} key={contact.id}><span className="feature-icon icon-violet letter-icon">{initial(contact.name)}</span><div><h2>{contact.name}</h2><p>{contact.id} · {languageLabel(contact.language)}{contact.preference ? ` · Prefers ${contact.preference}` : ''}</p><div className="inline-pills">{(contact.tags || []).map((tag) => <Pill key={tag}>{tag}</Pill>)}</div><small className="table-note">Last interaction {formatDate(contact.last_interaction)}</small></div><button className="button" onClick={() => setDraft({ ...contact, tagText: (contact.tags || []).join(', ') })}>Open</button></section>)}
      </div>
      {draft && <Panel title={existing ? 'Contact profile' : 'New fictional contact'}><form className="panel-body field-stack" onSubmit={(event) => { event.preventDefault(); save.mutate(draft) }}>
        <label className="field"><span>Profile ID</span><input placeholder="demo-name" required pattern="demo-[a-z0-9_\-]{1,32}" value={draft.id} disabled={existing} onChange={(event) => setDraft({ ...draft, id: event.target.value })} /></label>
        <label className="field"><span>Name</span><input required maxLength={80} value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.target.value })} /></label>
        <Select label="Preferred language" value={draft.language} onChange={(value) => setDraft({ ...draft, language: value as Language })} options={languageOptions} />
        <Select label="Appointment preference" value={draft.preference || ''} onChange={(value) => setDraft({ ...draft, preference: value || null })} options={[{ value: '', label: 'None saved' }, { value: 'morning', label: 'Morning' }, { value: 'afternoon', label: 'Afternoon' }]} />
        <label className="field"><span>Tags (comma separated)</span><input value={draft.tagText} onChange={(event) => setDraft({ ...draft, tagText: event.target.value })} /></label>
        <div className="form-actions"><button className="button primary" type="submit" disabled={save.isPending}>Save contact</button><button className="button" type="button" onClick={() => setDraft(null)}>Close</button>{existing && <button className="button danger" type="button" disabled={clear.isPending} onClick={() => { if (window.confirm('Delete all saved preferences for this contact?')) clear.mutate(draft.id) }}><Trash2 size={15} />Clear memory</button>}</div>
        {existing && <section className="stack contact-history"><h3>Previous conversations</h3>{previous.data?.filter((entry) => entry.contact_id === draft.id).length ? previous.data.filter((entry) => entry.contact_id === draft.id).map((entry) => <Link className="text-link" to={`/conversations/${entry.id}`} key={entry.id}>{formatDate(entry.started)} · {friendly(entry.outcome)}</Link>) : <p className="muted">No previous conversations.</p>}</section>}
      </form></Panel>}
    </div>
  </>
}
