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

export type TokenTone = "masked" | "protected" | "unchanged";

function classForTone(tone: TokenTone): string {
  if (tone === "masked") {
    return "border-danger bg-danger-subtle text-danger line-through";
  }
  if (tone === "protected") {
    return "border-info bg-info-subtle font-semibold text-info";
  }
  return "border-border bg-surface text-text";
}

export function TokenChip({
  token,
  tone,
  isSelected = false,
  onClick,
}: {
  readonly token: string;
  readonly tone: TokenTone;
  readonly isSelected?: boolean;
  readonly onClick?: () => void;
}) {
  const toneClass = classForTone(tone);
  const ringClass = isSelected ? " outline-2 outline-offset-1 outline-focus-ring" : "";
  const baseClass = `rounded-md border px-2 py-1 font-mono text-xs ${toneClass}${ringClass}`;
  if (onClick === undefined) {
    return <span className={baseClass}>{token}</span>;
  }
  return (
    <button type="button" className={`${baseClass} cursor-pointer`} onClick={onClick}>
      {token}
    </button>
  );
}

export function TokenList({ children }: { readonly children: ReactNode }) {
  return <div className="flex flex-wrap gap-2">{children}</div>;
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
