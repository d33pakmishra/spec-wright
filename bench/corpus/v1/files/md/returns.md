---
draft: true
drafted_by: claude-opus
feature: returns
split: dev
version: 1
title: Returns, Refunds & Replacement
space: ShopNova Commerce / Post-purchase
---

# Returns, Refunds & Replacement

> Status: Approved · Version 4 · Owner: Post-purchase squad · Last updated: 21 Oct 2026

Buyers can return delivered items for a refund or a replacement. This page defines who can
return what, until when, in what condition, and how the money comes back.

## 1. Overview

- A return request is raised per order, for one or more units of one or more line items
  (partial returns are allowed). One reason applies to the whole request; units with
  different reasons need separate requests.
- Only line items whose shipment is **Delivered** can be returned (see *Order Management* §5
  for split shipments). Items of a shipment that is not yet delivered cannot be returned.
- A return is picked up from the buyer, checked by quality control (QC), and then resolved
  as a refund or a replacement.
- When every unit of an order has been returned with a refund and all those refunds are
  completed, the order moves from **Delivered** to **Returned**. Partially returned orders
  stay **Delivered**.

## 2. Return windows

The window starts on the delivery date of the item's shipment (day 0) and closes at 23:59:59 IST on the last day.
Example: an item with a 10-day window delivered on 1 March can be returned until
23:59:59 IST on 11 March.

| Category | Return window | Accepted reasons | Condition required |
|---|---|---|---|
| Electronics (mobiles, laptops, tablets, accessories) | 10 days | All except `CHANGED_MIND` | All accessories and box included; serial/IMEI must match the order |
| Large appliances (TVs, washing machines, refrigerators) and furniture | 10 days | `DAMAGED`, `DEFECTIVE`, `WRONG_ITEM` only | Technician inspection at pickup |
| Fashion (apparel, footwear, bags) | 30 days | All | Unused, unwashed, original tags attached |
| Home & kitchen | 15 days | All | Unused, original packaging |
| Toys & baby | 15 days | All | Unused, original packaging |
| Beauty & personal care | 7 days | All except `CHANGED_MIND` | Seal unbroken |
| Books | 7 days | All | No markings or damage by the buyer |

### 2.1 Non-returnable categories

The following cannot be returned through a return request: innerwear and lingerie,
perishable groceries, gift cards, digital products, personalised or made-to-order items,
and gold & silver coins. A product page shows "Not returnable" for these items.

## 3. Business rules

### 3.1 Return reasons

| Reason code | Meaning | Photos required | Comment required |
|---|---|---|---|
| `DAMAGED` | Arrived damaged | Yes | No |
| `DEFECTIVE` | Does not work as expected | No | Yes |
| `WRONG_ITEM` | Different item delivered | Yes | No |
| `SIZE_FIT_ISSUE` | Size or fit not right | No | No |
| `NOT_AS_DESCRIBED` | Differs from the listing | Yes | Yes |
| `CHANGED_MIND` | No longer needed | No | No |

- Photos: 1 to 5 images, each no larger than 5 MB, JPEG or PNG. Images are uploaded first and
  referenced by id in the return request.
- Comment: optional, up to 500 characters. When required, it must have at least 20 characters.
- `DAMAGED`, `DEFECTIVE` and `WRONG_ITEM` are **seller-fault** reasons; the others are
  **buyer-initiated** reasons.

### 3.2 Quantity and repeat requests

- For each line item, the quantity requested must be at least 1 and no more than the
  delivered quantity minus units already returned or in an open return request.
- A unit can be part of only one open return request. A unit resolved by replacement cannot
  be returned again for a replacement; the replacement unit can be returned for a refund
  within its own window, counted from the replacement's delivery date.

### 3.3 Resolution: refund or replacement

- `REPLACEMENT` is allowed only for seller-fault reasons, for the same SKU and seller, and only
  when the seller has stock. If there is no stock, the request is rejected with
  `RETURN_REPLACEMENT_UNAVAILABLE` and the buyer can choose `REFUND`.
- `REFUND` is allowed for every accepted reason.
- `REPLACEMENT` with a buyer-initiated reason is rejected with `RETURN_RESOLUTION_NOT_ALLOWED`.
- For a `REPLACEMENT`, `refundMode` is not used and is ignored if sent.

### 3.4 Refund destination

| Order paid by | Allowed `refundMode` | Default |
|---|---|---|
| UPI, card, net banking | `ORIGINAL_SOURCE`, `NOVA_WALLET` | `ORIGINAL_SOURCE` |
| NovaWallet only | `NOVA_WALLET` | `NOVA_WALLET` |
| NovaWallet + another method | `ORIGINAL_SOURCE` (split back proportionally), `NOVA_WALLET` | `ORIGINAL_SOURCE` |
| Cash on delivery (COD) | `NOVA_WALLET`, `BANK_ACCOUNT` | `NOVA_WALLET` |

