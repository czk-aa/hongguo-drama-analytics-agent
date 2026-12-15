import { cn } from "@/lib/utils";

export function AnimatedGradientText({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <span className={cn("text-gradient animate-gradient-x inline-block", className)}>
      {children}
    </span>
  );
}
