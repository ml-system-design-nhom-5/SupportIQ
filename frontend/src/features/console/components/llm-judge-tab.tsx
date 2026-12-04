/**
 * The LLM Judge tab of the Developer details modal (developer observability design; UI-35): the
 * evaluation of the runtime judge, its scores, the critical gates, its findings, and the one
 * regeneration. Values are shown as `backend` sent them, also one that this version does not
 * know. A rejected draft is never shown (ESC-05), so a regeneration shows the lengths of its
 * drafts, never their text. While the deferred judgment of the draft is pending (ADR-0043), the
 * tab says so; its evaluation shows once the verdict arrives.
 */
import { Clock, Info, MinusCircle } from "lucide-react";

import {
  CodeBlock,
  DescriptionList,
  formatMilliseconds,
  Heading,
  InlineMessage,
  MetricCard,
  MetricGrid,
  ScoreBar,
  Stack,
  StatusBadge,
  SurfaceCard,
} from "@/design-system";
import type {
  JudgeEvaluationContract,
  RegenerationAttemptContract,
} from "@/features/console/api/contract-types";
import { formatCharacterCount, yesNo } from "@/features/console/model/developer-judge";

/**
 * Render one regeneration: the lengths of its drafts, the feedback, and the new evaluation.
 *
 * @param props - The attempt.
 * @param props.attempt - The attempt as sent.
 * @returns The card of the attempt.
 */
function RegenerationAttemptCard({ attempt }: { readonly attempt: RegenerationAttemptContract }) {
  const regenerated = attempt.regenerated_draft_char_count;
  return (
    <SurfaceCard>
      <Stack gap="3">
        <Heading level={3} size="item">
          {`Attempt ${String(attempt.attempt_number)}: ${attempt.final_outcome}`}
        </Heading>
        <DescriptionList
          items={[
            {
              term: "Rejected draft",
              description: formatCharacterCount(attempt.original_draft_char_count),
            },
            {
              term: "Regenerated draft",
              description:
                regenerated === undefined
                  ? "No draft passed the grounding check"
                  : formatCharacterCount(regenerated),
            },
          ]}
        />
        <CodeBlock label="Judge feedback" text={JSON.stringify(attempt.judge_feedback, null, 2)} />
        {attempt.subsequent_evaluation !== undefined && (
          <CodeBlock
            label="Evaluation of the regenerated draft"
            text={JSON.stringify(attempt.subsequent_evaluation, null, 2)}
          />
        )}
      </Stack>
    </SurfaceCard>
  );
}

/**
 * Render a list of findings of the judge.
 *
 * @param props - The title and the findings.
 * @param props.title - The heading of the list.
 * @param props.items - The findings, or undefined when there are none.
 * @returns The card, or nothing when there are no findings.
 */
function FindingsCard({
  title,
  items,
}: {
  readonly title: string;
  readonly items: readonly string[] | undefined;
}) {
  if (items === undefined || items.length === 0) {
    return null;
  }
  return (
    <SurfaceCard>
      <Stack gap="2">
        <Heading level={3} size="item">
          {title}
        </Heading>
        <ul>
          {items.map((item, index) => (
            <li key={`${String(index)}-${item}`}>{item}</li>
          ))}
        </ul>
      </Stack>
    </SurfaceCard>
  );
}

/**
 * Render the summary of an evaluation.
 *
 * @param props - The evaluation.
 * @param props.judge - The evaluation as sent.
 * @returns The grid of values.
 */
function JudgeSummaryGrid({ judge }: { readonly judge: JudgeEvaluationContract }) {
  return (
    <MetricGrid>
      <MetricCard label="Provider" value={judge.provider} />
      <MetricCard label="Model" value={judge.model} />
      <MetricCard label="Evaluated at" value={judge.evaluated_at} />
      <MetricCard label="Judge duration" value={formatMilliseconds(judge.execution_duration_ms)} />
      <MetricCard label="Verdict of the judge" value={judge.initial_verdict} />
      <MetricCard
        label="Changed by the critical gates"
        value={yesNo(judge.has_critical_gate_override)}
      />
      <MetricCard label="Verdict after the gates" value={judge.verdict} />
      <MetricCard label="Final decision" value={judge.final_decision} />
    </MetricGrid>
  );
}

