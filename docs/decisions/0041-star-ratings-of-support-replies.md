# ADR-0041: Star ratings of support replies in the shop

- **Status:** Proposed
- **Date:** 2026-12-03
- **Deciders:** project lead, frontend engineer, backend engineer, contracts gatekeeper
- **Related:** [ADR-0013](0013-shop-demo-with-read-only-catalog.md), [ADR-0006](0006-staff-feedback-and-reason-codes.md), [ADR-0012](0012-roles-v1.md), [requirements](../product/requirements.md) (FR-04, FR-07, FR-10, NFR-09), [reply ratings design](../design/reply-ratings.md), [shop UI design](../design/shop-ui.md), [console UI design](../design/console-ui.md#reports)

## Context

- A customer writes to support about an order and reads the reply on the order page ([shop UI design](../design/shop-ui.md#support-for-this-order)). Nothing tells the team whether customers found the replies helpful. The Reports page shows how staff handled drafts and how fast, but nothing about the result for the customer ([FR-10](../product/requirements.md#4-functional-requirements)).
- [ADR-0013](0013-shop-demo-with-read-only-catalog.md) fixes the scope of the shop. Its table lists "reviews, ratings" among the excluded features, and "Reviews reject shop features outside the table." That row is about the product catalog, but a rating of a reply is not in the table either, so it needs a decision of its own. Accepted ADRs are not edited ([docs/README.md](../README.md)), so this ADR extends ADR-0013 for one feature.
- The author of the request decided on 2026-12-02: managers read the ratings; a customer cannot change a rating once sent; a rating is stars only, without a comment.
- A rating is about a reply that staff approved and sent (FR-04). It is not about a product, and it says nothing to the AI.

## Decision drivers

1. Correctness and safety: no guardrail weakens. The rating never reaches `ai-service`, training, tuning, or prompts, and adds no free text from customers.
2. Traceability: each rating is recorded once, with who rated and when, and cannot change afterwards (NFR-09).
3. Human control: managers see the ratings as aggregates on the Reports page, next to the other figures of FR-10.
4. Reliability and cost: one small table and one operation, with no new dependency.

## Considered options

1. Do nothing: keep ADR-0013 as it is.
2. Star ratings of replies: 1 to 5 stars, once per ticket, after the reply, read by managers as aggregates.
3. Stars with an optional comment.
4. A thumbs up or down per reply.

## Decision

We will extend the shop scope of ADR-0013 with star ratings of support replies, and with nothing else. This ADR replaces two passages of [ADR-0013](0013-shop-demo-with-read-only-catalog.md), and only for ratings of support replies:

- the word "ratings" in the out-of-scope column of the table, which now excludes ratings of products only;
- the sentence "Reviews reject shop features outside the table." in Validation, which no longer rejects the rating of a reply.

The rest of ADR-0013 still holds, and ADR-0013 itself is not edited.


1. A customer can rate the reply of one of their own tickets with 1 to 5 whole stars, once the reply was sent (`customer_status` `replied`). Each ticket has at most one rating, and a rating never changes. A rating has no text.
2. `backend` stores each rating once, in a table that the application role can only read and insert into, and refuses a second rating, a rating before the reply, and a rating of another customer's ticket. Only the role `customer` can rate (ADR-0012).
3. The shop shows the stars under the reply, and the rating once sent. The console shows no rating on a ticket.
4. `getConsoleReport` adds aggregates of the ratings in the period: their count, the average stars, and the count per star value. Managers read them on the Reports page. The report holds no rating of a single ticket.
5. A rating never goes to `ai-service`, to the decision-record export, to training, to tuning, or to a prompt, and no figure of the AI depends on it.
6. Product reviews, product ratings, and comments stay out of scope, as ADR-0013 decided.

## Consequences

### Positive

- The team sees, for the first time, how customers judge the replies that staff send.
- The data is small and simple: a number from 1 to 5 per ticket, with no text and no personal data beyond the account that rated.

### Negative

- A new operation, a table, a migration, a report section, and screens to build and test.
- Ratings are voluntary, so their average speaks for the customers who rate, not for all.
- In the demo, every customer is simulated, so the figures show that the feature works, not what real customers think.

### Follow-ups

- The requirements add the ratings to FR-10, and to the scope of the shop in §2, in the same change as this ADR.
- `backend` contract 1.6.0 adds the operation and the fields ([reply ratings design](../design/reply-ratings.md#data-and-contracts)).
- The [ADR index](README.md) notes that this ADR replaces the two passages of ADR-0013 above.

## Pros and cons of the options

### Do nothing

- Good, because it adds no work and keeps the shop as small as ADR-0013 wanted.
- Bad, because the team has no signal of how customers judge the replies.

### Star ratings of replies

- Good, because one number per reply is easy to give, easy to aggregate, and holds no free text.
- Good, because the existing rules hold: a reply is sent once, so it is rated once.
- Bad, because it needs a contract change and a migration.

### Stars with an optional comment

- Good, because a comment says why.
- Bad, because a comment is free text from a customer: Confidential data that may hold personal data ([SEC-01](../rules/security-and-privacy.md#data-classification)), with pseudonymization, logging, and retention questions. The author chose stars only.

### A thumbs up or down per reply

- Good, because it is the smallest choice.
- Bad, because it cannot show degrees, and the author asked for 5 stars.

## Validation

- Tests of `backend` prove that a second rating, a rating before the reply, a rating of another customer's ticket, a rating by another role, and a value outside 1 to 5 are refused, and that the table rejects `UPDATE` and `DELETE`.
- A test proves that no request to `ai-service` and no export holds a rating.
- The Reports page shows the count, the average, and the count per star for a period, and nothing per ticket.
- Revisit when real customers use the shop, or when the team wants comments.
