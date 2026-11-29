/**
 * The query keys of the admin feature (TS-19).
 */

/** The one key factory of the admin feature. */
export const adminQueryKeys = {
  all: ["admin"] as const,
  accounts: () => [...adminQueryKeys.all, "accounts"] as const,
  versions: () => [...adminQueryKeys.all, "versions"] as const,
};
