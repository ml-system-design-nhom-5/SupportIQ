/**
 * The contract types of the console operations, for the mappings in model/ (TS-09).
 */
import type { components } from "@/api/generated/backend";

type Schemas = components["schemas"];

/** `TicketSummary`: one ticket of a console queue. */
export type TicketSummaryContract = Schemas["TicketSummary"];

/** `TicketSummaryPage`: one page of `listConsoleTickets`. */
export type TicketSummaryPageContract = Schemas["TicketSummaryPage"];

/** `TicketWorkspace`: the body of `getConsoleTicket`. */
export type TicketWorkspaceContract = Schemas["TicketWorkspace"];

/** `ConsoleOrderView`: the order of a ticket. */
export type ConsoleOrderContract = Schemas["ConsoleOrderView"];

/** `ConsoleOtherOrderView`: another order of the same customer. */
export type ConsoleOtherOrderContract = Schemas["ConsoleOtherOrderView"];

/** `ShopOrderLine`: one line of an order. */
export type OrderLineContract = Schemas["ShopOrderLine"];

/** `SuggestionView`: the current suggestion of a ticket. */
export type SuggestionContract = Schemas["SuggestionView"];

/** `SuggestionDeveloperDetails`: per-suggestion trace and judge payload. */
export type SuggestionDeveloperDetailsContract = Schemas["SuggestionDeveloperDetails"];

/** `PipelineTrace`: stage-by-stage execution trace. */
export type PipelineTraceContract = Schemas["PipelineTrace"];

/** `TraceStage`: one stage of the pipeline trace. */
export type TraceStageContract = Schemas["TraceStage"];

/** `JudgeEvaluation`: LLM-as-a-Judge evaluation record. */
export type JudgeEvaluationContract = Schemas["JudgeEvaluation"];

/** `RegenerationAttempt`: one judge-triggered regeneration attempt. */
export type RegenerationAttemptContract = Schemas["RegenerationAttempt"];

/** `AnalysisPart`: the analysis part of a suggestion. */
export type AnalysisPartContract = Schemas["AnalysisPart"];

/** `ReadyAnalysisPart`: an analysis that `ai-service` returned. */
export type ReadyAnalysisContract = Schemas["ReadyAnalysisPart"];

/** `DraftPart`: the draft part of a suggestion. */
export type DraftPartContract = Schemas["DraftPart"];

/** `ReadyDraftPart`: a draft for staff to review. */
export type ReadyDraftContract = Schemas["ReadyDraftPart"];

/** `DraftJudgmentView`: the deferred judgment of a ready draft (ADR-0045). */
export type DraftJudgmentContract = Schemas["DraftJudgmentView"];

/** `DraftJudgmentStatus`: the status of a deferred judgment. */
export type DraftJudgmentStatusContract = Schemas["DraftJudgmentStatus"];

/** `SentDraftJudgment`: the deferred judgment of the draft of a reply or a proposal. */
export type SentDraftJudgmentContract = Schemas["SentDraftJudgment"];

/** `CitationView`: a citation of a draft. */
export type CitationContract = Schemas["CitationView"];

/** `RankedDocument`: a KB document version that retrieval found. */
export type RankedDocumentContract = Schemas["RankedDocument"];

/** `IntentLabel`: one of the 46 intent labels. */
export type IntentLabelContract = Schemas["IntentLabel"];

/** `ConsoleReplyView`: the reply sent to the customer. */
export type ConsoleReplyContract = Schemas["ConsoleReplyView"];

/** `KbDocumentVersion`: the body of `getConsoleKbDocumentVersion`. */
export type KbDocumentVersionContract = Schemas["KbDocumentVersion"];

/** `SendReplyRequest`: the body of `sendReply`, discriminated by `basis`. */
export type SendReplyRequestContract = Schemas["SendReplyRequest"];

/** `StaffReasonCode`: why staff edited, rejected, or escalated a draft (ADR-0006). */
export type StaffReasonCodeContract = Schemas["StaffReasonCode"];

/** `TicketAction`: an action that `backend` allows the caller on a ticket now. */
export type TicketActionContract = Schemas["TicketAction"];

/** `ReplyProposalView`: a reply that staff prepared for a manager to send. */
export type ReplyProposalContract = Schemas["ReplyProposalView"];

/** `EscalationView`: the escalation of a ticket to the manager queue. */
export type EscalationContract = Schemas["EscalationView"];

/** `CreateReplyProposalRequest`: the body of `createReplyProposal`, discriminated by `basis`. */
export type CreateReplyProposalRequestContract = Schemas["CreateReplyProposalRequest"];

/** `CreateEscalationRequest`: the body of `createEscalation`. */
export type CreateEscalationRequestContract = Schemas["CreateEscalationRequest"];

/** `StaffMemberView`: the staff member of a proposal or an escalation. */
export type StaffMemberContract = Schemas["StaffMemberView"];

/** `ReplyProposalBasis`: what a proposal is based on. */
export type ReplyProposalBasisContract = Schemas["ReplyProposalBasis"];

/** `SuggestionProgressEvent`: the data of one event of the suggestion progress stream. */
export type SuggestionProgressEventContract = Schemas["SuggestionProgressEvent"];

/** `ConsoleReport`: the body of `getConsoleReport`. */
export type ConsoleReportContract = Schemas["ConsoleReport"];

/** `ModeHandlingTime`: the median handling time of the tickets of one mode. */
export type ModeHandlingTimeContract = Schemas["ModeHandlingTime"];

/** `StaffReasonReplyCount`: the replies of one draft decision with one staff reason code. */
export type StaffReasonReplyCountContract = Schemas["StaffReasonReplyCount"];

/** `CompletedDraftStatus`: the status of a draft part that left `pending`. */
export type CompletedDraftStatusContract = Schemas["CompletedDraftStatus"];
