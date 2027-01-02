import * as React from "react"
import {
  columnFilteringFeature,
  columnVisibilityFeature,
  createColumnHelper,
  createFilteredRowModel,
  createPaginatedRowModel,
  createSortedRowModel,
  filterFn_includesString,
  FlexRender,
  rowPaginationFeature,
  rowSortingFeature,
  sortFn_alphanumeric,
  sortFn_text,
  tableFeatures,
  useTable,
  type ColumnFiltersState,
  type SortingState,
} from "@tanstack/react-table"
import { ArrowUpDownIcon, ChevronLeftIcon, ChevronRightIcon } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import type { SignalRow } from "@/lib/types"

const STATUS_LABELS: Record<string, string> = {
  recognized: "Распознан",
  executed: "Исполнен",
  error: "Ошибка",
  breakeven: "Безубыток",
  skipped: "Пропущен",
  pending: "Лимит",
  closed_win: "Прибыль",
  closed_loss: "Убыток",
}

const CLOSED_STATUSES = new Set(["closed_win", "closed_loss"])

const features = tableFeatures({
  columnFilteringFeature,
  columnVisibilityFeature,
  rowPaginationFeature,
  rowSortingFeature,
  filteredRowModel: createFilteredRowModel(),
  paginatedRowModel: createPaginatedRowModel(),
  sortedRowModel: createSortedRowModel(),
  filterFns: { includesString: filterFn_includesString },
  sortFns: { alphanumeric: sortFn_alphanumeric, text: sortFn_text },
})

const columnHelper = createColumnHelper<typeof features, SignalRow>()

function statusOf(row: SignalRow) {
  return row.trade_status || row.status || "recognized"
}

function SideBadge({ side }: { side: string }) {
  const value = (side || "").toUpperCase()
  if (value === "BUY" || value === "LONG") {
    return (
      <Badge className="border-emerald-500/30 bg-emerald-500/10 text-emerald-500">
        LONG
      </Badge>
    )
  }
  if (value === "SELL" || value === "SHORT") {
    return (
      <Badge className="border-rose-500/30 bg-rose-500/10 text-rose-500">
        SHORT
      </Badge>
    )
  }
  return <Badge variant="outline">{side || "—"}</Badge>
}

const columns = columnHelper.columns([
  columnHelper.accessor("parsed_at", {
    header: ({ column }) => (
      <Button
        variant="ghost"
        size="sm"
        onClick={() => column.toggleSorting(column.getIsSorted() === "asc")}
      >
        Время
        <ArrowUpDownIcon />
      </Button>
    ),
    cell: ({ row }) => (
      <span className="font-mono text-xs tabular-nums text-muted-foreground">
        {row.original.parsed_at}
      </span>
    ),
  }),
  columnHelper.accessor("symbol", {
    filterFn: "includesString",
    header: ({ column }) => (
      <Button
        variant="ghost"
        size="sm"
        onClick={() => column.toggleSorting(column.getIsSorted() === "asc")}
      >
        Тикер
        <ArrowUpDownIcon />
      </Button>
    ),
    cell: ({ row }) => (
      <span className="font-mono tabular-nums">{row.original.symbol || "—"}</span>
    ),
  }),
  columnHelper.accessor("side", {
    header: "Сторона",
    cell: ({ row }) => <SideBadge side={row.original.side} />,
  }),
  columnHelper.accessor("action", {
    header: "Действие",
    cell: ({ row }) => row.original.action,
  }),
  columnHelper.accessor((row) => statusOf(row), {
    id: "status",
    header: "Статус",
    cell: ({ row }) => {
      const status = statusOf(row.original)
      if (status === "closed_win") {
        return (
          <Badge className="border-emerald-500/30 bg-emerald-500/10 text-emerald-500">
            {STATUS_LABELS[status]}
          </Badge>
        )
      }
      if (status === "closed_loss") {
        return (
          <Badge className="border-rose-500/30 bg-rose-500/10 text-rose-500">
            {STATUS_LABELS[status]}
          </Badge>
        )
      }
      return (
        <Badge variant="outline">{STATUS_LABELS[status] || status}</Badge>
      )
    },
    filterFn: "includesString",
  }),
  columnHelper.accessor("pnl", {
    header: ({ column }) => (
      <Button
        variant="ghost"
        size="sm"
        onClick={() => column.toggleSorting(column.getIsSorted() === "asc")}
      >
        PnL
        <ArrowUpDownIcon />
      </Button>
    ),
    cell: ({ row }) => {
      const status = statusOf(row.original)
      if (!CLOSED_STATUSES.has(status) || row.original.pnl == null) {
        return <span className="font-mono tabular-nums text-muted-foreground">—</span>
      }
      const pnl = Number(row.original.pnl)
      return (
        <span
          className={`font-mono tabular-nums ${pnl > 0 ? "text-emerald-500" : pnl < 0 ? "text-rose-500" : "text-muted-foreground"}`}
        >
          {pnl > 0 ? "+" : ""}
          {pnl.toFixed(2)}
        </span>
      )
    },
  }),
])

