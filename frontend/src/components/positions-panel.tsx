import { useState } from "react"
import { XIcon } from "lucide-react"

import { api } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import type { BybitStatus } from "@/lib/types"

function num(value: number | string | undefined, digits = 4) {
  return Number(value || 0).toLocaleString("ru-RU", {
    minimumFractionDigits: 2,
    maximumFractionDigits: digits,
  })
}

export function PositionsPanel({
  bybit,
  onRefresh,
}: {
  bybit: BybitStatus | null
  onRefresh: () => Promise<void>
}) {
  const positions = bybit?.positions || []
  const [busy, setBusy] = useState("")
  const [error, setError] = useState("")

  async function closePosition(symbol: string) {
    try {
      setError("")
      setBusy(symbol)
      await api(`/api/bybit/positions/${encodeURIComponent(symbol)}/close`, {
        method: "POST",
        body: "{}",
      })
      await onRefresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy("")
    }
  }

  return (
    <Card className="border-zinc-800 bg-zinc-900/50 shadow-none">
      <CardHeader>
        <CardTitle>Позиции Bybit</CardTitle>
        <CardDescription>
          {bybit?.connected
            ? `Живые позиции ${bybit.demo ? "демо-счёта" : "основного счёта"}`
            : "Подключите Bybit, чтобы увидеть позиции"}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {error ? <p className="text-sm text-rose-500">{error}</p> : null}
        <div className="overflow-hidden rounded-lg border border-zinc-800">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Символ</TableHead>
                <TableHead>Сторона</TableHead>
                <TableHead className="text-right">Объём</TableHead>
                <TableHead className="text-right">Вход</TableHead>
                <TableHead className="text-right">Марка</TableHead>
                <TableHead className="text-right">PnL</TableHead>
                <TableHead className="text-right">SL / TP</TableHead>
                <TableHead className="w-10" />
              </TableRow>
            </TableHeader>
            <TableBody>
              {positions.length ? (
                positions.map((row) => {
                  const long = row.side === "Buy"
                  const pnlUp = row.unrealised_pnl >= 0
                  return (
                    <TableRow key={`${row.symbol}-${row.side}`}>
                      <TableCell className="font-mono">{row.symbol}</TableCell>
                      <TableCell>
                        <Badge
                          className={
                            long
                              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-500"
                              : "border-rose-500/30 bg-rose-500/10 text-rose-500"
                          }
                        >
                          {long ? "LONG" : "SHORT"}
                        </Badge>
                      </TableCell>
                      <TableCell className="text-right font-mono tabular-nums">{num(row.size, 6)}</TableCell>
                      <TableCell className="text-right font-mono tabular-nums">{num(row.avg_price)}</TableCell>
                      <TableCell className="text-right font-mono tabular-nums">{num(row.mark_price)}</TableCell>
                      <TableCell
                        className={`text-right font-mono tabular-nums ${pnlUp ? "text-emerald-500" : "text-rose-500"}`}
                      >
                        {pnlUp ? "+" : ""}
                        {num(row.unrealised_pnl)}
                      </TableCell>
                      <TableCell className="text-right font-mono tabular-nums text-zinc-400">
                        {row.stop_loss || "—"} / {row.take_profit || "—"}
                      </TableCell>
                      <TableCell className="text-right">
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          disabled={busy === row.symbol}
                          aria-label={`Закрыть ${row.symbol}`}
                          onClick={() => closePosition(row.symbol).catch(() => undefined)}
                        >
                          <XIcon />
                        </Button>
                      </TableCell>
                    </TableRow>
                  )
                })
              ) : (
                <TableRow>
                  <TableCell colSpan={8} className="h-16 text-center text-muted-foreground">
                    Открытых позиций нет.
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </div>
      </CardContent>
    </Card>
  )
}
