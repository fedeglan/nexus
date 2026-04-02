import { useState } from 'react'
import { useStore } from '../store'
import { api } from '../api'
import Panel from './Panel'
import HelpTip from './HelpTip'

export default function Controls() {
  const bot = useStore((s) => s.bot)
  const activeTab = useStore((s) => s.activeStrategyTab)
  const setActiveTab = useStore((s) => s.setActiveStrategyTab)
  const [paperMode, setPaperMode] = useState(true)
  const [paperBalance, setPaperBalance] = useState(1000)

  // Latency arb parameters
  const [edge, setEdge] = useState(0.03)
  const [maxPos, setMaxPos] = useState(0.08)
  const [dailyLoss, setDailyLoss] = useState(0.20)
  const [minMove, setMinMove] = useState(0.03)
  const [minVol24h, setMinVol24h] = useState(1000)
  const [kellyCap, setKellyCap] = useState(0.5)
  const [totalDDKill, setTotalDDKill] = useState(0.40)
  const [sigmoidK, setSigmoidK] = useState(4.0)
  const [sigmoidScale, setSigmoidScale] = useState(2.0)
  const [edgeConfidence, setEdgeConfidence] = useState(0.5)

  // Strike mono parameters
  const [smMinEdge, setSmMinEdge] = useState(0.03)
  const [smScanInterval, setSmScanInterval] = useState(30)
  const [smMaxPos, setSmMaxPos] = useState(0.06)
  const [smMaxSpread, setSmMaxSpread] = useState(10000)

  // Strategy enable flags
  const [latArbEnabled, setLatArbEnabled] = useState(true)
  const [strikeMonoEnabled, setStrikeMonoEnabled] = useState(false)

  const [msg, setMsg] = useState('')

  const status = bot?.status ?? 'stopped'
  const flash = (t: string) => { setMsg(t); setTimeout(() => setMsg(''), 3000) }

  const toggleStrategy = async (strategy: 'latency_arb' | 'strike_mono') => {
    if (strategy === 'latency_arb') {
      const next = !latArbEnabled
      setLatArbEnabled(next)
      await api.updateConfig({ latency_arb_enabled: next })
      flash(next ? 'Latency arb ON' : 'Latency arb OFF')
    } else {
      const next = !strikeMonoEnabled
      setStrikeMonoEnabled(next)
      await api.updateConfig({ strike_mono_enabled: next })
      flash(next ? 'Strike arb ON' : 'Strike arb OFF')
    }
  }

  return (
    <Panel title="Command">
      <div className="h-full flex flex-col text-[0.65rem]">

        {/* Engine controls */}
        <div className="px-3 py-1.5 border-b border-border">
          <div className="flex gap-1">
            <CmdBtn label="START" color="up"
              active={status === 'paper' || status === 'live'}
              onClick={async () => {
                const res: any = await api.start(paperMode, paperMode ? paperBalance : undefined)
                flash(res.status === 'started' ? `Started — ${res.mode}` : res.message || res.status)
              }} />
            <CmdBtn label="KILL" color="down"
              onClick={async () => { await api.stop(); flash('Killed — positions liquidated') }} />
          </div>
          <div className="flex items-center gap-3 mt-1.5">
            <ModeChip label="PAPER" active={paperMode} onClick={() => setPaperMode(true)} />
            <HelpTip text="Simulated trading with virtual balance. No real money at risk." />
            <ModeChip label="LIVE" active={!paperMode} onClick={() => setPaperMode(false)} />
            <HelpTip text="Real trading on Polymarket. Requires private key and real USDC." />
            <div className="flex-1" />
            {paperMode && <>
              <span className="text-text-dim text-[0.5rem]">BAL</span>
              <input type="number" value={paperBalance}
                onChange={(e) => setPaperBalance(Number(e.target.value))}
                className="w-14 text-[0.6rem] font-mono bg-surface-0 text-text-primary border border-border
                           rounded-sm px-1.5 py-0.5 text-right focus:border-accent focus:outline-none transition-colors" />
            </>}
          </div>
        </div>

        {/* Strategy toggles */}
        <div className="px-3 py-1.5 border-b border-border">
          <span className="text-text-dim uppercase tracking-widest text-[0.5rem]">Strategies</span>
          <div className="flex items-center gap-2 mt-1">
            <StrategyToggle label="Latency Arb" enabled={latArbEnabled}
              onClick={() => toggleStrategy('latency_arb')} />
            <HelpTip text="Trades when Binance price moves before Polymarket odds update. Reactive, high-frequency." />
            <StrategyToggle label="Strike Arb" enabled={strikeMonoEnabled}
              onClick={() => toggleStrategy('strike_mono')} />
            <HelpTip text="Detects mispriced strike levels across same-expiry markets. Pairs trade, periodic scanner." />
          </div>
        </div>

        {/* Scrollable middle: Parameters */}
        <div className="flex-1 overflow-y-auto overflow-x-hidden">

          {/* Parameter tab header */}
          <div className="px-3 py-1.5 border-b border-border">
            <div className="flex items-center mb-1">
              <span className="text-text-dim uppercase tracking-widest text-[0.5rem]">Parameters</span>
              <div className="flex gap-0.5 ml-2">
                <TabChip label="Latency" active={activeTab === 'latency_arb'}
                  onClick={() => setActiveTab('latency_arb')} />
                <TabChip label="Strike" active={activeTab === 'strike_mono'}
                  onClick={() => setActiveTab('strike_mono')} />
              </div>
              {activeTab === 'latency_arb' && (
                <div className="flex gap-1 ml-auto items-center">
                  <HelpTip text="Quick presets that adjust latency arb parameters to predefined risk profiles." />
                  {(['conservative', 'moderate', 'aggressive'] as const).map((p) => (
                    <button key={p} onClick={() => {
                      api.preset(p)
                      const v = { conservative: [0.05, 0.04, 0.10, 0.05], moderate: [0.03, 0.08, 0.20, 0.03], aggressive: [0.015, 0.12, 0.40, 0.01] }
                      const [e, m, d, mm] = v[p]; setEdge(e); setMaxPos(m); setDailyLoss(d); setMinMove(mm)
                      flash(p)
                    }}
                      className="px-1.5 py-0.5 text-[0.45rem] uppercase tracking-wider text-text-dim
                                 bg-surface-0 border border-border rounded-sm
                                 hover:text-text-secondary hover:border-border-hover transition-colors"
                    >{p.slice(0, 3)}</button>
                  ))}
                </div>
              )}
            </div>

            {/* Latency arb parameters */}
            {activeTab === 'latency_arb' && (
              <>
                <Slider label="Edge Threshold" value={edge} min={0.01} max={0.10} step={0.005}
                  format={(v) => `${(v * 100).toFixed(1)}%`} onChange={setEdge}
                  help="Minimum probability divergence between model and market to trigger a trade." />
                <Slider label="Max Position" value={maxPos} min={0.02} max={0.15} step={0.01}
                  format={(v) => `${(v * 100).toFixed(0)}%`} onChange={setMaxPos}
                  help="Maximum size of a single trade as % of portfolio balance." />
                <Slider label="Daily Loss Limit" value={dailyLoss} min={0.05} max={0.50} step={0.05}
                  format={(v) => `${(v * 100).toFixed(0)}%`} onChange={setDailyLoss}
                  help="Maximum cumulative loss in a day before the bot halts." />
                <Slider label="Min Price Move" value={minMove} min={0.001} max={0.20} step={0.001}
                  format={(v) => `${v.toFixed(3)}%`} onChange={setMinMove}
                  help="Minimum Binance price change (%) to evaluate for opportunities." />
              </>
            )}

            {/* Strike mono parameters */}
            {activeTab === 'strike_mono' && (
              <>
                <Slider label="Min Violation" value={smMinEdge} min={0.01} max={0.10} step={0.005}
                  format={(v) => `${(v * 100).toFixed(1)}%`} onChange={setSmMinEdge}
                  help="Minimum probability difference between mispriced strikes to trigger a spread trade." />
                <Slider label="Max Strike Dist" value={smMaxSpread} min={1000} max={50000} step={1000}
                  format={(v) => v >= 1000 ? `$${(v / 1000).toFixed(0)}k` : `$${v.toFixed(0)}`} onChange={setSmMaxSpread}
                  help="Maximum dollar distance between strikes to consider as a tradeable pair." />
                <Slider label="Scan Interval" value={smScanInterval} min={10} max={120} step={5}
                  format={(v) => `${v.toFixed(0)}s`} onChange={setSmScanInterval}
                  help="How often (seconds) to scan for new monotonicity violations." />
                <Slider label="Max Position" value={smMaxPos} min={0.02} max={0.15} step={0.01}
                  format={(v) => `${(v * 100).toFixed(0)}%`} onChange={setSmMaxPos}
                  help="Maximum size of a spread trade as % of portfolio balance." />
              </>
            )}
          </div>

          {/* Risk management (shared, only show for latency arb tab) */}
          {activeTab === 'latency_arb' && (
            <>
              <div className="px-3 py-1.5 border-b border-border">
                <span className="text-text-dim uppercase tracking-widest text-[0.5rem]">Risk</span>
                <div className="mt-1">
                  <Slider label="Kelly Cap" value={kellyCap} min={0.1} max={1.0} step={0.05}
                    format={(v) => `${(v * 100).toFixed(0)}%`} onChange={setKellyCap}
                    help="Upper bound on Kelly Criterion fraction. Lower = more conservative sizing." />
                  <Slider label="Drawdown Kill" value={totalDDKill} min={0.10} max={0.60} step={0.05}
                    format={(v) => `${(v * 100).toFixed(0)}%`} onChange={setTotalDDKill}
                    help="Total drawdown from peak that triggers emergency halt." />
                </div>
              </div>

              {/* Sigmoid calibration */}
              <div className="px-3 py-1.5 border-b border-border">
                <span className="text-text-dim uppercase tracking-widest text-[0.5rem]">Model</span>
                <div className="mt-1">
                  <Slider label="Sigmoid K" value={sigmoidK} min={1.0} max={10.0} step={0.5}
                    format={(v) => v.toFixed(1)} onChange={setSigmoidK}
                    help="Steepness of the sigmoid curve mapping price moves to probabilities. Higher = more aggressive." />
                  <Slider label="Sigmoid Scale" value={sigmoidScale} min={0.5} max={5.0} step={0.25}
                    format={(v) => v.toFixed(2)} onChange={setSigmoidScale}
                    help="Price move amplitude (%) that maps to 1.0 normalized input. Larger = flatter response." />
                  <Slider label="Edge Confidence" value={edgeConfidence} min={0.0} max={1.0} step={0.05}
                    format={(v) => `${(v * 100).toFixed(0)}%`} onChange={setEdgeConfidence}
                    help="How much to trust the model. Blends signal toward 50% — lower = more conservative." />
                </div>
              </div>

              {/* Liquidity filters */}
              <div className="px-3 py-1.5 border-b border-border">
                <span className="text-text-dim uppercase tracking-widest text-[0.5rem]">Liquidity</span>
                <div className="mt-1">
                  <Slider label="Min Vol 24h" value={minVol24h} min={100} max={50000} step={100}
                    format={(v) => v >= 1000 ? `$${(v / 1000).toFixed(1)}k` : `$${v.toFixed(0)}`} onChange={setMinVol24h}
                    help="Minimum 24h trading volume on Polymarket to consider a market liquid enough." />
                </div>
              </div>
            </>
          )}

        </div>

        {/* Actions */}
        <div className="px-3 py-1.5 flex items-center gap-2">
          <button onClick={() => {
            if (activeTab === 'latency_arb') {
              api.updateConfig({
                edge_threshold: edge,
                max_position_pct: maxPos,
                daily_loss_limit: dailyLoss,
                min_price_change_pct: minMove,
                min_ask_depth_usdc: minVol24h,
                kelly_cap: kellyCap,
                total_drawdown_kill: totalDDKill,
                sigmoid_k: sigmoidK,
                sigmoid_scale: sigmoidScale,
                edge_confidence: edgeConfidence,
              })
            } else {
              api.updateConfig({
                sm_min_violation_edge: smMinEdge,
                sm_scan_interval_s: smScanInterval,
                sm_max_position_pct: smMaxPos,
                sm_max_spread_width: smMaxSpread,
              })
            }
            flash('Applied')
          }}
            className="px-3 py-1 text-[0.55rem] uppercase tracking-wider font-medium
                       bg-accent/10 text-accent border border-accent/30 rounded-sm
                       hover:bg-accent/20 transition-colors"
          >Apply</button>
          <button onClick={async () => {
            if (!confirm('Reset all trades and metrics?')) return
            await api.reset(paperMode ? paperBalance : undefined)
            flash('Reset')
          }}
            className="px-3 py-1 text-[0.55rem] uppercase tracking-wider
                       text-text-dim border border-border rounded-sm
                       hover:text-text-secondary hover:border-border-hover transition-colors"
          >Reset</button>
          <div className="flex-1" />
          {msg && <span className="text-accent font-mono text-[0.55rem] animate-pulse">{msg}</span>}
        </div>
      </div>
    </Panel>
  )
}

