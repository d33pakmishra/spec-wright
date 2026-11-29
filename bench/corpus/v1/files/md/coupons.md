---
draft: true
drafted_by: claude-opus
feature: coupons
split: dev
version: 1
title: Coupons & Offers
space: ShopNova Commerce / Promotions
---

# Coupons & Offers

> Status: Approved · Version 5 · Owner: Promotions squad · Last updated: 02 Nov 2026

Coupons give a buyer a discount on eligible cart items or waive the shipping fee. This page
covers coupon codes entered by the buyer in the cart. Automatic offers (bank offers, bundle
prices) are out of scope.

## 1. Overview

- A coupon is applied to the cart and re-evaluated on every cart change and at place-order.
- Three coupon types exist:

| Type | Effect | Example |
|---|---|---|
| `FLAT` | Fixed ₹ amount off the eligible subtotal | NOVA200: ₹200 off on orders of ₹1,499 or more |
| `PERCENT` | Percentage off the eligible subtotal, limited by a ₹ cap | FEST10: 10% off, up to ₹500 |
| `FREE_SHIPPING` | Waives the order's shipping fee | SHIPFREE: no shipping fee |

- The discount is shown as a separate line in the order summary (see *Checkout* §4).

## 2. Coupon code format

- A code is 6 to 12 characters long, uses only uppercase letters `A`–`Z` and digits `0`–`9`,
  and starts with a letter. Equivalent pattern: `^[A-Z][A-Z0-9]{5,11}$`.
- Before validation, leading and trailing spaces are removed and the code is converted to
  uppercase. `  fest10 ` is therefore accepted as `FEST10`.
- Spaces or other characters inside the code (for example `FEST-10`) make it invalid.

## 3. Business rules

### 3.1 Validity period

- Each coupon has a `validFrom` date-time and a `validUntil` date.
- A coupon becomes usable at `validFrom` (inclusive) and stays usable until 23:59:59 IST on
  the `validUntil` date (inclusive).
- Validity is checked when the coupon is applied and again at place-order. A coupon that
  expires between apply and place-order causes place-order to fail (see *Checkout* §7).

### 3.2 Eligible subtotal

The **eligible subtotal** is the sum of *quantity × current unit selling price* for cart
lines the coupon can apply to. Lines are excluded when:

- the item is in a category that is excluded from all coupons: **Gift cards**,
  **Gold & silver coins**;
- the item is in a category or from a seller listed in the coupon's own exclusion list;
- the item is a **sale-event item** (sold at a sale-event price during a sale event) and the
  coupon is not marked `saleEligible`;
- the line is unavailable (out of stock).

Shipping fee and COD fee are never part of the eligible subtotal.

### 3.3 Minimum order value

- A coupon can define a minimum order value (MOV). The eligible subtotal must be at least
  the MOV. With an MOV of ₹999, an eligible subtotal of ₹999.00 qualifies and ₹998.99 does not.
- A coupon without an MOV has an MOV of ₹0.00, but the eligible subtotal must still be
  more than ₹0.00.

### 3.4 Discount calculation

- **FLAT**: discount = the coupon value. The value is always less than the coupon's MOV
  (enforced when the coupon is configured), so the discount never exceeds the eligible subtotal.
- **PERCENT**: discount = eligible subtotal × percentage ÷ 100, rounded **down** to the paisa,
  and then limited to the coupon's cap. Example: FEST10 on an eligible subtotal of ₹3,456.78
  gives ₹345.67; on ₹7,000.00 it gives ₹500.00 (capped).
- **FREE_SHIPPING**: the shipping fee becomes ₹0.00. It has no effect when the order already
  qualifies for free shipping.
- The coupon discount is apportioned to eligible lines in proportion to their line amount
  (rounded to the paisa; any rounding remainder goes to the line with the largest amount).
  This apportioned share is used for cancellation and return refunds.

### 3.5 Stacking

- An order can carry **at most one discount coupon** (`FLAT` or `PERCENT`).
- A `FREE_SHIPPING` coupon can be added in addition to a discount coupon only if the discount
  coupon is marked `stackable`. So an order carries at most two coupons.
