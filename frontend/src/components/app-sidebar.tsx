import * as React from "react"
import {
  CableIcon,
  FlaskConicalIcon,
  LayoutDashboardIcon,
  ScrollTextIcon,
  ShieldIcon,
  TerminalIcon,
} from "lucide-react"

import { NavMain } from "@/components/nav-main"
import { NavUser } from "@/components/nav-user"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
} from "@/components/ui/sidebar"
import type { SectionId } from "@/lib/types"

const NAV = [
  {
    id: "dashboard" as const,
    title: "Дашборд",
    icon: <LayoutDashboardIcon />,
  },
  {
    id: "connections" as const,
    title: "Подключения",
    icon: <CableIcon />,
  },
  {
    id: "strategy" as const,
    title: "Стратегия и Безубыток",
    icon: <ShieldIcon />,
  },
  {
    id: "calibration" as const,
    title: "Калибровка и Бэктест",
    icon: <FlaskConicalIcon />,
  },
  {
    id: "logs" as const,
    title: "Логи",
    icon: <ScrollTextIcon />,
  },
]

export function AppSidebar({
  active,
  onNavigate,
  account,
  version,
  ...props
}: React.ComponentProps<typeof Sidebar> & {
  active: SectionId
  onNavigate: (id: SectionId) => void
  account: string
  version?: string
}) {
  return (
    <Sidebar collapsible="icon" {...props}>
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton
              className="data-[slot=sidebar-menu-button]:p-1.5!"
              tooltip="TeleBit"
            >
              <TerminalIcon className="size-5!" />
              <span className="text-base font-semibold">TeleBit</span>
              {version ? (
                <span className="ml-auto font-mono text-xs tabular-nums text-zinc-500 group-data-[collapsible=icon]:hidden">
                  {version}
                </span>
              ) : null}
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        <NavMain items={NAV} active={active} onSelect={onNavigate} />
      </SidebarContent>
      <SidebarFooter>
        <NavUser
          user={{
            name: account || "Не подключено",
            email: "Telegram / Bybit",
            avatar: "",
          }}
        />
      </SidebarFooter>
    </Sidebar>
  )
}
