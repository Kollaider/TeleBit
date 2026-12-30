import * as React from "react"
import { Area, AreaChart, CartesianGrid, XAxis, YAxis } from "recharts"

import { useIsMobile } from "@/hooks/use-mobile"
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  ChartContainer,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from "@/components/ui/chart"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  ToggleGroup,
  ToggleGroupItem,
} from "@/components/ui/toggle-group"
import type { PnlPoint } from "@/lib/types"
import { zeroSplitOffset } from "@/lib/chart-zero"

const chartConfig = {
  pnl: {
    label: "PnL",
    color: "#10b981",
  },
} satisfies ChartConfig

const PNL_GREEN = "#10b981"
const PNL_RED = "#f43f5e"

export function ChartAreaInteractive({ data }: { data: PnlPoint[] }) {
  const isMobile = useIsMobile()
  const [timeRange, setTimeRange] = React.useState("30d")

  React.useEffect(() => {
    if (isMobile) {
      setTimeRange("7d")
    }
  }, [isMobile])

  const filteredData = React.useMemo(() => {
    const days = timeRange === "7d" ? 7 : timeRange === "14d" ? 14 : 30
    return data.slice(-days)
  }, [data, timeRange])
  const pnlZeroOffset = zeroSplitOffset(filteredData.map((point) => point.pnl))

  return (
    <Card className="@container/card border-zinc-800 bg-zinc-900/50 shadow-none">
      <CardHeader>
        <CardTitle>Кривая доходности</CardTitle>
        <CardDescription>
          PnL по дням, USDT
        </CardDescription>
        <CardAction>
          <ToggleGroup
            type="single"
            value={timeRange}
            onValueChange={(value) => {
              if (value) setTimeRange(value)
            }}
            variant="outline"
            className="hidden *:data-[slot=toggle-group-item]:px-4! @[767px]/card:flex"
          >
            <ToggleGroupItem value="30d">30 дней</ToggleGroupItem>
            <ToggleGroupItem value="14d">14 дней</ToggleGroupItem>
            <ToggleGroupItem value="7d">7 дней</ToggleGroupItem>
          </ToggleGroup>
          <Select value={timeRange} onValueChange={setTimeRange}>
            <SelectTrigger
              className="flex w-40 **:data-[slot=select-value]:block **:data-[slot=select-value]:truncate @[767px]/card:hidden"
              size="sm"
              aria-label="Период графика"
            >
              <SelectValue placeholder="30 дней" />
            </SelectTrigger>
            <SelectContent className="rounded-xl">
              <SelectItem value="30d" className="rounded-lg">
                30 дней
              </SelectItem>
              <SelectItem value="14d" className="rounded-lg">
                14 дней
              </SelectItem>
              <SelectItem value="7d" className="rounded-lg">
                7 дней
              </SelectItem>
            </SelectContent>
          </Select>
        </CardAction>
      </CardHeader>
      <CardContent className="px-2 pt-4 sm:px-6 sm:pt-6">
        <ChartContainer
          config={chartConfig}
          className="aspect-auto h-[250px] w-full"
        >
          <AreaChart data={filteredData}>
            <defs>
              <linearGradient id="fillPnl" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={PNL_GREEN} stopOpacity={0.8} />
                <stop offset={`${pnlZeroOffset * 100}%`} stopColor={PNL_GREEN} stopOpacity={0.1} />
                <stop offset={`${pnlZeroOffset * 100}%`} stopColor={PNL_RED} stopOpacity={0.1} />
                <stop offset="100%" stopColor={PNL_RED} stopOpacity={0.8} />
              </linearGradient>
              <linearGradient id="strokePnl" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={PNL_GREEN} />
                <stop offset={`${pnlZeroOffset * 100}%`} stopColor={PNL_GREEN} />
                <stop offset={`${pnlZeroOffset * 100}%`} stopColor={PNL_RED} />
                <stop offset="100%" stopColor={PNL_RED} />
              </linearGradient>
            </defs>
            <CartesianGrid vertical={false} />
            <YAxis
              tickLine={false}
              axisLine={false}
              width={56}
              domain={[
                (dataMin: number) => Math.min(0, dataMin),
                (dataMax: number) => Math.max(0, dataMax),
              ]}
              tickFormatter={(value) => Number(value).toFixed(0)}
              tick={{ className: "font-mono tabular-nums" }}
            />
            <XAxis
              dataKey="date"
              tickLine={false}
              axisLine={false}
              tickMargin={8}
              minTickGap={32}
              tickFormatter={(value) => {
                const date = new Date(value)
                return date.toLocaleDateString("ru-RU", {
                  month: "short",
                  day: "numeric",
                })
              }}
            />
            <ChartTooltip
              cursor={false}
              content={
                <ChartTooltipContent
                  labelFormatter={(value) =>
                    new Date(value).toLocaleDateString("ru-RU", {
                      month: "short",
                      day: "numeric",
                    })
                  }
                  indicator="dot"
                />
              }
            />
            <Area
              dataKey="pnl"
              type="natural"
              fill="url(#fillPnl)"
              stroke="url(#strokePnl)"
            />
          </AreaChart>
        </ChartContainer>
      </CardContent>
    </Card>
  )
}
