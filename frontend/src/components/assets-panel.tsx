import { Badge } from "@/components/ui/badge"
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
import type { BybitAssets, BybitStatus } from "@/lib/types"

function money(value: number | string | undefined) {
  return Number(value || 0).toLocaleString("ru-RU", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 4,
  })
}

export function AssetsPanel({ bybit }: { bybit: BybitStatus | null }) {
  const assets: BybitAssets = bybit?.assets || {
    total_equity: 0,
    total_wallet: 0,
    available: 0,
    usdt: Number(bybit?.balance_usdt || 0),
    coins: [],
  }

  return (
    <Card className="border-zinc-800 bg-zinc-900/50 shadow-none">
      <CardHeader>
        <div className="flex items-center justify-between gap-3">
          <div>
            <CardTitle>Assets</CardTitle>
            <CardDescription>
              {bybit?.connected
                ? `Демо-счёт Bybit ${bybit.demo ? "Demo" : "Mainnet"}`
                : "Подключите Bybit, чтобы увидеть активы"}
            </CardDescription>
          </div>
          {bybit?.connected ? (
            <Badge className="border-emerald-500/30 bg-emerald-500/10 text-emerald-500">
              Подключено
            </Badge>
          ) : (
            <Badge variant="outline">Нет связи</Badge>
          )}
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <div>
            <div className="text-xs text-muted-foreground">Equity, USD</div>
            <div className="font-mono text-lg tabular-nums">{money(assets.total_equity)}</div>
          </div>
          <div>
            <div className="text-xs text-muted-foreground">Wallet</div>
            <div className="font-mono text-lg tabular-nums">{money(assets.total_wallet)}</div>
          </div>
          <div>
            <div className="text-xs text-muted-foreground">Available</div>
            <div className="font-mono text-lg tabular-nums">{money(assets.available)}</div>
          </div>
          <div>
            <div className="text-xs text-muted-foreground">USDT</div>
            <div className="font-mono text-lg tabular-nums text-emerald-500">
              {money(assets.usdt)}
            </div>
          </div>
        </div>
        <div className="overflow-hidden rounded-lg border border-zinc-800">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Монета</TableHead>
                <TableHead className="text-right">Wallet</TableHead>
                <TableHead className="text-right">Equity</TableHead>
                <TableHead className="text-right">USD</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {assets.coins.length ? (
                assets.coins.map((row) => (
                  <TableRow key={row.coin}>
                    <TableCell>{row.coin}</TableCell>
                    <TableCell className="text-right font-mono tabular-nums">
                      {money(row.wallet)}
                    </TableCell>
                    <TableCell className="text-right font-mono tabular-nums">
                      {money(row.equity)}
                    </TableCell>
                    <TableCell className="text-right font-mono tabular-nums">
                      {money(row.usd)}
                    </TableCell>
                  </TableRow>
                ))
              ) : (
                <TableRow>
                  <TableCell colSpan={4} className="h-16 text-center text-muted-foreground">
                    Активов пока нет.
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
