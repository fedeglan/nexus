import { useStore } from '../store'
import Panel from './Panel'

const statusColor: Record<string, string> = {
  BUYING: 'text-warn',
  HOLDING: 'text-up',
  SELLING: 'text-accent',
}

const stratBadge: Record<string, { label: string; color: string; title: string }> = {
  latency_arb: { label: 'LAT', color: 'text-accent bg-accent/10 border-accent/30', title: 'Latency Arbitrage' },
  strike_mono: { label: 'STK', color: 'text-purple-400 bg-purple-400/10 border-purple-400/30', title: 'Strike Monotonicity Arbitrage' },
}

export default function PositionsTable() {
  const bot = useStore((s) => s.bot)
  const positions = bot?.positions ?? []

  return (
    <Panel title="Positions" right={
      <span className="text-text-dim font-mono">{positions.length > 0 ? `${positions.length} open` : ''}</span>
    }>
      <div className="overflow-y-auto max-h-80 px-0.5">
        {positions.length === 0 ? (
          <p className="text-text-dim text-center py-10 text-xs">No open positions</p>
        ) : (
          <table className="w-full font-mono text-xs border-collapse">
            <thead>
              <tr className="text-[0.55rem] uppercase tracking-wider text-text-dim border-b border-border">
                <th className="text-left py-1 px-1">Strat</th>
                <th className="text-left py-1 px-2">Market</th>
                <th className="text-right py-1 px-2">Entry</th>
                <th className="text-right py-1 px-2">Size</th>
                <th className="text-right py-1 px-2">Hold</th>
                <th className="text-left py-1 px-2">Status</th>
              </tr>
            </thead>
            <tbody>
              {positions.map((p) => {
                const mins = Math.floor(p.held_s / 60)
                const secs = Math.floor(p.held_s % 60)
                const badge = stratBadge[p.strategy] || stratBadge.latency_arb
                return (
                  <tr key={p.trade_id} className="border-b border-border/50 hover:bg-surface-2 transition-colors border-l-2 border-l-warn">
                    <td className="py-1 px-1">
                      <span title={badge.title} className={`px-1 py-0.5 text-[0.45rem] uppercase tracking-wider rounded-sm border ${badge.color}`}>
                        {badge.label}
                      </span>
                    </td>
                    <td className="py-1 px-2">
                      <span className="text-text-primary">{p.symbol} {p.direction}</span>
                      {p.contract_name && (
                        <div className="text-text-dim text-[0.5rem] leading-tight mt-0.5 max-w-[12rem] truncate" title={p.contract_name}>
                          {p.contract_name.length > 35 ? p.contract_name.slice(0, 35) + '…' : p.contract_name}
                        </div>
                      )}
                    </td>
                    <td className="py-1 px-2 text-right text-text-secondary">{p.entry_prob.toFixed(3)}</td>
                    <td className="py-1 px-2 text-right text-text-secondary">${p.size_usdc.toFixed(2)}</td>
                    <td className="py-1 px-2 text-right text-text-dim">{mins}:{String(secs).padStart(2, '0')}</td>
                    <td className={`py-1 px-2 text-[0.55rem] font-semibold uppercase ${statusColor[p.status] || 'text-text-dim'}`}>
                      {p.status}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </div>
    </Panel>
  )
}
