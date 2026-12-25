import { Badge } from "@/components/ui/badge"
import {
  Card,
  CardAction,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import type { DashboardStats } from "@/lib/types"
import { TrendingDownIcon, TrendingUpIcon } from "lucide-react"

export function SectionCards({ stats }: { stats: DashboardStats }) {
  const pnlPositive = stats.pnl_usdt >= 0
  return (
    <div className="grid grid-cols-1 gap-3 px-4 *:data-[slot=card]:border *:data-[slot=card]:border-zinc-800 *:data-[slot=card]:bg-zinc-900/50 *:data-[slot=card]:shadow-none lg:px-6 @xl/main:grid-cols-2 @5xl/main:grid-cols-4">
      <Card className="@container/card">
        <CardHeader>
          <CardDescription>Всего сигналов</CardDescription>
          <CardTitle className="font-mono text-2xl font-semibold tabular-nums">
            {stats.total_signals}
          </CardTitle>
        </CardHeader>
        <CardFooter className="text-sm text-muted-foreground">
          Распознанные сообщения каналов
        </CardFooter>
      </Card>
      <Card className="@container/card">
        <CardHeader>
          <CardDescription>Открытых позиций</CardDescription>
          <CardTitle className="font-mono text-2xl font-semibold tabular-nums">
            {stats.open_positions}
          </CardTitle>
        </CardHeader>
        <CardFooter className="text-sm text-muted-foreground">
          Сделки в статусе recognized / executed
        </CardFooter>
      </Card>
      <Card className="@container/card">
        <CardHeader>
          <CardDescription>Общий PnL, USDT</CardDescription>
          <CardTitle
            className={`font-mono text-2xl font-semibold tabular-nums ${pnlPositive ? "text-emerald-500" : "text-rose-500"}`}
          >
            {pnlPositive ? "+" : ""}
            {stats.pnl_usdt.toFixed(2)}
          </CardTitle>
          <CardAction>
            <Badge variant="outline">
              {pnlPositive ? <TrendingUpIcon /> : <TrendingDownIcon />}
              {pnlPositive ? "плюс" : "минус"}
            </Badge>
          </CardAction>
        </CardHeader>
        <CardFooter className="text-sm text-muted-foreground">
          Сумма зафиксированного результата
        </CardFooter>
      </Card>
      <Card className="@container/card">
        <CardHeader>
          <CardDescription>Winrate</CardDescription>
          <CardTitle className="font-mono text-2xl font-semibold tabular-nums">
            {stats.winrate}%
          </CardTitle>
        </CardHeader>
        <CardFooter className="text-sm text-muted-foreground">
          Доля закрытых прибыльных сделок
        </CardFooter>
      </Card>
    </div>
  )
}
