---
draft: true
drafted_by: claude-opus
feature: checkout
split: test
version: 1
title: Checkout & Address Validation
space: ShopNova Commerce / Buyer Experience
---

# Checkout & Address Validation

> Status: Approved · Version 5 · Owner: Buyer Experience squad · Last updated: 05 Nov 2026

Checkout turns a cart into an order. It covers the delivery address, PIN code
serviceability, delivery slots, the order summary, GST invoice details, the preconditions
for *place order* and its idempotency.

## 1. Overview

Checkout has three steps:

1. **Address**: choose or add a delivery address; serviceability is checked.
2. **Delivery & summary**: choose a delivery slot if needed, review the order summary,
   optionally add GST invoice details.
3. **Payment mode & place order**: choose `PREPAID` or `COD`, then place the order.

Only signed-in buyers can check out. Guests are asked to sign in; their cart is merged
(see *Cart* §2.6).

## 2. Serviceability

- Every PIN code has a serviceability record: whether ShopNova delivers there, whether COD is
  allowed there, and whether reverse pickup is available there.
- Serviceability is checked for the PIN as a whole and for each item (some sellers or
  categories, for example large appliances, do not ship to every serviceable PIN).
- If the PIN is not serviceable at all, the address cannot be used for this order.
- If only some items are not serviceable at the PIN, those items are flagged in the summary and
  place-order is blocked until they are removed or a different address is chosen.

## 3. Address validation

| Field | Required | Rule |
|---|---|---|
| `fullName` | Yes | 2 to 50 characters; letters, spaces, `.` and `'` only |
| `phone` | Yes | 10 digits, first digit 6, 7, 8 or 9 (`^[6-9][0-9]{9}$`) |
| `line1` | Yes | 5 to 100 characters |
| `line2` | No | Up to 100 characters |
| `landmark` | No | Up to 60 characters |
| `city` | Yes | 2 to 50 characters |
| `state` | Yes | One of the 36 Indian states and union territories (code list in the address service) |
| `pinCode` | Yes | Exactly 6 digits, first digit not 0 (`^[1-9][0-9]{5}$`) |
| `addressType` | Yes | `HOME`, `WORK` or `OTHER` |

- A buyer can save at most 20 addresses. Adding a 21st is rejected with `ADDRESS_LIMIT_REACHED`.
- Leading and trailing spaces are trimmed before validation; length limits apply to the trimmed
  value.
- Format failures are rejected with HTTP 400 `VALIDATION_ERROR`; the failing field is named in
  `details.field`.

## 4. Order summary

The summary shows these lines, in this order:

| Line | How it is calculated |
|---|---|
| Item subtotal | Sum of quantity × current unit selling price (GST-inclusive) of available lines |
| Coupon discount | Discount coupon amount (see *Coupons & Offers* §3.4), shown as a negative amount |
| Shipping fee | ₹40.00 if item subtotal minus coupon discount is below ₹499.00; ₹0.00 at ₹499.00 or more; ₹0.00 with a `FREE_SHIPPING` coupon |
| COD fee | ₹20.00 for COD orders whose total before the COD fee is below ₹1,000.00, else ₹0.00 (see *Payments* §3) |
| **Order total** | Item subtotal − coupon discount + shipping fee + COD fee |
| NovaWallet used | Prepaid only; chosen at the payment step (see *Payments* §4) |
| **Amount payable** | Order total − NovaWallet used |

- All lines are shown with 2 decimal places. The summary is recalculated whenever the cart,
  the coupons, the address or the payment mode changes.
- The order total must not exceed ₹5,00,000.00 (same limit as the cart value).
- The summary shows an estimated delivery date per shipment.

## 5. Delivery slots

- Items flagged for **scheduled delivery** (large appliances and furniture) need a delivery slot.
  If the order has at least one such item, a slot is required for that shipment.
- Slot dates run from the 2nd to the 8th calendar day after the order date, inclusive
  (7 dates).
- Slots per date: `SLOT_08_12` (08:00–12:00), `SLOT_12_16` (12:00–16:00), `SLOT_16_20`
  (16:00–20:00), all IST.
- Each slot has a capacity per PIN zone. Full slots are shown but cannot be selected.
- A slot sent for an order with no scheduled-delivery item is ignored.
- Other items use standard delivery and show an estimated date only.

## 6. GST invoice details

- A buyer can ask for a GST invoice by entering a GSTIN and a registered business name at
  checkout. This cannot be added or changed after the order is placed.
