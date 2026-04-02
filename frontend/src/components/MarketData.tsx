import { useStore } from '../store'

export default function MarketData() {
  const bot = useStore((s) => s.bot)

  return (
    <div className="bg-surface-1 border border-border rounded flex items-center h-full px-4 py-1.5 gap-4">
      <span className="text-[0.5rem] text-text-dim uppercase tracking-widest font-medium shrink-0">
        Market Feed
      </span>
      <div className="w-px h-4 bg-border" />
      <PriceTicker symbol="BTC" price={bot?.btc_price ?? 0} change={bot?.btc_change ?? 0} />
      <PriceTicker symbol="ETH" price={bot?.eth_price ?? 0} change={bot?.eth_change ?? 0} />
    </div>
  )
}

function PriceTicker({ symbol, price, change }: { symbol: string; price: number; change: number }) {
  const up = change >= 0
  const arrow = up ? '▲' : '▼'
  const color = up ? 'text-up' : 'text-down'

  return (
    <div className="flex items-center gap-2">
      <span className="text-[0.6rem] text-text-secondary font-semibold tracking-wide">{symbol}</span>
      <span className="font-mono text-[0.75rem] text-text-primary font-medium tabular-nums">
        {price > 0
          ? `$${price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
          : '—'}
      </span>
      {price > 0 && (
        <span className={`font-mono text-[0.55rem] ${color} flex items-center gap-0.5`}>
          <span className="text-[0.45rem]">{arrow}</span>
          {Math.abs(change).toFixed(3)}%
        </span>
      )}
    </div>
  )
}
