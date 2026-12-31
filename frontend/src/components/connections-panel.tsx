import { useEffect, useRef, useState } from "react"
import { Trash2Icon } from "lucide-react"

import { api } from "@/lib/api"
import type { BybitStatus, ChannelRow, PublicSettings, TelegramSnapshot } from "@/lib/types"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"

const PROVIDER_LABELS: Record<string, string> = {
  grok: "Grok",
  deepseek: "DeepSeek",
}

function modelsForProvider(models: string[], provider: string) {
  if (provider === "deepseek") {
    return models.filter((model) => model.startsWith("deepseek-"))
  }
  return models.filter((model) => !model.startsWith("deepseek-"))
}

function defaultModel(provider: string) {
  return provider === "deepseek" ? "deepseek-flash" : "grok-3-mini"
}

export function ConnectionsPanel({
  telegram,
  bybit,
  settings,
  channels,
  models,
  onRefresh,
}: {
  telegram: TelegramSnapshot | null
  bybit: BybitStatus | null
  settings: PublicSettings | null
  channels: ChannelRow[]
  models: string[]
  onRefresh: () => Promise<void>
}) {
  const [apiId, setApiId] = useState(settings?.telegram_api_id || "")
  const [apiHash, setApiHash] = useState("")
  const [password, setPassword] = useState("")
  const [bybitKey, setBybitKey] = useState("")
  const [bybitSecret, setBybitSecret] = useState("")
  const [demo, setDemo] = useState(bybit?.demo ?? settings?.bybit_demo ?? true)
  const [llmKey, setLlmKey] = useState("")
  const [llmProvider, setLlmProvider] = useState(settings?.llm_provider || "grok")
  const [grokModel, setGrokModel] = useState(settings?.grok_model || "grok-3-mini")
  const [llmEnabled, setLlmEnabled] = useState(settings?.llm_enabled ?? true)
  const [channelQuery, setChannelQuery] = useState("")
  const [message, setMessage] = useState("")
  const llmHydrated = useRef(false)
  const providerModels = modelsForProvider(models, llmProvider)
  const savedProvider = settings?.llm_provider || "grok"
  const llmPayload = {
    llm_api_key: llmKey,
    llm_provider: llmProvider,
    grok_model: grokModel,
    llm_enabled: llmEnabled,
  }

  useEffect(() => {
    if (!settings || llmHydrated.current) return
    setLlmProvider(settings.llm_provider || "grok")
    setGrokModel(settings.grok_model || defaultModel(settings.llm_provider || "grok"))
    setLlmEnabled(settings.llm_enabled)
    llmHydrated.current = true
  }, [settings])

  async function run(action: () => Promise<void>) {
    try {
      setMessage("")
      await action()
      await onRefresh()
    } catch (err) {
      setMessage(err instanceof Error ? err.message : String(err))
    }
  }

  return (
    <div className="grid gap-3 px-4 lg:grid-cols-2 lg:px-6">
      <Card className="border-zinc-800 bg-zinc-900/50 shadow-none">
        <CardHeader>
          <CardTitle>Telegram</CardTitle>
          <CardDescription>
            {telegram?.state === "connected"
              ? `Connected: ${telegram.account}`
              : "QR-авторизация пользовательского аккаунта"}
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <div className="grid gap-3 md:grid-cols-2">
            <div className="grid gap-1.5">
              <Label htmlFor="api-id">api_id</Label>
              <Input id="api-id" value={apiId} onChange={(e) => setApiId(e.target.value)} />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="api-hash">api_hash</Label>
              <Input
                id="api-hash"
                type="password"
                value={apiHash}
                placeholder={settings?.telegram_api_hash_mask || "api_hash"}
                onChange={(e) => setApiHash(e.target.value)}
              />
            </div>
          </div>
          <Button
            variant="outline"
            onClick={() =>
              run(async () => {
                await api("/api/telegram/keys", {
                  method: "POST",
                  body: JSON.stringify({ api_id: apiId, api_hash: apiHash }),
                })
                setApiHash("")
              })
            }
          >
            Сохранить ключи приложения
          </Button>
          {telegram?.qr_png ? (
            <img
              alt="QR Telegram"
              className="mx-auto size-52 rounded-lg bg-white p-2"
              src={`data:image/png;base64,${telegram.qr_png}`}
            />
          ) : null}
          {telegram?.state === "password_required" ? (
            <div className="grid gap-2">
              <Label htmlFor="tg-pass">Облачный пароль 2FA</Label>
              <Input
                id="tg-pass"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
              <Button
                onClick={() =>
                  run(async () => {
                    await api("/api/telegram/password", {
                      method: "POST",
                      body: JSON.stringify({ password }),
                    })
                    setPassword("")
                  })
                }
              >
                Отправить пароль
              </Button>
            </div>
          ) : null}
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => run(() => api("/api/telegram/qr/start", { method: "POST", body: "{}" }).then(() => undefined))}>
              Подключить Telegram
            </Button>
            <Button variant="outline" onClick={() => run(() => api("/api/telegram/logout", { method: "POST", body: "{}" }).then(() => undefined))}>
              Logout
            </Button>
            <Button variant="destructive" onClick={() => run(() => api("/api/telegram/session/delete", { method: "POST", body: "{}" }).then(() => undefined))}>
              Удалить сессию
            </Button>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="channel-query">Канал</Label>
            <div className="flex gap-2">
              <Input
                id="channel-query"
                value={channelQuery}
                placeholder="@username, t.me/... или имя"
                onChange={(e) => setChannelQuery(e.target.value)}
              />
              <Button
                variant="outline"
                disabled={!channelQuery.trim()}
                onClick={() =>
                  run(async () => {
                    await api("/api/telegram/channels/add", {
                      method: "POST",
                      body: JSON.stringify({ query: channelQuery.trim() }),
                    })
                    setChannelQuery("")
                  })
                }
              >
                Добавить
              </Button>
            </div>
          </div>
          <div className="max-h-56 space-y-2 overflow-auto rounded-lg border border-zinc-800 p-2">
            {channels.length ? (
              channels.map((row) => (
                <div key={row.id} className="flex items-center justify-between gap-2 text-sm">
                  <div className="min-w-0">
                    <div className="truncate">{row.title}</div>
                    <div className="truncate font-mono text-xs text-zinc-500">
                      {row.username ? `@${row.username}` : row.id}
                    </div>
                  </div>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() =>
                      run(async () => {
                        await api(`/api/telegram/channels/${encodeURIComponent(row.id)}`, {
                          method: "DELETE",
                        })
                      })
                    }
                  >
                    <Trash2Icon />
                  </Button>
                </div>
              ))
            ) : (
              <p className="px-1 py-2 text-xs text-zinc-500">Добавленных каналов пока нет.</p>
            )}
          </div>
        </CardContent>
      </Card>

      <Card className="border-zinc-800 bg-zinc-900/50 shadow-none">
        <CardHeader>
          <CardTitle>Bybit API</CardTitle>
          <CardDescription>
            {bybit?.connected
              ? `Подключено (${bybit.demo ? "Demo" : "Mainnet"}), USDT ${bybit.balance_usdt || "0"}`
              : "Ключи демо-счёта, как у реального аккаунта"}
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <div className="grid gap-1.5">
            <Label htmlFor="bybit-key">API Key</Label>
            <Input id="bybit-key" value={bybitKey} onChange={(e) => setBybitKey(e.target.value)} />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="bybit-secret">API Secret</Label>
            <Input
              id="bybit-secret"
              type="password"
              value={bybitSecret}
              onChange={(e) => setBybitSecret(e.target.value)}
            />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <Switch checked={demo} onCheckedChange={setDemo} />
            Демо-счёт
          </label>
          <p className="text-xs text-muted-foreground">
            Ключи создаются в Demo Trading на основном сайте Bybit. Снимите
            переключатель только для реального счёта.
          </p>
          <Button
            onClick={() =>
              run(async () => {
                await api("/api/bybit/connect", {
                  method: "POST",
                  body: JSON.stringify({
                    api_key: bybitKey,
                    api_secret: bybitSecret,
                    demo,
                  }),
                })
                setBybitKey("")
                setBybitSecret("")
              })
            }
          >
            Сохранить и проверить
          </Button>
          {message && !/grok|deepseek|llm|подключ/i.test(message) ? (
            <p className="text-sm text-rose-500">{message}</p>
          ) : null}
        </CardContent>
      </Card>

      <Card className="border-zinc-800 bg-zinc-900/50 shadow-none lg:col-span-2">
        <CardHeader>
          <CardTitle>LLM</CardTitle>
          <CardDescription>
            {settings
              ? `${PROVIDER_LABELS[settings.llm_provider] || settings.llm_provider} · ${settings.grok_model}`
              : "Grok или DeepSeek для разбора сигналов"}
            {settings?.llm_api_key_set ? ` · ${settings.llm_api_key_mask}` : ""}
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3 md:grid-cols-2">
          <div className="grid gap-1.5">
            <Label>Провайдер</Label>
            <Select
              value={llmProvider}
              onValueChange={(value) => {
                setLlmProvider(value)
                setLlmKey("")
                setMessage("")
                const nextModels = modelsForProvider(models, value)
                if (!nextModels.includes(grokModel)) {
                  setGrokModel(nextModels[0] || defaultModel(value))
                }
              }}
            >
              <SelectTrigger className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="grok">Grok</SelectItem>
                <SelectItem value="deepseek">DeepSeek</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-1.5">
            <Label>Модель</Label>
            <Select value={grokModel} onValueChange={setGrokModel}>
              <SelectTrigger className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectLabel>{PROVIDER_LABELS[llmProvider] || llmProvider}</SelectLabel>
                  {(providerModels.length ? providerModels : [defaultModel(llmProvider)]).map((model) => (
                    <SelectItem key={model} value={model}>
                      {model}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-1.5 md:col-span-2">
            <Label htmlFor="llm-key">API key</Label>
            <Input
              id="llm-key"
              type="password"
              value={llmKey}
              placeholder={
                llmProvider === savedProvider
                  ? settings?.llm_api_key_mask || "API key"
                  : "API key"
              }
              onChange={(e) => setLlmKey(e.target.value)}
            />
          </div>
          <label className="flex items-center gap-2 text-sm md:col-span-2">
            <Switch checked={llmEnabled} onCheckedChange={setLlmEnabled} />
            Разбор через LLM
          </label>
          <div className="flex flex-wrap gap-2 md:col-span-2">
            <Button
              onClick={() =>
                run(async () => {
                  if (!settings) throw new Error("Настройки ещё не загружены")
                  await api("/api/settings", {
                    method: "POST",
                    body: JSON.stringify({
                      ...llmPayload,
                      risk_mode: settings.risk_mode,
                      risk_basis: settings.risk_basis,
                      risk_usdt: settings.risk_usdt,
                      risk_percent: settings.risk_percent,
                      leverage: settings.leverage,
                      breakeven_enabled: settings.breakeven_enabled,
                      breakeven_trigger: settings.breakeven_trigger,
                      breakeven_trigger_percent: settings.breakeven_trigger_percent,
                      breakeven_offset_percent: settings.breakeven_offset_percent,
                      one_trade_per_symbol: settings.one_trade_per_symbol,
                    }),
                  })
                  setLlmKey("")
                })
              }
            >
              Сохранить LLM
            </Button>
            <Button
              variant="outline"
              onClick={() =>
                run(async () => {
                  if (settings) {
                    await api("/api/settings", {
                      method: "POST",
                      body: JSON.stringify({
                        ...llmPayload,
                        risk_mode: settings.risk_mode,
                        risk_basis: settings.risk_basis,
                        risk_usdt: settings.risk_usdt,
                        risk_percent: settings.risk_percent,
                        leverage: settings.leverage,
                        breakeven_enabled: settings.breakeven_enabled,
                        breakeven_trigger: settings.breakeven_trigger,
                        breakeven_trigger_percent: settings.breakeven_trigger_percent,
                        breakeven_offset_percent: settings.breakeven_offset_percent,
                        one_trade_per_symbol: settings.one_trade_per_symbol,
                      }),
                    })
                    setLlmKey("")
                  }
                  const data = await api<{ message: string }>("/api/settings/llm/probe", {
                    method: "POST",
                    body: "{}",
                  })
                  setMessage(data.message)
                })
              }
            >
              Проверить LLM
            </Button>
          </div>
          {message ? (
            <p className={`text-sm md:col-span-2 ${message.toLowerCase().includes("подключ") ? "text-emerald-500" : "text-rose-500"}`}>
              {message}
            </p>
          ) : null}
        </CardContent>
      </Card>
    </div>
  )
}
