/**
 * The values of the LLM Judge tab (developer observability design; UI-35) that need formatting:
 * a flag as "Yes" or "No", and the length of a draft, which replaces its text (ESC-05).
 */

/**
 * Format a flag of the evaluation.
 *
 * @param isSet - The flag as sent.
 * @returns "Yes" or "No".
 */
export function yesNo(isSet: boolean): string {
  return isSet ? "Yes" : "No";
}

/**
 * Format the length of a draft.
 *
 * @param count - The number of characters.
 * @returns For example "1 character" or "212 characters".
 */
export function formatCharacterCount(count: number): string {
  return count === 1 ? "1 character" : `${count.toLocaleString("en-US")} characters`;
}