- GSTIN: 15 characters, pattern `^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$`. The first two
  digits are a state code and must be between 01 and 38 inclusive.
- Business name: required when a GSTIN is given; 2 to 100 characters.
- A GSTIN whose state code is outside 01–38 passes the format check but is rejected with
  `CHECKOUT_INVALID_GSTIN`.
- The invoice is generated per shipment when it ships. It shows the buyer GSTIN and business
  name, the seller GSTIN, the HSN code of each line, and the tax split: CGST + SGST when the
  seller's state equals the delivery address state, IGST otherwise.

## 7. Place-order preconditions

*Place order* succeeds only if every check below passes. Checks run in this order and the first
failure is returned:

1. The `Idempotency-Key` header is present and valid (§8).
2. The cart has at least one available line item.
3. A delivery address is selected and valid, and its PIN is serviceable.
4. Every line item is serviceable at that PIN.
5. Every line item has enough stock for its quantity.
6. No unit price has changed since the buyer last viewed the summary. If a price changed, the
   new summary is returned and the buyer must confirm again.
7. Every applied coupon is still valid (see *Coupons & Offers* §4).
8. A delivery slot is selected when required and the slot still has capacity.
9. GSTIN, if given, is valid.
10. The order total is at most ₹5,00,000.00.
11. With payment mode `COD`, COD is available (see *Payments* §3).

On success:

- The order is created in state **Created** (prepaid) or created and moved to **Paid** (COD).
- For prepaid orders, stock is reserved for 15 minutes (the payment window, see *Payments* §5).
  For COD orders, stock is deducted immediately.
- Coupon uses are counted and the cart is emptied.

## 8. Idempotency of place order

- *Place order* requires an `Idempotency-Key` header: a UUID version 4, generated by the client
  for each place-order intent.
- A repeat request with the same key and the same request body within 24 hours returns the
  original order with HTTP 200 instead of creating a new one (the first request returns 201).
- The same key with a different request body within 24 hours is rejected with
  `IDEMPOTENCY_KEY_REUSED`.
- If a request with the same key is still being processed, the repeat is rejected with
  `ORDER_IN_PROGRESS`; the client should retry after 2 seconds.
- After 24 hours a key may be reused and is treated as new.

## 9. Error handling

| Situation | HTTP | Error code |
|---|---|---|
| `Idempotency-Key` missing or not a UUID v4 | 400 | `IDEMPOTENCY_KEY_MISSING` |
| Field format errors (address, phone, PIN, GSTIN pattern) | 400 | `VALIDATION_ERROR` |
| Cart has no available line item | 422 | `CHECKOUT_CART_EMPTY` |
| PIN not serviceable | 422 | `CHECKOUT_PIN_NOT_SERVICEABLE` |
| One or more items not serviceable at the PIN | 422 | `CHECKOUT_ITEM_NOT_SERVICEABLE` |
| Not enough stock for a line | 409 | `CHECKOUT_OUT_OF_STOCK` |
| Price changed since the last summary | 409 | `CHECKOUT_PRICE_CHANGED` |
| Applied coupon no longer valid (coupon error code in `details.reason`) | 409 | `CHECKOUT_COUPON_INVALID` |
| Slot required but missing | 422 | `CHECKOUT_SLOT_REQUIRED` |
| Selected slot is full | 409 | `CHECKOUT_SLOT_UNAVAILABLE` |
| GSTIN state code outside 01–38 | 422 | `CHECKOUT_INVALID_GSTIN` |
| Order total above ₹5,00,000.00 | 422 | `CART_VALUE_LIMIT` |
| COD not available | 422 | `PAYMENT_COD_NOT_AVAILABLE` |
| Same key, different body | 409 | `IDEMPOTENCY_KEY_REUSED` |
| Same key, still processing | 409 | `ORDER_IN_PROGRESS` |
| 21st saved address | 409 | `ADDRESS_LIMIT_REACHED` |

## 10. Notifications

- Order placed: see *Order Management* §8 (→ Created; → Paid for COD).
- No notification is sent for a failed place-order.

## 11. Non-functional notes

- Place order: p95 at most 800 ms at a peak-sale load of 20,000 orders per minute.
- Serviceability lookup for a PIN: p95 at most 100 ms.

## 12. Out of scope

- Multiple delivery addresses in one order.
- Store pickup.
- Express or same-day delivery.