- `BANK_ACCOUNT` is allowed only for COD orders. It requires account holder name
  (2 to 50 characters), account number (9 to 18 digits) and IFSC (11 characters, pattern
  `^[A-Z]{4}0[A-Z0-9]{6}$`).

### 3.5 Refund amount

- Refund for a returned unit = the unit's paid price minus its apportioned coupon share
  (see *Coupons & Offers* §3.4).
- The shipping fee is refunded only when **all** units of the order are returned and every
  returned unit has a seller-fault reason. The COD fee is never refunded.

### 3.6 Pickup scheduling

- The buyer chooses a pickup date from the day after the request up to 7 days after the
  request (inclusive), and one of three slots: 09:00–13:00, 13:00–17:00, 17:00–21:00 IST.
- The pickup address must be in a PIN code that is serviceable for reverse pickup. The
  pickup address defaults to the delivery address.
- A pickup can be rescheduled at most 2 times, up to 2 hours before the slot starts.
- The courier makes at most 3 pickup attempts. After the 3rd failed attempt the return is
  cancelled automatically and the buyer is notified.

### 3.7 Quality check and refund timing

- QC is completed within 48 hours of pickup. If QC fails (wrong unit, used, missing parts),
  the item is sent back to the buyer and no refund is issued.
- The refund is initiated within 24 hours of QC passing.
- **Pickup refund**: when the total refund of the request is at most ₹1,000.00 and the buyer
  has fewer than 3 return requests in the last 90 days, the refund is initiated as soon as
  the item is picked up, without waiting for QC.
- After initiation, the refund reaches the buyer within these timelines (same as
  *Payments* §7):

| Refund destination | Completed within |
|---|---|
| NovaWallet | 2 hours |
| UPI | 2 business days |
| Net banking | 5 business days |
| Card | 7 business days |
| Bank account (COD orders) | 3 business days |

### 3.8 Return request statuses

| Status | Meaning |
|---|---|
| `REQUESTED` | Request accepted, pickup not yet confirmed by the courier |
| `PICKUP_SCHEDULED` | Courier confirmed the pickup date and slot |
| `PICKED_UP` | Item collected from the buyer |
| `QC_PASSED` | QC passed; refund initiated or replacement dispatched |
| `QC_FAILED` | QC failed; item sent back to the buyer (final) |
| `COMPLETED` | Refund completed or replacement delivered (final) |
| `CANCELLED` | Cancelled by the buyer, or after 3 failed pickup attempts (final) |

- Buyers can cancel a return request only in `REQUESTED` or `PICKUP_SCHEDULED`.
- With a pickup refund (§3.7), the refund is initiated in `PICKED_UP`; the request still goes
  through QC. If QC then fails, the refund is not reversed automatically; the case is passed
  to support.

## 4. Error handling

| Situation | HTTP | Error code |
|---|---|---|
| Line item's shipment not in state Delivered | 409 | `RETURN_ORDER_NOT_DELIVERED` |
| Return window closed | 422 | `RETURN_WINDOW_EXPIRED` |
| Non-returnable category | 422 | `RETURN_NOT_ALLOWED_CATEGORY` |
| Reason not accepted for the category | 422 | `RETURN_REASON_NOT_ALLOWED` |
| Requested quantity greater than returnable quantity | 422 | `RETURN_QTY_EXCEEDS` |
| Unit already in an open return request | 409 | `RETURN_ALREADY_REQUESTED` |
| Photos or comment missing when required | 422 | `RETURN_EVIDENCE_REQUIRED` |
| Refund mode not allowed for this payment method | 422 | `RETURN_REFUND_MODE_NOT_ALLOWED` |
| Replacement requested with a buyer-initiated reason | 422 | `RETURN_RESOLUTION_NOT_ALLOWED` |
| Replacement requested but no stock | 409 | `RETURN_REPLACEMENT_UNAVAILABLE` |
| Pickup PIN not serviceable for reverse pickup | 422 | `RETURN_PICKUP_NOT_SERVICEABLE` |
| Pickup date outside the allowed range | 422 | `RETURN_PICKUP_DATE_INVALID` |
| Order or refund id not found | 404 | `ORDER_NOT_FOUND` / `REFUND_NOT_FOUND` |

## 5. Notifications

| Event | Channels |
|---|---|
| Return request created, pickup scheduled | Email, push |
| Pickup rescheduled or pickup attempt failed | SMS, push |
| QC failed | Email, SMS |
| Refund initiated | Email, push (includes expected completion date) |
| Refund completed | Email, SMS |
| Return cancelled after 3 failed pickups | Email, SMS |

## 6. Non-functional notes

- Return eligibility (which units, which reasons, the window end date) must be shown on the
  order page within 1 second (p95).
- Refund status is visible to the buyer via *Refund status* within 5 minutes of any change.

## 7. Out of scope

- Self-ship returns when reverse pickup is not available.
- Exchange for a different size or colour (a return plus a new order is used instead).
- Damage claims for non-returnable items (handled by support, not by a return request).
- Seller return-to-origin (RTO) for undelivered shipments (see *Order Management*).
