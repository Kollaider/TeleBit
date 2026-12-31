import { useCallback, useEffect, useMemo, useState } from "react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  DashboardStats,
  LogRow,
  PnlPoint,
  PublicSettings,
  SignalRow,
  StatusResponse,
  TelegramSnapshot,
  BybitStatus,
  ChannelRow,
  BacktestProgress,
  KlinesProgress,
} from "@/lib/types"

const TOAST_MS = 30000

function notifyLog(row: LogRow) {
  const text = row.message || ""
  if (!text) return
  if (row.level === "ERROR") {
    toast.error(text, { duration: TOAST_MS })
    return
  }
  if (row.level === "WARNING") {
    toast.warning(text, { duration: TOAST_MS })
    return
  }
  if (/^(Bybit:|Разбор|Сигнал|Добавлен канал|Канал )/.test(text)) {
    toast(text, { duration: TOAST_MS })
  }
}

function notifyTradeEvent(kind: string, payload: unknown) {
  const data = (payload || {}) as {
    symbol?: string
    side?: string
    status?: string
    action?: string
  }
  if (!data.symbol) return
  const side = data.side === "SELL" || data.side === "Sell" ? "SHORT" : "LONG"
  if (kind === "trade") {
    const failed = data.status === "error"
    const skipped = data.status === "skipped"
    const text = skipped
      ? `${data.symbol} ${side}: повторная сделка пропущена`
      : `${data.symbol} ${side}: ${data.status || data.action || "сделка"}`
    if (failed) toast.error(text, { duration: TOAST_MS })
    else if (skipped) toast.warning(text, { duration: TOAST_MS })
    else toast.success(text, { duration: TOAST_MS })
    return
  }
  toast(`Сигнал ${data.symbol} ${side}`, { duration: TOAST_MS })
}

const EMPTY_STATS: DashboardStats = {
  total_signals: 0,
  open_positions: 0,
  pnl_usdt: 0,
  pnl_today: 0,
  pnl_week: 0,
  pnl_month: 0,
  winrate: 0,
}

function buildPnlSeries(signals: SignalRow[], days: number): PnlPoint[] {
  const today = new Date()
  const points: PnlPoint[] = []
  for (let offset = days - 1; offset >= 0; offset -= 1) {
    const day = new Date(today)
    day.setDate(today.getDate() - offset)
    const key = day.toISOString().slice(0, 10)
    const pnl = signals
      .filter((row) => (row.parsed_at || "").slice(0, 10) === key)
      .reduce((sum, row) => sum + Number(row.pnl || 0), 0)
    points.push({ date: key, pnl })
  }
  return points
}

export function useTelebit() {
  const [telegram, setTelegram] = useState<TelegramSnapshot | null>(null)
  const [bybit, setBybit] = useState<BybitStatus | null>(null)
  const [settings, setSettings] = useState<PublicSettings | null>(null)
  const [stats, setStats] = useState<DashboardStats>(EMPTY_STATS)
  const [signals, setSignals] = useState<SignalRow[]>([])
  const [logs, setLogs] = useState<LogRow[]>([])
  const [channels, setChannels] = useState<ChannelRow[]>([])
  const [models, setModels] = useState<string[]>(["grok-3-mini"])
  const [online, setOnline] = useState(false)
  const [error, setError] = useState("")
  const [klinesProgress, setKlinesProgress] = useState<KlinesProgress | null>(null)
  const [backtestProgress, setBacktestProgress] = useState<BacktestProgress | null>(null)

  const refresh = useCallback(async () => {
    const data = await api<StatusResponse>("/api/status")
    setTelegram(data.telegram)
    setBybit(data.bybit)
    setSettings(data.settings)
    setStats(data.stats)
    setSignals(data.signals || [])
    setLogs(data.logs || [])
    setChannels(data.channels || [])
    setModels(data.llm_models || data.grok_models || ["grok-3-mini"])
    setError("")
  }, [])

  useEffect(() => {
    let cancelled = false
    let timer = 0
    const load = () => {
      refresh().catch((err: Error) => {
        if (cancelled) return
        setError(err.message)
        timer = window.setTimeout(load, 1500)
      })
    }
    load()
    const poll = window.setInterval(() => {
      refresh().catch(() => undefined)
    }, 5000)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
      window.clearInterval(poll)
    }
  }, [refresh])

  useEffect(() => {
    const proto = location.protocol === "https:" ? "wss" : "ws"
    let socket: WebSocket | null = null
    let timer = 0
    let closed = false

    const connect = () => {
      socket = new WebSocket(`${proto}://${location.host}/ws`)
      socket.onopen = () => {
        setOnline(true)
        refresh().catch(() => undefined)
      }
      socket.onclose = () => {
        setOnline(false)
        if (!closed) timer = window.setTimeout(connect, 1500)
      }
      socket.onmessage = (event) => {
        const msg = JSON.parse(event.data) as { type: string; payload: unknown }
        if (msg.type === "hello") {
          const payload = msg.payload as {
            telegram: TelegramSnapshot
            bybit: BybitStatus
            stats: DashboardStats
          }
          setTelegram(payload.telegram)
          setBybit(payload.bybit)
          setStats(payload.stats)
          setError("")
        } else if (msg.type === "auth" || msg.type === "qr") {
          refresh().catch(() => undefined)
        } else if (msg.type === "log") {
          const row = msg.payload as LogRow
          setLogs((prev) => [...prev.slice(-199), row])
          notifyLog(row)
        } else if (msg.type === "stats") {
          setStats(msg.payload as DashboardStats)
        } else if (msg.type === "bybit") {
          setBybit(msg.payload as BybitStatus)
        } else if (msg.type === "signal" || msg.type === "trade") {
          notifyTradeEvent(msg.type, msg.payload)
          refresh().catch(() => undefined)
        } else if (msg.type === "klines_progress") {
          setKlinesProgress(msg.payload as KlinesProgress)
        } else if (msg.type === "backtest_progress") {
          setBacktestProgress(msg.payload as BacktestProgress)
        }
      }
    }

    connect()
    return () => {
      closed = true
      window.clearTimeout(timer)
      socket?.close()
    }
  }, [refresh])

  const pnlSeries = useMemo(() => buildPnlSeries(signals, 30), [signals])

  return {
    telegram,
    bybit,
    settings,
    stats,
    signals,
    logs,
    channels,
    models,
    online,
    error,
    pnlSeries,
    refresh,
    setChannels,
    setError,
    klinesProgress,
    backtestProgress,
  }
}