function CmdBtn({ label, color, active, onClick }: {
  label: string; color: 'up' | 'down' | 'neutral'; active?: boolean; onClick: () => void
}) {
  const c = {
    up:      'border-up/40 text-up hover:bg-up/10 hover:border-up',
    down:    'bg-down/80 border-down text-white hover:bg-down',
    neutral: 'border-border text-text-secondary hover:text-text-primary hover:border-border-hover',
  }
  return (
    <button onClick={onClick}
      className={`flex-1 py-1.5 text-[0.6rem] font-semibold uppercase tracking-widest
                  border rounded-sm transition-all cursor-pointer ${c[color]}
                  ${active ? 'ring-1 ring-up/30' : ''}`}
    >{label}</button>
  )
}

function ModeChip({ label, active, onClick }: {
  label: string; active: boolean; onClick: () => void
}) {
  return (
    <button onClick={onClick}
      className={`px-2.5 py-0.5 text-[0.55rem] uppercase tracking-wider rounded-sm transition-all
        ${active
          ? 'bg-accent/15 text-accent border border-accent/30'
          : 'text-text-dim border border-transparent hover:text-text-secondary'}`}
    >{label}</button>
  )
}

function StrategyToggle({ label, enabled, onClick }: {
  label: string; enabled: boolean; onClick: () => void
}) {
  return (
    <button onClick={onClick}
      className={`flex items-center gap-1.5 px-2.5 py-1 text-[0.55rem] uppercase tracking-wider
                  rounded-sm border transition-all cursor-pointer
        ${enabled
          ? 'bg-up/10 text-up border-up/30'
          : 'text-text-dim border-border hover:text-text-secondary hover:border-border-hover'}`}
    >
      <span className={`w-1.5 h-1.5 rounded-full ${enabled ? 'bg-up' : 'bg-text-dim'}`} />
      {label}
    </button>
  )
}

