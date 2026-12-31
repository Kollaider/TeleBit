import { useEffect, useRef, useState } from "react"

import { api } from "@/lib/api"
import type { PublicSettings } from "@/lib/types"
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
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"

type StrategyForm = {
  llm_api_key: string
  llm_provider: string
  grok_model: string
  llm_enabled: boolean
  risk_mode: string
  risk_basis: string
  risk_usdt: number
  risk_percent: number
  leverage: number
  breakeven_enabled: boolean
  breakeven_trigger: string
  breakeven_trigger_percent: number
  breakeven_offset_percent: number
  one_trade_per_symbol: boolean
}

const EMPTY_FORM: StrategyForm = {
  llm_api_key: "",
  llm_provider: "grok",
  grok_model: "grok-3-mini",
  llm_enabled: true,
  risk_mode: "percent",
  risk_basis: "margin",
  risk_usdt: 10,
  risk_percent: 1,
  leverage: 10,
  breakeven_enabled: true,
  breakeven_trigger: "tp1",
  breakeven_trigger_percent: 1,
  breakeven_offset_percent: 0.05,
  one_trade_per_symbol: true,
}

function formFromSettings(settings: PublicSettings): StrategyForm {
  return {
    llm_api_key: "",
    llm_provider: settings.llm_provider || "grok",
    grok_model: settings.grok_model,
    llm_enabled: settings.llm_enabled,
    risk_mode: settings.risk_mode,
    risk_basis: settings.risk_basis || "margin",
    risk_usdt: settings.risk_usdt,
    risk_percent: settings.risk_percent,
    leverage: settings.leverage,
    breakeven_enabled: settings.breakeven_enabled,
    breakeven_trigger: settings.breakeven_trigger,
    breakeven_trigger_percent: settings.breakeven_trigger_percent,
    breakeven_offset_percent: settings.breakeven_offset_percent,
    one_trade_per_symbol: settings.one_trade_per_symbol ?? true,
  }
}

function formsEqual(left: StrategyForm, right: StrategyForm) {
  return (
    left.risk_mode === right.risk_mode &&
    left.risk_basis === right.risk_basis &&
    left.risk_usdt === right.risk_usdt &&
    left.risk_percent === right.risk_percent &&
    left.leverage === right.leverage &&
    left.breakeven_enabled === right.breakeven_enabled &&
    left.breakeven_trigger === right.breakeven_trigger &&
    left.breakeven_trigger_percent === right.breakeven_trigger_percent &&
    left.breakeven_offset_percent === right.breakeven_offset_percent &&
    left.one_trade_per_symbol === right.one_trade_per_symbol
  )
}

