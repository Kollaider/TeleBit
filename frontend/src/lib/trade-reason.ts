import type { BacktestTrade } from "@/lib/types"

export function formatTradeReason(trade: BacktestTrade): string {
  if (trade.exit_label) return trade.exit_label
  if (trade.status === "skipped" || trade.exit_reason === "duplicate_symbol") {
    return "Пропуск: тикер уже в сделке"
  }
  if (trade.status === "expired" || trade.exit_reason === "expired") {
    return "Зона не достигнута"
  }
  const hits = trade.hits || []
  const tps = hits.filter((hit) => hit.startsWith("TP"))
  const highest = tps[tps.length - 1] || ""
  if (trade.exit_reason === "timeout") {
    return highest ? `${highest} → таймаут` : "Таймаут"
  }
  if (trade.exit_reason === "sl") {
    if (highest && hits.includes("BE")) return `${highest} → SL в БУ`
    if (highest) return `${highest} → SL`
    return "SL"
  }
  if (trade.exit_reason === "tp") {
    return highest || "TP"
  }
  return highest || trade.exit_reason || trade.status || "—"
}
