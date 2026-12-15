import { Database } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { fmtValue } from "@/lib/format";
import type { DashTable } from "@/types";

export function DataTableCard({ table, onSql }: { table: DashTable; onSql: () => void }) {
  return (
    <Card className="border-border/70 bg-card/80 p-4 shadow-none sm:p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold">{table.title}</h3>
          <p className="text-[11px] text-muted-foreground">
            按 {table.dim_label} 拆分 · Top {table.limit}
          </p>
        </div>
        <Button
          variant="ghost"
          size="sm"
          onClick={onSql}
          className="h-7 gap-1 px-2 text-[10px] text-muted-foreground"
        >
          <Database className="h-3 w-3" />
          SQL 溯源（{table.sqls.length}）
        </Button>
      </div>
      <Table>
        <TableHeader>
          <TableRow className="bg-muted/30 hover:bg-muted/30">
            <TableHead>{table.dim_label}</TableHead>
            {table.columns.map((column) => (
              <TableHead key={column.key} className="text-right">
                <span className="block">{column.label}</span>
                <span className="block text-[10px] font-normal text-muted-foreground/80">
                  {column.mode_label}
                </span>
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {table.rows.map((row, index) => (
            <TableRow key={index}>
              <TableCell>{String(row[table.dim] ?? "—")}</TableCell>
              {table.columns.map((column) => (
                <TableCell key={column.key} className="text-right tabular-nums">
                  {fmtValue(row[column.key], column.unit)}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <details className="mt-3">
        <summary className="cursor-pointer text-[11px] text-muted-foreground hover:text-foreground">
          查看口径说明
        </summary>
        <ul className="mt-2 space-y-1 text-[11px] leading-relaxed text-muted-foreground">
          {table.footnotes.map((note, index) => (
            <li key={index}>· {note}</li>
          ))}
        </ul>
      </details>
    </Card>
  );
}
