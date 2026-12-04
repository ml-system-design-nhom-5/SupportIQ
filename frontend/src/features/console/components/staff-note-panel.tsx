/**
 * The note for staff only (UI-21; console UI design, For staff only): AI text, so it carries the
 * `ai` marker (UI-13), in its own panel and never in the draft. It is never sent to the customer.
 * The note of a verdict of the AI judge (ADR-0045) follows the note of the draft, under a label
 * that names its author. Text is rendered as text (SEC-22).
 */
import { Info } from "lucide-react";

import { Panel, PanelHeader, PanelSection, Stack, StaffNote, Tag, Text } from "@/design-system";

/** Props of {@link StaffNotePanel}; the caller renders the panel only with at least one note. */
type StaffNotePanelProps = {
  /** The note of the draft or of the analysis. */
  readonly note?: string | undefined;
  /** The note of the verdict of the AI judge. */
  readonly judgmentNote?: string | undefined;
};

/**
 * Render the staff notes.
 *
 * @param props - The note of the draft, and the note of the AI judge.
 * @returns The panel.
 */
export function StaffNotePanel({ note, judgmentNote }: StaffNotePanelProps) {
  return (
    <Panel density="compact" as="section" label="For staff only" tone="ai">
      <PanelHeader
        icon={Info}
        level={2}
        title="For staff only"
        trailing={<Tag tone="ai">AI note</Tag>}
      />
      <PanelSection>
        {note === undefined ? null : <StaffNote>{note}</StaffNote>}
        {judgmentNote === undefined ? null : (
          <Stack gap="1">
            <Text tone="muted">From the AI judge</Text>
            <StaffNote>{judgmentNote}</StaffNote>
          </Stack>
        )}
      </PanelSection>
    </Panel>
  );
}
