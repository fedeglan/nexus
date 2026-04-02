import { useEffect, useState } from 'react'
import { connectWebSocket, disconnectWebSocket, api } from './api'
import { useStore } from './store'

import Header from './components/Header'
import DataBar from './components/DataBar'
import MarketData from './components/MarketData'
import Controls from './components/Controls'
import PositionsTable from './components/PositionsTable'
import TradesTable from './components/TradesTable'
import QuantLog from './components/QuantLog'
import PortfolioChart from './components/PortfolioChart'
import Settings from './components/Settings'

export default function App() {
  const theme = useStore((s) => s.theme)
  const page = useStore((s) => s.page)
  const apiKey = useStore((s) => s.apiKey)
  const setApiKey = useStore((s) => s.setApiKey)

  useEffect(() => {
    document.documentElement.classList.toggle('light', theme === 'light')
  }, [theme])

  // Connect WebSocket once authenticated
  useEffect(() => {
    if (apiKey) {
      disconnectWebSocket()
      connectWebSocket()
    }
  }, [apiKey])

  // If no API key, show full-screen lock
  if (!apiKey) {
    return <AuthGate onValidated={setApiKey} theme={theme} />
  }

  return (
    <div className="h-screen bg-surface-0 text-text-primary flex flex-col overflow-hidden">
      <Header />
      {page === 'dashboard' ? <Dashboard /> : <Settings />}
      <footer className="flex items-center justify-between h-5 px-3 bg-surface-1 border-t border-border text-[0.5rem] text-text-dim shrink-0">
        <span>Algorithmic trading involves substantial risk.</span>
        <span className="font-mono">NEXUS v3.0</span>
      </footer>
    </div>
  )
}

function Dashboard() {
  return (
    <>
      <DataBar />
      <div className="flex-1 px-1.5 pb-1 flex flex-col gap-1.5 min-h-0">
        <div className="flex-[3] min-h-0 grid grid-cols-12 grid-rows-[auto_1fr] gap-1.5">
          <div className="col-span-8"><MarketData /></div>
          <div className="col-span-4 row-span-2 min-h-0"><Controls /></div>
          <div className="col-span-8 min-h-0"><PortfolioChart /></div>
        </div>
        <div className="flex-[2] min-h-0 grid grid-cols-3 gap-1.5">
          <div className="min-h-0"><PositionsTable /></div>
          <div className="min-h-0"><TradesTable /></div>
          <div className="min-h-0"><QuantLog /></div>
        </div>
      </div>
    </>
  )
}

function AuthGate({ onValidated, theme }: { onValidated: (key: string) => void; theme: string }) {
  const [key, setKey] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    document.documentElement.classList.toggle('light', theme === 'light')
  }, [theme])

  const handleSubmit = async () => {
    if (!key.trim()) return
    setLoading(true)
    setError('')
    try {
      const valid = await api.validateAuth(key.trim())
      if (valid) {
        onValidated(key.trim())
      } else {
        setError('Invalid API key')
      }
    } catch {
      setError('Connection failed')
    }
    setLoading(false)
  }

  return (
    <div className="h-screen bg-surface-0 flex items-center justify-center">
      <div className="w-80 bg-surface-2 border border-border rounded-md p-6">
        <div className="text-center mb-6">
          <h1 className="font-bold text-lg tracking-[4px] text-text-primary">NEXUS</h1>
          <p className="text-text-dim text-[0.65rem] mt-1">Enter your API key to continue</p>
        </div>
        <input
          type="password"
          value={key}
          onChange={(e) => setKey(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && handleSubmit()}
          placeholder="API Secret"
          autoFocus
          className="w-full px-3 py-2 text-sm font-mono bg-surface-0 text-text-primary
                     border border-border rounded-sm
                     focus:border-accent focus:outline-none transition-colors"
        />
        {error && (
          <p className="text-down text-[0.6rem] mt-1.5">{error}</p>
        )}
        <button
          onClick={handleSubmit}
          disabled={loading || !key.trim()}
          className="w-full mt-3 py-2 text-[0.7rem] uppercase tracking-wider font-medium
                     bg-accent/10 text-accent border border-accent/30 rounded-sm
                     hover:bg-accent/20 transition-colors
                     disabled:opacity-40 disabled:cursor-not-allowed"
        >
          {loading ? 'Validating...' : 'Connect'}
        </button>
      </div>
    </div>
  )
}
