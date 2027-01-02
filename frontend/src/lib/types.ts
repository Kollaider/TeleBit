export type SectionId = "dashboard" | "connections" | "strategy" | "calibration" | "logs"

export type TelegramState =
  | "disconnected"
  | "qr_pending"
  | "password_required"
  | "connected"

export interface TelegramSnapshot {
  state: TelegramState | string
  busy: boolean
  account: string
  qr_png: string
  session_file: boolean
}

export interface BybitCoin {
  coin: string
  wallet: number
  equity: number
  usd: number
}

export interface BybitAssets {
  total_equity: number
  total_wallet: number
  available: number
  usdt: number
  coins: BybitCoin[]
}

export interface BybitPosition {
  symbol: string
  side: string
  size: number
  avg_price: number
  mark_price: number
  leverage: string
  unrealised_pnl: number
  stop_loss: string
  take_profit: string
}

export interface BybitStatus {
  connected: boolean
  demo: boolean
  testnet?: boolean
  balance_usdt: string
  api_key_mask: string
  api_key_set: boolean
  assets?: BybitAssets
  positions?: BybitPosition[]
}

export interface PublicSettings {
  telegram_api_id: string
  telegram_api_hash_set: boolean
  telegram_api_hash_mask: string
  xai_api_key_set: boolean
  xai_api_key_mask: string
  deepseek_api_key_set: boolean
  deepseek_api_key_mask: string
  llm_provider: "grok" | "deepseek" | string
  grok_model: string
  llm_api_key_set: boolean
  llm_api_key_mask: string
  llm_enabled: boolean
  bybit_api_key_set: boolean
  bybit_api_key_mask: string
  bybit_demo: boolean
  bybit_testnet?: boolean
  bybit_connected: boolean
  bybit_balance_usdt: string
  risk_mode: "usdt" | "percent" | string
  risk_basis: "margin" | "stop" | string
  risk_usdt: number
  risk_percent: number
  leverage: number
  breakeven_enabled: boolean
  breakeven_trigger: "tp1" | "percent" | string
  breakeven_trigger_percent: number
  breakeven_offset_percent: number
  one_trade_per_symbol: boolean
}

export interface DashboardStats {
  total_signals: number
  open_positions: number
  pnl_usdt: number
  pnl_today?: number
  pnl_week?: number
  pnl_month?: number
  winrate: number
  pnl_series?: PnlPoint[]
}

export interface SignalRow {
  signal_id: string
  channel_id: string
  telegram_msg_id: number
  parsed_at: string
  parser: string
  action: string
  symbol: string
  side: string
  status: string
  trade_status?: string | null
  trade_id?: string | null
  pnl?: number | null
  closed_at?: string | null
  text?: string
}

export interface ChannelRow {
  id: string
  title: string
  username?: string | null
  kind: string
  enabled: boolean
}

export interface LogRow {
  ts: string
  level: string
  message: string
}

export interface StatusResponse {
  telegram: TelegramSnapshot
  bybit: BybitStatus
  settings: PublicSettings
  stats: DashboardStats
  grok_models: string[]
  llm_models?: string[]
  llm_providers?: string[]
  channels: ChannelRow[]
  signals: SignalRow[]
  logs: LogRow[]
  version?: string
}

export interface AppVersion {
  name: string
  version: string
}

export interface DashboardResponse {
  stats: DashboardStats
  signals: SignalRow[]
  logs: LogRow[]
}

export interface PnlPoint {
  date: string
  pnl: number
}

export interface DetectedSymbol {
  raw: string
  symbol: string
  status: "available" | "mapped" | "unmapped" | string
  bybit_symbol: string
}

export interface ChannelProfile {
  channel_id: string
  title: string
  signal_keywords: string[]
  noise_patterns: string[]
  custom_parsing_prompt: string
  default_leverage: number | null
  symbol_aliases: Record<string, string>
  detected_symbols: DetectedSymbol[]
  history_count: number
  updated_at: string
}

export interface BacktestTradeEvent {
  kind: string
  ts: number | null
  price: number | null
  note: string
}

export interface BacktestChannelUpdate {
  msg_id: number
  ts: number
  text: string
  kind: string
}

export interface BacktestTrade {
  msg_id: number
  signal_ts: number
  symbol: string
  side: string
  entry_price: number | null
  exit_price: number | null
  entry_ts?: number | null
  exit_ts?: number | null
  exit_reason: string
  exit_label?: string
  pnl_pct: number
  pnl_usdt?: number
  pnl_account_pct?: number
  margin_usdt?: number
  status: string
  text?: string
  stop?: number | null
  take_profits?: number[]
  entry_from?: number | null
  entry_to?: number | null
  events?: BacktestTradeEvent[]
  channel_updates?: BacktestChannelUpdate[]
  compare?: "match" | "mismatch" | "unknown" | string
  hits?: string[]
}

export interface BacktestCandle {
  ts: number
  open: number
  high: number
  low: number
  close: number
  volume: number
}

export interface BacktestResult {
  channel_id: string
  title: string
  messages: number
  signals: number
  noise: { msg_id: number; reason: string; text: string }[]
  noise_count: number
  trades: BacktestTrade[]
  trades_total: number
  trades_closed: number
  trades_expired: number
  winrate: number
  net_pnl_pct: number
  net_pnl_usdt?: number
  max_drawdown_pct: number
  max_drawdown_usdt?: number
  start_balance_usdt?: number
  end_balance_usdt?: number
  trades_skipped?: number
  equity_curve: {
    ts: number
    equity: number
    equity_usdt?: number
    pnl_pct: number
    pnl_usdt?: number
    symbol: string
  }[]
  params?: {
    risk_mode?: string
    risk_basis?: string
    risk_usdt?: number
    risk_percent?: number
    leverage?: number
    start_balance_usdt?: number
    one_trade_per_symbol?: boolean
    breakeven_enabled?: boolean
  }
}

export interface KlinesProgress {
  run_id?: string
  symbol?: string
  pct?: number
  written?: number
  missing?: number
  done?: number
  index?: number
  total?: number
}

export interface BacktestProgress {
  run_id?: string
  stage?: string
  pct?: number
  symbol?: string
  error?: string
  index?: number
  total?: number
  missing?: number
  done?: number
}
