import { useState } from "react"
import { CopyIcon, KeyRoundIcon } from "lucide-react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { activateLicense } from "@/licensing/license-api"
import type { LicenseStatus } from "@/licensing/types"

const STATE_LABEL: Record<string, string> = {
  missing: "Не активировано",
  invalid: "Лицензия недействительна",
  wrong_machine: "Чужая машина",
  expired: "Срок истёк",
  active: "Активна",
}

export function ActivationScreen({
  status,
  error,
  version,
  onActivated,
}: {
  status: LicenseStatus | null
  error: string
  version?: string
  onActivated: (status: LicenseStatus) => void
}) {
  const [license, setLicense] = useState("")
  const [busy, setBusy] = useState(false)
  const [localError, setLocalError] = useState("")
  const machineId = status?.machine_id || ""
  const stateLabel = STATE_LABEL[status?.state || "missing"] || "Не активировано"

  async function copyMachineId() {
    if (!machineId) return
    try {
      await navigator.clipboard.writeText(machineId)
      toast.success("Отпечаток скопирован")
    } catch {
      toast.error("Не удалось скопировать отпечаток")
    }
  }

  async function submit() {
    const raw = license.trim()
    if (!raw) {
      setLocalError("Вставьте содержимое файла лицензии")
      return
    }
    setBusy(true)
    setLocalError("")
    try {
      const next = await activateLicense(raw)
      onActivated(next)
      toast.success("Лицензия активирована")
    } catch (err) {
      const message = err instanceof Error ? err.message : "Не удалось активировать лицензию"
      setLocalError(message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-svh items-center justify-center bg-zinc-950 p-4">
      <Card className="w-full max-w-xl border-zinc-800 bg-zinc-900/50 p-4 shadow-none ring-zinc-800">
        <CardHeader className="px-0">
          <div className="flex items-center gap-2">
            <KeyRoundIcon className="size-4 text-zinc-300" />
            <CardTitle>Активация TeleBit</CardTitle>
            {version ? (
              <span className="ml-auto font-mono text-xs tabular-nums text-zinc-500">
                v{version}
              </span>
            ) : null}
          </div>
          <CardDescription>
            Скопируйте отпечаток компьютера и передайте владельцу. После получения
            лицензии вставьте её содержимое ниже.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3 px-0">
          <div className="flex items-center justify-between gap-3">
            <span className="text-xs text-zinc-400">Статус</span>
            <span className="text-xs text-rose-500">{stateLabel}</span>
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor="machine-id">Отпечаток компьютера</Label>
            <div className="flex items-start gap-2">
              <p
                id="machine-id"
                className="min-h-10 flex-1 break-all rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-2 font-mono text-xs tabular-nums text-zinc-200"
              >
                {machineId || "загрузка…"}
              </p>
              <Button
                type="button"
                variant="outline"
                size="icon"
                onClick={() => void copyMachineId()}
                disabled={!machineId}
                aria-label="Скопировать отпечаток"
              >
                <CopyIcon />
              </Button>
            </div>
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor="license-text">Лицензия</Label>
            <Textarea
              id="license-text"
              value={license}
              onChange={(event) => setLicense(event.target.value)}
              placeholder="Вставьте JSON лицензии или base64"
              className="min-h-40 font-mono text-xs"
            />
          </div>
          {status?.detail && status.state !== "missing" ? (
            <p className="text-sm text-rose-500">{status.detail}</p>
          ) : null}
          {localError || error ? (
            <p className="text-sm text-rose-500">{localError || error}</p>
          ) : null}
          <Button type="button" onClick={() => void submit()} disabled={busy}>
            {busy ? "Проверка…" : "Активировать"}
          </Button>
        </CardContent>
      </Card>
    </div>
  )
}
