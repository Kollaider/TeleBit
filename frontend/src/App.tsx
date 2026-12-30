import { useMemo, useState, type CSSProperties } from "react"

import { AssetsPanel } from "@/components/assets-panel"
import { PositionsPanel } from "@/components/positions-panel"
import { AppSidebar } from "@/components/app-sidebar"
import { CalibrationBacktestPanel } from "@/components/calibration-backtest-panel"
import { ChartAreaInteractive } from "@/components/chart-area-interactive"
import { ConnectionsPanel } from "@/components/connections-panel"
import { DataTable } from "@/components/data-table"
import { LogsPanel } from "@/components/logs-panel"
import { SectionCards } from "@/components/section-cards"
import { SiteHeader } from "@/components/site-header"
import { StrategyPanel } from "@/components/strategy-panel"
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar"
import { useTelebit } from "@/hooks/use-telebit"
import type { SectionId } from "@/lib/types"

const TITLES: Record<SectionId, string> = {
  dashboard: "Дашборд",
  connections: "Подключения",
  strategy: "Стратегия и Безубыток",
  calibration: "Калибровка и Бэктест",
  logs: "Логи",
}

function App() {
  const [section, setSection] = useState<SectionId>("dashboard")
  const state = useTelebit()
  const title = useMemo(() => TITLES[section], [section])

  return (
    <SidebarProvider
      style={
        {
          "--sidebar-width": "calc(var(--spacing) * 72)",
          "--header-height": "calc(var(--spacing) * 12)",
        } as CSSProperties
      }
    >
      <AppSidebar
        variant="inset"
        active={section}
        onNavigate={setSection}
        account={state.telegram?.account || ""}
      />
      <SidebarInset className="bg-zinc-950">
        <SiteHeader title={title} online={state.online} />
        <div className="flex flex-1 flex-col">
          <div className="@container/main flex flex-1 flex-col gap-2">
            <div className="flex flex-col gap-3 py-4 md:gap-4">
              {state.error ? (
                <p className="px-4 text-sm text-rose-500 lg:px-6">{state.error}</p>
              ) : null}
              {section === "dashboard" ? (
                <>
                  <SectionCards stats={state.stats} />
                  <div className="px-4 lg:px-6">
                    <AssetsPanel bybit={state.bybit} />
                  </div>
                  <div className="px-4 lg:px-6">
                    <PositionsPanel bybit={state.bybit} onRefresh={state.refresh} />
                  </div>
                  <div className="px-4 lg:px-6">
                    <ChartAreaInteractive data={state.pnlSeries} />
                  </div>
                  <DataTable data={state.signals} />
                </>
              ) : null}
              {section === "connections" ? (
                <ConnectionsPanel
                  telegram={state.telegram}
                  bybit={state.bybit}
                  settings={state.settings}
                  channels={state.channels}
                  models={state.models}
                  onRefresh={state.refresh}
                />
              ) : null}
              {section === "strategy" ? (
                <StrategyPanel
                  settings={state.settings}
                  onRefresh={state.refresh}
                />
              ) : null}
              {section === "calibration" ? (
                <CalibrationBacktestPanel
                  telegram={state.telegram}
                  channels={state.channels}
                  klinesProgress={state.klinesProgress}
                  backtestProgress={state.backtestProgress}
                />
              ) : null}
              {section === "logs" ? <LogsPanel logs={state.logs} /> : null}
            </div>
          </div>
        </div>
      </SidebarInset>
    </SidebarProvider>
  )
}

export default App
