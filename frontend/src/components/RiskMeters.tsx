import { useStore } from '../store'

export default function RiskMeters() {
  const bot = useStore((s) => s.bot)
  if (!bot) return <div className="flex-1 bg-surface-1 border border-border rounded h-full" />

  return (
    <div className="flex-1 bg-surface-1 border border-border rounded flex items-center gap-6 px-4 py-1.5">
      <MiniMeter
        label="Daily P&L"
        value={`${bot.daily_pnl_pct >= 0 ? '+' : ''}${bot.daily_pnl_pct.toFixed(2)}%`}
        pct={Math.abs(bot.daily_pnl_pct) * 5}
        color={bot.daily_pnl_pct >= 0 ? 'up' : 'down'}
      />
      <div className="w-px h-5 bg-border" />
      <MiniMeter
        label="Drawdown"
        value={`${bot.drawdown.toFixed(2)}%`}
        pct={bot.drawdown * 4}
        color={bot.drawdown > 10 ? 'down' : 'warn'}
      />
    </div>
  )
}

function MiniMeter({ label, value, pct, color }: {
  label: string; value: string; pct: number; color: 'up' | 'down' | 'warn'
}) {
  const barColor = { up: 'bg-up', down: 'bg-down', warn: 'bg-warn' }[color]
  const textColor = { up: 'text-up', down: 'text-down', warn: 'text-warn' }[color]
  return (
    <div className="flex-1 min-w-0">
      <div className="flex justify-between mb-0.5">
        <span className="text-[0.5rem] text-text-dim uppercase tracking-wide">{label}</span>
        <span className={`text-[0.55rem] font-mono font-medium ${textColor}`}>{value}</span>
      </div>
      <div className="h-[2px] bg-border rounded-full overflow-hidden">
        <div className={`h-full rounded-full transition-all duration-300 ${barColor}`}
          style={{ width: `${Math.min(pct, 100)}%` }} />
      </div>
    </div>
  )
}
