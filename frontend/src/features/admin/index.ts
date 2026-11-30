/**
 * The public API of the admin feature (admin UI design, UI-45): the Accounts screen with the
 * random source of its suggested passwords, which the composition root provides, and the
 * Versions screen.
 */
export { RandomBytesContext } from "@/features/admin/api/random-bytes";
export { AccountsPage } from "@/features/admin/components/accounts-page";
export { VersionsPage } from "@/features/admin/components/versions-page";
export { ACCOUNTS_PATH, ACCOUNTS_ROUTE } from "@/features/admin/model/accounts-paths";
export type { RandomBytes } from "@/features/admin/model/suggested-password";
export { VERSIONS_PATH, VERSIONS_ROUTE } from "@/features/admin/model/versions-paths";
