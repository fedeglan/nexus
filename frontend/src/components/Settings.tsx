import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { useStore } from '../store'
import type { LogEntry } from '../types'
import HelpTip from './HelpTip'

export default function Settings() {
  return (
    <div className="flex-1 px-3 py-2 flex flex-col gap-3 min-h-0 overflow-y-auto">
      <CredentialsSection />
      <LogsSection />
    </div>
  )
}

// ── Polymarket Credentials ──────────────────────────────────────────────────

function CredentialsSection() {
  const [pk, setPk] = useState('')
  const [hasCredentials, setHasCredentials] = useState(false)
  const [msg, setMsg] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    api.getCredentialsStatus().then((r) => setHasCredentials(r.has_credentials)).catch(() => {})
  }, [])

  const handleSave = async () => {
    setSaving(true)
    setMsg('')
    try {
      const res = await api.saveCredentials({ polymarket_pk: pk })
      setHasCredentials(res.has_credentials)
      setMsg(res.has_credentials ? 'Credentials saved — API keys will be derived automatically' : 'Private key required')
    } catch {
      setMsg('Failed to save')
    }
    setSaving(false)
  }

  const handleClear = async () => {
    setPk('')
    try {
      const res = await api.saveCredentials({ polymarket_pk: '' })
      setHasCredentials(res.has_credentials)
      setMsg('Credentials cleared')
    } catch { setMsg('Failed') }
  }

  return (
    <div className="bg-surface-1 border border-border rounded-md p-4">
      <div className="flex items-center gap-2 mb-3">
        <h2 className="text-[0.75rem] font-semibold uppercase tracking-widest text-text-primary">Polymarket Credentials</h2>
        <HelpTip text="Your Polymarket private key for live trading. Only needed for LIVE mode. Stored in memory only — never persisted to disk." />
        <span className={`w-2 h-2 rounded-full ${hasCredentials ? 'bg-up' : 'bg-text-dim'}`} />
        <span className="text-[0.6rem] text-text-dim">{hasCredentials ? 'Configured' : 'Not set'}</span>
      </div>
      <div>
        <CredInput label="Private Key" value={pk} onChange={setPk} placeholder="0x..." />
        <p className="text-[0.5rem] text-text-dim mt-1">API key, secret, and passphrase are derived automatically from your private key.</p>
      </div>
      <div className="flex items-center gap-2 mt-3">
        <button onClick={handleSave} disabled={saving}
          className="px-4 py-1.5 text-[0.6rem] uppercase tracking-wider font-medium
                     bg-accent/10 text-accent border border-accent/30 rounded-sm
                     hover:bg-accent/20 transition-colors disabled:opacity-40"
        >{saving ? 'Saving...' : 'Save'}</button>
        <button onClick={handleClear}
          className="px-4 py-1.5 text-[0.6rem] uppercase tracking-wider
                     text-text-dim border border-border rounded-sm
                     hover:text-text-secondary hover:border-border-hover transition-colors"
        >Clear</button>
        {msg && <span className="text-accent text-[0.6rem] font-mono ml-2">{msg}</span>}
      </div>
    </div>
  )
}

function CredInput({ label, value, onChange, placeholder }: {
  label: string; value: string; onChange: (v: string) => void; placeholder: string
}) {
  return (
    <div>
      <label className="block text-[0.55rem] text-text-dim uppercase tracking-wider mb-0.5">{label}</label>
      <input
        type="password"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        className="w-full px-2 py-1.5 text-[0.65rem] font-mono bg-surface-0 text-text-primary
                   border border-border rounded-sm
                   focus:border-accent focus:outline-none transition-colors"
      />
    </div>
  )
}

// ── Application Logs ────────────────────────────────────────────────────────

const levelColor: Record<string, string> = {
  ERROR: 'text-down',
  WARNING: 'text-warn',
  INFO: 'text-text-dim',
  DEBUG: 'text-text-dim/50',
}

function LogsSection() {
  const [logs, setLogs] = useState<LogEntry[]>([])
  const [autoScroll, setAutoScroll] = useState(true)
  const scrollRef = useRef<HTMLDivElement>(null)
  const apiKey = useStore((s) => s.apiKey)

  useEffect(() => {
    if (!apiKey) return
    const fetchLogs = () => {
      api.getLogs(500).then((r) => setLogs(r.entries)).catch(() => {})
    }
    fetchLogs()
    const interval = setInterval(fetchLogs, 2000)
    return () => clearInterval(interval)
  }, [apiKey])

  useEffect(() => {
    if (autoScroll && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [logs, autoScroll])

  return (
    <div className="flex-1 min-h-0 bg-surface-1 border border-border rounded-md flex flex-col">
      <div className="flex items-center justify-between px-3 py-1.5 border-b border-border">
        <h2 className="text-[0.75rem] font-semibold uppercase tracking-widest text-text-primary">Application Logs</h2>
        <div className="flex items-center gap-2">
          <span className="text-text-dim text-[0.55rem] font-mono">{logs.length} entries</span>
          <button
            onClick={() => setAutoScroll(!autoScroll)}
            className={`px-2 py-0.5 text-[0.5rem] uppercase tracking-wider rounded-sm border transition-colors
              ${autoScroll
                ? 'bg-accent/15 text-accent border-accent/30'
                : 'text-text-dim border-border hover:text-text-secondary'}`}
          >Auto-scroll</button>
        </div>
      </div>
      <div ref={scrollRef} className="flex-1 overflow-y-auto p-2 font-mono text-[0.6rem] leading-relaxed">
        {logs.length === 0 ? (
          <p className="text-text-dim text-center py-4">No logs yet</p>
        ) : (
          logs.map((entry, i) => (
            <div key={i} className="flex gap-2 hover:bg-surface-2/50 px-1 rounded-sm">
              <span className="text-text-dim shrink-0 w-14">{entry.ts}</span>
              <span className={`shrink-0 w-12 ${levelColor[entry.level] || 'text-text-dim'}`}>
                {entry.level.slice(0, 4)}
              </span>
              <span className="text-text-dim shrink-0 w-20 truncate">{entry.name}</span>
              <span className="text-text-secondary break-all">{entry.message}</span>
            </div>
          ))
        )}
      </div>
    </div>
  )
}
