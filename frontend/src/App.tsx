import { lazy, Suspense, useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { AudioLines, BarChart3, BookOpen, Bot, ClipboardCheck, ContactRound, Globe2, Headphones, LayoutDashboard, Menu, MessageSquare, Moon, Network, Settings2, ShieldCheck, Sun, X } from 'lucide-react'
import { Link, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { api } from './api'
import type { Health } from './contracts'
import { Empty, Loading, Pill } from './ui'

const Dashboard = lazy(() => import('./Dashboard').then((module) => ({ default: module.Dashboard })))
const VoiceStudio = lazy(() => import('./VoiceStudio'))
const Agents = lazy(() => import('./WorkspacePages').then((module) => ({ default: module.Agents })))
const Contacts = lazy(() => import('./WorkspacePages').then((module) => ({ default: module.Contacts })))
const Conversations = lazy(() => import('./WorkspacePages').then((module) => ({ default: module.Conversations })))
const Knowledge = lazy(() => import('./WorkspacePages').then((module) => ({ default: module.Knowledge })))
const Evaluations = lazy(() => import('./OperationsPages').then((module) => ({ default: module.Evaluations })))
const Integrations = lazy(() => import('./OperationsPages').then((module) => ({ default: module.Integrations })))
const Settings = lazy(() => import('./OperationsPages').then((module) => ({ default: module.Settings })))

const navigation = [
  { label: 'Workspace', ar: 'مساحة العمل', links: [
    { href: '/', name: 'Overview', ar: 'نظرة عامة', icon: LayoutDashboard },
    { href: '/studio', name: 'Voice Studio', ar: 'استوديو الصوت', icon: Headphones },
    { href: '/agents', name: 'AI Agents', ar: 'وكلاء الذكاء الاصطناعي', icon: Bot },
    { href: '/knowledge', name: 'Knowledge Base', ar: 'قاعدة المعرفة', icon: BookOpen },
  ] },
  { label: 'Operations', ar: 'العمليات', links: [
    { href: '/conversations', name: 'Conversations', ar: 'المحادثات', icon: MessageSquare },
    { href: '/contacts', name: 'Contacts & Memory', ar: 'جهات الاتصال والذاكرة', icon: ContactRound },
    { href: '/evaluations', name: 'Evaluations', ar: 'التقييمات', icon: ClipboardCheck },
    { href: '/analytics', name: 'Analytics', ar: 'التحليلات', icon: BarChart3 },
  ] },
  { label: 'System', ar: 'النظام', links: [
    { href: '/integrations', name: 'Integrations', ar: 'التكاملات', icon: Network },
    { href: '/settings', name: 'Settings & Audit', ar: 'الإعدادات والتدقيق', icon: Settings2 },
  ] },
]

export default function App() {
  const location = useLocation()
  const [light, setLight] = useState(() => localStorage.getItem('voiceops-theme') === 'light')
  const [rtl, setRtl] = useState(() => localStorage.getItem('voiceops-dir') === 'rtl')
  const [menu, setMenu] = useState(false)
  const health = useQuery({ queryKey: ['health'], queryFn: ({ signal }) => api<Health>('/health', { signal }), refetchInterval: 15000 })
  const nav = navigation.flatMap((group) => group.links).find((link) => link.href === `/${location.pathname.split('/')[1] ?? ''}`)

  useEffect(() => {
    document.documentElement.dataset.theme = light ? 'light' : 'dark'
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', light ? '#f4f5fa' : '#11121a')
    localStorage.setItem('voiceops-theme', light ? 'light' : 'dark')
  }, [light])

  useEffect(() => {
    document.documentElement.dir = rtl ? 'rtl' : 'ltr'
    localStorage.setItem('voiceops-dir', rtl ? 'rtl' : 'ltr')
  }, [rtl])

  useEffect(() => { setMenu(false) }, [location.pathname])

  return <div className="app-shell">
    <a className="skip-link" href="#main">Skip to content</a>
    {menu && <button className="nav-scrim" aria-label="Close navigation" onClick={() => setMenu(false)} />}
    <aside className={`sidebar${menu ? ' sidebar-open' : ''}`} aria-label={rtl ? 'التنقل الرئيسي' : 'Main navigation'}>
      <div className="brand-row"><Link className="brand" to="/" aria-label="VoiceOps AI home"><span className="brand-icon"><AudioLines size={22} strokeWidth={2.5} /></span><span>VoiceOps<span className="brand-ai"> AI</span></span></Link><button className="button icon-button mobile-close" aria-label="Close navigation" onClick={() => setMenu(false)}><X size={19} /></button></div>
      <nav>{navigation.map((group) => <div className="nav-group" key={group.label}><div className="nav-label" lang={rtl ? 'ar' : 'en'}>{rtl ? group.ar : group.label}</div>{group.links.map((link) => <NavLink key={link.href} to={link.href} end={link.href === '/'} lang={rtl ? 'ar' : 'en'}><link.icon size={18} />{rtl ? link.ar : link.name}</NavLink>)}</div>)}</nav>
      <div className="sidebar-footer"><span className="local-icon"><ShieldCheck size={17} /></span><div><strong lang={rtl ? 'ar' : 'en'}>{rtl ? 'مساحة عمل محلية' : 'Local workspace'}</strong><small>127.0.0.1</small></div></div>
    </aside>
    <div className="workspace">
      <div className="topbar">
        <div className="breadcrumb"><button className="button icon-button mobile-menu" aria-label="Open navigation" aria-expanded={menu} onClick={() => setMenu((value) => !value)}><Menu size={20} /></button><span lang={rtl ? 'ar' : 'en'}>{rtl ? 'مساحة العمل' : 'Workspace'}</span><b>/</b><strong lang={rtl ? 'ar' : 'en'}>{nav ? rtl ? nav.ar : nav.name : 'VoiceOps AI'}</strong></div>
        <div className="topbar-actions"><Link to="/settings" title="Local runtime diagnostics" aria-label="Local runtime diagnostics"><Pill tone={health.data?.ollama.available ? 'good' : health.isPending ? 'neutral' : 'warn'}><i className="status-dot" />{health.data?.ollama.available ? 'Ollama online' : health.isPending ? 'Checking runtime' : 'Ollama unavailable'}</Pill></Link><button className="button icon-button" type="button" title="Arabic right-to-left layout" aria-label="Arabic right-to-left layout" aria-pressed={rtl} onClick={() => setRtl((value) => !value)}><Globe2 size={17} /></button><button className="button icon-button" type="button" title={light ? 'Switch to dark theme' : 'Switch to light theme'} aria-label={light ? 'Switch to dark theme' : 'Switch to light theme'} onClick={() => setLight((value) => !value)}>{light ? <Moon size={17} /> : <Sun size={17} />}</button></div>
      </div>
      <main id="main" className="page" tabIndex={-1}>
        <Suspense fallback={<Loading label="Opening workspace page" />}><Routes>
          <Route index element={<Dashboard />} />
          <Route path="studio" element={<VoiceStudio />} />
          <Route path="agents" element={<Agents />} />
          <Route path="knowledge" element={<Knowledge />} />
          <Route path="conversations/:id?" element={<Conversations />} />
          <Route path="contacts" element={<Contacts />} />
          <Route path="evaluations" element={<Evaluations />} />
          <Route path="analytics" element={<Dashboard full />} />
          <Route path="integrations" element={<Integrations />} />
          <Route path="settings" element={<Settings />} />
          <Route path="*" element={<Empty title="Page not found" action={<Link className="button" to="/">Back to Overview</Link>} />} />
        </Routes></Suspense>
      </main>
    </div>
  </div>
}
