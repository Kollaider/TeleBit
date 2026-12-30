import { Badge } from "@/components/ui/badge"
import {
  Card,
  CardAction,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import type { DashboardStats } from "@/lib/types"
import { TrendingDownIcon, TrendingUpIcon } from "lucide-react"

function formatPnl(value: number) {
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}`
}

function pnlTone(value: number) {
  return value >= 0 ? "text-emerald-500" : "text-rose-500"
}

function PeriodRow({ label, value }: { label: string; value: number }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <span className="text-muted-foreground">{label}</span>
      <span className={`font-mono tabular-nums ${pnlTone(value)}`}>{formatPnl(value)}</span>
    </div>
  )
}

export function SectionCards({ stats }: { stats: DashboardStats }) {
  const pnlPositive = stats.pnl_usdt >= 0
  const pnlToday = Number(stats.pnl_today ?? 0)
  const pnlWeek = Number(stats.pnl_week ?? 0)
  const pnlMonth = Number(stats.pnl_month ?? 0)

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
          Живые позиции на Bybit
        </CardFooter>
      </Card>
      <Card className="@container/card relative cursor-pointer">
        <Popover>
          <PopoverTrigger asChild>
            <button
              type="button"
              className="absolute inset-0 z-10 rounded-xl border-0 bg-transparent p-0"
              aria-label="Показать PnL за сегодня, неделю и месяц"
            />
          </PopoverTrigger>
          <CardHeader>
            <CardDescription>Общий PnL, USDT</CardDescription>
            <CardTitle
              className={`font-mono text-2xl font-semibold tabular-nums ${pnlTone(stats.pnl_usdt)}`}
            >
              {formatPnl(stats.pnl_usdt)}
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
          <PopoverContent
            align="start"
            className="w-[var(--radix-popover-trigger-width)] border-zinc-800 bg-zinc-900 p-4 shadow-none"
          >
            <div className="text-sm text-muted-foreground">PnL по периодам, USDT</div>
            <PeriodRow label="Сегодня" value={pnlToday} />
            <PeriodRow label="Эта неделя" value={pnlWeek} />
            <PeriodRow label="Этот месяц" value={pnlMonth} />
          </PopoverContent>
        </Popover>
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
