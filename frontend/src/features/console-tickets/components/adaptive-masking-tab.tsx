import { AlertCircle, Info, MinusCircle } from "lucide-react";
import { useState } from "react";

import {
  Cluster,
  CodeBlock,
  DescriptionList,
  Heading,
  Identifier,
  InlineMessage,
  MetricCard,
  MetricGrid,
  SplitGrid,
  Stack,
  StatusBadge,
  SurfaceCard,
  TokenChip,
  TokenList,
} from "@/design-system";
import type { AdaptiveMaskingExecutionContract } from "@/features/console-tickets/api/contract-types";

function formatMetric(value: number | null | undefined, suffix = ""): string {
  if (value === null || value === undefined) {
    return "N/A";
  }
  return suffix ? `${String(value)}${suffix}` : value.toFixed(4);
}

function decisionForToken(isMasked: boolean, isProtected: boolean): string {
  if (isMasked) return "MASKED";
  if (isProtected) return "PROTECTED";
  return "UNCHANGED";
}

function toneForToken(isMasked: boolean, isProtected: boolean) {
  if (isMasked) return "masked" as const;
  if (isProtected) return "protected" as const;
  return "unchanged" as const;
}

function tokenDecisionAndStatus(masking: AdaptiveMaskingExecutionContract, index: number) {
  const isMasked = (masking.masked_token_indices ?? []).includes(index);
  const isProtected = Boolean((masking.protected_tokens ?? [])[index]);
  return {
    decision: decisionForToken(isMasked, isProtected),
    status: isProtected ? "Protected" : "Not protected",
  };
}

function tokenInspectorItems(masking: AdaptiveMaskingExecutionContract, index: number) {
  const token = (masking.tokens ?? [])[index] ?? "";
  const importance = (masking.token_importance ?? [])[index];
  const reason = (masking.protection_reasons ?? [])[index] ?? "None";
  const { decision, status } = tokenDecisionAndStatus(masking, index);
  return [
    { term: "Original token", description: <Identifier>{token}</Identifier> },
    { term: "Masking decision", description: decision },
    {
      term: "Importance score",
      description: importance === undefined ? "Not available" : importance.toFixed(4),
    },
    { term: "Protection status", description: status },
    { term: "Protection reason", description: reason },
    { term: "Position", description: String(index) },
  ];
}

function TokenInspector({
  masking,
  index,
}: {
  readonly masking: AdaptiveMaskingExecutionContract;
  readonly index: number;
}) {
  return (
    <SurfaceCard>
      <Stack gap="2">
        <Heading level={3} size="item">
          Token Inspector (Position {String(index)})
        </Heading>
        <DescriptionList items={tokenInspectorItems(masking, index)} />
      </Stack>
    </SurfaceCard>
  );
}

function MaskingSummaryGrid({
  masking,
  eligibleCount,
  maskedCount,
  protectedCount,
}: {
  readonly masking: AdaptiveMaskingExecutionContract;
  readonly eligibleCount: number;
  readonly maskedCount: number;
  readonly protectedCount: number;
}) {
  return (
    <MetricGrid>
      <MetricCard label="Execution status" value={masking.execution_status} />
      <MetricCard label="FastText model version" value={masking.fasttext_version || "N/A"} />
      <MetricCard label="Algorithm version" value={masking.algorithm_version || "N/A"} />
      <MetricCard label="Configuration version" value={masking.configuration_version || "N/A"} />
      <MetricCard label="Predictive entropy" value={formatMetric(masking.predictive_entropy)} />
      <MetricCard label="Normalized entropy" value={formatMetric(masking.normalized_entropy)} />
      <MetricCard label="Masking budget" value={formatMetric(masking.masking_budget, " tokens")} />
      <MetricCard label="Eligible tokens" value={String(eligibleCount)} />
      <MetricCard label="Masked tokens" value={String(maskedCount)} />
      <MetricCard label="Protected tokens" value={String(protectedCount)} />
      <MetricCard
        label="Execution duration"
        value={`${String(masking.execution_duration_ms)} ms`}
      />
    </MetricGrid>
  );
}

function TokenVisualizationSection({
  masking,
  tokens,
  maskedSet,
  protectedFlags,
}: {
  readonly masking: AdaptiveMaskingExecutionContract;
  readonly tokens: readonly string[];
  readonly maskedSet: ReadonlySet<number>;
  readonly protectedFlags: readonly boolean[];
}) {
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  if (tokens.length === 0) {
    return null;
  }
  return (
    <Stack gap="3">
      <Heading level={3} size="item">
        Token-Level Visualization
      </Heading>
      <Cluster>
        <TokenChip token="Masked" tone="masked" />
        <TokenChip token="Protected" tone="protected" />
        <TokenChip token="Unchanged" tone="unchanged" />
      </Cluster>
      <TokenList>
        {tokens.map((token, idx) => (
          <TokenChip
            key={`${String(idx)}-${token}`}
            token={token}
            tone={toneForToken(maskedSet.has(idx), Boolean(protectedFlags[idx]))}
            isSelected={selectedIndex === idx}
            onClick={() => {
              setSelectedIndex(idx);
            }}
          />
        ))}
      </TokenList>
      {selectedIndex !== null && selectedIndex < tokens.length && (
        <TokenInspector masking={masking} index={selectedIndex} />
      )}
    </Stack>
  );
}

function MaskingBody({ masking }: { readonly masking: AdaptiveMaskingExecutionContract }) {
  const tokens = masking.tokens ?? [];
  const maskedSet = new Set(masking.masked_token_indices ?? []);
  const protectedFlags = masking.protected_tokens ?? [];
  const eligibleCount = tokens.filter((_, idx) => !protectedFlags[idx]).length;
  const protectedCount = protectedFlags.filter(Boolean).length;

  return (
    <Stack gap="4">
      <MaskingSummaryGrid
        masking={masking}
        eligibleCount={eligibleCount}
        maskedCount={maskedSet.size}
        protectedCount={protectedCount}
      />
      {masking.skip_reason != null && (
        <InlineMessage tone="muted" icon={Info}>
          Skipped: {masking.skip_reason}
        </InlineMessage>
      )}
      {masking.failure_reason != null && (
        <InlineMessage tone="danger" icon={AlertCircle}>
          Failure: {masking.failure_reason}
        </InlineMessage>
      )}
      <SplitGrid>
        <SurfaceCard>
          <CodeBlock
            label="Original Request (Sanitized)"
            text={masking.original_input || "(empty)"}
          />
        </SurfaceCard>
        <SurfaceCard>
          <CodeBlock
            label="Transformed Request (Passed to DistilBERT)"
            text={masking.transformed_input || "(empty)"}
          />
        </SurfaceCard>
      </SplitGrid>
      <TokenVisualizationSection
        masking={masking}
        tokens={tokens}
        maskedSet={maskedSet}
        protectedFlags={protectedFlags}
      />
    </Stack>
  );
}

/** Adaptive Masking tab showing per-ticket masking execution and token inspector. */
export function AdaptiveMaskingTab({
  masking,
}: {
  readonly masking: AdaptiveMaskingExecutionContract | undefined;
}) {
  if (masking === undefined || masking.execution_status === "NOT_EXECUTED") {
    return (
      <Stack gap="3">
        <StatusBadge presentation={{ tone: "neutral", icon: MinusCircle, label: "NOT EXECUTED" }} />
        <InlineMessage tone="muted" icon={Info}>
          Adaptive masking was NOT EXECUTED for this ticket. This execution predates runtime
          FastText adaptive masking integration.
        </InlineMessage>
      </Stack>
    );
  }
  return <MaskingBody masking={masking} />;
}
