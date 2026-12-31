import { useEffect, useMemo, useRef, useState } from "react"
import { Area, AreaChart, CartesianGrid, XAxis, YAxis } from "recharts"
import { ChevronDownIcon, FileJsonIcon, PlayIcon, UploadIcon } from "lucide-react"

import { BacktestReplay } from "@/components/backtest-replay"
import { api } from "@/lib/api"
import { zeroSplitOffset } from "@/lib/chart-zero"
import { formatTradeReason } from "@/lib/trade-reason"
import type {
  BacktestProgress,
  BacktestResult,
  BacktestTrade,
  ChannelProfile,
  ChannelRow,
  KlinesProgress,
  PublicSettings,
  TelegramSnapshot,
} from "@/lib/types"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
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
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Progress } from "@/components/ui/progress"
import { ScrollArea } from "@/components/ui/scroll-area"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Textarea } from "@/components/ui/textarea"

const chartConfig = {
  equity: { label: "Equity %", color: "#10b981" },
} satisfies ChartConfig

const EQUITY_GREEN = "#10b981"
const EQUITY_RED = "#f43f5e"

async function parseError(response: Response): Promise<string> {
  const data = (await response.json().catch(() => ({}))) as {
    detail?: unknown
    message?: unknown
  }
  const detail = data.detail ?? data.message ?? response.statusText
  return typeof detail === "string" ? detail : JSON.stringify(detail)
}

async function postForm<T>(path: string, form: FormData): Promise<T> {
  const response = await fetch(path, { method: "POST", body: form })
  if (!response.ok) throw new Error(await parseError(response))
  return (await response.json()) as T
}

function statusLabel(status: string): string {
  if (status === "available" || status === "mapped") return "Доступен на Bybit"
  return "Нет на Bybit"
}

function formatUsd(value: number | undefined): string {
  if (value == null || Number.isNaN(value)) return "—"
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)} USDT`
}

function formatPct(value: number | undefined): string {
  if (value == null || Number.isNaN(value)) return "—"
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}%`
}

function strategySummary(settings: PublicSettings | null, result: BacktestResult | null): string {
  const riskMode = result?.params?.risk_mode || settings?.risk_mode || "percent"
  const riskBasis = result?.params?.risk_basis || settings?.risk_basis || "margin"
  const riskPercent = result?.params?.risk_percent ?? settings?.risk_percent ?? 1
  const riskUsdt = result?.params?.risk_usdt ?? settings?.risk_usdt ?? 10
  const leverage = result?.params?.leverage ?? settings?.leverage ?? 10
  const balance = result?.start_balance_usdt ?? result?.params?.start_balance_usdt
  const risk =
    riskMode === "usdt" ? `${riskUsdt} USDT` : `${riskPercent}% депозита`
  const basis = riskBasis === "stop" ? "по SL" : "маржа × плечо"
  const deposit =
    balance != null ? ` · депозит ${Number(balance).toFixed(2)} USDT` : ""
  return `Риск ${risk} · ${basis} · плечо ${leverage}${deposit}`
}

