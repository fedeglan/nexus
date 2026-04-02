/**
 * Inline help tooltip — hover over the "?" to see an explanation.
 * Uses the native title attribute so the tooltip is never clipped by
 * overflow containers (scroll panels, panels, etc.).
 */
export default function HelpTip({ text }: { text: string }) {
  return (
    <span className="inline-flex ml-1 align-middle" title={text}>
      <span
        className="w-3 h-3 rounded-full border border-text-dim/40 text-text-dim
                   text-[0.4rem] flex items-center justify-center cursor-help
                   hover:border-accent hover:text-accent transition-colors"
      >?</span>
    </span>
  )
}