export function DataTable({ data }: { data: SignalRow[] }) {
  const [sorting, setSorting] = React.useState<SortingState>([
    { id: "parsed_at", desc: true },
  ])
  const [columnFilters, setColumnFilters] = React.useState<ColumnFiltersState>([])
  const [pagination, setPagination] = React.useState({
    pageIndex: 0,
    pageSize: 10,
  })
  const [query, setQuery] = React.useState("")
  const [status, setStatus] = React.useState("all")

  const table = useTable({
    features,
    data,
    columns,
    state: {
      sorting,
      columnFilters,
      pagination,
    },
    getRowId: (row) => row.signal_id,
    onSortingChange: setSorting,
    onColumnFiltersChange: setColumnFilters,
    onPaginationChange: setPagination,
  })

  React.useEffect(() => {
    table.getColumn("symbol")?.setFilterValue(query)
  }, [query, table])

  React.useEffect(() => {
    table.getColumn("status")?.setFilterValue(status === "all" ? "" : status)
  }, [status, table])

  return (
    <div className="flex flex-col gap-3 px-4 lg:px-6">
      <div className="flex flex-wrap items-center gap-2">
        <Input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Фильтр по тикеру"
          className="max-w-xs"
        />
        <Select value={status} onValueChange={setStatus}>
          <SelectTrigger size="sm" className="w-44">
            <SelectValue placeholder="Статус" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">Все статусы</SelectItem>
            <SelectItem value="recognized">Распознан</SelectItem>
            <SelectItem value="executed">Исполнен</SelectItem>
            <SelectItem value="error">Ошибка</SelectItem>
            <SelectItem value="breakeven">Безубыток</SelectItem>
            <SelectItem value="pending">Лимит</SelectItem>
            <SelectItem value="closed_win">Прибыль</SelectItem>
            <SelectItem value="closed_loss">Убыток</SelectItem>
          </SelectContent>
        </Select>
      </div>
      <div className="overflow-hidden rounded-lg border border-zinc-800">
        <Table>
          <TableHeader className="bg-zinc-900/80">
            {table.getHeaderGroups().map((headerGroup) => (
              <TableRow key={headerGroup.id}>
                {headerGroup.headers.map((header) => (
                  <TableHead key={header.id}>
                    {header.isPlaceholder ? null : <FlexRender header={header} />}
                  </TableHead>
                ))}
              </TableRow>
            ))}
          </TableHeader>
          <TableBody>
            {table.getRowModel().rows.length ? (
              table.getRowModel().rows.map((row) => (
                <TableRow key={row.id}>
                  {row.getVisibleCells().map((cell) => (
                    <TableCell key={cell.id}>
                      <FlexRender cell={cell} />
                    </TableCell>
                  ))}
                </TableRow>
              ))
            ) : (
              <TableRow>
                <TableCell colSpan={columns.length} className="h-24 text-center">
                  Сигналов пока нет.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>
      <div className="flex items-center justify-end gap-2">
        <span className="font-mono text-xs tabular-nums text-muted-foreground">
          {table.state.pagination.pageIndex + 1} / {Math.max(table.getPageCount(), 1)}
        </span>
        <Button
          variant="outline"
          size="icon"
          onClick={() => table.previousPage()}
          disabled={!table.getCanPreviousPage()}
        >
          <ChevronLeftIcon />
        </Button>
        <Button
          variant="outline"
          size="icon"
          onClick={() => table.nextPage()}
          disabled={!table.getCanNextPage()}
        >
          <ChevronRightIcon />
        </Button>
      </div>
    </div>
  )
}
