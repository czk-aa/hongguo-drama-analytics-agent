import { Skeleton } from "@/components/ui/skeleton";

export function PageFallback() {
  return (
    <div className="mx-auto max-w-4xl space-y-4 py-8" aria-label="页面加载中">
      <Skeleton className="h-6 w-40" />
      <Skeleton className="h-40 w-full rounded-3xl" />
      <div className="grid gap-3 sm:grid-cols-2">
        <Skeleton className="h-12 w-full rounded-xl" />
        <Skeleton className="h-12 w-full rounded-xl" />
      </div>
    </div>
  );
}

export function AnswerFallback() {
  return (
    <div className="space-y-3" aria-label="回答加载中">
      <Skeleton className="h-3 w-2/3" />
      <Skeleton className="h-3 w-5/6" />
      <Skeleton className="h-24 w-full rounded-xl" />
    </div>
  );
}
