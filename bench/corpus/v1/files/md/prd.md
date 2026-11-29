---
draft: true
drafted_by: claude-opus
feature: overview
split: shared
version: 1
title: ShopNova Purchase Journey PRD
---

# ShopNova Purchase Journey: Product Requirements

> Status: Approved · Version 2 · Owner: Commerce Product · Last updated: 10 Nov 2026

## 1. Background

ShopNova is a large online marketplace where independent sellers list products and buyers
across India purchase them. This PRD describes the buyer purchase journey, from adding items
to the cart to returns and refunds, and links the detailed feature pages that product,
engineering and QA work from.

All amounts are in Indian Rupees (₹) with paise precision. Times are in IST unless stated.

## 2. Goals

- Let buyers move from cart to a placed order in under 60 seconds for a returning buyer with a
  saved address.
- Keep checkout failures caused by stale prices or stock below 1% of place-order attempts.
- Offer cash on delivery where it is safe to do so, and prepaid methods everywhere.
- Make returns predictable: the buyer always sees the window end date and the refund timeline.

## 3. Non-goals

- Seller onboarding, catalogue management and seller payouts.
- Search ranking and recommendations (search is only used as the entry point to the cart).
- Loyalty programmes, subscriptions and EMI.

## 4. Users

| Role | Description |
|---|---|
| Buyer | Signed-in customer; guests can browse and use a cart but must sign in to check out |
| Seller | Lists items, packs and hands over shipments |
| Support agent | Handles cases that fall outside self-service (for example damage claims) |
| Admin | Configures coupons, serviceability and category policies |

## 5. Journey and feature pages

| Step | Feature page | Key rules owned by the page |
|---|---|---|
| 1. Build a cart | [Cart](cart.md) | Quantity limits, line and value limits, stock checks, price recalculation, saved for later, expiry |
| 2. Apply offers | [Coupons & Offers](coupons.md) | Code format, validity, eligible subtotal, MOV, stacking, usage caps |
| 3. Check out | [Checkout & Address Validation](checkout.md) | Address rules, serviceability, slots, order summary, GST invoice, place-order checks, idempotency |
| 4. Pay | [Payments](payments.md) | Methods, COD eligibility, payment window and retries, partial wallet, payment statuses, refunds |
| 5. Track and change the order | [Order Management](order-management.md) | Lifecycle, cancellation, address change, split shipments, notifications |
| 6. Return | [Returns, Refunds & Replacement](returns.md) | Category windows, reasons, refund destination, pickup, QC, refund timelines |

Terms are defined in the [Glossary](glossary.md).

## 6. Diagrams and API

| Artifact | Describes |
|---|---|
| `order_lifecycle.puml` | Order states and transitions (Order Management, Returns) |
| `payment_lifecycle.puml` | Payment statuses, retries and refunds (Payments) |
| `coupon_eligibility.puml` | Order of coupon eligibility checks (Coupons & Offers) |
| `shopnova.openapi.yaml` | Buyer-facing API: search, cart, coupons, orders, payments, returns, refunds |

The feature pages are the source of truth for rules. The API spec carries the same limits
as schema constraints and error codes.

## 7. Cross-cutting requirements

### 7.1 Errors

- Every error response has a machine-readable `code`, a buyer-safe `message`, and optional
  `details`.
- Malformed requests (missing fields, wrong types, pattern failures) return HTTP 400
  `VALIDATION_ERROR` unless a feature page names a more specific code.
- Well-formed requests that break a business rule return 409 (conflict with current state)
  or 422 (rule violation) with a feature-specific code.

### 7.2 Money and rounding

- Amounts are stored and returned with 2 decimal places.
- Percentage discounts are rounded down to the paisa. Apportioned amounts are rounded to the
  paisa with the remainder assigned to the largest line.

### 7.3 Performance and availability

| Operation | Target |
|---|---|
| Add to cart, update quantity | p95 at most 300 ms |
| Place order | p95 at most 800 ms at 20,000 orders per minute |
| Initiate payment | p95 at most 500 ms, excluding bank time |
| Payment service | 99.95% monthly availability |

### 7.4 Privacy and security

- Card details are handled only by NovaPay; ShopNova stores tokens.
- Phone numbers and addresses are masked in support tools except for the last 4 digits / PIN.
- Bank account numbers for COD refunds are stored encrypted and shown masked.

## 8. Success metrics

| Metric | Target |
|---|---|
| Cart-to-order conversion | +3 percentage points over the previous release |
| Payment success on first attempt | at least 85% |
| Refunds completed within the published timeline | at least 99% |
| Return requests raised through self-service | at least 95% |

## 9. Release plan

- Phase A: cart, coupons, checkout and payments.
- Phase B: order management changes (address change, split shipment notifications).
- Phase C: returns with pickup refunds.

## 10. Open questions

- Should the COD limit vary by city tier? (Not in this release; single limit, see *Payments*.)
- Should *Saved for later* be merged with the wishlist? (Not in this release.)
