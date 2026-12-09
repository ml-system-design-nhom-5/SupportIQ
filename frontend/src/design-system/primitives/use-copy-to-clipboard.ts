/**
 * Copy text to the clipboard and remember the outcome, so a screen can announce it (UI-25: the
 * copyable trace ID; account management design: Copy password).
 */
import { useState } from "react";

/** What the last copy did. */
export type CopyOutcome = "idle" | "copied" | "failed";

/** The copy function and the outcome of the last copy. */
type ClipboardCopy = {
  /** The outcome of the last copy, or `idle` once the text differs from the text that was copied. */
  readonly copyOutcome: CopyOutcome;
  /** Copies the text; a refusal of the browser becomes the `failed` outcome. */
  readonly copy: () => Promise<void>;
};

/** The last copy: the text it copied and what it did. */
type LastCopy = {
  readonly text: string;
  readonly outcome: Exclude<CopyOutcome, "idle">;
};

/**
 * Copy text to the clipboard. The outcome belongs to the text that was copied, so a changed text,
 * such as a password the admin typed after Copy password, never shows "Password copied." for a
 * value that is not on the clipboard.
 *
 * @param text - The text to copy.
 * @returns The copy function and the outcome of the last copy of this text.
 */
export function useCopyToClipboard(text: string): ClipboardCopy {
  const [lastCopy, setLastCopy] = useState<LastCopy | undefined>(undefined);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setLastCopy({ text, outcome: "copied" });
    } catch (error) {
      if (!isClipboardRefusal(error)) {
        throw error;
      }
      setLastCopy({ text, outcome: "failed" });
    }
  };
  const copyOutcome = lastCopy?.text === text ? lastCopy.outcome : "idle";
  return { copyOutcome, copy };
}

/**
 * Tell whether the browser refused the clipboard: a `DOMException` when it denies the write, a
 * `TypeError` on a page without the clipboard API.
 *
 * @param error - What the write threw.
 * @returns True for a refusal.
 */
function isClipboardRefusal(error: unknown): boolean {
  return error instanceof DOMException || error instanceof TypeError;
}
