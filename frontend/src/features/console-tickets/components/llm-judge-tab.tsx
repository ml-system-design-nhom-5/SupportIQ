import { Info, MinusCircle } from "lucide-react";

import {
  CodeBlock,
  DescriptionList,
  Heading,
  InlineMessage,
  MetricCard,
  MetricGrid,
  ScoreBar,
  SplitGrid,
  Stack,
  StatusBadge,
  SurfaceCard,
} from "@/design-system";
import type {
  JudgeEvaluationContract,
  RegenerationAttemptContract,
} from "@/features/console-tickets/api/contract-types";

function RegenerationAttemptCard({ attempt }: { readonly attempt: RegenerationAttemptContract }) {
  return (
    <SurfaceCard>
      <Stack gap="3">
        <Heading level={3} size="item">
          Attempt {String(attempt.attempt_number)} — {attempt.final_outcome}
        </Heading>
        <SplitGrid>
          <CodeBlock label="Original Draft" text={attempt.original_draft} />
          <CodeBlock
            label="Regenerated Draft"
            text={attempt.regenerated_draft ?? "(regeneration failed)"}
          />
        </SplitGrid>
        <CodeBlock label="Judge Feedback" text={JSON.stringify(attempt.judge_feedback, null, 2)} />
        {attempt.subsequent_evaluation != null && (
          <CodeBlock
            label="Subsequent Evaluation"
            text={JSON.stringify(attempt.subsequent_evaluation, null, 2)}
          />
        )}
      </Stack>
    </SurfaceCard>
  );
}

function StringListCard({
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
          {items.map((item, idx) => (
            <li key={`${String(idx)}-${item}`}>{item}</li>
          ))}
        </ul>
      </Stack>
    </SurfaceCard>
  );
}

function JudgeSummaryGrid({ judge }: { readonly judge: JudgeEvaluationContract }) {
  return (
    <MetricGrid>
      <MetricCard label="Provider" value={judge.provider} />
      <MetricCard label="Model" value={judge.model} />
      <MetricCard label="Execution status" value={judge.execution_status ?? "EXECUTED"} />
      <MetricCard label="Evaluated at" value={judge.evaluated_at ?? "Not recorded"} />
      <MetricCard label="Initial verdict" value={judge.initial_verdict ?? judge.verdict} />
      <MetricCard
        label="Critical gate override"
        value={judge.has_critical_gate_override ? "Yes (forced FAIL)" : "No"}
      />
      <MetricCard label="Verdict after gates" value={judge.verdict} />
      <MetricCard label="Final system decision" value={judge.final_decision ?? "Not recorded"} />
      <MetricCard label="Judge duration" value={`${String(judge.execution_duration_ms)} ms`} />
    </MetricGrid>
  );
}

function RegenerationHistorySection({
  attempts,
}: {
  readonly attempts: readonly RegenerationAttemptContract[] | undefined;
}) {
  if (attempts === undefined || attempts.length === 0) {
    return null;
  }
  return (
    <Stack gap="2">
      <Heading level={3} size="item">
        Regeneration Attempts
      </Heading>
      {attempts.map((attempt) => (
        <RegenerationAttemptCard key={attempt.attempt_number} attempt={attempt} />
      ))}
    </Stack>
  );
}

function JudgeAssessmentCard({ judge }: { readonly judge: JudgeEvaluationContract }) {
  const items = [
    {
      term: "Critical policy violation",
      description: judge.has_critical_policy_violation ? "Yes" : "No",
    },
    {
      term: "Can pass critical gates",
      description: judge.can_pass_critical_gates ? "Yes" : "No",
    },
    { term: "Regeneration count", description: String(judge.regeneration_count) },
  ];
  if (judge.insufficiency_type !== undefined) {
    items.push({ term: "Insufficiency type", description: judge.insufficiency_type });
  }
  if (judge.reasoning != null) {
    items.push({ term: "Reasoning", description: judge.reasoning });
  }
  return (
    <SurfaceCard>
      <Stack gap="2">
        <Heading level={3} size="item">
          Critical Gates &amp; Grounding Assessment
        </Heading>
        <DescriptionList items={items} />
      </Stack>
    </SurfaceCard>
  );
}

function JudgeExecutedView({ judge }: { readonly judge: JudgeEvaluationContract }) {
  const initialVerdict = judge.initial_verdict ?? judge.verdict;
  const gateText = judge.can_pass_critical_gates ? "PASS" : "FAIL";
  const regenStep = judge.regeneration_count > 0 ? " → Regeneration → Subsequent Evaluation" : "";
  const finalDecision = judge.final_decision ?? judge.verdict;

  return (
    <Stack gap="4">
      <JudgeSummaryGrid judge={judge} />
      <SurfaceCard>
        <Stack gap="2">
          <Heading level={3} size="item">
            Evaluation Scores
          </Heading>
          <ScoreBar label="Factual grounding" value={judge.scores.factual_grounding} />
          <ScoreBar label="Intent alignment" value={judge.scores.intent_alignment} />
          <ScoreBar label="Completeness" value={judge.scores.completeness} />
          <ScoreBar label="Consistency" value={judge.scores.consistency} />
          <ScoreBar label="Policy compliance" value={judge.scores.policy_compliance} />
        </Stack>
      </SurfaceCard>
      <JudgeAssessmentCard judge={judge} />
      <StringListCard title="Identified Issues" items={judge.issues} />
      <StringListCard title="Unsupported Claims" items={judge.unsupported_claims} />
      <SurfaceCard>
        <Stack gap="2">
          <Heading level={3} size="item">
            Evaluation Timeline
          </Heading>
          <p>
            Draft Generation → Grounding Validation → LLM Judge ({initialVerdict}) → Critical Gates
            ({gateText}){regenStep} → Final Decision ({finalDecision})
          </p>
        </Stack>
      </SurfaceCard>
      <RegenerationHistorySection attempts={judge.regeneration_attempts} />
    </Stack>
  );
}

/** LLM Judge tab showing Gemini evaluation, critical gates, and regeneration history. */
export function LlmJudgeTab({ judge }: { readonly judge: JudgeEvaluationContract | undefined }) {
  if (judge === undefined) {
    return (
      <Stack gap="3">
        <StatusBadge presentation={{ tone: "neutral", icon: MinusCircle, label: "NOT EXECUTED" }} />
        <InlineMessage tone="muted" icon={Info}>
          LLM-as-a-Judge evaluation was NOT EXECUTED for this suggestion (either routing did not
          generate a draft or this record predates judge persistence).
        </InlineMessage>
      </Stack>
    );
  }
  return <JudgeExecutedView judge={judge} />;
}
