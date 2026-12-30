export type LicenseMode = "offline" | "online"

export type LicenseState =
  | "missing"
  | "active"
  | "invalid"
  | "wrong_machine"
  | "expired"

export interface LicenseStatus {
  mode: LicenseMode | string
  state: LicenseState | string
  machine_id: string
  issued_to: string
  license_id: string
  expires_at: string | null
  features: string[]
  watermark: string
  detail: string
  active: boolean
}
