import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { columnLabel, fmtValue } from "@/lib/format";

export function ResultTable({
  rows,
  columns,
  unit,
  maxRows = 30,
}: {
  rows: Record<string, unknown>[];
  columns?: string[];
  unit?: string;
  maxRows?: number;
}) {
  if (!rows?.length) return null;
  const cols = (columns?.length ? columns : Object.keys(rows[0])).filter(
    (key) => key !== "lo80" && key !== "hi80" && key !== "lo95" && key !== "hi95",
  );
  const visible = rows.slice(0, maxRows);
  const numeric = (key: string) => key === "value" || key.endsWith("_cnt") || key.endsWith("_rate");

  return (
    <div className="overflow-hidden rounded-xl border border-border/70">
      <Table>
        <TableHeader>
          <TableRow className="bg-muted/40 hover:bg-muted/40">
            {cols.map((col) => (
              <TableHead key={col}>{columnLabel(col)}</TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {visible.map((row, index) => (
            <TableRow key={index}>
              {cols.map((col) => (
                <TableCell
                  key={col}
                  className={numeric(col) ? "text-right tabular-nums" : undefined}
                >
                  {col === "value" || numeric(col)
                    ? fmtValue(row[col], unit)
                    : String(row[col] ?? "—")}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {rows.length > maxRows && (
        <div className="border-t border-border/70 px-3 py-2 text-[11px] text-muted-foreground">
          仅展示前 {maxRows} 行，共 {rows.length} 行
        </div>
      )}
    </div>
  );
}
