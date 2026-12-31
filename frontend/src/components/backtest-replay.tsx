import { useEffect, useState } from "react"
import { SkipBackIcon, SkipForwardIcon } from "lucide-react"

import type { BacktestTrade } from "@/lib/types"
import { TradePnlChart } from "@/components/trade-pnl-chart"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { ScrollArea } from "@/components/ui/scroll-area"

function compareLabel(value?: string): string {
  if (value === "match") return "Совпадает с каналом"
  if (value === "mismatch") return "Расхождение с каналом"
  return "Канал не дал итог"
}

export function BacktestReplay({
  trades,
  focusMsgId,
}: {
  trades: BacktestTrade[]
  focusMsgId?: number | null
}) {
  const [index, setIndex] = useState(0)
  const trade = trades[index] || null

  useEffect(() => {
    if (focusMsgId == null) return
    const next = trades.findIndex((item) => item.msg_id === focusMsgId)
    if (next >= 0) setIndex(next)
  }, [focusMsgId, trades])

  useEffect(() => {
    if (index >= trades.length) setIndex(0)
  }, [index, trades.length])

  if (!trade) return null

  return (
    <Card className="border-zinc-800 bg-zinc-900/50 shadow-none">
      <CardHeader>
        <CardTitle>Сделки бэктеста</CardTitle>
        <CardDescription>
          {index + 1} / {trades.length} · {trade.symbol} ·{" "}
          {trade.side === "BUY" ? "Long" : "Short"}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={index <= 0}
            onClick={() => setIndex((value) => Math.max(0, value - 1))}
          >
            <SkipBackIcon />
            Назад
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={index >= trades.length - 1}
            onClick={() => setIndex((value) => Math.min(trades.length - 1, value + 1))}
          >
            Вперёд
            <SkipForwardIcon />
          </Button>
          <Badge
            variant="outline"
            className={
              trade.compare === "mismatch"
                ? "border-rose-500/40 text-rose-500"
                : trade.compare === "match"
                  ? "border-emerald-500/40 text-emerald-500"
                  : "border-zinc-700 text-zinc-400"
            }
          >
            {compareLabel(trade.compare)}
          </Badge>
          <span
            className={`font-mono tabular-nums ${trade.pnl_pct >= 0 ? "text-emerald-500" : "text-rose-500"}`}
          >
            {trade.pnl_usdt != null
              ? `${trade.pnl_usdt >= 0 ? "+" : ""}${trade.pnl_usdt.toFixed(2)} USDT · `
              : ""}
            {trade.pnl_pct >= 0 ? "+" : ""}
            {trade.pnl_pct.toFixed(2)}%
          </span>
        </div>

        <TradePnlChart trades={trades} activeIndex={index} onSelect={setIndex} />

        <div className="grid gap-3 lg:grid-cols-2">
          <div className="flex flex-col gap-2">
            <Label>Сообщение сигнала</Label>
            <ScrollArea className="h-40 rounded-md border border-zinc-800 p-3">
              <pre className="whitespace-pre-wrap font-mono text-xs text-zinc-200">
                {trade.text || "Текст сигнала недоступен. Перезапустите бэктест."}
              </pre>
            </ScrollArea>
            <Label>Ответы канала</Label>
            <ScrollArea className="h-32 rounded-md border border-zinc-800 p-3">
              {(trade.channel_updates || []).length ? (
                <ul className="space-y-2 text-xs text-zinc-300">
                  {(trade.channel_updates || []).map((item) => (
                    <li key={item.msg_id}>
                      <span className="font-mono tabular-nums text-zinc-500">
                        {new Date(item.ts * 1000).toLocaleString("ru-RU")}
                      </span>{" "}
                      {item.text}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-xs text-zinc-500">Ответов канала по этой сделке нет.</p>
              )}
            </ScrollArea>
          </div>
          <div>
            <Label>События симуляции</Label>
            <ScrollArea className="mt-1 h-[19.5rem] rounded-md border border-zinc-800 p-3">
              <ul className="space-y-1 text-xs">
                {(trade.events || []).map((item, eventIndex) => (
                  <li key={`${item.kind}-${item.ts}-${eventIndex}`} className="flex gap-2">
                    <span className="font-mono tabular-nums text-zinc-500">
                      {item.ts ? new Date(item.ts * 1000).toLocaleString("ru-RU") : "—"}
                    </span>
                    <span className="text-zinc-200">{item.note || item.kind}</span>
                    {item.price != null ? (
                      <span className="font-mono tabular-nums text-zinc-400">{item.price}</span>
                    ) : null}
                  </li>
                ))}
              </ul>
            </ScrollArea>
          </div>
        </div>
      </CardContent>
    </Card>
  )
}
