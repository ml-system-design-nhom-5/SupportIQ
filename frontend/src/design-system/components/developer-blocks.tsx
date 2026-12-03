import type { ReactNode } from "react";

export function MetricGrid({ children }: { readonly children: ReactNode }) {
  return <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">{children}</div>;
}

export function SplitGrid({ children }: { readonly children: ReactNode }) {
  return <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">{children}</div>;
}

export function RowBetween({ children }: { readonly children: ReactNode }) {
  return <div className="flex flex-wrap items-center justify-between gap-2">{children}</div>;
}

export function MetricCard({ label, value }: { readonly label: string; readonly value: string }) {
  return (
    <div className="rounded-md border border-border bg-surface px-4 py-3">
      <div className="mb-1 text-xs text-text-muted">{label}</div>
      <div className="text-sm font-semibold text-text">{value}</div>
    </div>
  );
}

export function SurfaceCard({ children }: { readonly children: ReactNode }) {
  return <div className="rounded-md border border-border bg-surface p-4">{children}</div>;
}

export function CodeBlock({ label, text }: { readonly label?: string; readonly text: string }) {
  return (
    <div>
      {label !== undefined && <div className="mb-1 text-xs text-text-muted">{label}</div>}
      <pre className="m-0 rounded-md border border-border bg-background p-3 font-mono text-xs break-words whitespace-pre-wrap text-text">
        {text}
      </pre>
    </div>
  );
}

export function ScoreBar({ label, value }: { readonly label: string; readonly value: number }) {
  const pct = Math.max(0, Math.min(100, Math.round(value * 100)));
  return (
    <div>
      <div className="mb-1 flex items-center justify-between text-sm">
        <span>{label}</span>
        <span className="font-semibold">{value.toFixed(2)}</span>
      </div>
      <progress className="h-2 w-full accent-primary" value={pct} max={100} />
    </div>
  );
}
