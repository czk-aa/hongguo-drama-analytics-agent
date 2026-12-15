import { cn } from "@/lib/utils";

export function ShineBorder({
  children,
  className,
  innerClassName,
}: {
  children: React.ReactNode;
  className?: string;
  innerClassName?: string;
}) {
  return (
    <div className={cn("relative overflow-hidden rounded-2xl p-px", className)}>
      <div className="pointer-events-none absolute inset-[-120%] animate-[spin_9s_linear_infinite] bg-[conic-gradient(from_0deg,transparent_0%,hsl(var(--primary)/0.32)_12%,transparent_28%,transparent_100%)] opacity-80" />
      <div className={cn("relative h-full rounded-[calc(1rem-1px)] bg-card", innerClassName)}>
        {children}
      </div>
    </div>
  );
}
