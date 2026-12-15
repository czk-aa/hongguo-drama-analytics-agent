import { Braces } from "lucide-react";

import { CopyButton } from "@/components/copy-button";
import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";

export interface SqlEntry {
  label?: string;
  sql: string;
}

export function SqlSheet({
  open,
  onOpenChange,
  title,
  description,
  entries,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  entries: SqlEntry[];
}) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent>
        <SheetHeader>
          <SheetTitle className="flex items-center gap-2">
            <Braces className="h-4 w-4 text-primary" />
            {title}
          </SheetTitle>
          <SheetDescription>{description || "看板与问答共用指标语义层，SQL 可直接审计。"}</SheetDescription>
        </SheetHeader>
        <SheetBody className="space-y-4">
          {entries.map((entry, index) => (
            <div key={`${entry.label || "sql"}-${index}`} className="space-y-2">
              <div className="flex items-center justify-between gap-3">
                <p className="text-xs font-medium text-foreground">
                  {entry.label || `SQL ${index + 1}`}
                </p>
                <CopyButton value={entry.sql} label="复制 SQL" />
              </div>
              <pre className="overflow-x-auto rounded-xl bg-slate-950 p-4 text-[12px] leading-relaxed text-slate-200">
                <code>{entry.sql}</code>
              </pre>
            </div>
          ))}
          {!entries.length && <p className="text-sm text-muted-foreground">暂无 SQL。</p>}
        </SheetBody>
      </SheetContent>
    </Sheet>
  );
}
