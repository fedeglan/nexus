import { useStore } from './store'
import type { BotState, QuantLogEntry, LogEntry } from './types'

const BASE = ''

function getApiKey(): string {
  return useStore.getState().apiKey
}

// ── REST helpers ───────────────────────────────────────────────────────

export async function fetchJSON<T>(path: string, opts?: RequestInit): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  const token = getApiKey()
  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }
  const res = await fetch(`${BASE}${path}`, { headers, ...opts })
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`)
  return res.json()
}

export const api = {
  getState:      () => fetchJSON<BotState>('/api/state'),
  getTrades:     (filter?: string) => fetchJSON<{ trades: any[] }>(`/api/trades${filter ? `?win=${filter}` : ''}`),
  getQuantLog:   () => fetchJSON<{ entries: any[] }>('/api/quant-log'),
  getPnlHistory: (tf: string) => fetchJSON<{ history: any[]; initial_balance: number }>(`/api/pnl-history?timeframe=${tf}`),
  getConfig:     () => fetchJSON<any>('/api/config'),

  start:        (paper_mode: boolean, paper_balance?: number) =>
    fetchJSON('/api/start', { method: 'POST', body: JSON.stringify({ paper_mode, paper_balance }) }),
  stop:         () => fetchJSON('/api/stop', { method: 'POST' }),
  reset:        (balance?: number) =>
    fetchJSON('/api/reset', { method: 'POST', body: JSON.stringify({ initial_balance: balance }) }),
  liquidate:    () => fetchJSON('/api/liquidate', { method: 'POST' }),
  preset:       (name: string) => fetchJSON(`/api/preset/${name}`, { method: 'POST' }),
  updateConfig: (cfg: Record<string, number | boolean>) =>
    fetchJSON('/api/config', { method: 'POST', body: JSON.stringify(cfg) }),

  // Auth
  validateAuth: (key: string) =>
    fetch(`${BASE}/api/auth/validate`, {
      headers: { 'Authorization': `Bearer ${key}` },
    }).then((r) => r.ok),

  // Credentials
  getCredentialsStatus: () => fetchJSON<{ has_credentials: boolean }>('/api/credentials/status'),
  saveCredentials:      (creds: { polymarket_pk: string }) =>
    fetchJSON<{ status: string; has_credentials: boolean }>('/api/credentials', {
      method: 'POST', body: JSON.stringify(creds),
    }),

  // Logs
  getLogs: (limit = 200) => fetchJSON<{ entries: LogEntry[] }>(`/api/logs?limit=${limit}`),
}


// ── WebSocket + REST fallback ──────────────────────────────────────────

let ws: WebSocket | null = null
let reconnectTimer: ReturnType<typeof setTimeout> | null = null
let pollTimer: ReturnType<typeof setInterval> | null = null

export function connectWebSocket() {
  const token = getApiKey()
  const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
  const tokenParam = token ? `?token=${token}` : ''
  const url = `${proto}://${window.location.host}/ws${tokenParam}`

  console.log('[NEXUS] Connecting WebSocket:', url)
  ws = new WebSocket(url)

  ws.onopen = () => {
    console.log('[NEXUS] WebSocket connected')
    useStore.getState().setConnected(true)
    if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null }
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
  }

  ws.onclose = () => {
    console.log('[NEXUS] WebSocket disconnected, falling back to REST polling')
    useStore.getState().setConnected(false)
    startRestPolling()
    reconnectTimer = setTimeout(connectWebSocket, 5000)
  }

  ws.onerror = () => { ws?.close() }

  ws.onmessage = (event) => {
    try {
      const msg = JSON.parse(event.data)
      if (msg.type === 'tick') {
        useStore.getState().updateBot(msg.data as BotState)
      } else if (msg.type === 'quant') {
        useStore.getState().appendQuantLog(msg.entries as QuantLogEntry[])
      }
    } catch { /* ignore */ }
  }
}

export function disconnectWebSocket() {
  if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null }
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
  if (ws) { ws.onclose = null; ws.close(); ws = null }
}

function startRestPolling() {
  if (pollTimer) return
  console.log('[NEXUS] Starting REST polling fallback')

  const poll = async () => {
    try {
      const state = await api.getState()
      useStore.getState().updateBot(state)
      useStore.getState().setConnected(true)
    } catch {
      useStore.getState().setConnected(false)
    }

    try {
      const { entries } = await api.getQuantLog()
      const current = useStore.getState().quantLog.length
      if (entries.length > current) {
        useStore.getState().appendQuantLog(entries.slice(current))
      }
    } catch { /* ignore */ }
  }

  poll()
  pollTimer = setInterval(poll, 2000)
}
