import type { ReactNode } from 'react'

type Tone = 'neutral' | 'success'

interface BadgeProps {
  /** What it says */
  label: string
  tone?: Tone
  size?: 'sm' | 'md'
  onClick?: (e: MouseEvent) => void
  icon?: ReactNode
}

/** A small label for status. */
export const Badge = ({ label, tone = 'neutral', size = 'md', icon }: BadgeProps) => (
  <span className={`badge badge-${tone} badge-${size}`} style={{ color: 'var(--brand)' }}>{icon}{label}</span>
)

export function makeLabel(n: number) {
  return `${n} items`
}
