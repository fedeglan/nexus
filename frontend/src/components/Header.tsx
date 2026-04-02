import { useStore } from '../store'
import HelpTip from './HelpTip'

const ledColor: Record<string, string> = {
  stopped: 'bg-text-dim',
  paper: 'bg-accent',
  live: 'bg-up animate-[pulse-slow_3s_infinite]',
  halted: 'bg-down',
}

export default function Header() {
  const bot = useStore((s) => s.bot)
  const connected = useStore((s) => s.connected)
  const theme = useStore((s) => s.theme)
  const toggleTheme = useStore((s) => s.toggleTheme)
  const page = useStore((s) => s.page)
  const setPage = useStore((s) => s.setPage)

  const status = bot?.status ?? 'stopped'
  const hasBinance = (bot?.btc_price ?? 0) > 0
  const uptime = bot?.started_at && ['paper', 'live'].includes(status)
    ? formatUptime(bot.started_at)
    : '--'

  return (
    <header className="flex items-center justify-between h-8 px-3 bg-surface-1 border-b border-border text-xs text-text-secondary">
      <div className="flex items-center gap-4">
        <span className="font-bold text-sm tracking-[3px] text-text-primary">NEXUS</span>
        <span className="text-text-dim font-mono text-[0.6rem]">v3.0</span>

        {/* Page tabs */}
        <div className="flex items-center gap-0.5 ml-2">
          <TabBtn label="Dashboard" active={page === 'dashboard'} onClick={() => setPage('dashboard')} />
          <TabBtn label="Settings" active={page === 'settings'} onClick={() => setPage('settings')} />
        </div>
      </div>

      <div className="flex items-center gap-5">
        {/* Status */}
        <div className="flex items-center gap-1.5">
          <span className={`w-1.5 h-1.5 rounded-full ${ledColor[status] || 'bg-text-dim'}`} />
          <span className="font-mono text-[0.65rem] uppercase">{status}</span>
        </div>

        {/* Connections */}
        <div className="flex items-center gap-3 font-mono text-text-dim text-[0.6rem]">
          <span className="flex items-center gap-1">
            <span className={`w-1 h-1 rounded-full ${hasBinance ? 'bg-up' : 'bg-text-dim'}`} />
            BIN
            <HelpTip text="Binance WebSocket price feed status." />
          </span>
          <span className="flex items-center gap-1">
            <span className={`w-1 h-1 rounded-full ${connected ? 'bg-up' : 'bg-text-dim'}`} />
            API
            <HelpTip text="Backend WebSocket connection status." />
          </span>
        </div>

        {/* Uptime */}
        <span className="font-mono text-text-dim text-[0.6rem]">{uptime}</span>

        {/* Theme toggle */}
        <button
          onClick={toggleTheme}
          className="text-text-dim hover:text-text-secondary transition-colors text-[0.65rem]"
        >
          {theme === 'dark' ? '☀' : '☾'}
        </button>
      </div>
    </header>
  )
}

function TabBtn({ label, active, onClick }: { label: string; active: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      className={`px-2.5 py-0.5 text-[0.6rem] uppercase tracking-wider rounded-sm transition-all
        ${active
          ? 'bg-accent/15 text-accent border border-accent/30'
          : 'text-text-dim border border-transparent hover:text-text-secondary'}`}
    >{label}</button>
  )
}

function formatUptime(startedAt: string): string {
  try {
    const start = new Date(startedAt).getTime()
    const now = Date.now()
    const s = Math.floor((now - start) / 1000)
    const h = Math.floor(s / 3600)
    const m = Math.floor((s % 3600) / 60)
    const sec = s % 60
    return `${String(h).padStart(2, '0')}h ${String(m).padStart(2, '0')}m ${String(sec).padStart(2, '0')}s`
  } catch {
    return '--'
  }
}
