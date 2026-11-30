/**
 * The public API of the console feature (console UI design): the inbox with its area, the prompt
 * to select a ticket, the ticket workspace, the route of the workspace, the opener of the
 * suggestion progress stream that the composition root provides, and the Reports page of managers
 * (UI-44) with its path and the rule of who reads the report.
 */
export type {
  OpenEventSource,
  SuggestionEventSource,
} from "@/features/console/api/suggestion-events";
export { EventSourceContext } from "@/features/console/api/suggestion-events";
export type { ConsoleTicketsAreaProps } from "@/features/console/components/console-tickets-area";
export { ConsoleTicketsArea } from "@/features/console/components/console-tickets-area";
export { NoTicketSelected } from "@/features/console/components/no-ticket-selected";
export { ReportsPage } from "@/features/console/components/reports-page";
export type { TicketWorkspacePageProps } from "@/features/console/components/ticket-workspace-page";
export { TicketWorkspacePage } from "@/features/console/components/ticket-workspace-page";
export { TICKET_ID_PARAMETER, TICKET_ROUTE } from "@/features/console/model/console-paths";
export { canReadReports } from "@/features/console/model/reports-access";
export { REPORTS_PATH, REPORTS_ROUTE } from "@/features/console/model/reports-paths";
