import { useStore } from '../store'
import Panel from './Panel'
import type { QuantLogEntry } from '../types'

const stratTag: Record<string, { label: string; color: string }> = {
  latency_arb: { label: 'LATENCY', color: 'text-accent' },
  strike_mono: { label: 'STRIKE', color: 'text-purple-400' },
}

export default function QuantLog() {
  const quantLog = useStore((s) => s.quantLog)

  return (
    <Panel title="Quant Log" right={
      <span className="text-text-dim font-mono">{quantLog.length > 0 ? `${quantLog.length}` : ''}</span>
    }>
      <div className="overflow-y-auto max-h-80 font-mono text-[0.6rem] leading-relaxed">
        {quantLog.length === 0 ? (
          <p className="text-text-dim text-center py-10 text-xs">Waiting for engine cycles...</p>
        ) : (
          [...quantLog].reverse().map((e, i) => {
            const strategy = e.strategy || 'latency_arb'
            if (strategy === 'strike_mono') {
              return <StrikeMonoEntry key={i} e={e} />
            }
            return <LatencyArbEntry key={i} e={e} />
          })
        )}
      </div>
    </Panel>
  )
}

function LatencyArbEntry({ e }: { e: QuantLogEntry }) {
  const edgeBest = Math.max(e.edge_up ?? 0, e.edge_down ?? 0)
  let borderColor = 'border-l-transparent'
  let badge: React.ReactNode = null

  if (e.decision === 'TRADE') {
    borderColor = 'border-l-up'
    badge = <span className="text-up font-semibold">TRADE {e.direction} ${e.size_usdc.toFixed(2)} (K={(e.half_kelly ?? 0).toFixed(1)}%)</span>
  } else if (edgeBest > 0) {
    borderColor = 'border-l-warn'
    badge = <span className="text-warn font-semibold">SKIP</span>
  } else {
    badge = <span className="text-text-dim">SKIP</span>
  }

  const tag = stratTag.latency_arb

  return (
    <div className={`flex items-baseline gap-1.5 px-2 py-0.5 border-l-2 ${borderColor} hover:bg-surface-2 transition-colors`}>
      <span className="text-text-dim shrink-0 w-12">{e.timestamp}</span>
      <span className={`text-[0.5rem] ${tag.color}`}>{tag.label}</span>
      <span className="text-text-secondary">[{e.symbol}]</span>
      <span className={`font-semibold ${(e.price_change_pct ?? 0) >= 0 ? 'text-up' : 'text-down'}`}>
        Δ{(e.price_change_pct ?? 0) >= 0 ? '+' : ''}{(e.price_change_pct ?? 0).toFixed(2)}%
      </span>
      <span className="text-text-dim">
        edge {(e.edge_up ?? 0) >= 0 ? '+' : ''}{((e.edge_up ?? 0) * 100).toFixed(1)}%/{(e.edge_down ?? 0) >= 0 ? '+' : ''}{((e.edge_down ?? 0) * 100).toFixed(1)}%
      </span>
      <span>→</span>
      {badge}
      {e.decision === 'SKIP' && e.reason && (
        <span className="text-text-dim whitespace-nowrap truncate max-w-[18rem]">({e.reason})</span>
      )}
    </div>
  )
}

function StrikeMonoEntry({ e }: { e: QuantLogEntry }) {
  const tag = stratTag.strike_mono
  const lowK = (e.low_strike ?? 0) >= 1000 ? `${((e.low_strike ?? 0) / 1000).toFixed(0)}k` : `${(e.low_strike ?? 0).toFixed(0)}`
  const highK = (e.high_strike ?? 0) >= 1000 ? `${((e.high_strike ?? 0) / 1000).toFixed(0)}k` : `${(e.high_strike ?? 0).toFixed(0)}`

  let borderColor = 'border-l-transparent'
  let badge: React.ReactNode = null

  if (e.decision === 'TRADE') {
    borderColor = 'border-l-up'
    badge = <span className="text-up font-semibold">TRADE SPREAD ${e.size_usdc.toFixed(2)}</span>
  } else if ((e.violation_edge ?? 0) > 0) {
    borderColor = 'border-l-warn'
    badge = <span className="text-warn font-semibold">SKIP</span>
  } else {
    badge = <span className="text-text-dim">SKIP</span>
  }

  return (
    <div className={`flex items-baseline gap-1.5 px-2 py-0.5 border-l-2 ${borderColor} hover:bg-surface-2 transition-colors`}>
      <span className="text-text-dim shrink-0 w-12">{e.timestamp}</span>
      <span className={`text-[0.5rem] ${tag.color}`}>{tag.label}</span>
      <span className="text-text-secondary">[{e.symbol}]</span>
      <span className="text-text-primary font-semibold">
        {lowK}/{highK}
      </span>
      <span className={`${(e.violation_edge ?? 0) > 0 ? 'text-warn' : 'text-text-dim'}`}>
        violation {((e.violation_edge ?? 0) * 100).toFixed(1)}%
      </span>
      <span>→</span>
      {badge}
      {e.decision === 'SKIP' && e.reason && (
        <span className="text-text-dim whitespace-nowrap truncate max-w-[18rem]">({e.reason})</span>
      )}
    </div>
  )
}
