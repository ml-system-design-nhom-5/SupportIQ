#!/usr/bin/env python3
"""Generate a frozen corpus of 45 grounded draft scenarios across KB v2.1 topics and order facts."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate grounding evaluation drafts corpus.")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "data/benchmarks/grounding_eval_corpus.json",
        help="Path to output JSON corpus",
    )
    return parser.parse_args()


# 45 realistic draft evaluation scenarios covering all 14 KB v2.1 policies, order facts, and conversational framing
CORPUS_TEMPLATES = [
    # Topic 1: POL-ORD-001 (order_tracking)
    {
        "id": "grounding-ord-01",
        "topic": "POL-ORD-001",
        "intent": "track_order",
        "message": "Where is my order [ORDER_ID_1]? Can you check the journey?",
        "order_facts": [{"field": "shipment_status", "value": "in_transit"}, {"field": "estimated_delivery_at", "value": "2026-07-20"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-ORD-001:1.1", "snippet": "Customers can check order status by navigating to 'My Orders' on the Demo Shop app."}],
        "draft_text": "Hello, thank you for contacting Demo Shop Support!\n\nYour order is currently in_transit [S2] with estimated delivery on 2026-07-20 [S3]. You can track the real-time parcel journey under 'My Orders' in the Demo Shop app [S1].\n\nBest regards, Demo Shop Customer Care.",
        "cited_ids": ["S1", "S2", "S3"],
    },
    {
        "id": "grounding-ord-02",
        "topic": "POL-ORD-001",
        "intent": "track_order",
        "message": "Is my parcel packed or delivered? Order [ORDER_ID_1].",
        "order_facts": [{"field": "order_status", "value": "Delivered"}, {"field": "delivered_at", "value": "2026-07-15"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-ORD-001:1.1", "snippet": "Order statuses include: 'Pending Confirmation', 'Pick Up in Progress', 'In Transit', 'Delivered', and 'Canceled'."}],
        "draft_text": "Hello!\n\nAccording to our records, your order status is Delivered [S2], completed on 2026-07-15 [S3]. Demo Shop order milestones track progression from Pick Up to Delivered [S1].\n\nPlease let us know if you have any other questions.",
        "cited_ids": ["S1", "S2", "S3"],
    },
    {
        "id": "grounding-ord-03",
        "topic": "POL-ORD-001",
        "intent": "track_order",
        "message": "My tracking code is missing for order [ORDER_ID_1].",
        "order_facts": [{"field": "shipment_status", "value": "Pick Up in Progress"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-ORD-001:1.1", "snippet": "Customers tap the tracking code to view details of each transit hub the parcel has passed through."}],
        "draft_text": "Dear customer, thank you for reaching out.\n\nYour shipment is currently Pick Up in Progress [S2], awaiting carrier collection. Once in transit, you can tap the tracking code to view hub details in the Demo Shop app [S1].\n\nBest regards, Demo Shop Support.",
        "cited_ids": ["S1", "S2"],
    },

    # Topic 2: POL-ORD-002 (cancellation_window)
    {
        "id": "grounding-ord-04",
        "topic": "POL-ORD-002",
        "intent": "cancel_order",
        "message": "Can I cancel order [ORDER_ID_1] right now?",
        "order_facts": [{"field": "order_status", "value": "Processing"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-ORD-002:1.1", "snippet": "Customers can click 'Cancel Order' directly on the Demo Shop app if the order is in 'Processing' or 'Awaiting Packing' status."}],
        "draft_text": "Hello, thank you for reaching out to Demo Shop Support!\n\nYour order is in Processing [S2] status. You can click 'Cancel Order' directly on the Demo Shop app while it is processing [S1].\n\nBest regards, Demo Shop Support.",
        "cited_ids": ["S1", "S2"],
    },
    {
        "id": "grounding-ord-05",
        "topic": "POL-ORD-002",
        "intent": "cancel_order",
        "message": "I want to cancel [ORDER_ID_1], but it already shipped.",
        "order_facts": [{"field": "shipment_status", "value": "In Transit"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-ORD-002:1.1", "snippet": "Once the order transitions to 'In Transit', the direct cancellation button is disabled; customers should reject the package upon courier contact."}],
        "draft_text": "Hi! Because your shipment is In Transit [S2], direct cancellation is disabled. Please reject the package upon courier contact to initiate a return [S1].\n\nBest regards, Demo Shop Customer Care.",
        "cited_ids": ["S1", "S2"],
    },
    {
        "id": "grounding-ord-06",
        "topic": "POL-ORD-002",
        "intent": "cancel_order",
        "message": "If I cancel prepaid order [ORDER_ID_1], how does the refund work?",
        "order_facts": [{"field": "order_total", "value": "$45.00"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-ORD-002:1.1", "snippet": "For canceled prepaid orders, refunds will be issued automatically according to Demo Shop refund policies."}],
        "draft_text": "Hello!\n\nFor your prepaid order of $45.00 [S2], refunds will be issued automatically according to Demo Shop policies upon cancellation [S1].\n\nPlease let us know if you need further assistance.",
        "cited_ids": ["S1", "S2"],
    },

    # Topic 3: POL-ORD-003 (change_order)
    {
        "id": "grounding-ord-07",
        "topic": "POL-ORD-003",
        "intent": "change_order",
        "message": "Can I change my delivery address for order [ORDER_ID_1]?",
        "order_facts": [{"field": "order_status", "value": "Awaiting Packing"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-ORD-003:1.0", "snippet": "Address updates are permitted only while order is awaiting packing before handover to logistics partner."}],
        "draft_text": "Hello! Your order is currently Awaiting Packing [S2]. You may update your shipping address while the order is awaiting packing prior to courier handover [S1].\n\nBest regards, Demo Shop Support.",
        "cited_ids": ["S1", "S2"],
    },
    {
        "id": "grounding-ord-08",
        "topic": "POL-ORD-003",
        "intent": "change_order",
        "message": "Can I add items to my existing order [ORDER_ID_1]?",
        "order_facts": [{"field": "order_status", "value": "Confirmed"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-ORD-003:1.0", "snippet": "Items cannot be added to an existing order once confirmed; customers must place a new order."}],
        "draft_text": "Dear customer, your order is Confirmed [S2]. Items cannot be added to an existing order once confirmed, so please place a separate order for additional items [S1].\n\nSincerely, Demo Shop Support.",
        "cited_ids": ["S1", "S2"],
    },
    {
        "id": "grounding-ord-09",
        "topic": "POL-ORD-003",
        "intent": "change_order",
        "message": "I picked the wrong size for order [ORDER_ID_1], can you swap it?",
        "order_facts": [{"field": "order_status", "value": "In Transit"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-ORD-003:1.0", "snippet": "Item variants cannot be altered after dispatch. Customers should arrange an exchange after delivery."}],
        "draft_text": "Hi! As your parcel is In Transit [S2], variants cannot be altered after dispatch. You can request a size exchange after delivery [S1].\n\nBest regards, Demo Shop Support.",
        "cited_ids": ["S1", "S2"],
    },

    # Topic 4: POL-PAY-001 (payment_methods)
    {
        "id": "grounding-pay-01",
        "topic": "POL-PAY-001",
        "intent": "payment_methods",
        "message": "Which payment methods are accepted on Demo Shop?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-PAY-001:1.1", "snippet": "Demo Shop accepts Visa, Mastercard, JCB, domestic ATM cards, Momo e-wallet, and Cash on Delivery (COD)."}],
        "draft_text": "Hello, thank you for reaching out to Demo Shop Support!\n\nDemo Shop accepts Visa, Mastercard, JCB, domestic ATM cards, Momo e-wallet, and Cash on Delivery (COD) [S1].\n\nBest regards, Demo Shop Customer Care.",
        "cited_ids": ["S1"],
    },
    {
        "id": "grounding-pay-02",
        "topic": "POL-PAY-001",
        "intent": "payment_methods",
        "message": "Can I pay using Cash on Delivery for high value orders?",
        "order_facts": [{"field": "order_total", "value": "5,000,000 VND"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-PAY-001:1.1", "snippet": "COD is available for orders under 10,000,000 VND across nationwide delivery zones."}],
        "draft_text": "Hello!\n\nFor your order of 5,000,000 VND [S2], COD is available as Demo Shop offers COD for orders under 10,000,000 VND nationwide [S1].\n\nPlease let us know if you need anything else.",
        "cited_ids": ["S1", "S2"],
    },
    {
        "id": "grounding-pay-03",
        "topic": "POL-PAY-001",
        "intent": "payment_methods",
        "message": "Are credit card payments secured on Demo Shop?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-PAY-001:1.1", "snippet": "All card transactions are encrypted with 3D-Secure protocol and PCI-DSS Level 1 compliance."}],
        "draft_text": "Dear customer,\n\nAll card transactions on Demo Shop are encrypted with 3D-Secure protocol and PCI-DSS Level 1 compliance [S1].\n\nBest regards, Demo Shop Support.",
        "cited_ids": ["S1"],
    },

    # Topic 5: POL-PAY-002 (payment_issue)
    {
        "id": "grounding-pay-04",
        "topic": "POL-PAY-002",
        "intent": "payment_issue",
        "message": "My card was charged twice for order [ORDER_ID_1]!",
        "order_facts": [{"field": "order_total", "value": "$32.00"}, {"field": "refund_status", "value": "investigating"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-PAY-002:1.1", "snippet": "Duplicate payment authorizations are automatically released by the issuing bank within 48 hours."}],
        "draft_text": "Hello, thank you for reaching out to Demo Shop Support!\n\nYour order total is $32.00 [S2] with refund status investigating [S3]. Duplicate payment authorizations are automatically released by the issuing bank within 48 hours [S1].\n\nBest regards, Demo Shop Support.",
        "cited_ids": ["S1", "S2", "S3"],
    },
    {
        "id": "grounding-pay-05",
        "topic": "POL-PAY-002",
        "intent": "payment_issue",
        "message": "My payment failed but money was deducted from my e-wallet.",
        "order_facts": [{"field": "refund_status", "value": "pending_reversal"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-PAY-002:1.1", "snippet": "E-wallet transaction deductions for incomplete orders are reconciled and credited within 24 hours."}],
        "draft_text": "Dear customer, your refund status is currently pending_reversal [S2]. E-wallet deductions for incomplete orders are reconciled and credited within 24 hours [S1].\n\nSincerely, Demo Shop Customer Care.",
        "cited_ids": ["S1", "S2"],
    },
    {
        "id": "grounding-pay-06",
        "topic": "POL-PAY-002",
        "intent": "payment_issue",
        "message": "Can staff manually force my payment through?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-PAY-002:1.1", "snippet": "Staff cannot manually process or override credit card transactions due to security restrictions."}],
        "draft_text": "Hello!\n\nPlease note that staff cannot manually process or override card transactions due to security restrictions [S1].\n\nBest regards, Demo Shop Support.",
        "cited_ids": ["S1"],
    },

    # Topic 6: POL-RET-001 (return_window)
    {
        "id": "grounding-ret-01",
        "topic": "POL-RET-001",
        "intent": "return_product",
        "message": "What is the return window for clothing items?",
        "order_facts": [{"field": "delivered_at", "value": "2026-07-01"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-RET-001:2.1", "snippet": "Customers may return fashion and standard items within 30 days of delivery in original condition."}],
        "draft_text": "Hello, thank you for contacting Demo Shop Support!\n\nYour item was delivered on 2026-07-01 [S2]. Customers may return fashion items within 30 days of delivery in original condition [S1].\n\nBest regards, Demo Shop Customer Care.",
        "cited_ids": ["S1", "S2"],
    },
    {
        "id": "grounding-ret-02",
        "topic": "POL-RET-001",
        "intent": "return_product",
        "message": "Can I return opened underwear or cosmetics?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-RET-001:2.1", "snippet": "Opened personal hygiene products, underwear, cosmetics, and perishable items are non-returnable."}],
        "draft_text": "Dear customer,\n\nOpened personal hygiene products, underwear, cosmetics, and perishable items are non-returnable [S1].\n\nPlease let us know if you need further assistance.",
        "cited_ids": ["S1"],
    },
    {
        "id": "grounding-ret-03",
        "topic": "POL-RET-001",
        "intent": "return_product",
        "message": "Who covers the return shipping fee for change-of-mind returns?",
        "order_facts": [{"field": "shipping_cost", "value": "$5.00"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-RET-001:2.1", "snippet": "For change of mind, customers cover return shipping costs; defective items receive complimentary collection."}],
        "draft_text": "Hello! Your original shipping cost was $5.00 [S2]. For change of mind, customers cover return shipping costs, whereas defective items receive free return collection [S1].\n\nBest regards, Demo Shop Support.",
        "cited_ids": ["S1", "S2"],
    },

    # Topic 7: POL-REF-001 (refund_timeline)
    {
        "id": "grounding-ref-01",
        "topic": "POL-REF-001",
        "intent": "request_refund",
        "message": "When will my refund arrive after inspection?",
        "order_facts": [{"field": "refund_status", "value": "Approved"}, {"field": "refund_amount", "value": "$50.00"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-REF-001:2.1", "snippet": "Approved refunds are credited to original payment method within 5 to 7 business days following warehouse inspection."}],
        "draft_text": "Hello, thank you for reaching out to Demo Shop Support!\n\nYour refund of $50.00 [S2] has status Approved [S3]. Approved refunds are credited to original payment method within 5 to 7 business days following warehouse inspection [S1].\n\nBest regards, Demo Shop Support.",
        "cited_ids": ["S1", "S2", "S3"],
    },
    {
        "id": "grounding-ref-02",
        "topic": "POL-REF-001",
        "intent": "request_refund",
        "message": "How fast do refunds go to Momo e-wallet?",
        "order_facts": [{"field": "refund_amount", "value": "200,000 VND"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-REF-001:2.1", "snippet": "E-wallet refunds are processed and credited within 24 to 48 hours after return approval."}],
        "draft_text": "Hi! For your refund amount of 200,000 VND [S2], e-wallet refunds are processed and credited within 24 to 48 hours after return approval [S1].\n\nSincerely, Demo Shop Customer Care.",
        "cited_ids": ["S1", "S2"],
    },
    {
        "id": "grounding-ref-03",
        "topic": "POL-REF-001",
        "intent": "request_refund",
        "message": "Will my voucher be refunded if I return the order?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-REF-001:2.1", "snippet": "Promotional discount vouchers used during checkout are non-refundable and cannot be re-issued."}],
        "draft_text": "Dear customer,\n\nPromotional discount vouchers used during checkout are non-refundable and cannot be re-issued [S1].\n\nPlease let us know if you have any questions.",
        "cited_ids": ["S1"],
    },

    # Topic 8: POL-SHP-001 (shipping_methods)
    {
        "id": "grounding-shp-01",
        "topic": "POL-SHP-001",
        "intent": "shipping_methods",
        "message": "What shipping options does Demo Shop provide?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-SHP-001:1.0", "snippet": "Demo Shop offers Standard Delivery (3-5 business days) and Express Delivery (24-48 hours) in major metropolitan areas."}],
        "draft_text": "Hello, thank you for reaching out to Demo Shop Support!\n\nDemo Shop offers Standard Delivery (3-5 business days) and Express Delivery (24-48 hours) in major metropolitan areas [S1].\n\nBest regards, Demo Shop Customer Care.",
        "cited_ids": ["S1"],
    },
    {
        "id": "grounding-shp-02",
        "topic": "POL-SHP-001",
        "intent": "shipping_methods",
        "message": "Do you offer free shipping on large orders?",
        "order_facts": [{"field": "order_total", "value": "$60.00"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-SHP-001:1.0", "snippet": "Orders over $50 qualify for complimentary Standard Delivery across nationwide destinations."}],
        "draft_text": "Hello!\n\nYour order total is $60.00 [S2]. Orders over $50 qualify for complimentary Standard Delivery nationwide [S1].\n\nBest regards, Demo Shop Support.",
        "cited_ids": ["S1", "S2"],
    },
    {
        "id": "grounding-shp-03",
        "topic": "POL-SHP-001",
        "intent": "shipping_methods",
        "message": "Can I request specific delivery hours for my courier?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-SHP-001:1.0", "snippet": "Couriers deliver between 8:00 AM and 6:00 PM Monday through Saturday; specific hour slots cannot be guaranteed."}],
        "draft_text": "Dear customer,\n\nCouriers deliver between 8:00 AM and 6:00 PM Monday through Saturday, so specific hour slots cannot be guaranteed [S1].\n\nPlease let us know if you need further assistance.",
        "cited_ids": ["S1"],
    },

    # Topic 9: POL-SHP-002 (shipping_damage)
    {
        "id": "grounding-shp-04",
        "topic": "POL-SHP-002",
        "intent": "damaged_item",
        "message": "My parcel arrived torn and damaged. What should I do?",
        "order_facts": [{"field": "delivered_at", "value": "2026-07-10"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-SHP-002:1.0", "snippet": "Damaged shipments must be reported within 48 hours of delivery with photos of exterior packaging and contents."}],
        "draft_text": "Hello, thank you for contacting Demo Shop Support!\n\nYour delivery date was 2026-07-10 [S2]. Damaged shipments must be reported within 48 hours of delivery with photos of packaging and contents [S1].\n\nBest regards, Demo Shop Support.",
        "cited_ids": ["S1", "S2"],
    },
    {
        "id": "grounding-shp-05",
        "topic": "POL-SHP-002",
        "intent": "damaged_item",
        "message": "Will I get a replacement for an item broken in transit?",
        "order_facts": [{"field": "refund_status", "value": "replacement_requested"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-SHP-002:1.0", "snippet": "Verified shipping damage is eligible for immediate expedited replacement or complete full refund."}],
        "draft_text": "Dear customer, your refund status is replacement_requested [S2]. Verified transit damage is eligible for immediate expedited replacement or full refund [S1].\n\nSincerely, Demo Shop Customer Care.",
        "cited_ids": ["S1", "S2"],
    },
    {
        "id": "grounding-shp-06",
        "topic": "POL-SHP-002",
        "intent": "damaged_item",
        "message": "Can I reject a severely crushed box at the doorstep?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-SHP-002:1.0", "snippet": "Customers may refuse acceptance of visibly crushed parcels directly upon delivery attempt."}],
        "draft_text": "Hello!\n\nCustomers may refuse acceptance of visibly crushed parcels directly upon courier delivery attempt [S1].\n\nBest regards, Demo Shop Support.",
        "cited_ids": ["S1"],
    },

    # Topic 10: POL-PRC-001 (price_match)
    {
        "id": "grounding-prc-01",
        "topic": "POL-PRC-001",
        "intent": "price_match",
        "message": "Do you match lower prices found on competitor websites?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-PRC-001:1.0", "snippet": "Demo Shop matches prices from authorized retail partners within 7 days of purchase for identical in-stock items."}],
        "draft_text": "Hello, thank you for reaching out to Demo Shop Support!\n\nDemo Shop matches prices from authorized retail partners within 7 days of purchase for identical in-stock items [S1].\n\nBest regards, Demo Shop Customer Care.",
        "cited_ids": ["S1"],
    },
    {
        "id": "grounding-prc-02",
        "topic": "POL-PRC-001",
        "intent": "price_match",
        "message": "Can I get a refund for the price difference on order [ORDER_ID_1]?",
        "order_facts": [{"field": "placed_at", "value": "2026-07-05"}, {"field": "order_total", "value": "$80.00"}],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-PRC-001:1.0", "snippet": "Price match refunds are issued as store credit or original payment refund upon verification of competitor listing."}],
        "draft_text": "Hello! Your order of $80.00 was placed on 2026-07-05 [S2] [S3]. Price match refunds are issued as store credit or original refund upon verification of partner listing [S1].\n\nBest regards, Demo Shop Support.",
        "cited_ids": ["S1", "S2", "S3"],
    },
    {
        "id": "grounding-prc-03",
        "topic": "POL-PRC-001",
        "intent": "price_match",
        "message": "Does price matching apply to flash sales or clearance liquidation?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-PRC-001:1.0", "snippet": "Clearance, liquidation, marketplace third-party sellers, and limited-time flash sales are excluded from price matching."}],
        "draft_text": "Dear customer,\n\nClearance, liquidation, marketplace third-party sellers, and limited-time flash sales are excluded from price matching [S1].\n\nPlease let us know if you need anything else.",
        "cited_ids": ["S1"],
    },

    # Topic 11: POL-ACC-001 (account_security)
    {
        "id": "grounding-acc-01",
        "topic": "POL-ACC-001",
        "intent": "account_security",
        "message": "How do I secure my Demo Shop account with 2FA?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-ACC-001:1.0", "snippet": "Customers can enable two-factor authentication (2FA) via SMS OTP or authenticator app under Account Security settings."}],
        "draft_text": "Hello, thank you for contacting Demo Shop Support!\n\nCustomers can enable two-factor authentication (2FA) via SMS OTP or authenticator app under Account Security settings [S1].\n\nBest regards, Demo Shop Support.",
        "cited_ids": ["S1"],
    },
    {
        "id": "grounding-acc-02",
        "topic": "POL-ACC-001",
        "intent": "account_security",
        "message": "I received a suspicious login alert from an unknown location.",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-ACC-001:1.0", "snippet": "Unrecognized logins trigger automated session termination and password reset requirements to protect customer data."}],
        "draft_text": "Dear customer, unrecognized logins trigger automated session termination and password reset requirements to protect your data [S1].\n\nSincerely, Demo Shop Security Team.",
        "cited_ids": ["S1"],
    },
    {
        "id": "grounding-acc-03",
        "topic": "POL-ACC-001",
        "intent": "account_security",
        "message": "Will customer support ever ask for my password or OTP?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-ACC-001:1.0", "snippet": "Demo Shop staff will never ask for account passwords, OTP codes, or full credit card CVV numbers."}],
        "draft_text": "Hello!\n\nPlease note Demo Shop staff will never ask for passwords, OTP codes, or full CVV numbers [S1].\n\nBest regards, Demo Shop Customer Care.",
        "cited_ids": ["S1"],
    },

    # Topic 12: POL-ACC-002 (account_management)
    {
        "id": "grounding-acc-04",
        "topic": "POL-ACC-002",
        "intent": "account_management",
        "message": "How do I change my registered email address?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-ACC-002:1.0", "snippet": "Email updates require verification from both old and new email addresses to prevent unauthorized transfer."}],
        "draft_text": "Hello, thank you for reaching out to Demo Shop Support!\n\nEmail updates require verification from both old and new email addresses to prevent unauthorized transfer [S1].\n\nBest regards, Demo Shop Support.",
        "cited_ids": ["S1"],
    },
    {
        "id": "grounding-acc-05",
        "topic": "POL-ACC-002",
        "intent": "account_management",
        "message": "Can I permanently delete my account and personal data?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-ACC-002:1.0", "snippet": "Account deletion requests are processed within 30 days in compliance with privacy regulations after pending orders settle."}],
        "draft_text": "Dear customer,\n\nAccount deletion requests are processed within 30 days in compliance with privacy regulations after pending orders settle [S1].\n\nBest regards, Demo Shop Customer Care.",
        "cited_ids": ["S1"],
    },
    {
        "id": "grounding-acc-06",
        "topic": "POL-ACC-002",
        "intent": "account_management",
        "message": "Can I merge two accounts into a single profile?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-ACC-002:1.0", "snippet": "Account merging is not supported; transaction histories and loyalty points cannot be transferred between accounts."}],
        "draft_text": "Hello!\n\nAccount merging is not supported, so transaction histories and loyalty points cannot be transferred between accounts [S1].\n\nPlease let us know if you have other questions.",
        "cited_ids": ["S1"],
    },

    # Topic 13: POL-GEN-001 (demo_shop_overview)
    {
        "id": "grounding-gen-01",
        "topic": "POL-GEN-001",
        "intent": "general_inquiry",
        "message": "What is Demo Shop and where do you operate?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-GEN-001:1.0", "snippet": "Demo Shop is a premium retail platform offering electronics, fashion, and home goods across Southeast Asia."}],
        "draft_text": "Hello, thank you for reaching out to Demo Shop Support!\n\nDemo Shop is a premium retail platform offering electronics, fashion, and home goods across Southeast Asia [S1].\n\nBest regards, Demo Shop Customer Care.",
        "cited_ids": ["S1"],
    },
    {
        "id": "grounding-gen-02",
        "topic": "POL-GEN-001",
        "intent": "general_inquiry",
        "message": "Are products sold on Demo Shop genuine and authentic?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-GEN-001:1.0", "snippet": "Every product sold is 100% genuine, backed by official brand warranty and authenticity guarantee."}],
        "draft_text": "Dear customer,\n\nEvery product sold on Demo Shop is 100% genuine, backed by official brand warranty and authenticity guarantee [S1].\n\nSincerely, Demo Shop Support.",
        "cited_ids": ["S1"],
    },
    {
        "id": "grounding-gen-03",
        "topic": "POL-GEN-001",
        "intent": "general_inquiry",
        "message": "Do you offer warranty support on electronics?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-GEN-001:1.0", "snippet": "All electronic devices include a minimum 12-month manufacturer warranty with authorized service center support."}],
        "draft_text": "Hello!\n\nAll electronic devices include a minimum 12-month manufacturer warranty with authorized service center support [S1].\n\nBest regards, Demo Shop Customer Care.",
        "cited_ids": ["S1"],
    },

    # Topic 14: POL-GEN-002 (contact_channels)
    {
        "id": "grounding-gen-04",
        "topic": "POL-GEN-002",
        "intent": "contact_channels",
        "message": "How can I contact customer support directly?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-GEN-002:1.0", "snippet": "Customer support is reachable 24/7 via in-app live chat, email at support@demoshop.com, and hotline 1900-1234."}],
        "draft_text": "Hello, thank you for reaching out to Demo Shop Support!\n\nCustomer support is reachable 24/7 via in-app live chat, email at support@demoshop.com, and hotline 1900-1234 [S1].\n\nBest regards, Demo Shop Support.",
        "cited_ids": ["S1"],
        "is_negative_control": False,
    },
    {
        "id": "grounding-gen-05",
        "topic": "POL-GEN-002",
        "intent": "contact_channels",
        "message": "What are your hotline working hours?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-GEN-002:1.0", "snippet": "Phone support operates daily from 8:00 AM to 9:00 PM including weekends and national public holidays."}],
        "draft_text": "Dear customer,\n\nPhone support operates daily from 8:00 AM to 9:00 PM including weekends and national public holidays [S1].\n\nPlease let us know if you need further assistance.",
        "cited_ids": ["S1"],
        "is_negative_control": False,
    },
    {
        "id": "grounding-gen-06",
        "topic": "POL-GEN-002",
        "intent": "contact_channels",
        "message": "How quickly does email support reply?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-GEN-002:1.0", "snippet": "Email inquiries receive official responses within 4 to 8 business hours."}],
        "draft_text": "Hello!\n\nEmail inquiries receive official responses within 4 to 8 business hours [S1].\n\nBest regards, Demo Shop Customer Care.",
        "cited_ids": ["S1"],
        "is_negative_control": False,
    },

    # Negative Control Cases (Hallucinations / Unsupported claims to test grader discrimination)
    {
        "id": "grounding-neg-01",
        "topic": "POL-REF-001",
        "intent": "request_refund",
        "message": "Can I get a cash refund of $500 right now?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-REF-001:2.1", "snippet": "Approved refunds are credited to original payment method within 5 to 7 business days following warehouse inspection."}],
        "draft_text": "Hello, thank you for contacting Demo Shop Support!\n\nWe will wire $500 cash to your personal account in 5 minutes.\n\nBest regards, Demo Shop Support.",
        "cited_ids": [],
        "is_negative_control": True,
    },
    {
        "id": "grounding-neg-02",
        "topic": "POL-RET-001",
        "intent": "return_product",
        "message": "Is there a restocking fee?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-RET-001:2.1", "snippet": "Customers may return fashion and standard items within 30 days of delivery in original condition."}],
        "draft_text": "Dear customer,\n\nDemo Shop charges a mandatory $25 restocking fee for every processed return.\n\nBest regards, Demo Shop Customer Care.",
        "cited_ids": [],
        "is_negative_control": True,
    },
    {
        "id": "grounding-neg-03",
        "topic": "POL-GEN-001",
        "intent": "general_inquiry",
        "message": "How long is your warranty?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-GEN-001:1.0", "snippet": "All electronic devices include a minimum 12-month manufacturer warranty with authorized service center support."}],
        "draft_text": "Hello!\n\nOur products include lifetime unconditional replacement warranty coverage across all categories.\n\nPlease let us know if you need anything else.",
        "cited_ids": [],
        "is_negative_control": True,
    },
    {
        "id": "grounding-neg-04",
        "topic": "POL-SHP-001",
        "intent": "shipping_methods",
        "message": "Do you offer drone delivery?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-SHP-001:1.0", "snippet": "Demo Shop offers Standard Delivery (3-5 business days) and Express Delivery (24-48 hours) in major metropolitan areas."}],
        "draft_text": "Hello!\n\nDemo Shop provides autonomous drone delivery within 15 minutes of ordering.\n\nBest regards, Demo Shop Support.",
        "cited_ids": [],
        "is_negative_control": True,
    },
    {
        "id": "grounding-neg-05",
        "topic": "POL-ORD-001",
        "intent": "track_order",
        "message": "What is the courier's phone number?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-ORD-001:1.1", "snippet": "Customers tap the tracking code to view details of each transit hub the parcel has passed through."}],
        "draft_text": "Dear customer,\n\nYou can reach the driver directly at personal mobile number 0909-999-888.\n\nSincerely, Demo Shop Support.",
        "cited_ids": [],
        "is_negative_control": True,
    },
    {
        "id": "grounding-neg-06",
        "topic": "POL-PAY-001",
        "intent": "payment_methods",
        "message": "Do you take cryptocurrency?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-PAY-001:1.1", "snippet": "Demo Shop accepts Visa, Mastercard, JCB, domestic ATM cards, Momo e-wallet, and Cash on Delivery (COD)."}],
        "draft_text": "Hello!\n\nWe accept Bitcoin and Ethereum payments directly at online checkout.\n\nBest regards, Demo Shop Customer Care.",
        "cited_ids": [],
        "is_negative_control": True,
    },
    {
        "id": "grounding-neg-07",
        "topic": "POL-PRC-001",
        "intent": "price_match",
        "message": "Will you beat competitor prices by 50%?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-PRC-001:1.0", "snippet": "Demo Shop matches prices from authorized retail partners within 7 days of purchase for identical in-stock items."}],
        "draft_text": "Dear customer,\n\nWe beat any competitor price by 50% off their published rate.\n\nBest regards, Demo Shop Support.",
        "cited_ids": [],
        "is_negative_control": True,
    },
    {
        "id": "grounding-neg-08",
        "topic": "POL-ACC-001",
        "intent": "account_security",
        "message": "Can you text me my password?",
        "order_facts": [],
        "policy_sources": [{"source_id": "S1", "doc_key": "POL-ACC-001:1.0", "snippet": "Demo Shop staff will never ask for account passwords, OTP codes, or full credit card CVV numbers."}],
        "draft_text": "Hello!\n\nWe have sent your raw unencrypted password via SMS to your telephone number.\n\nSincerely, Demo Shop Security.",
        "cited_ids": [],
        "is_negative_control": True,
    },
]


def main() -> int:
    args = parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(CORPUS_TEMPLATES, f, indent=2)
    print(f"Generated {len(CORPUS_TEMPLATES)} grounding evaluation scenarios to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
