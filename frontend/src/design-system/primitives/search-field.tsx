/**
 * A search field (inbox search and filters design): a `search` input named by its label, which
 * assistive technology reads, with a help line as its description and a Clear search button while
 * it holds text. Enter submits the text at once. The field never stores what it holds.
 */
import { X } from "lucide-react";
import { useId } from "react";

import { IconButton } from "@/design-system/primitives/icon-button";
import { TEXT_INPUT_CLASSES } from "@/design-system/primitives/text-input";
import { VisuallyHidden } from "@/design-system/primitives/visually-hidden";

/** Props of {@link SearchField}. */
type SearchFieldProps = {
  /** The name of the field, such as "Search tickets". */
  readonly label: string;
  /** What the field finds, shown as its placeholder and read as its description. */
  readonly help: string;
  readonly value: string;
  /** The largest number of characters, as the contract allows. */
  readonly maxLength: number;
  readonly onChange: (value: string) => void;
  /** Enter: search for the text now. */
  readonly onSubmit: () => void;
  readonly onClear: () => void;
};

/**
 * Render the search field.
 *
 * @param props - The label, the help, the text, its limit, and the handlers.
 * @returns The field, with Clear search while it holds text.
 */
export function SearchField({
  label,
  help,
  value,
  maxLength,
  onChange,
  onSubmit,
  onClear,
}: SearchFieldProps) {
  const helpId = useId();
  return (
    <div className="flex min-w-0 flex-1 items-center gap-1">
      <VisuallyHidden>
        <span id={helpId}>{help}</span>
      </VisuallyHidden>
      <input
        type="search"
        aria-label={label}
        aria-describedby={helpId}
        placeholder={help}
        className={TEXT_INPUT_CLASSES}
        value={value}
        maxLength={maxLength}
        onChange={(event) => {
          onChange(event.target.value);
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            onSubmit();
          }
        }}
      />
      {value === "" ? null : <IconButton label="Clear search" icon={X} onClick={onClear} />}
    </div>
  );
}
