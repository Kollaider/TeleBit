import { Separator } from "@/components/ui/separator"
import { SidebarTrigger } from "@/components/ui/sidebar"

export function SiteHeader({
  title,
  online,
  licenseId,
  version,
}: {
  title: string
  online: boolean
  licenseId?: string
  version?: string
}) {
  return (
    <header className="flex h-(--header-height) shrink-0 items-center gap-2 border-b border-zinc-800 transition-[width,height] ease-linear group-has-data-[collapsible=icon]/sidebar-wrapper:h-(--header-height)">
      <div className="flex w-full items-center gap-1 px-4 lg:gap-2 lg:px-6">
        <SidebarTrigger className="-ml-1" />
        <Separator
          orientation="vertical"
          className="mx-2 data-[orientation=vertical]:h-4"
        />
        <h1 className="text-base font-medium">{title}</h1>
        {version ? (
          <span className="ml-3 font-mono text-xs tabular-nums text-zinc-500">
            v{version}
          </span>
        ) : null}
        {licenseId ? (
          <span className="ml-2 font-mono text-xs tabular-nums text-zinc-500">
            {licenseId}
          </span>
        ) : null}
        <span
          className={`ml-auto text-xs ${online ? "text-emerald-500" : "text-rose-500"}`}
        >
          {online ? "онлайн" : "нет связи"}
        </span>
      </div>
    </header>
  )
}
