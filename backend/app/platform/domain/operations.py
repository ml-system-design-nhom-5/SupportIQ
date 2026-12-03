"""The contract operations that code names, by `operationId` (CON-04)."""

from enum import StrEnum


class OperationId(StrEnum):
    """The operations that a role check, a cursor, or an idempotency record names.

    `createSession`, `getCurrentSession`, and `deleteCurrentSession` are open to every role and
    take no `Idempotency-Key`, so no code names them. `changeOwnPassword` is open to every role
    too, but its `Idempotency-Key` belongs to the operation.
    """

    LIST_SHOP_PRODUCTS = "listShopProducts"
    GET_SHOP_PRODUCT = "getShopProduct"
    GET_SHOP_CART = "getShopCart"
    UPSERT_SHOP_CART_ITEM = "upsertShopCartItem"
    DELETE_SHOP_CART_ITEM = "deleteShopCartItem"
    LIST_SHOP_ORDERS = "listShopOrders"
    CREATE_SHOP_ORDER = "createShopOrder"
    GET_SHOP_ORDER = "getShopOrder"
    CANCEL_SHOP_ORDER = "cancelShopOrder"
    CREATE_SHOP_TICKET = "createShopTicket"
    LIST_SHOP_TICKETS = "listShopTickets"
    GET_SHOP_TICKET = "getShopTicket"
    LIST_CONSOLE_TICKETS = "listConsoleTickets"
    GET_CONSOLE_TICKET = "getConsoleTicket"
    RECORD_TICKET_VIEW = "recordTicketView"
    CREATE_SUGGESTION = "createSuggestion"
    GET_SUGGESTION_EVENTS = "getSuggestionEvents"
    GET_SUGGESTION_DEVELOPER_DETAILS = "getSuggestionDeveloperDetails"
    CREATE_REPLY_PROPOSAL = "createReplyProposal"
    SEND_REPLY = "sendReply"
    CREATE_ESCALATION = "createEscalation"
    GET_CONSOLE_KB_DOCUMENT_VERSION = "getConsoleKbDocumentVersion"
    GET_CONSOLE_REPORT = "getConsoleReport"
    LIST_ADMIN_ACCOUNTS = "listAdminAccounts"
    CHANGE_ACCOUNT_ROLE = "changeAccountRole"
    CHANGE_ACCOUNT_STATUS = "changeAccountStatus"
    CHANGE_OWN_PASSWORD = "changeOwnPassword"  # noqa: S105  # an operation ID
    CREATE_ADMIN_ACCOUNT = "createAdminAccount"
    RESET_ACCOUNT_PASSWORD = "resetAccountPassword"  # noqa: S105  # an operation ID
    GET_ADMIN_VERSIONS = "getAdminVersions"