- Two `FREE_SHIPPING` coupons can never be combined.
- Applying a second discount coupon does not replace the first: the request is rejected and
  the buyer must remove the existing coupon first.

### 3.6 Usage limits

| Limit | Rule |
|---|---|
| Per-user cap | Set per coupon, from 1 to 5 uses per account; default 1 |
| Global cap | Optional total number of redemptions across all buyers |
| New-user coupons | Usable only by accounts with no delivered order |

- A use is counted when the order is placed, not when the coupon is applied to the cart.
- If the whole order is cancelled before it is shipped, the use is restored (per-user and
  global). Partial cancellations and returns never restore a use.
- When an order is partly cancelled or returned, the coupon stays on the order even if the
  remaining eligible amount falls below the MOV; the discount already given is not clawed back.
  The refund for a cancelled or returned line is its paid amount minus its apportioned
  coupon share (§3.4).

### 3.7 Abuse protection

- After 10 failed apply attempts by the same account within a rolling 15-minute window, coupon
  apply is locked for that account for 30 minutes. While locked, every apply request is rejected,
  even with a valid code.

## 4. Evaluation order

Checks are evaluated in this order and the first failing check determines the error
(see the *coupon_eligibility* activity diagram):

1. Apply lock (§3.7)
2. Code format (§2)
3. Coupon exists
4. Validity period: started, then not expired (§3.1)
5. Global cap, then per-user cap (§3.6)
6. New-user restriction (§3.6)
7. Eligible subtotal is more than ₹0.00 (§3.2)
8. Minimum order value (§3.3)
9. Stacking (§3.5)
10. Discount calculation (§3.4)

## 5. Configuration limits (admin)

| Setting | Allowed values |
|---|---|
| Percentage (`PERCENT`) | 1 to 80, whole numbers |
| Cap (`PERCENT`) | Required; ₹1.00 to ₹10,000.00 |
| Value (`FLAT`) | ₹1.00 to ₹5,000.00 and less than the MOV |
| MOV | ₹0.00 to ₹1,00,000.00 |
| Per-user cap | 1 to 5 |

## 6. Error handling

| Situation | HTTP | Error code |
|---|---|---|
| Apply locked after repeated failures | 429 | `COUPON_RATE_LIMITED` |
| Code does not match the format | 400 | `COUPON_INVALID_FORMAT` |
| No coupon with this code | 404 | `COUPON_NOT_FOUND` |
| Before `validFrom` | 422 | `COUPON_NOT_YET_ACTIVE` |
| After 23:59:59 IST on `validUntil` | 422 | `COUPON_EXPIRED` |
| Global cap reached | 422 | `COUPON_EXHAUSTED` |
| Per-user cap reached | 422 | `COUPON_USAGE_LIMIT_REACHED` |
| New-user coupon used by an existing customer, or eligible subtotal is ₹0.00 | 422 | `COUPON_NOT_APPLICABLE` |
| Eligible subtotal below MOV | 422 | `COUPON_MIN_ORDER_NOT_MET` |
| Stacking rule broken | 409 | `COUPON_NOT_STACKABLE` |

- `COUPON_MIN_ORDER_NOT_MET` responses include `details.shortfall`, the amount still needed.
- Only failures with codes `COUPON_INVALID_FORMAT`, `COUPON_NOT_FOUND`, `COUPON_EXPIRED` and
  `COUPON_NOT_YET_ACTIVE` count as failed attempts for §3.7.
- When re-evaluation after a cart change makes an applied coupon ineligible, it is removed and
  the cart shows the reason, for example "FEST10 removed: add ₹120.00 more to use it".

## 7. Notifications

- No push, SMS or email is sent for coupon apply or removal; feedback is inline in the cart.
- Coupons expiring within 3 days that a buyer has saved in *My Coupons* trigger one email,
  sent at 10:00 IST.

## 8. Out of scope

- Bank and card offers, cashback, and loyalty points.
- Seller-funded vs platform-funded accounting.
- Coupon creation UI for admins (only its limits are listed in §5).
