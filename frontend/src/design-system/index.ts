/**
 * The public API of the design system (ADR-0008, UI-01). Features and app/ import only from here.
 */
export type { AccountMenuProps, AccountMenuVariant } from "@/design-system/components/account-menu";
export { AccountMenu } from "@/design-system/components/account-menu";
export type { ActionBarProps, ActionMenuItem } from "@/design-system/components/action-bar";
export { ActionBar } from "@/design-system/components/action-bar";
export type {
  AiReasonCodeName,
  RecommendationName,
} from "@/design-system/components/ai-presentations";
export {
  presentationByAiReasonCode,
  presentationByRecommendation,
} from "@/design-system/components/ai-presentations";
export { AppBar } from "@/design-system/components/app-bar";
export { Breadcrumbs } from "@/design-system/components/breadcrumbs";
export { CenteredContent } from "@/design-system/components/centered-content";
export { CenteredPanel } from "@/design-system/components/centered-panel";
export { Chip } from "@/design-system/components/chip";
export type { CitationSource } from "@/design-system/components/citation-marker";
export { CitationMarker } from "@/design-system/components/citation-marker";
export type { ColumnRailMark } from "@/design-system/components/column-rail";
export type { ConfidenceBandName } from "@/design-system/components/confidence-meter";
export { ConfidenceMeter } from "@/design-system/components/confidence-meter";
export { ConsoleShell } from "@/design-system/components/console-shell";
export { CopyableText } from "@/design-system/components/copyable-text";
export { CustomerOrders } from "@/design-system/components/customer-orders";
export { DateText } from "@/design-system/components/date-text";
export {
  CodeBlock,
  MetricCard,
  MetricGrid,
  RowBetween,
  ScoreBar,
  SplitGrid,
  SurfaceCard,
} from "@/design-system/components/developer-blocks";
export type {
  DeveloperModalProps,
  DeveloperModalTab,
} from "@/design-system/components/developer-modal";
export { DeveloperModal } from "@/design-system/components/developer-modal";
export { DialogWarning } from "@/design-system/components/dialog-warning";
export type { DisclosurePanelProps } from "@/design-system/components/disclosure-panel";
export { DisclosurePanel } from "@/design-system/components/disclosure-panel";
export type { DraftTextTone } from "@/design-system/components/draft-text";
export { DraftText } from "@/design-system/components/draft-text";
export { FigureTable } from "@/design-system/components/figure-table";
export { FormField, getFieldDescriptionId } from "@/design-system/components/form-field";
export { InboxItem } from "@/design-system/components/inbox-item";
export { InboxItemSkeleton } from "@/design-system/components/inbox-item-skeleton";
export { InboxLayout } from "@/design-system/components/inbox-layout";
export type { InboxClearActionsProps } from "@/design-system/components/inbox-match";
export { InboxClearActions, InboxMatchBar } from "@/design-system/components/inbox-match";
export { InboxMessage } from "@/design-system/components/inbox-message";
export { InboxPanel } from "@/design-system/components/inbox-panel";
export { InlineMessage } from "@/design-system/components/inline-message";
export { IntentChoice } from "@/design-system/components/intent-choice";
export { IntentStrip } from "@/design-system/components/intent-strip";
export { KbDocumentText } from "@/design-system/components/kb-document-text";
export { LoadMoreButton } from "@/design-system/components/load-more-button";
export type { MarkedTextPart } from "@/design-system/components/marked-text";
export { MarkedText } from "@/design-system/components/marked-text";
export type { MessageBoxProps } from "@/design-system/components/message-box";
export { MessageBox } from "@/design-system/components/message-box";
export { MessageBubble } from "@/design-system/components/message-bubble";
export { MoneyText } from "@/design-system/components/money-text";
export { OrderChip } from "@/design-system/components/order-chip";
export { OrderCitationMarker } from "@/design-system/components/order-citation-marker";
export type { OrderFactItem } from "@/design-system/components/order-facts";
export { OrderFacts } from "@/design-system/components/order-facts";
export { OrderRecord } from "@/design-system/components/order-record";
export { OrderRecordHeader } from "@/design-system/components/order-record-header";
export type { OrderRowStatus } from "@/design-system/components/order-row";
export { OrderRow } from "@/design-system/components/order-row";
export type { OrderSummaryStatus } from "@/design-system/components/order-summary";
export { OrderSummary } from "@/design-system/components/order-summary";
export type { IntentCorrection, IntentUse } from "@/design-system/components/other-intent-menu";
export { PageHeader } from "@/design-system/components/page-header";
export { ProductCard } from "@/design-system/components/product-card";
export { ProductCardSkeleton } from "@/design-system/components/product-card-skeleton";
export { ProductDetails } from "@/design-system/components/product-details";
export { ProductImage } from "@/design-system/components/product-image";
export { ProposalComparison } from "@/design-system/components/proposal-comparison";
export { RelativeTime } from "@/design-system/components/relative-time";
export { RelativeTimeText } from "@/design-system/components/relative-time-text";
export type { ReplyEditorProps } from "@/design-system/components/reply-editor";
export { ReplyEditor } from "@/design-system/components/reply-editor";
export { ReplyPreview } from "@/design-system/components/reply-preview";
export { RowList } from "@/design-system/components/row-list";
export { RowListItem } from "@/design-system/components/row-list-item";
export type { SourceListItem } from "@/design-system/components/source-list";
export { SourceList } from "@/design-system/components/source-list";
export { StaffNote } from "@/design-system/components/staff-note";
export { RatedStars, StarRatingForm } from "@/design-system/components/star-rating";
export { StateMessage } from "@/design-system/components/state-message";
export { StatusBadge } from "@/design-system/components/status-badge";
export { StatusBanner } from "@/design-system/components/status-banner";
export type {
  AiServiceStatusName,
  AiStatusName,
  CompletedDraftStatusName,
  ConsoleTicketStatusName,
  DocumentValidityName,
  DraftJudgmentStatusName,
  HandlingModeName,
  InternalRoleName,
  OrderStatusName,
  RefundStatusName,
  ShipmentStatusName,
  ShopTicketStatusName,
  StatusPresentation,
  StatusTone,
} from "@/design-system/components/status-presentations";
export {
  authorityRequiredPresentation,
  presentationByAccountStatus,
  presentationByAiServiceStatus,
  presentationByAiStatus,
  presentationByCompletedDraftStatus,
  presentationByConsoleTicketStatus,
  presentationByDocumentValidity,
  presentationByDraftJudgmentStatus,
  presentationByHandlingMode,
  presentationByInternalRole,
  presentationByOrderStatus,
  presentationByRefundStatus,
  presentationByShipmentStatus,
  presentationByShopTicketStatus,
} from "@/design-system/components/status-presentations";
export { Tag } from "@/design-system/components/tag";
export { TicketHeader } from "@/design-system/components/ticket-header";
export { TicketHeaderSkeleton } from "@/design-system/components/ticket-header-skeleton";
export { TicketItem } from "@/design-system/components/ticket-item";
export type { ToggleChipOption } from "@/design-system/components/toggle-chip-group";
export { ToggleChipGroup } from "@/design-system/components/toggle-chip-group";
export { TraceId } from "@/design-system/components/trace-id";
export { WarningList } from "@/design-system/components/warning-list";
export { WorkspaceLayout } from "@/design-system/components/workspace-layout";
export type { Clock } from "@/design-system/format/clock";
export { ClockContext, systemClock, useNow } from "@/design-system/format/clock";
export { formatDate, formatDateTime, formatRelativeTime } from "@/design-system/format/date-time";
export { formatDuration, formatMilliseconds } from "@/design-system/format/duration";
export type { Money } from "@/design-system/format/money";
export { formatMicroUsd, formatMoney } from "@/design-system/format/money";
export {
  formatCount,
  formatPercent,
  formatShareOneDecimal,
  formatUpToTwoDecimals,
} from "@/design-system/format/number";
export type { ButtonSize, ButtonVariant, ButtonWidth } from "@/design-system/primitives/button";
export { Button } from "@/design-system/primitives/button";
export { ButtonLink } from "@/design-system/primitives/button-link";
export { Checkbox } from "@/design-system/primitives/checkbox";
export { Cluster } from "@/design-system/primitives/cluster";
export type {
  ConfirmDialogProps,
  ConfirmDialogText,
  ConfirmDialogTone,
} from "@/design-system/primitives/confirm-dialog";
export { ConfirmDialog } from "@/design-system/primitives/confirm-dialog";
export type { DataTableColumn, DataTableRow } from "@/design-system/primitives/data-table";
export { buildRowHeaderId, DataTable } from "@/design-system/primitives/data-table";
export type { DescriptionItem } from "@/design-system/primitives/description-list";
export { DescriptionList } from "@/design-system/primitives/description-list";
export type { DialogReturnFocus } from "@/design-system/primitives/dialog-return-focus";
export { ExternalLink } from "@/design-system/primitives/external-link";
export { FieldLabel } from "@/design-system/primitives/field-label";
export type { FilterOption, FilterSection } from "@/design-system/primitives/filter-menu";
export { FilterMenu } from "@/design-system/primitives/filter-menu";
export type { FormDialogText } from "@/design-system/primitives/form-dialog";
export { FormDialog } from "@/design-system/primitives/form-dialog";
export { Grid } from "@/design-system/primitives/grid";
export { Heading } from "@/design-system/primitives/heading";
export { Icon } from "@/design-system/primitives/icon";
export { Identifier } from "@/design-system/primitives/identifier";
export type { MenuSelectOption } from "@/design-system/primitives/menu-select";
export { MenuSelect } from "@/design-system/primitives/menu-select";
export { NavItem } from "@/design-system/primitives/nav-item";
export { PageColumn } from "@/design-system/primitives/page-column";
export type { PanelHeight } from "@/design-system/primitives/panel";
export { Panel } from "@/design-system/primitives/panel";
export { PanelHeader } from "@/design-system/primitives/panel-header";
export { PanelSection } from "@/design-system/primitives/panel-section";
export type { PasswordInputProps } from "@/design-system/primitives/password-input";
export { PasswordInput } from "@/design-system/primitives/password-input";
export { Popover } from "@/design-system/primitives/popover";
export type { RadioOption } from "@/design-system/primitives/radio-group";
export { RadioGroup } from "@/design-system/primitives/radio-group";
export { SearchField } from "@/design-system/primitives/search-field";
export { Sheet } from "@/design-system/primitives/sheet";
export { Skeleton } from "@/design-system/primitives/skeleton";
export { Stack } from "@/design-system/primitives/stack";
export { Text } from "@/design-system/primitives/text";
export { TextArea } from "@/design-system/primitives/text-area";
export type { TextInputProps } from "@/design-system/primitives/text-input";
export { TextInput } from "@/design-system/primitives/text-input";
export type { TextLinkEmphasis } from "@/design-system/primitives/text-link";
export { TextLink } from "@/design-system/primitives/text-link";
export { Tooltip } from "@/design-system/primitives/tooltip";
export type { ColumnState, ResizableColumn } from "@/design-system/primitives/use-column-panel";
export type { CopyOutcome } from "@/design-system/primitives/use-copy-to-clipboard";
export { useCopyToClipboard } from "@/design-system/primitives/use-copy-to-clipboard";
export { VisuallyHidden } from "@/design-system/primitives/visually-hidden";
export { consoleColumnSizes } from "@/design-system/tokens/column-sizes";
