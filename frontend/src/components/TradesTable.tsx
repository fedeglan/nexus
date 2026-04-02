import { useState, useEffect } from 'react'
import { api } from '../api'
import Panel from './Panel'
import type { Trade } from '../types'

type WinFilter = 'all' | 'true' | 'false'
type StratFilter = 'all' | 'latency_arb' | 'strike_mono'

const stratBadge: Record<string, { label: string; color: string; title: string }> = {
  latency_arb: { label: 'LAT', color: 'text-accent', title: 'Latency Arbitrage' },
  strike_mono: { label: 'STK', color: 'text-purple-400', title: 'Strike Monotonicity Arbitrage' },
}

export default function TradesTable() {
  const [trades, setTrades] = useState<Trade[]>([])
  const [winFilter, setWinFilter] = useState<WinFilter>('all')
  const [stratFilter, setStratFilter] = useState<StratFilter>('all')

  useEffect(() => {
    const load = () => {
      api.getTrades(winFilter === 'all' ? undefined : winFilter).then((r) => {
        let result = r.trades
        if (stratFilter !== 'all') {
          result = result.filter((t: Trade) => t.strategy === stratFilter)
        }
        setTrades(result)
      })
    }
    load()
    const iv = setInterval(load, 5000)
    return () => clearInterval(iv)
  }, [winFilter, stratFilter])

  const winTabs: [WinFilter, string][] = [['all', 'All'], ['true', 'W'], ['false', 'L']]
  const stratTabs: [StratFilter, string][] = [['all', 'All'], ['latency_arb', 'Latency'], ['strike_mono', 'Strike']]

  return (
    <Panel title="Trades" right={
      <div className="flex gap-1">
        <div className="flex gap-0.5">
          {winTabs.map(([f, label]) => (
            <button key={f} onClick={() => setWinFilter(f)}
              className={`px-1.5 py-0.5 text-[0.55rem] font-mono rounded-sm transition-colors
                ${winFilter === f ? 'text-text-primary bg-surface-3' : 'text-text-dim hover:text-text-secondary'}`}
            >{label}</button>
          ))}
        </div>
        <span className="text-border">|</span>
        <div className="flex gap-0.5">
          {stratTabs.map(([f, label]) => (
            <button key={f} onClick={() => setStratFilter(f)}
              className={`px-1.5 py-0.5 text-[0.55rem] font-mono rounded-sm transition-colors
                ${stratFilter === f ? 'text-text-primary bg-surface-3' : 'text-text-dim hover:text-text-secondary'}`}
            >{label}</button>
          ))}
        </div>
      </div>
    }>
      <div className="overflow-y-auto max-h-80 px-0.5">
        {trades.length === 0 ? (
          <p className="text-text-dim text-center py-10 text-xs">No trades yet</p>
        ) : (
          <table className="w-full font-mono text-xs border-collapse">
            <thead>
              <tr className="text-[0.55rem] uppercase tracking-wider text-text-dim border-b border-border">
                <th className="text-left py-1 px-2"></th>
                <th className="text-left py-1 px-2">Market</th>
                <th className="text-right py-1 px-2">Size</th>
                <th className="text-right py-1 px-2">Entry</th>
                <th className="text-right py-1 px-2">Exit</th>
                <th className="text-right py-1 px-2">P&L</th>
                <th className="text-right py-1 px-2">Time</th>
              </tr>
            </thead>
            <tbody>
              {trades.slice(0, 50).map((t) => {
                const badge = stratBadge[t.strategy] || stratBadge.latency_arb
                return (
                  <tr
                    key={t.id + t.timestamp}
                    className={`border-b border-border/50 hover:bg-surface-2 transition-colors border-l-2 ${
                      t.win ? 'border-l-up' : 'border-l-down'
                    }`}
                  >
                    <td className="py-1 px-2">
                      <div className="flex items-center gap-1">
                        <span className={`text-[0.55rem] font-semibold ${t.win ? 'text-up' : 'text-down'}`}>
                          {t.win ? 'W' : 'L'}
                        </span>
                        <span title={badge.title} className={`text-[0.4rem] uppercase ${badge.color}`}>{badge.label}</span>
                      </div>
                    </td>
                    <td className="py-1 px-2">
                      <span className="text-text-primary">{t.symbol} {t.direction}</span>
                      {t.contract_name && (
                        <div className="text-text-dim text-[0.5rem] leading-tight mt-0.5 max-w-[12rem] truncate" title={t.contract_name}>
                          {t.contract_name.length > 35 ? t.contract_name.slice(0, 35) + '…' : t.contract_name}
                        </div>
                      )}
                    </td>
                    <td className="py-1 px-2 text-right text-text-secondary">${t.size_usdc.toFixed(2)}</td>
                    <td className="py-1 px-2 text-right text-text-secondary">{t.entry_prob.toFixed(3)}</td>
                    <td className="py-1 px-2 text-right text-text-secondary">{t.exit_prob.toFixed(3)}</td>
                    <td className={`py-1 px-2 text-right font-semibold ${t.pnl >= 0 ? 'text-up' : 'text-down'}`}>
                      {t.pnl >= 0 ? '+' : '-'}${Math.abs(t.pnl).toFixed(2)}
                    </td>
                    <td className="py-1 px-2 text-right text-text-dim">
                      {t.timestamp.slice(11, 19)}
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
