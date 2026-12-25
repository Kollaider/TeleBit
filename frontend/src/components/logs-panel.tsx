import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { ScrollArea } from "@/components/ui/scroll-area"
import type { LogRow } from "@/lib/types"

export function LogsPanel({ logs }: { logs: LogRow[] }) {
  return (
    <div className="px-4 lg:px-6">
      <Card className="border-zinc-800 bg-zinc-900/50 shadow-none">
        <CardHeader>
          <CardTitle>Живая консоль</CardTitle>
        </CardHeader>
        <CardContent>
          <ScrollArea className="h-[60vh] rounded-lg border border-zinc-800 p-3">
            <div className="space-y-1 font-mono text-xs tabular-nums">
              {logs.length ? (
                logs.map((row, index) => (
                  <div key={`${row.ts}-${index}`} className="text-zinc-300">
                    <span className="text-zinc-500">[{row.ts}]</span> {row.level}{" "}
                    {row.message}
                  </div>
                ))
              ) : (
                <div className="text-muted-foreground">Логов пока нет.</div>
              )}
            </div>
          </ScrollArea>
        </CardContent>
      </Card>
    </div>
  )
}
