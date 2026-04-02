import { create } from 'zustand'
import type { BotState, Trade, QuantLogEntry, PnlHistoryPoint, Config } from './types'

interface NexusStore {
  // State
  bot: BotState | null
  trades: Trade[]
  quantLog: QuantLogEntry[]
  pnlHistory: PnlHistoryPoint[]
  config: Config | null
  connected: boolean
  theme: 'dark' | 'light'
  page: 'dashboard' | 'settings'
  apiKey: string
  activeStrategyTab: 'latency_arb' | 'strike_mono'

  // Actions
  updateBot: (data: BotState) => void
  setTrades: (trades: Trade[]) => void
  appendQuantLog: (entries: QuantLogEntry[]) => void
  setPnlHistory: (history: PnlHistoryPoint[]) => void
  setConfig: (config: Config) => void
  setConnected: (v: boolean) => void
  toggleTheme: () => void
  setPage: (p: 'dashboard' | 'settings') => void
  setApiKey: (key: string) => void
  setActiveStrategyTab: (t: 'latency_arb' | 'strike_mono') => void
}

export const useStore = create<NexusStore>((set) => ({
  bot: null,
  trades: [],
  quantLog: [],
  pnlHistory: [],
  config: null,
  connected: false,
  theme: (localStorage.getItem('nexus-theme') as 'dark' | 'light') || 'dark',
  page: 'dashboard',
  apiKey: localStorage.getItem('nexus-api-key') || '',
  activeStrategyTab: 'latency_arb',

  updateBot: (data) => set({ bot: data }),
  setTrades: (trades) => set({ trades }),
  appendQuantLog: (entries) =>
    set((s) => ({
      quantLog: [...s.quantLog, ...entries].slice(-100),
    })),
  setPnlHistory: (history) => set({ pnlHistory: history }),
  setConfig: (config) => set({ config }),
  setConnected: (v) => set({ connected: v }),
  toggleTheme: () =>
    set((s) => {
      const next = s.theme === 'dark' ? 'light' : 'dark'
      localStorage.setItem('nexus-theme', next)
      document.documentElement.classList.toggle('light', next === 'light')
      return { theme: next }
    }),
  setPage: (p) => set({ page: p }),
  setApiKey: (key) => {
    localStorage.setItem('nexus-api-key', key)
    set({ apiKey: key })
  },
  setActiveStrategyTab: (t) => set({ activeStrategyTab: t }),
}))
