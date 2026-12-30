import { api } from "@/lib/api"
import type { LicenseStatus } from "@/licensing/types"

export function fetchLicenseStatus(): Promise<LicenseStatus> {
  return api<LicenseStatus>("/api/license/status")
}

export function activateLicense(license: string): Promise<LicenseStatus> {
  return api<LicenseStatus>("/api/license/activate", {
    method: "POST",
    body: JSON.stringify({ license }),
  })
}
