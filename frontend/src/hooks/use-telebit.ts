import { useCallback, useEffect, useMemo, useState } from "react"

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

const EMPTY_STATS: DashboardStats = {
  total_signals: 0,
  open_positions: 0,
  pnl_usdt: 0,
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
    setModels(data.grok_models || ["grok-3-mini"])
    setError("")
  }, [])

  useEffect(() => {
    refresh().catch((err: Error) => setError(err.message))
  }, [refresh])

  useEffect(() => {
    const proto = location.protocol === "https:" ? "wss" : "ws"
    let socket: WebSocket | null = null
    let timer = 0
    let closed = false

    const connect = () => {
      socket = new WebSocket(`${proto}://${location.host}/ws`)
      socket.onopen = () => setOnline(true)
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
        } else if (msg.type === "auth" || msg.type === "qr") {
          refresh().catch(() => undefined)
        } else if (msg.type === "log") {
          setLogs((prev) => [...prev.slice(-199), msg.payload as LogRow])
        } else if (msg.type === "stats") {
          setStats(msg.payload as DashboardStats)
        } else if (msg.type === "signal" || msg.type === "trade") {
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
