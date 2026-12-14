import { Badge } from '../components/Badge'
import { Card } from '../components/Card'

function Stat({ value }: { value: number }) {
  return <Card><Badge label={String(value)} tone="warning" /></Card>
}

export default function Home() {
  return (
    <main>
      <Stat value={3} />
      <Badge label="New" />
    </main>
  )
}