function TabChip({ label, active, onClick }: {
  label: string; active: boolean; onClick: () => void
}) {
  return (
    <button onClick={onClick}
      className={`px-2 py-0.5 text-[0.5rem] uppercase tracking-wider rounded-sm transition-all
        ${active
          ? 'bg-accent/15 text-accent border border-accent/30'
          : 'text-text-dim border border-transparent hover:text-text-secondary'}`}
    >{label}</button>
  )
}

function Slider({ label, value, min, max, step, format, onChange, help }: {
  label: string; value: number; min: number; max: number; step: number
  format: (v: number) => string; onChange: (v: number) => void; help?: string
}) {
  const pct = ((value - min) / (max - min)) * 100
  return (
    <div className="mb-1.5 last:mb-0">
      <div className="flex justify-between mb-0.5">
        <span className="text-text-secondary text-[0.55rem] flex items-center">
          {label}
          {help && <HelpTip text={help} />}
        </span>
        <span className="font-mono text-text-primary text-[0.6rem] font-medium">{format(value)}</span>
      </div>
      <div className="relative h-4 flex items-center group">
        <div className="absolute inset-x-0 h-[3px] bg-border rounded-full" />
        <div className="absolute left-0 h-[3px] bg-accent/60 rounded-full transition-all"
          style={{ width: `${pct}%` }} />
        <input type="range" min={min} max={max} step={step} value={value}
          onChange={(e) => onChange(Number(e.target.value))}
          className="absolute inset-0 w-full opacity-0 cursor-pointer z-10" />
        <div className="absolute w-2.5 h-2.5 bg-surface-0 border-2 border-accent rounded-full
                        shadow-[0_0_0_2px_rgba(92,124,250,0.15)]
                        group-hover:shadow-[0_0_0_3px_rgba(92,124,250,0.25)]
                        transition-shadow pointer-events-none"
          style={{ left: `calc(${pct}% - 5px)` }} />
      </div>
    </div>
  )
}
