import { useEffect, useRef, useState } from 'react'
import { createChart, AreaSeries, ColorType, type IChartApi, type ISeriesApi } from 'lightweight-charts'
import { api } from '../api'
import Panel from './Panel'

export default function PortfolioChart() {
  const wrapperRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<HTMLDivElement>(null)
  const chartApi = useRef<IChartApi | null>(null)
  const seriesRef = useRef<ISeriesApi<'Area'> | null>(null)
  const [timeframe, setTimeframe] = useState('all')

  useEffect(() => {
    if (!chartRef.current || !wrapperRef.current) return

    const chart = createChart(chartRef.current, {
      width: wrapperRef.current.clientWidth,
      height: wrapperRef.current.clientHeight,
      layout: {
        background: { type: ColorType.Solid, color: 'transparent' },
        textColor: '#464c58',
        fontFamily: "'JetBrains Mono', monospace",
        fontSize: 10,
      },
      grid: {
        vertLines: { visible: false },
        horzLines: { color: '#1e232c' },
      },
      crosshair: {
        horzLine: { color: '#2a3040', labelBackgroundColor: '#181c23' },
        vertLine: { color: '#2a3040', labelBackgroundColor: '#181c23' },
      },
      rightPriceScale: { borderColor: '#1e232c' },
      timeScale: { borderColor: '#1e232c', timeVisible: true },
      handleScroll: false,
      handleScale: false,
    })

    const series = chart.addSeries(AreaSeries, {
      lineColor: '#26a69a',
      topColor: 'rgba(38, 166, 154, 0.08)',
      bottomColor: 'rgba(38, 166, 154, 0.01)',
      lineWidth: 2,
      priceFormat: { type: 'custom', formatter: (p: number) => `$${p.toFixed(2)}` },
    })

    chartApi.current = chart
    seriesRef.current = series

    // Resize both width AND height
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const { width, height } = entry.contentRect
        if (width > 0 && height > 0) {
          chart.applyOptions({ width, height })
        }
      }
    })
    ro.observe(wrapperRef.current)

    return () => { ro.disconnect(); chart.remove() }
  }, [])

  useEffect(() => {
    const load = async () => {
      try {
        const { history } = await api.getPnlHistory(timeframe)
        if (!seriesRef.current || !history?.length) return

        const seen = new Set<number>()
        const data = history
          .map((h: any) => ({
            time: Math.floor(new Date(h.ts).getTime() / 1000) as any,
            value: h.balance,
          }))
          .filter((d: any) => {
            if (seen.has(d.time)) return false
            seen.add(d.time)
            return true
          })

        if (data.length > 0) {
          const isUp = data[data.length - 1].value >= data[0].value
          seriesRef.current.applyOptions({
            lineColor: isUp ? '#26a69a' : '#ef5350',
            topColor: isUp ? 'rgba(38,166,154,0.08)' : 'rgba(239,83,80,0.08)',
            bottomColor: isUp ? 'rgba(38,166,154,0.01)' : 'rgba(239,83,80,0.01)',
          })
          seriesRef.current.setData(data)
          chartApi.current?.timeScale().fitContent()
        }
      } catch { /* API not ready */ }
    }
    load()
    const iv = setInterval(load, 10000)
    return () => clearInterval(iv)
  }, [timeframe])

  const tfs = ['1h', '4h', '1d', '1w', 'all']

  return (
    <Panel title="Portfolio" right={
      <div className="flex gap-0.5">
        {tfs.map((tf) => (
          <button key={tf} onClick={() => setTimeframe(tf)}
            className={`px-1.5 py-0.5 text-[0.55rem] font-mono uppercase rounded-sm transition-colors
              ${timeframe === tf ? 'text-text-primary bg-surface-3' : 'text-text-dim hover:text-text-secondary'}`}
          >{tf}</button>
        ))}
      </div>
    }>
      {/* Wrapper fills Panel body; chart canvas renders inside */}
      <div ref={wrapperRef} className="w-full h-full overflow-hidden">
        <div ref={chartRef} />
      </div>
    </Panel>
  )
}