/**
 * Render the critical gates and the counts of an evaluation.
 *
 * @param props - The evaluation.
 * @param props.judge - The evaluation as sent.
 * @returns The card.
 */
function CriticalGatesCard({ judge }: { readonly judge: JudgeEvaluationContract }) {
  const items = [
    { term: "Critical policy violation", description: yesNo(judge.has_critical_policy_violation) },
    { term: "Passes the critical gates", description: yesNo(judge.can_pass_critical_gates) },
    { term: "Regenerations", description: String(judge.regeneration_count) },
    ...(judge.insufficiency_type === undefined
      ? []
      : [{ term: "Insufficiency type", description: judge.insufficiency_type }]),
  ];
  return (
    <SurfaceCard>
      <Stack gap="2">
        <Heading level={3} size="item">
          Critical gates
        </Heading>
        <DescriptionList items={items} />
      </Stack>
    </SurfaceCard>
  );
}

/**
 * Render an evaluation that the judge returned.
 *
 * @param props - The evaluation.
 * @param props.judge - The evaluation as sent.
 * @returns The tab content.
 */
function JudgeEvaluationView({ judge }: { readonly judge: JudgeEvaluationContract }) {
  const attempts = judge.regeneration_attempts ?? [];
  return (
    <Stack gap="4">
      <JudgeSummaryGrid judge={judge} />
      <SurfaceCard>
        <Stack gap="2">
          <Heading level={3} size="item">
            Scores
          </Heading>
          <ScoreBar label="Factual grounding" value={judge.scores.factual_grounding} />
          <ScoreBar label="Intent alignment" value={judge.scores.intent_alignment} />
          <ScoreBar label="Completeness" value={judge.scores.completeness} />
          <ScoreBar label="Consistency" value={judge.scores.consistency} />
          <ScoreBar label="Policy compliance" value={judge.scores.policy_compliance} />
        </Stack>
      </SurfaceCard>
      <CriticalGatesCard judge={judge} />
      <FindingsCard title="Issues" items={judge.issues} />
      <FindingsCard title="Unsupported claims" items={judge.unsupported_claims} />
      {attempts.length > 0 && (
        <Stack gap="2">
          <Heading level={3} size="item">
            Regeneration
          </Heading>
          {attempts.map((attempt) => (
            <RegenerationAttemptCard key={attempt.attempt_number} attempt={attempt} />
          ))}
        </Stack>
      )}
    </Stack>
  );
}

/** Props of {@link LlmJudgeTab}. */
export type LlmJudgeTabProps = {
  /** The evaluation as sent; undefined when the judge did not run or its call failed. */
  readonly judge: JudgeEvaluationContract | undefined;
  /** True while the deferred judgment of the draft has no verdict. */
  readonly isJudgmentPending: boolean;
};

/**
 * Render the evaluation of the runtime judge, or that there is none.
 *
 * @param props - The evaluation, and whether the deferred judgment is pending.
 * @returns The tab content.
 */
export function LlmJudgeTab({ judge, isJudgmentPending }: LlmJudgeTabProps) {
  if (judge === undefined && isJudgmentPending) {
    return (
      <Stack gap="3">
        <StatusBadge presentation={{ tone: "info", icon: Clock, label: "Judgment pending" }} />
        <InlineMessage tone="muted" icon={Info}>
          The judge could not finish within the time of the draft, so it checks the draft
          afterwards. Its evaluation shows here once the verdict arrives.
        </InlineMessage>
      </Stack>
    );
  }
  if (judge === undefined) {
    return (
      <Stack gap="3">
        <StatusBadge
          presentation={{ tone: "neutral", icon: MinusCircle, label: "Not evaluated" }}
        />
        <InlineMessage tone="muted" icon={Info}>
          The judge did not evaluate a draft of this suggestion: routing recommended no draft, no
          draft passed the grounding check, or the judge call failed. The Pipeline Trace tab shows
          which.
        </InlineMessage>
      </Stack>
    );
  }
  return <JudgeEvaluationView judge={judge} />;
}
