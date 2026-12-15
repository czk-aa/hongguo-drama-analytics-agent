import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

export function DashboardSkeleton() {
  return (
    <div className="space-y-6">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }).map((_, index) => (
          <Card key={index} className="space-y-3 border-border/60 bg-card/60 p-5 shadow-none">
            <Skeleton className="h-3 w-1/2" />
            <Skeleton className="h-8 w-2/3" />
            <Skeleton className="h-2.5 w-1/3" />
          </Card>
        ))}
      </div>
      <div className="grid gap-3 xl:grid-cols-2">
        {Array.from({ length: 2 }).map((_, index) => (
          <Card key={index} className="space-y-4 border-border/60 bg-card/60 p-5 shadow-none">
            <Skeleton className="h-3 w-1/3" />
            <Skeleton className="h-[220px] w-full rounded-xl" />
            <Skeleton className="h-2.5 w-2/3" />
          </Card>
        ))}
      </div>
    </div>
  );
}
