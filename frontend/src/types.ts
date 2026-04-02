// ═══ NEXUS TypeScript Types — mirrors Python dataclasses ═══

export interface BotState {
  status: 'stopped' | 'paper' | 'live' | 'halted'
  halt_reason: string
  started_at: string | null
  balance: number
  initial_balance: number
  peak_balance: number
  total_pnl: number
  total_pnl_pct: number
  win_rate: number
  total_trades: number
  wins: number
  losses: number
  drawdown: number
  daily_pnl: number
  daily_pnl_pct: number
  btc_price: number
  btc_change: number
  eth_price: number
  eth_change: number
  positions: Position[]
}

export interface Position {
  trade_id: number
  symbol: string
  direction: string
  size_usdc: number
  shares: number
  entry_prob: number
  win_prob: number
  entered_at: number
  held_s: number
  market_id: string
  contract_name: string
  strategy: string
  status: 'BUYING' | 'HOLDING' | 'SELLING'
}

export interface Trade {
  id: number
  timestamp: string
  symbol: string
  direction: string
  size_usdc: number
  entry_prob: number
  exit_prob: number
  pnl: number
  win: boolean
  resolved: boolean
  market_id: string
  contract_name: string
  strategy: string
}

export interface QuantLogEntry {
  timestamp: string
  symbol: string
  strategy: string
  // Latency arb fields
  price_change_pct?: number
  up_mid?: number
  down_mid?: number
  implied_up?: number
  implied_down?: number
  edge_up?: number
  edge_down?: number
  kelly_frac?: number
  half_kelly?: number
  // Strike mono fields
  expiry?: string
  low_strike?: number
  high_strike?: number
  low_prob?: number
  high_prob?: number
  violation_edge?: number
  // Common fields
  decision: 'TRADE' | 'SKIP'
  reason: string
  direction?: string
  size_usdc: number
}

export interface PnlHistoryPoint {
  ts: string
  balance: number
}

export interface Config {
  edge_threshold: number
  max_position_pct: number
  daily_loss_limit: number
  total_drawdown_kill: number
  min_price_change_pct: number
  min_ask_depth_usdc: number
  kelly_cap: number
  sigmoid_k: number
  sigmoid_scale: number
  edge_confidence: number
  initial_balance: number
  paper_mode: boolean
  check_interval_s: number
  // Strategy flags
  latency_arb_enabled: boolean
  strike_mono_enabled: boolean
  // Strike Monotonicity params
  sm_min_violation_edge: number
  sm_scan_interval_s: number
  sm_max_position_pct: number
  sm_max_spread_width: number
}

export interface LogEntry {
  ts: string
  level: string
  name: string
  message: string
}
