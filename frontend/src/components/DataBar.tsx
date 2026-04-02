import { useStore } from '../store'
import HelpTip from './HelpTip'

function Stat({ label, value, sub, color, help }: {
  label: string; value: string; sub?: string; color?: string; help?: string
}) {
  return (
    <div className="flex-1 px-3 py-1.5 border-r border-border last:border-r-0 min-w-0">
      <div className="text-[0.6rem] text-text-dim uppercase tracking-wider flex items-center">
        {label}
        {help && <HelpTip text={help} />}
      </div>
      <div className={`font-mono text-sm font-medium ${color || 'text-text-primary'}`}>{value}</div>
      {sub && <div className="font-mono text-[0.6rem] text-text-secondary">{sub}</div>}
    </div>
  )
}

export default function DataBar() {
  const bot = useStore((s) => s.bot)
  if (!bot) return <div className="h-12 bg-surface-1 border border-border rounded animate-pulse" />

  const pnlColor = bot.total_pnl >= 0 ? 'text-up' : 'text-down'
  const pnlSign = bot.total_pnl >= 0 ? '+' : '-'

  return (
    <div className="flex bg-surface-1 border border-border rounded mb-2">
      <Stat
        label="Status"
        value={bot.status.toUpperCase()}
        sub="USDC"
      />
      <Stat
        label="Balance"
        value={`$${bot.balance.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`}
      />
      <Stat
        label="P&L"
        value={`${pnlSign}$${Math.abs(bot.total_pnl).toFixed(2)}`}
        sub={`${pnlSign}${Math.abs(bot.total_pnl_pct).toFixed(2)}%`}
        color={pnlColor}
      />
      <Stat
        label="Win Rate"
        value={`${bot.win_rate.toFixed(1)}%`}
        sub={`${bot.wins}W / ${bot.losses}L`}
        help="Percentage of closed trades that were profitable."
      />
      <Stat
        label="Trades"
        value={`${bot.total_trades}`}
        sub={bot.positions.length > 0 ? `${bot.positions.length} open` : 'none open'}
      />
      <Stat
        label="Drawdown"
        value={`${bot.drawdown.toFixed(1)}%`}
        sub={`peak $${bot.peak_balance.toFixed(2)}`}
        help="Maximum decline from portfolio peak value. Triggers kill switch at the configured threshold."
      />
    </div>
  )
}