export function CalibrationBacktestPanel({
  telegram,
  channels,
  settings,
  klinesProgress,
  backtestProgress,
}: {
  telegram: TelegramSnapshot | null
  channels: ChannelRow[]
  settings: PublicSettings | null
  klinesProgress: KlinesProgress | null
  backtestProgress: BacktestProgress | null
}) {
  const fileRef = useRef<HTMLInputElement>(null)
  const [dragOver, setDragOver] = useState(false)
  const [busy, setBusy] = useState("")
  const [error, setError] = useState("")
  const [profile, setProfile] = useState<ChannelProfile | null>(null)
  const [prompt, setPrompt] = useState("")
  const [channelId, setChannelId] = useState("")
  const [ttl, setTtl] = useState(240)
  const [zoneFill, setZoneFill] = useState<"mid" | "edge">("mid")
  const [historyLimit, setHistoryLimit] = useState(0)
  const [historyDays, setHistoryDays] = useState(7)
  const [runId, setRunId] = useState("")
  const [result, setResult] = useState<BacktestResult | null>(null)
  const [promptOpen, setPromptOpen] = useState(false)
  const [profileOpen, setProfileOpen] = useState(false)
  const [polledProgress, setPolledProgress] = useState<BacktestProgress | null>(null)
  const [focusMsgId, setFocusMsgId] = useState<number | null>(null)

  const enabledChannels = useMemo(
    () => channels.filter((item) => item.enabled),
    [channels],
  )
  const channelOptions = useMemo(() => {
    const rows = enabledChannels.length ? enabledChannels : channels
    if (profile && !rows.some((item) => item.id === profile.channel_id)) {
      return [{ id: profile.channel_id, title: profile.title, kind: "канал", enabled: true }, ...rows]
    }
    return rows
  }, [channels, enabledChannels, profile])
  const telegramReady = telegram?.state === "connected"

  useEffect(() => {
    api<{ profile: ChannelProfile | null }>("/api/channels/profile")
      .then((data) => {
        if (data.profile) {
          setProfile(data.profile)
          setPrompt(data.profile.custom_parsing_prompt || "")
          setChannelId(data.profile.channel_id)
        }
      })
      .catch(() => undefined)
    const saved = sessionStorage.getItem("telebit.backtest")
    if (saved) {
      try {
        setResult(JSON.parse(saved) as BacktestResult)
      } catch {
        sessionStorage.removeItem("telebit.backtest")
      }
    }
    const savedRun = sessionStorage.getItem("telebit.backtest.run")
    if (savedRun) setRunId(savedRun)
  }, [])

  useEffect(() => {
    if (!channelId && enabledChannels[0]) setChannelId(enabledChannels[0].id)
  }, [channelId, enabledChannels])

  useEffect(() => {
    if (!runId) return
    let cancelled = false
    let timer = 0
    const tick = async () => {
      try {
        const data = await api<{
          status: string
          result: BacktestResult | null
          error?: string | null
          progress?: BacktestProgress | null
        }>(`/api/backtest/${runId}`)
        if (cancelled) return
        if (data.progress) setPolledProgress(data.progress)
        if (data.status === "done" && data.result) {
          setResult(data.result)
          sessionStorage.setItem("telebit.backtest", JSON.stringify(data.result))
          sessionStorage.setItem("telebit.backtest.run", runId)
          setBusy("")
          window.clearInterval(timer)
        } else if (data.status === "error") {
          setError(data.error || "Бэктест завершился ошибкой")
          setBusy("")
          window.clearInterval(timer)
        }
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err))
      }
    }
    timer = window.setInterval(() => {
      tick().catch(() => undefined)
    }, 1500)
    tick().catch(() => undefined)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [runId])

  const liveProgress = backtestProgress || polledProgress
  const progressPct = Math.max(
    liveProgress?.pct || 0,
    klinesProgress?.pct || 0,
    polledProgress?.pct || 0,
  )
  const progressLabel = [
    liveProgress?.stage || klinesProgress?.symbol || "ожидание",
    liveProgress?.index && liveProgress?.total
      ? `${liveProgress.index}/${liveProgress.total}`
      : "",
    liveProgress?.symbol || klinesProgress?.symbol || "",
    liveProgress?.missing
      ? `${liveProgress.done || 0}/${liveProgress.missing} свечей`
      : "",
  ]
    .filter(Boolean)
    .join(" · ")

  async function analyzeFile(file: File) {
    setError("")
    setBusy("analyze")
    try {
      const form = new FormData()
      form.append("file", file)
      const data = await postForm<ChannelProfile>("/api/channels/analyze-history", form)
      setProfile(data)
      setPrompt(data.custom_parsing_prompt || "")
      setChannelId(data.channel_id)
      setResult(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy("")
    }
  }

  async function analyzeTelethon() {
    setError("")
    setBusy("analyze")
    try {
      const data = await api<ChannelProfile>("/api/channels/analyze-history", {
        method: "POST",
        body: JSON.stringify({
          source: "telethon",
          channel_id: channelId,
          limit: 100,
        }),
      })
      setProfile(data)
      setPrompt(data.custom_parsing_prompt || "")
      setChannelId(data.channel_id)
      setResult(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy("")
    }
  }

  async function saveProfile() {
    if (!profile) return
    setError("")
    setBusy("save")
    try {
      const data = await api<ChannelProfile>("/api/channels/profile", {
        method: "PUT",
        body: JSON.stringify({
          ...profile,
          custom_parsing_prompt: prompt,
        }),
      })
      setProfile(data)
      setPrompt(data.custom_parsing_prompt || "")
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy("")
    }
  }

  async function runBacktest() {
    if (!profile) {
      setError("Сначала выполните калибровку канала")
      return
    }
    setError("")
    setBusy("backtest")
    setResult(null)
    setPolledProgress({ stage: "parse", pct: 2 })
    try {
      const data = await api<{ run_id: string }>("/api/backtest/run", {
        method: "POST",
        body: JSON.stringify({
          channel_id: profile.channel_id,
          zone_ttl_minutes: ttl,
          zone_fill: zoneFill,
          history_limit: historyLimit,
          history_days: historyDays,
          hold_hours: 168,
        }),
      })
      setRunId(data.run_id)
    } catch (err) {
      setBusy("")
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  const equityData = (result?.equity_curve || []).map((point, index) => ({
    date: String(point.ts || index),
    equity: point.equity,
  }))
  const equityZeroOffset = zeroSplitOffset(equityData.map((point) => point.equity))
  const availablePairs = profile?.detected_symbols.filter((item) => item.status !== "unmapped").length || 0
  const missingPairs = profile?.detected_symbols.filter((item) => item.status === "unmapped").length || 0

  return (
    <div className="flex flex-col gap-3 px-4 lg:px-6">
      {error ? <p className="text-sm text-rose-500">{error}</p> : null}

      <Card className="border-zinc-800 bg-zinc-900/50 shadow-none">
        <CardHeader>
          <CardTitle>История канала</CardTitle>
          <CardDescription>
            Загрузите result.json из Telegram Desktop или последние сообщения подключённого канала.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <div
            className={`flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed px-4 py-8 text-sm ${
              dragOver ? "border-zinc-400 bg-zinc-800/40" : "border-zinc-800"
            }`}
            onDragOver={(event) => {
              event.preventDefault()
              setDragOver(true)
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(event) => {
              event.preventDefault()
              setDragOver(false)
              const file = event.dataTransfer.files[0]
              if (file) analyzeFile(file).catch(() => undefined)
            }}
            onClick={() => fileRef.current?.click()}
          >
            <UploadIcon className="size-5 text-zinc-400" />
            <span>Перетащите result.json или нажмите для выбора файла</span>
            <input
              ref={fileRef}
              type="file"
              accept="application/json,.json"
              className="hidden"
              onChange={(event) => {
                const file = event.target.files?.[0]
                if (file) analyzeFile(file).catch(() => undefined)
              }}
            />
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <div className="grid gap-1">
              <Label>Канал</Label>
              <Select value={channelId} onValueChange={setChannelId}>
                <SelectTrigger className="w-64">
                  <SelectValue placeholder="Выберите канал" />
                </SelectTrigger>
                <SelectContent>
                  {channelOptions.map((item) => (
                    <SelectItem key={item.id} value={item.id}>
                      {item.title}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <Button
              variant="outline"
              disabled={!telegramReady || busy !== ""}
              onClick={() => analyzeTelethon().catch(() => undefined)}
            >
              <FileJsonIcon />
              Загрузить историю из подключённого канала
            </Button>
          </div>
        </CardContent>
      </Card>

      {profile ? (
        <Card className="border-zinc-800 bg-zinc-900/50 shadow-none">
          <Collapsible open={profileOpen} onOpenChange={setProfileOpen}>
            <CardHeader>
              <CardTitle>Профиль канала</CardTitle>
              <CardDescription>
                {profile.title} · сообщ.:{" "}
                <span className="font-mono tabular-nums">{profile.history_count}</span>
                {!profileOpen ? (
                  <>
                    {" · "}на Bybit:{" "}
                    <span className="font-mono tabular-nums text-emerald-500">{availablePairs}</span>
                    {" · "}нет:{" "}
                    <span className="font-mono tabular-nums text-rose-500">{missingPairs}</span>
                  </>
                ) : null}
              </CardDescription>
              <CardAction>
                <CollapsibleTrigger asChild>
                  <Button variant="ghost" size="sm" className="h-8 gap-1 px-2 text-xs text-zinc-400">
                    {profileOpen ? "Свернуть" : "Развернуть"}
                    <ChevronDownIcon
                      className={`size-4 transition-transform ${profileOpen ? "rotate-180" : ""}`}
                    />
                  </Button>
                </CollapsibleTrigger>
              </CardAction>
            </CardHeader>
            <CollapsibleContent>
              <CardContent className="flex flex-col gap-3">
                <div className="flex flex-wrap gap-2">
                  {profile.detected_symbols.map((item) => (
                    <Badge
                      key={`${item.raw}-${item.symbol}`}
                      variant="outline"
                      className={
                        item.status === "unmapped"
                          ? "border-rose-500/40 text-rose-500"
                          : "border-emerald-500/40 text-emerald-500"
                      }
                    >
                      <span className="font-mono tabular-nums">{item.symbol || item.raw}</span>
                      <span className="text-zinc-400">{statusLabel(item.status)}</span>
                    </Badge>
                  ))}
                </div>
                <div>
                  <Label>Правила шума</Label>
                  <ScrollArea className="mt-1 h-24 rounded-md border border-zinc-800 p-2">
                    <ul className="space-y-1 text-xs text-zinc-300">
                      {profile.noise_patterns.map((pattern) => (
                        <li key={pattern} className="font-mono">
                          {pattern}
                        </li>
                      ))}
                    </ul>
                  </ScrollArea>
                </div>
                <Collapsible open={promptOpen} onOpenChange={setPromptOpen} className="grid gap-1">
                  <CollapsibleTrigger asChild>
                    <Button variant="ghost" className="h-8 justify-between px-0 hover:bg-transparent">
                      <Label className="cursor-pointer">AI-промпт канала</Label>
                      <span className="flex items-center gap-1 text-xs text-zinc-400">
                        {promptOpen ? "Свернуть" : "Развернуть"}
                        <ChevronDownIcon
                          className={`size-4 transition-transform ${promptOpen ? "rotate-180" : ""}`}
                        />
                      </span>
                    </Button>
                  </CollapsibleTrigger>
                  <CollapsibleContent>
                    <Textarea
                      value={prompt}
                      onChange={(event) => setPrompt(event.target.value)}
                      className="min-h-40 font-mono text-xs"
                    />
                  </CollapsibleContent>
                </Collapsible>
                <Button
                  variant="outline"
                  disabled={busy !== ""}
                  onClick={() => saveProfile().catch(() => undefined)}
                >
                  Сохранить профиль
                </Button>
              </CardContent>
            </CollapsibleContent>
          </Collapsible>
        </Card>
      ) : null}

      <Card className="border-zinc-800 bg-zinc-900/50 shadow-none">
        <CardHeader>
          <CardTitle>Бэктест M1</CardTitle>
          <CardDescription>
            Докачка минутных свечей Bybit и прогон сигналов по локальной базе.{" "}
            {strategySummary(settings, result)}
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <div className="flex flex-wrap items-end gap-3">
            <div className="grid gap-1">
              <Label>TTL зоны, мин</Label>
              <Input
                type="number"
                className="w-28 font-mono tabular-nums"
                value={ttl}
                onChange={(event) => setTtl(Number(event.target.value) || 240)}
              />
            </div>
            <div className="grid gap-1">
              <Label>Вход в зону</Label>
              <Select value={zoneFill} onValueChange={(value) => setZoneFill(value as "mid" | "edge")}>
                <SelectTrigger className="w-40">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="mid">Середина</SelectItem>
                  <SelectItem value="edge">Граница</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-1">
              <Label>Период</Label>
              <Select
                value={String(historyDays)}
                onValueChange={(value) => setHistoryDays(Number(value) || 0)}
              >
                <SelectTrigger className="w-40">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="7">Неделя</SelectItem>
                  <SelectItem value="30">Месяц</SelectItem>
                  <SelectItem value="0">Вся история</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-1">
              <Label>Лимит истории</Label>
              <Input
                type="number"
                className="w-28 font-mono tabular-nums"
                value={historyLimit}
                onChange={(event) => setHistoryLimit(Number(event.target.value) || 0)}
              />
            </div>
            <Button disabled={!profile || busy !== ""} onClick={() => runBacktest().catch(() => undefined)}>
              <PlayIcon />
              Скачать котировки Bybit и запустить бэктест
            </Button>
          </div>
          {busy === "backtest" || progressPct > 0 ? (
            <div className="grid gap-1">
              <div className="flex justify-between text-xs text-zinc-400">
                <span>{progressLabel}</span>
                <span className="font-mono tabular-nums">{progressPct}%</span>
              </div>
              <Progress value={progressPct} className="h-1.5 bg-zinc-800" />
            </div>
          ) : null}
        </CardContent>
      </Card>

      {result ? (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard label="Winrate" value={`${result.winrate.toFixed(1)}%`} />
            <StatCard
              label="Net PnL"
              value={
                result.net_pnl_usdt != null
                  ? `${formatUsd(result.net_pnl_usdt)} · ${formatPct(result.net_pnl_pct)}`
                  : formatPct(result.net_pnl_pct)
              }
              tone={result.net_pnl_pct >= 0 ? "up" : "down"}
            />
            <StatCard
              label="Max Drawdown"
              value={
                result.max_drawdown_usdt != null
                  ? `${result.max_drawdown_usdt.toFixed(2)} USDT · ${result.max_drawdown_pct.toFixed(2)}%`
                  : `${result.max_drawdown_pct.toFixed(2)}%`
              }
              tone="down"
            />
            <StatCard
              label="Сделок"
              value={
                result.trades_skipped
                  ? `${result.trades_closed} · пропущено ${result.trades_skipped}`
                  : String(result.trades_closed)
              }
            />
          </div>

          {runId ? (
            <BacktestReplay trades={result.trades} focusMsgId={focusMsgId} />
          ) : (
            <p className="text-sm text-zinc-400">
              Перезапустите бэктест, чтобы открыть последовательный реплей сделок.
            </p>
          )}

          <Card className="border-zinc-800 bg-zinc-900/50 shadow-none">
            <CardHeader>
              <CardTitle>Кривая доходности</CardTitle>
              <CardDescription>
                Накопленный PnL депозита в % после комиссий, плеча и риска из настроек стратегии
              </CardDescription>
            </CardHeader>
            <CardContent>
              <ChartContainer config={chartConfig} className="aspect-auto h-[240px] w-full">
                <AreaChart data={equityData}>
                  <defs>
                    <linearGradient id="fillEquityZero" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor={EQUITY_GREEN} stopOpacity={0.35} />
                      <stop offset={`${equityZeroOffset * 100}%`} stopColor={EQUITY_GREEN} stopOpacity={0.08} />
                      <stop offset={`${equityZeroOffset * 100}%`} stopColor={EQUITY_RED} stopOpacity={0.08} />
                      <stop offset="100%" stopColor={EQUITY_RED} stopOpacity={0.35} />
                    </linearGradient>
                    <linearGradient id="strokeEquityZero" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor={EQUITY_GREEN} />
                      <stop offset={`${equityZeroOffset * 100}%`} stopColor={EQUITY_GREEN} />
                      <stop offset={`${equityZeroOffset * 100}%`} stopColor={EQUITY_RED} />
                      <stop offset="100%" stopColor={EQUITY_RED} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid vertical={false} />
                  <XAxis dataKey="date" hide />
                  <YAxis
                    tickLine={false}
                    axisLine={false}
                    width={64}
                    domain={[
                      (dataMin: number) => Math.min(0, dataMin),
                      (dataMax: number) => Math.max(0, dataMax),
                    ]}
                    tickFormatter={(value) => `${Number(value).toFixed(0)}%`}
                    tick={{ className: "font-mono tabular-nums" }}
                  />
                  <ChartTooltip content={<ChartTooltipContent />} />
                  <Area
                    dataKey="equity"
                    type="natural"
                    fill="url(#fillEquityZero)"
                    stroke="url(#strokeEquityZero)"
                    fillOpacity={1}
                  />
                </AreaChart>
              </ChartContainer>
            </CardContent>
          </Card>

          <Card className="border-zinc-800 bg-zinc-900/50 shadow-none">
            <CardHeader>
              <CardTitle>Сделки</CardTitle>
            </CardHeader>
            <CardContent>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Время</TableHead>
                    <TableHead>Символ</TableHead>
                    <TableHead>Сторона</TableHead>
                    <TableHead>Вход</TableHead>
                    <TableHead>Выход</TableHead>
                    <TableHead>Причина</TableHead>
                    <TableHead>PnL USDT</TableHead>
                    <TableHead>PnL %</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {result.trades.map((trade: BacktestTrade) => (
                    <TableRow
                      key={`${trade.msg_id}-${trade.symbol}`}
                      className="cursor-pointer"
                      onClick={() => setFocusMsgId(trade.msg_id)}
                    >
                      <TableCell className="font-mono tabular-nums">
                        {trade.signal_ts
                          ? new Date(trade.signal_ts * 1000).toLocaleString("ru-RU")
                          : "—"}
                      </TableCell>
                      <TableCell className="font-mono">{trade.symbol}</TableCell>
                      <TableCell className={trade.side === "BUY" ? "text-emerald-500" : "text-rose-500"}>
                        {trade.side === "BUY" ? "Long" : "Short"}
                      </TableCell>
                      <TableCell className="font-mono tabular-nums">
                        {trade.entry_price ?? "—"}
                      </TableCell>
                      <TableCell className="font-mono tabular-nums">
                        {trade.exit_price ?? "—"}
                      </TableCell>
                      <TableCell>{formatTradeReason(trade)}</TableCell>
                      <TableCell
                        className={`font-mono tabular-nums ${
                          (trade.pnl_usdt ?? trade.pnl_pct) >= 0 ? "text-emerald-500" : "text-rose-500"
                        }`}
                      >
                        {trade.pnl_usdt != null ? formatUsd(trade.pnl_usdt) : "—"}
                      </TableCell>
                      <TableCell
                        className={`font-mono tabular-nums ${
                          trade.pnl_pct >= 0 ? "text-emerald-500" : "text-rose-500"
                        }`}
                      >
                        {formatPct(trade.pnl_pct)}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>

          <Card className="border-zinc-800 bg-zinc-900/50 shadow-none">
            <CardHeader>
              <CardTitle>Отфильтрованный шум</CardTitle>
              <CardDescription>
                {result.noise_count} сообщ., показаны первые {result.noise.length}
              </CardDescription>
            </CardHeader>
            <CardContent>
              <ScrollArea className="h-48">
                <ul className="space-y-2 text-xs text-zinc-400">
                  {result.noise.map((item) => (
                    <li key={`${item.msg_id}-${item.reason}`}>
                      <span className="font-mono tabular-nums text-zinc-500">#{item.msg_id}</span>{" "}
                      {item.reason}: {item.text}
                    </li>
                  ))}
                </ul>
              </ScrollArea>
            </CardContent>
          </Card>
        </>
      ) : null}
    </div>
  )
}

function StatCard({
  label,
  value,
  tone,
}: {
  label: string
  value: string
  tone?: "up" | "down"
}) {
  const color =
    tone === "up" ? "text-emerald-500" : tone === "down" ? "text-rose-500" : "text-zinc-100"
  return (
    <Card className="border-zinc-800 bg-zinc-900/50 p-4 shadow-none">
      <p className="text-xs text-zinc-400">{label}</p>
      <p className={`font-mono text-xl tabular-nums ${color}`}>{value}</p>
    </Card>
  )
}
