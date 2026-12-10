/**
 * The search of the inbox (inbox search and filters design): the text of the field and the search
 * that the queue runs. The search runs when staff press Enter or pause typing for 400 ms. It lives
 * only in the state of the page, never in the address, the browser history, or browser storage,
 * because it can hold an order ID or a name (Confidential).
 */
import { useEffect, useState } from "react";

/** How long staff pause typing before the search runs. */
export const SEARCH_PAUSE_MS = 400;

/** The largest number of characters of a search, as the contract allows. */
export const SEARCH_MAX_LENGTH = 100;

/** The text of the field, the search that runs, and their changes. */
export type InboxSearch = {
  /** What the field holds. */
  readonly text: string;
  /** The trimmed text that the queue searches for, absent without a search. */
  readonly search: string | undefined;
  readonly changeText: (text: string) => void;
  /** Run the search for the text now. */
  readonly submit: () => void;
  readonly clear: () => void;
};

/**
 * Trim a text into a search.
 *
 * @param text - What the field holds.
 * @returns The trimmed text, or `undefined` when nothing is left, so the queue never sends an
 *   empty search.
 */
export function toSearch(text: string): string | undefined {
  const trimmed = text.trim();
  return trimmed === "" ? undefined : trimmed;
}

/**
 * Hold the search of the inbox.
 *
 * @returns The text, the search, and the functions that change them.
 */
export function useInboxSearch(): InboxSearch {
  const [text, setText] = useState("");
  const [search, setSearch] = useState<string | undefined>(undefined);
  useEffect(() => {
    const timer = setTimeout(() => {
      setSearch(toSearch(text));
    }, SEARCH_PAUSE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [text]);
  return {
    text,
    search,
    changeText: setText,
    submit: () => {
      setSearch(toSearch(text));
    },
    clear: () => {
      setText("");
      setSearch(undefined);
    },
  };
}
