import type { ReactNode } from 'react'

export default function Panel({
  title,
  right,
  children,
  className = '',
}: {
  title: string
  right?: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <div className={`bg-surface-1 border border-border rounded overflow-hidden h-full flex flex-col ${className}`}>
      <div className="flex items-center justify-between px-3 py-1.5 bg-surface-2 border-b border-border text-[0.6rem] font-medium uppercase tracking-wider text-text-dim shrink-0">
        <span>{title}</span>
        {right && <div className="flex items-center gap-1">{right}</div>}
      </div>
      <div className="flex-1 overflow-hidden">{children}</div>
    </div>
  )
}
