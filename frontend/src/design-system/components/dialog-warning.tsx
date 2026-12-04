/**
 * A warning at the top of a confirmation, such as "The AI judge has not checked this draft yet"
 * before Send reply (UI-17, UI-18; ADR-0043). The icon and the bold first words keep color from
 * being the only signal (UI-11). It is made of spans, so it can sit inside the description
 * paragraph of a {@link ConfirmDialog}, which assistive technology reads when the dialog opens.
 */
import { TriangleAlert } from "lucide-react";

import { Icon } from "@/design-system/primitives/icon";

/** Props of {@link DialogWarning}. */
type DialogWarningProps = {
  /** What staff check before they confirm, in plain language. */
  readonly children: string;
};

/**
 * Render the warning.
 *
 * @param props - The text of the warning.
 * @returns The warning on a tinted box, one gap above the text after it.
 */
export function DialogWarning({ children }: DialogWarningProps) {
  return (
    <span className="mb-3 flex items-start gap-2 rounded-md border border-warning/35 bg-warning-subtle px-3 py-2 text-sm text-text">
      <Icon icon={TriangleAlert} tone="warning" />
      <span>{children}</span>
    </span>
  );
}
