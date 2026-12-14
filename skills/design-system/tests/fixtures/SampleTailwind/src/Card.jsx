import { cva } from 'class-variance-authority'
import { cn } from './cn'

const badge = cva('inline-flex rounded-full px-2 text-xs', {
  variants: { tone: { info: 'bg-blue-50 text-blue-700', danger: 'bg-[#FDECEC] text-red-700' } },
})

export function Card({ quiet, children }) {
  return (
    <div className={cn('rounded-card bg-white p-6 shadow-md', quiet && 'shadow-none opacity-80')}>
      <h2 className={`text-lg font-semibold ${quiet ? 'text-gray-500' : 'text-ink'}`}>{children}</h2>
      <button className="transition-colors duration-200 ease-out text-primary hover:underline">More</button>
    </div>
  )
}
