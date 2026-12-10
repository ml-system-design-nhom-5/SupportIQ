# Design: Visual refresh

- **Status:** Approved
- **Owner:** frontend engineer
- **Reviewers:** project lead, backend engineer, ML engineer
- **Last reviewed:** 2026-12-10
- **Related:** [ADR-0008](../decisions/0008-ui-design-system.md), [console UI design](console-ui.md) (in review), [shop UI design](shop-ui.md) (in review), [admin UI design](admin-ui.md), [account management design](account-management.md), [UI rules](../rules/ui.md), [requirements](../product/requirements.md) (FR-10, ASM-04)

## Summary

This design changes how the shop, the console, the admin area, and the sign-in page look. It does not change what they do. It has two parts:

1. **Round 1, the visual language.** A new palette, "Graphite", replaces the default Tailwind colors. The sparkles icon and other decoration around AI output go away. Pills become square tags, and helper sentences that only describe the screen are removed.
2. **Round 2, layout.** The inbox item takes 3 lines instead of 6. The AI recommendation moves into the reply panel. The editor fills the reply panel. Reports gets a row of headline figures. The sign-in page gets a neutral title, and each account row in the admin area keeps one visible action and puts the others in a menu.

The design keeps every UI rule. The AI marker and label of [UI-13](../rules/ui.md#visual-semantics) stay, status keeps an icon and a label ([UI-11](../rules/ui.md#visual-semantics)), and the UI still computes no figure ([UI-44](../rules/ui.md#reports)). Both rounds were prototyped on the running `frontend` against the Prism mock. The images below come from that prototype.

## Goals and non-goals

### Goals

- The product looks like a deliberate internal tool, not like a generated template.
- AI output is marked once, by its label and the `ai` role, not by decoration.
- Staff see about twice as many tickets in the inbox, and the reply area gives the editor all the room it has.
- Managers read the headline figures of Reports without scanning six tables.
- Every value stays on the token scales of [UI-05 to UI-09](../rules/ui.md#tokens), and every text and color pair meets WCAG 2.2 AA ([UI-30](../rules/ui.md#accessibility)).

### Non-goals

- New behavior, new screens, or new data. No contract changes.
- Changing the order of the inbox. Open queues stay oldest first ([console UI design](console-ui.md#inbox)).
- A shop brand. The shop keeps the name "Demo Shop", because the simulated data uses it.
- Charts or pass and fail marks on Reports. Both would mean the UI computes or judges a figure (UI-44).
- Hiding disabled actions. [UI-15 and UI-16](../rules/ui.md#console-interaction) keep every action in a fixed place.
- Dark mode.

## Background

A review of every screen against the UI rules found two kinds of problems.

**The product looks generated.**

- The tokens use the default Tailwind palette: `primary` is blue-700, `ai` is violet-700, and the neutrals are zinc. With Inter and rounded cards, this is the look of most generated interfaces, and violet now reads as "AI product".
- The sparkles icon appears 30 times in 10 files, also on things that are not AI output, such as the panel heading Intent and the status Assisted.
- One ticket shows about 10 pills with a border and an icon. Because all of them stand out equally, none does.
- Every region is a card with a border, a shadow, an 8 px radius, and an icon before its heading.
- Several sentences explain the screen instead of helping with the task, for example "Open a source to read the full version" or "Tickets wait in the inbox, oldest first."

**Some screens are harder to use than they need to be.**

- An inbox item takes about 170 px, so a 900 px window shows 4 tickets.
- The AI recommendation sits in the sidebar, away from the draft it is about, and repeats what the draft panel says.
- In Edit draft, the editor is about 150 px high, and half of the reply panel stays empty below it.
- Reports has no summary: the managers' main figures are spread over six tables, and the grid leaves holes between tables of different heights.
- The sign-in page shows the example login `staff-1` and the area name "Console" to customers too. After a session ends, it gives no reason.
- Each account row in the admin area shows three or four buttons, and the button that deactivates the account looks like the others.

## Design

### Components and responsibilities

| Change | Where in `frontend` | Rules |
|---|---|---|
| Palette, radius, elevation, label tracking | `design-system/tokens/tokens.css` | UI-05 to UI-09, UI-30 |
| Status and recommendation icons | `design-system/components/status-presentations.ts`, `ai-presentations.ts` | UI-11, UI-12, UI-13 |
| Tags instead of pills | `design-system/components/badge-tones.ts`, `status-badge.tsx` | UI-11, UI-12 |
| Panels without shadow and heading icons | The `Panel` and `PanelHeader` components of the design system | UI-09 |
| Inbox item | `design-system/components/inbox-item.tsx`, `inbox-panel.tsx` | UI-29 |
| Recommendation in the reply panel | `features/console/components/draft-reply-panel.tsx`, `draft-panel-header.tsx`, `recommendation-panel.tsx`, `ai-sidebar.tsx` | UI-13, UI-15, UI-16 |
| Editor height | `features/console/components/reply-editor-section.tsx`, `reply-editor-field.tsx` | UI-16 |
| Reports headline figures and targets | `features/console/components/reports-page.tsx`, `report-grid.tsx`, `design-system/components/figure-table.tsx` | UI-44 |
| Sign-in title and notice | `features/session/components/sign-in-form.tsx` | UI-30 |
| Account row actions | `features/admin/components/accounts-page.tsx` | UI-31, UI-45 |

### Round 1: visual language

#### Palette "Graphite"

The team compared two palettes on every screen: "Ink" (ink-blue primary, warm neutrals, teal AI) and "Graphite" (near-black primary, cool slate neutrals, slate-indigo AI). The team chose Graphite on 2026-12-08. Roles that this table does not list keep their values.

| Role | Today | Graphite | Contrast on `surface` |
|---|---|---|---|
| `background` | `#F4F4F5` | `#F5F6F8` | — |
| `border` | `#E4E4E7` | `#E4E7EC` | Decorative dividers only |
| `border-strong` | `#71717A` | `#6B7280` | 4.8:1 (4.5:1 on `background`) |
| `text` | `#18181B` | `#111827` | 17.7:1 |
| `text-muted` | `#52525B` | `#4B5563` | 7.6:1 |
| `primary` | `#1D4ED8` | `#1F2937` | 14.7:1; `primary-foreground` on it 14.7:1 |
| `focus-ring` | `#2563EB` | `#2563EB` | 5.2:1 |
| `info` / `info-subtle` | `#0369A1` / `#F0F9FF` | `#0E6390` / `#EEF6FB` | 6.5:1; 6.0:1 on `info-subtle` |
| `ai` / `ai-subtle` | `#6D28D9` / `#F5F3FF` | `#3F4A85` / `#EFF1F8` | 8.3:1; 7.4:1 on `ai-subtle` |

- The focus ring stays blue. It is the one saturated color that every screen can show, so it stays easy to find.
- `primary` is now close to `text`: the two differ by 1.2:1. A link in running text is therefore always underlined, because color alone no longer marks it ([UI-30](../rules/ui.md#accessibility), WCAG 1.4.1). The prototype does not show this yet.
- The `ai` role stays a distinct hue, so AI output is still told apart from staff text by its marker and label (UI-13), without the purple that reads as decoration.

#### Shape and type

| Token | Today | Proposed |
|---|---|---|
| `--radius-sm` | 4 px | 2 px |
| `--radius-md` | 6 px | 4 px |
| `--radius-lg` | 8 px | 6 px |
| `--shadow-sm` | `0 1px 2px` at 6 % | Unchanged; panels stop using it |
| `--tracking-label`, new | — | `0.06em` |

- UI-09 asks for three radius steps. The prototype set small and medium both to 4 px; the proposal keeps three distinct steps and uses medium for tags, so tags keep the 4 px of the prototype.
- Panels lose their shadow and stay on a 1 px `border`. Menus, popovers, and dialogs keep `shadow-md` and `shadow-lg`, so the three elevation levels stay.
- Uppercase labels (table column headers, the label of a headline figure, the label "AI suggests") are 12 px, weight 600, `text-muted`, with `--tracking-label`. This is the only new token.
- Numbers use tabular figures (`font-variant-numeric: tabular-nums`) on every page, so the columns of figures, money, and times line up.
- Page titles (`h1`) get a letter spacing of −0.02 em. The prototype applies this as a value; the implementation adds it as a second tracking token, `--tracking-tight`, so feature code stays free of literal values (UI-05).
- The app bar shows a 16 px square in `primary` before the product name, instead of an icon.

#### AI marker without decoration

- The sparkles icon is removed everywhere. Where it stood alone as decoration, such as before a panel heading, nothing replaces it.
- Where it is the icon of a status or a recommendation, another icon replaces it, because a status keeps its icon (UI-11) and each status has one presentation (UI-12). The [console UI status table](console-ui.md#status-presentations-ui-12) changes in the same change:

| Presentation | Defined in | Today | Proposed |
|---|---|---|---|
| Draft `draft_ready`, "Draft ready" | `status-presentations.ts` | Sparkles | File with lines (`FileText`) |
| Handling mode `assisted`, "Assisted" | `status-presentations.ts` | Sparkles | Chip (`Cpu`) |
| Recommendations "Reply with a draft", "Choose an intent", "Handle manually", "Recommend escalation" | `ai-presentations.ts` | Sparkles | Light bulb (`Lightbulb`) |

- AI panels lose the tinted `ai` border. Their label, such as "AI draft", and the `ai` role of their status keep them marked (UI-13).
- The intent strip has no AI status, so a predicted intent carries the tag "AI prediction" in the `ai` role, as the recommendation carries "AI suggestion" and the staff note "AI note" (UI-13). It replaces the tag "Predicted". An intent that staff chose keeps "Chosen by staff" and no `ai` tag.
- Panel headings lose their icon.

#### Tags instead of pills

- A status presentation is a square tag: `radius-md`, no border, a subtle fill of its role, 12 px text with a 24 px line height, the icon, and 4 px between icon and label.
- Facts that are not a status to act on, "Assisted", "In effect", and "Not requested", keep their icon and label but lose the fill, in `text-muted`. They keep their presentation in every place they appear (UI-12).

#### Less text

These sentences are removed. Each describes the screen, and the screen already shows what it says:

| Screen | Sentence |
|---|---|
| Shop, products | "A read-only catalog for the demo" |
| Shop, support | "Your messages to support, newest first. Each one opens on the page of its order." |
| Shop, product | "The demo shop has no cart. Questions about an order go through My orders." |
| Console, sources | "Open a source to read the full version" |
| Console, inbox | "Tickets wait in the inbox, oldest first." |
| Admin, accounts | "Internal accounts only. Customer accounts are never listed." |
| Admin, versions | "Read-only. Versions change only through the release process." |

Sentences that prevent a mistake stay, for example "Edited text is not checked against the sources." In Reports, "No target" becomes "—", which the targets now explain ([Reports](#reports)).

#### Smaller details of round 1

- **Shop cards:** the whole product card is the link, not only its name, and its border darkens on hover. The image placeholder gets a light tint of `primary`.
- **Reports layout:** the tables flow in three columns, so tables of different heights leave no holes.
- **Deactivate** uses the `danger` role in the admin area, as its confirmation button already does ([admin UI design](admin-ui.md)).

### Round 2: layout

#### Inbox item

Each ticket takes three lines:

1. The customer name, the "opened" indicator as an icon only, and the time received.
2. The message excerpt and the AI status tag.
3. The predicted intent with its band and percentage, at 12 px. A ticket without an analysis leaves this line out instead of showing "No analysis".

- The ticket ID leaves the item. It stays in the ticket header, and the item keeps it in its accessible name.
- The "opened" indicator keeps its text as the icon's accessible name and tooltip, for example "Opened 4 min ago" ([console UI design](console-ui.md#inbox)).
- The selected ticket gets a light neutral fill and a bar in `text` at its left edge, instead of a blue tint.
- An item is about 100 px high instead of about 170 px, so a 900 px window shows about 8 tickets instead of 4.

#### AI recommendation in the reply panel

- The AI recommendation panel leaves the sidebar. Its content becomes a strip directly under the header of the reply panel: the label "AI suggests", the recommendation tag, and the reason codes.
- The strip uses the `ai-subtle` fill and the `ai` role for its label, so it carries the AI marker (UI-13).
- The strip shows for every state that has a recommendation: draft ready, choose an intent, abstained, and escalation recommended. It is the same element in each state, so it never moves (UI-15).
- The sidebar then holds only "For staff only", Sources, and Developer details.

#### Editor height

In Edit draft and in a reply written by hand, the editor fills the height of the reply panel between the warnings and the action bar. The action bar stays at the bottom and never moves (UI-16).

#### Reports

- A row of four headline figures opens the page: drafts approved as is, end-to-end latency p95, average rating, and AI error rate. Each shows its label, its value as `backend` returns it, and one line under the value: the count behind it, or the target from the requirements.
- The tiles read the same fields of `ConsoleReport` as the tables. They select figures; they compute nothing (UI-44). The prototype took the values from the table text, which the implementation does not do.
- The Target column leaves the tables. Only three figures have a target, so each target becomes a line under the name of its figure, for example "Target: at most 4 s". The tables then have two columns, Figure and Value.

#### Sign-in

- The title is "SupportIQ" alone. Customers, staff, managers, and admins all sign in on this page, so it names no area.
- A line under the title says "Sign in with the account you were given."
- The login field has no placeholder. The example `staff-1` suggested a login name to every visitor.
- After a session ends, an `info` notice above the fields says "Your session ended. Sign in again to continue." The notice uses the design-system `StatusBanner`, so it has the `info` icon as well (UI-11).

#### Account row actions

- Reset password stays a visible button. The other actions of the row, Make manager or Make staff, and Deactivate or Reactivate, move into a menu behind a "More actions" button, `⋯`.
- The menu is the Radix-based `DropdownMenu` of the design system ([UI-31](../rules/ui.md#accessibility)); the prototype draws a stand-in. Deactivate is the last item, after a separator, in the `danger` role.
- A row without Reset password, an `admin` account, keeps Deactivate or Reactivate as a visible button and has no menu.
- Each item opens the same confirmation dialog as today ([admin UI design](admin-ui.md), [account management design](account-management.md#screens-and-dialogs)). When the dialog closes, the focus returns to "More actions". After a role change, the focus moves to the row header, as today.

### Flow

The account row actions are the one change that adds a step to a flow:

```mermaid
sequenceDiagram
    actor Admin
    participant FE as frontend
    participant BE as backend
    Admin->>FE: Choose More actions on a row
    FE-->>Admin: Menu: Make manager or Make staff, Deactivate or Reactivate
    alt Escape or a click outside
        FE-->>Admin: Menu closes, focus on More actions
    else Choose an item
        FE-->>Admin: Confirmation dialog, as today
        alt Cancel
            FE-->>Admin: Dialog closes, focus on More actions
        else Confirm
            FE->>BE: The same request as today
            alt Success
                BE-->>FE: Updated account
                FE-->>Admin: Row updates, focus on the row header
            else Failure
                BE-->>FE: Problem details
                FE-->>Admin: Error in the dialog, as today
            end
        end
    end
```

### Data and contracts

- No contract changes. Every value on every screen comes from the same field as today.
- The headline figures of Reports read existing fields of `ConsoleReport` ([backend ticket workflow design](backend-ticket-workflow.md#reports)).
- The "session ended" notice needs `frontend` to know why it shows the sign-in page ([Open questions](#open-questions)).

### Errors and guardrails

| Risk | Control |
|---|---|
| AI output looks like staff text once the decoration is gone | The label and the `ai` role stay on every AI element (UI-13); the recommendation strip carries both |
| A neutral confidence display reads as "correct" | Unchanged: `high` and `medium` stay neutral, `low` uses `warning` ([console UI design](console-ui.md#workspace-regions), rule 5; ASM-04) |
| Links no longer stand out from text in Graphite | Links in running text are underlined (UI-30) |
| A headline figure is computed or judged in the UI | The tiles show `backend` values and the target text only; no pass or fail mark (UI-44) |
| An action is harder to find in the menu | Only role changes and deactivation move; Reset password stays visible; the menu follows the WAI-ARIA menu pattern (UI-30, UI-31) |
| Deactivation is chosen by mistake | It sits last, after a separator, in `danger`, and still asks for confirmation |
| A status loses its icon with the sparkles | Each sparkles status gets a replacement icon (UI-11, UI-12) |

### Before and after

Each pair shows the screen as `frontend` draws it today and with both rounds of the prototype. "Session ended" and "More actions" have no screen today, so they have only an after image.

| Screen | Before | After |
|---|---|---|
| Sign-in | ![Sign-in, before](assets/visual-refresh/sign-in-before.png) | ![Sign-in, after](assets/visual-refresh/sign-in-after.png) |
| Sign-in, session ended | — | ![Sign-in after a session ended](assets/visual-refresh/sign-in-expired-after.png) |
| Shop, products | ![Products, before](assets/visual-refresh/shop-products-before.png) | ![Products, after](assets/visual-refresh/shop-products-after.png) |
| Shop, products, 390 px | ![Products on a phone, before](assets/visual-refresh/shop-products-mobile-before.png) | ![Products on a phone, after](assets/visual-refresh/shop-products-mobile-after.png) |
| Shop, order and support | ![Order page, before](assets/visual-refresh/shop-order-before.png) | ![Order page, after](assets/visual-refresh/shop-order-after.png) |
| Console, no ticket selected | ![Console inbox, before](assets/visual-refresh/console-empty-before.png) | ![Console inbox, after](assets/visual-refresh/console-empty-after.png) |
| Console, draft ready | ![Draft ready, before](assets/visual-refresh/console-draft-before.png) | ![Draft ready, after](assets/visual-refresh/console-draft-after.png) |
| Console, editing | ![Editing, before](assets/visual-refresh/console-edit-before.png) | ![Editing, after](assets/visual-refresh/console-edit-after.png) |
| Console, choose an intent | ![Abstained, before](assets/visual-refresh/console-abstained-before.png) | ![Abstained, after](assets/visual-refresh/console-abstained-after.png) |
| Console, escalated, manager | ![Escalated, before](assets/visual-refresh/console-escalated-before.png) | ![Escalated, after](assets/visual-refresh/console-escalated-after.png) |
| Reports | ![Reports, before](assets/visual-refresh/console-reports-before.png) | ![Reports, after](assets/visual-refresh/console-reports-after.png) |
| Admin, accounts | ![Accounts, before](assets/visual-refresh/admin-accounts-before.png) | ![Accounts, after](assets/visual-refresh/admin-accounts-after.png) |
| Admin, More actions open | — | ![Accounts with the More actions menu open](assets/visual-refresh/admin-menu-after.png) |

### Further changes not in the prototype

These follow from the same review and are small enough to decide from text:

1. **Warning acknowledgement:** the checkbox "I have checked this" sits directly under the warning text, not at the right edge of the warning, so it is next to what it confirms (UI-18).
2. **Ticket header:** the customer name sits next to the ticket ID, "TCK-1042 · Lan Tran", instead of at the far right of the header.
3. **Choose an intent:** the abstained state shows "Low confidence" twice, as the reason of the recommendation and as a warning. The strip keeps it once.
4. **Escalated, manager:** in the prototype, the recommendation strip sits inside the staff escalation panel when it is above the draft panel. The strip belongs to the draft panel only.
5. **Shop support list:** a ticket with a reply shows "Replied" and the relative time of the reply as its status, so customers see a new reply first.
6. **Shop order page:** the order date shows once. Today "Placed 28 Oct 2026" appears twice.
7. **New tickets in the inbox:** the inbox polls every 30 s and lists open tickets oldest first, so a new ticket arrives at the end of the list, where staff do not see it. See [New tickets notice](#new-tickets-notice).
8. **Citation and source together:** pointing at or focusing a citation marker in the draft highlights its document in Sources, and the other way round. See [Citations and sources](#citations-and-sources).

#### New tickets notice

- After a reload of the queue, `frontend` compares the ticket IDs with those it showed before. Tickets that were not there before and sit below the visible part of the list are new for this notice.
- A bar at the bottom of the inbox says "1 new ticket" or "3 new tickets". Choosing it scrolls the list to the first new ticket and closes the bar. The bar also closes when the first new ticket scrolls into view.
- Each new ticket gets a small "New" label in `info` until staff open it or switch the queue. The label has text, not only a color (UI-11).
- The bar is announced once through a polite live region, so screen reader users hear it without losing their place ([UI-30](../rules/ui.md#accessibility)).
- The order of the queue does not change (contract, [console UI design](console-ui.md#inbox)). The notice counts only tickets in the pages already loaded; when the queue has more pages, new tickets sit behind "Show more tickets" as today, and the bar does not show.
- The count is a count of list items that `frontend` shows, not a report figure, so UI-44 does not apply.

#### Citations and sources

- Pointing at or focusing a citation marker, such as [1], highlights the document with that number in Sources: its row gets the `info-subtle` fill and scrolls into view when the sidebar is open.
- Pointing at or focusing a source highlights each of its markers in the draft.
- Order citation markers have no source to highlight; they keep their popover ("From order records, not AI", [console UI design](console-ui.md#workspace-regions), rule 9).
- The highlight is the only change: no click is needed and nothing opens, so the check stays one glance ([ASM-04](../product/requirements.md#6-assumptions-and-constraints): staff check the AI instead of trusting it).
- When the AI sidebar is collapsed, nothing is highlighted, and the marker keeps its current behavior.

### Documents that change

The design changes approved designs and designs in review. When it is approved, these change with the implementation:

| Document | Change |
|---|---|
| [Console UI design](console-ui.md) | Design tokens table; Status presentations table; Workspace regions (AI recommendation moves into the reply area; citation and source highlight); Inbox item and the new tickets notice; Reports; the Sign in row of Screens (no hint, a helper line, the session-ended notice). Its mockups use the token values of `mockup.css`, so `mockup.css` takes the Graphite values and every PNG of [assets/console-ui/](assets/console-ui/) is rendered again with its `render.sh`, `tokens.png` included. It is in review, so the change can join its current review |
| [Shop UI design](shop-ui.md) | Removed sentences; product card link; support list and order page details; its mockups rendered again with the Graphite values |
| [Admin UI design](admin-ui.md) | Row actions and focus after a dialog, in a dated revision; its mockups rendered again with the Graphite values |
| [Account management design](account-management.md) mockups | Rendered again with the Graphite values; the texts do not change |
| [ADR-0008](../decisions/0008-ui-design-system.md) | None: the structure of the design system does not change |
| [UI rules](../rules/ui.md) | None: every change fits the current rules |

## Alternatives considered

- **Palette "Ink"** (ink-blue primary `#1F3A5F`, warm stone neutrals, teal AI `#0F5F5C`). It looked softer and more like a consumer product. Rejected on 2026-12-08: the console and the admin area are internal tools, and Graphite suits them better.
- **A fictional shop brand** with a name and a logo. Rejected on 2026-12-08: the simulated data names the shop "Demo Shop".
- **Newest tickets first in the inbox.** Withdrawn on 2026-12-08: the contract and the console UI design sort open queues oldest first, so no ticket waits behind newer ones.
- **One flat workspace** with dividers instead of cards. Not prototyped. The cards without shadow already read as one surface, and the change would touch every panel.
- **Absolute times** ("3 Nov, 10:05") in the inbox for tickets older than a day. Conflicts with [UI-29](../rules/ui.md#content), which asks for a relative time with the absolute time on hover ([Open questions](#open-questions)).
- **Keep the sparkles only for AI output.** Rejected: UI-13 already marks AI output by its label and role, and the icon is what makes the product read as generated.

## Testing and evaluation

- The unit tests of `status-presentations.ts` and `ai-presentations.ts` check the new icons.
- A unit test checks that every color pair of the token table meets its contrast ([UI-30](../rules/ui.md#accessibility)), with the values of this design.
- Component tests: the inbox item leaves out the analysis line without an analysis and keeps the ticket ID in its accessible name; the recommendation strip shows for each state that has a recommendation; the headline figures show the `backend` values unchanged; the More actions menu opens, closes on Escape, returns the focus, and runs each action through its confirmation dialog.
- Component tests of the inbox: a reload that adds a ticket below the visible part shows the bar with the right count and announces it once; choosing the bar scrolls to the first new ticket; a queue with a next page shows no bar.
- Component tests of the citation highlight: focusing a marker highlights its source, focusing a source highlights its markers, and an order marker highlights nothing.
- The Playwright check of narrow windows ([console UI design](console-ui.md), Testing) runs again, because the inbox and the reply panel change.
- Stories of the changed components are updated, so the visual review covers them.

## Observability

No change. The design adds no event, metric, or log.

## Security and privacy

- No new data reaches the page, and nothing leaves it.
- The sign-in page stops suggesting a login name.
- The images of this design use simulated data from the contract examples only.

## Rollout

The work ships in three pull requests, each with its tests and its document changes:

1. Tokens, tags, icons, and the removed sentences (round 1).
2. Console layout: inbox item, recommendation strip, editor height, Reports.
3. Sign-in, account row actions, and the further changes.

Each pull request renders again the mockups of every design document it changes, so the images in [docs/design/](.) never show the old palette next to the new one. All mockups share the token values of [console-ui/mockup.css](assets/console-ui/mockup.css): the shop, admin, and account management mockups load it before their own styles. Pull request 1 changes that file and renders the mockups of all four designs.

Each can be reverted alone. Round 1 is only a change of tokens and presentations, so it carries the lowest risk and goes first.

### Prototype sources

The images are review material, not `frontend` code. [assets/visual-refresh/](assets/visual-refresh/) holds the prototype: `prototype.css` and `prototype.js` for round 1, `prototype-2.css` and `prototype-2.js` for round 2, and `capture.cjs`, which loads each screen against the Prism mock, injects the prototype for the after image, and saves both PNGs. To render them again, with the `frontend` and `contracts` dependencies installed:

```bash
docs/design/assets/visual-refresh/render.sh
```

The script starts the Prism mock and the Vite dev server unless they already run, and stops what it started.

## Open questions

- How `frontend` knows that a session ended, to show the notice on the sign-in page: a query parameter set when a request returns `401`, or a value kept in the page state.
- Whether the inbox shows absolute times for tickets older than a day. This needs a change of UI-29, which today asks for relative times everywhere.
- Whether the headline figures of Reports are the four of this design, and whether the label "Drafts approved as is" replaces "Approved" for that figure.
- Whether the shop, where customers read on phones, uses the same reduced radius as the console.
