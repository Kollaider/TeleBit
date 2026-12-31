import { Bar, BarChart, CartesianGrid, Cell, ReferenceLine, XAxis, YAxis } from "recharts"

import type { BacktestTrade } from "@/lib/types"
import { formatTradeReason } from "@/lib/trade-reason"
import {
  ChartContainer,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from "@/components/ui/chart"

const chartConfig = {
  pnl: { label: "PnL %", color: "#a1a1aa" },
} satisfies ChartConfig

const WIN = "#10b981"
const LOSS = "#f43f5e"
const IDLE = "#3f3f46"

export function TradePnlChart({
  trades,
  activeIndex,
  onSelect,
}: {
  trades: BacktestTrade[]
  activeIndex: number
  onSelect: (index: number) => void
}) {
  const data = trades.map((trade, index) => ({
    index,
    label: `${index + 1}`,
    symbol: trade.symbol,
    side: trade.side === "BUY" ? "Long" : "Short",
    pnl: Number(trade.pnl_pct || 0),
    pnlUsdt: trade.pnl_usdt,
    reason: formatTradeReason(trade),
  }))

  return (
    <ChartContainer config={chartConfig} className="aspect-auto h-[280px] w-full">
      <BarChart
        data={data}
        margin={{ left: 4, right: 8, top: 8, bottom: 0 }}
        onClick={(state) => {
          const index = Number(state?.activeTooltipIndex)
          if (Number.isFinite(index)) onSelect(index)
        }}
      >
        <CartesianGrid vertical={false} />
        <XAxis
          dataKey="label"
          tickLine={false}
          axisLine={false}
          minTickGap={8}
          tick={{ className: "font-mono tabular-nums" }}
        />
        <YAxis
          tickLine={false}
          axisLine={false}
          width={56}
          tick={{ className: "font-mono tabular-nums" }}
          tickFormatter={(value) => `${Number(value).toFixed(0)}%`}
        />
        <ReferenceLine y={0} stroke="#52525b" />
        <ChartTooltip
          content={
            <ChartTooltipContent
              labelFormatter={(_, payload) => {
                const row = payload?.[0]?.payload as (typeof data)[number] | undefined
                if (!row) return ""
                return `${row.symbol} · ${row.side} · ${row.reason}`
              }}
              formatter={(value, _name, item) => {
                const row = item?.payload as (typeof data)[number] | undefined
                const usd =
                  row?.pnlUsdt != null
                    ? `${row.pnlUsdt >= 0 ? "+" : ""}${row.pnlUsdt.toFixed(2)} USDT · `
                    : ""
                return (
                  <span className="font-mono tabular-nums">
                    {usd}
                    {Number(value) >= 0 ? "+" : ""}
                    {Number(value).toFixed(2)}%
                  </span>
                )
              }}
            />
          }
        />
        <Bar
          dataKey="pnl"
          radius={[2, 2, 0, 0]}
          cursor="pointer"
          isAnimationActive={false}
          onClick={(entry, index) => {
            const payloadIndex = Number(
              (entry as { index?: number; payload?: { index?: number } }).payload?.index ??
                (entry as { index?: number }).index ??
                index,
            )
            if (Number.isFinite(payloadIndex)) onSelect(payloadIndex)
          }}
        >
          {data.map((item) => (
            <Cell
              key={`${item.symbol}-${item.index}`}
              fill={item.pnl === 0 ? IDLE : item.pnl > 0 ? WIN : LOSS}
              fillOpacity={item.index === activeIndex ? 1 : 0.45}
              stroke={item.index === activeIndex ? "#e4e4e7" : IDLE}
              strokeWidth={item.index === activeIndex ? 1 : 0}
              cursor="pointer"
              onClick={() => onSelect(item.index)}
            />
          ))}
        </Bar>
      </BarChart>
    </ChartContainer>
  )
}