export function StrategyPanel({
  settings,
  onRefresh,
}: {
  settings: PublicSettings | null
  onRefresh: () => Promise<void>
}) {
  const [form, setForm] = useState<StrategyForm>(EMPTY_FORM)
  const [message, setMessage] = useState("")
  const [saving, setSaving] = useState(false)
  const dirty = useRef(false)
  const savedForm = settings ? formFromSettings(settings) : null
  const changed = Boolean(savedForm && !formsEqual(form, savedForm))

  useEffect(() => {
    if (!settings || dirty.current) return
    setForm(formFromSettings(settings))
  }, [settings])

  function patchForm(patch: Partial<StrategyForm>) {
    dirty.current = true
    setForm((prev) => ({ ...prev, ...patch }))
  }

  return (
    <div className="px-4 lg:px-6">
      <Card className="max-w-3xl border-zinc-800 bg-zinc-900/50 shadow-none">
        <CardHeader>
          <CardTitle>Стратегия и безубыток</CardTitle>
          <CardDescription>Риск на сделку и перевод в БУ</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3">
          <div className="grid gap-3 md:grid-cols-2">
            <div className="grid gap-1.5">
              <Label>Режим объёма</Label>
              <Select
                value={form.risk_mode}
                onValueChange={(value) => patchForm({ risk_mode: value })}
              >
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="usdt">Фиксированный USDT</SelectItem>
                  <SelectItem value="percent">% депозита</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-1.5">
              <Label>Расчёт риска</Label>
              <Select
                value={form.risk_basis}
                onValueChange={(value) => patchForm({ risk_basis: value })}
              >
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="margin">Маржа × плечо</SelectItem>
                  <SelectItem value="stop">По стоп-лоссу</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-1.5">
              <Label>Плечо</Label>
              <Input
                type="number"
                className="font-mono tabular-nums"
                value={form.leverage}
                onChange={(e) => patchForm({ leverage: Number(e.target.value) })}
              />
            </div>
            {form.risk_mode === "usdt" ? (
              <div className="grid gap-1.5">
                <Label>{form.risk_basis === "stop" ? "Потеря по SL, USDT" : "Объём, USDT"}</Label>
                <Input
                  type="number"
                  className="font-mono tabular-nums"
                  value={form.risk_usdt}
                  onChange={(e) => patchForm({ risk_usdt: Number(e.target.value) })}
                />
              </div>
            ) : (
              <div className="grid gap-1.5">
                <Label>{form.risk_basis === "stop" ? "Риск по SL, %" : "Маржа, %"}</Label>
                <Input
                  type="number"
                  className="font-mono tabular-nums"
                  value={form.risk_percent}
                  onChange={(e) => patchForm({ risk_percent: Number(e.target.value) })}
                />
              </div>
            )}
          </div>
          <p className="text-xs text-muted-foreground">
            {form.risk_basis === "stop"
              ? "Объём считается так, чтобы при срабатывании стопа потеря равнялась риску. Плечо меняет только маржу."
              : "Риск задаёт маржу сделки. Объём позиции = маржа × плечо, поэтому плечо увеличивает прибыль и убыток."}
          </p>
          <label className="flex items-center gap-2 text-sm">
            <Switch
              checked={form.one_trade_per_symbol}
              onCheckedChange={(value) => patchForm({ one_trade_per_symbol: value })}
            />
            Запретить повторные сделки по одному инструменту
          </label>
          <p className="text-xs text-muted-foreground">
            Если по тикеру уже есть позиция, лимитный ордер или открытая сделка, новый вход
            пропускается.
          </p>
          <label className="flex items-center gap-2 text-sm">
            <Switch
              checked={form.breakeven_enabled}
              onCheckedChange={(value) => patchForm({ breakeven_enabled: value })}
            />
            Включить безубыток
          </label>
          {form.breakeven_enabled ? (
            <div className="grid gap-3 md:grid-cols-2">
              <div className="grid gap-1.5">
                <Label>Триггер</Label>
                <Select
                  value={form.breakeven_trigger}
                  onValueChange={(value) => patchForm({ breakeven_trigger: value })}
                >
                  <SelectTrigger className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="tp1">После TP1</SelectItem>
                    <SelectItem value="percent">После +X%</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              {form.breakeven_trigger === "percent" ? (
                <div className="grid gap-1.5">
                  <Label>Триггер, %</Label>
                  <Input
                    type="number"
                    className="font-mono tabular-nums"
                    value={form.breakeven_trigger_percent}
                    onChange={(e) =>
                      patchForm({ breakeven_trigger_percent: Number(e.target.value) })
                    }
                  />
                </div>
              ) : null}
              <div className="grid gap-1.5">
                <Label>Отступ, %</Label>
                <Input
                  type="number"
                  className="font-mono tabular-nums"
                  value={form.breakeven_offset_percent}
                  onChange={(e) =>
                    patchForm({ breakeven_offset_percent: Number(e.target.value) })
                  }
                />
              </div>
            </div>
          ) : null}
          <div className="flex gap-2">
            <Button
              disabled={!changed || saving}
              onClick={async () => {
                try {
                  setSaving(true)
                  await api("/api/settings", {
                    method: "POST",
                    body: JSON.stringify(form),
                  })
                  dirty.current = false
                  setForm({ ...form, llm_api_key: "" })
                  await onRefresh()
                  setMessage("Настройки сохранены.")
                } catch (err) {
                  setMessage(err instanceof Error ? err.message : String(err))
                } finally {
                  setSaving(false)
                }
              }}
            >
              Сохранить
            </Button>
          </div>
          {message ? <p className="text-sm text-muted-foreground">{message}</p> : null}
        </CardContent>
      </Card>
    </div>
  )
}
