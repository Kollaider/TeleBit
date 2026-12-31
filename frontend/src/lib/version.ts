import { api } from "@/lib/api"
import type { AppVersion } from "@/lib/types"

export const FALLBACK_VERSION = "0.2.2"

export function fetchAppVersion(): Promise<AppVersion> {
  return api<AppVersion>("/api/version")
}
