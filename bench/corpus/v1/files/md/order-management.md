---
draft: true
drafted_by: claude-opus
feature: order-management
split: test
version: 1
title: Order Management
space: ShopNova Commerce / Orders
---

# Order Management

> Status: Approved · Version 4 · Owner: Orders squad · Last updated: 28 Oct 2026

This page defines the order lifecycle after place-order: states and transitions, buyer
cancellation, delivery address changes, split shipments and the notifications sent on each
transition.

## 1. Overview

- An order is created by *place order* (see *Checkout*). It contains one or more line items
  from one or more sellers.
- Order states: **Created**, **Paid**, **Packed**, **Shipped**, **Delivered**, **Cancelled**,
  **Returned**. The API uses the uppercase codes `CREATED`, `PAID`, `PACKED`, `SHIPPED`,
  `DELIVERED`, `CANCELLED`, `RETURNED`.
- The lifecycle is shown in the *order_lifecycle* state diagram.

## 2. Order lifecycle

| From | To | Trigger |
|---|---|---|
| (new) | Created | Order placed |
| Created | Paid | Payment captured (prepaid) or COD confirmed at place-order |
| Created | Cancelled | Buyer cancels, or payment not completed (window ended or 3 attempts failed) |
| Paid | Packed | Seller packs all items of the shipment |
| Paid | Cancelled | Buyer cancels, seller cancels, or seller does not pack within 48 hours of Paid |
| Packed | Shipped | Courier picks up the shipment from the seller |
| Packed | Cancelled | Buyer cancels before courier pickup |
| Shipped | Delivered | Delivery confirmed |
| Shipped | Cancelled | Returned to origin: buyer refuses delivery, or 3 delivery attempts fail |
| Delivered | Returned | All units returned and refunded (see *Returns*) |

- **Cancelled** and **Returned** are final. **Delivered** is final once every return window for
  the order has closed and no return request is open.
- No other transitions are allowed. For example, an order cannot go from **Packed** back to
  **Paid**, and a **Cancelled** order cannot be reopened.
- A COD order is confirmed at place-order, so it moves from **Created** to **Paid** without a
  payment attempt; its payment stays `PENDING` until cash is collected at delivery
  (see *Payments* §6).

### 2.1 Delivery confirmation

- For orders with an order total above ₹5,000.00, delivery requires a 4-digit OTP sent to the
  buyer's registered mobile number. Orders of ₹5,000.00 or less are confirmed by the courier
  without an OTP.
- The courier makes at most 3 delivery attempts on different days. After the 3rd failed attempt
  the shipment is returned to origin.

## 3. Cancellation

### 3.1 Who can cancel and when

| Order state | Buyer can cancel? | Notes |
|---|---|---|
| Created | Yes | No payment captured; nothing to refund |
| Paid | Yes | Full refund of the cancelled items |
| Packed | Yes | Until the courier picks up the shipment |
| Shipped | No | Buyer may refuse delivery instead |
| Delivered | No | Use a return request |
| Cancelled, Returned | No | Final states |

- Personalised and made-to-order items cannot be cancelled by the buyer once the order is
  **Paid**. Other items in the same order can still be cancelled.
- Items bought as **deal items** during a sale event can be cancelled under the same rules
  as other items.

### 3.2 Partial cancellation

- A buyer can cancel the whole order or selected line items. Cancellation is per line item
  (all units of the line); cancelling some units of a line is not supported.
- Line items can be cancelled only while their shipment is not yet shipped.
- When the last remaining line item of an order is cancelled, the order moves to **Cancelled**.

### 3.3 Cancellation reasons

The buyer must give one reason: `CHANGED_MIND`, `ORDERED_BY_MISTAKE`, `FOUND_BETTER_PRICE`,
`DELIVERY_TOO_LATE`, `OTHER`. With `OTHER`, a comment of 10 to 250 characters is required.

### 3.4 Effects of cancellation

- Prepaid orders: a refund to source is initiated within 1 hour of cancellation, for the
  cancelled lines' paid amount minus their apportioned coupon share (see *Coupons & Offers* §3.4
  and *Payments* §7). If the whole order is cancelled, the shipping fee is also refunded.
- COD orders: nothing is refunded; the COD payment becomes `VOIDED` when the whole order is
  cancelled.
- Return to origin (Shipped → Cancelled): prepaid orders get the same refund as a buyer
  cancellation once the shipment is back at the seller; COD payments become `VOIDED`.
- Stock is released immediately on buyer or seller cancellation, and when the shipment is back
  at the seller on return to origin.
- Coupon uses are restored only when the whole order is cancelled before it is shipped
  (see *Coupons & Offers* §3.6).

## 4. Delivery address change

- The delivery address can be changed only while the order is **Created** or **Paid**.
- An order's address can be changed at most 2 times.
- The new address must pass the same validation as at checkout (see *Checkout* §3) and its PIN
  code must be serviceable for every item in the order.
- The new PIN code must be in the same delivery zone as the original one: the first 3 digits
  of the new PIN must equal the first 3 digits of the PIN used at place-order.
- For COD orders, the new PIN must also be COD-serviceable.
- An address change does not change the shipping fee, the delivery slot or the GST invoice
  details.

## 5. Split shipments

- An order is split into shipments: one shipment per seller per fulfilment centre.
- Each shipment moves through **Created → Paid → Packed → Shipped → Delivered** (or **Cancelled**)
  independently.
- The order-level state is the **least advanced** state among its shipments that are not
  cancelled, in the order Created < Paid < Packed < Shipped < Delivered. Example: one shipment
  Shipped and one Packed gives an order state of **Packed**.
- If all shipments are cancelled, the order is **Cancelled**.
- The shipping fee is charged once per order, not per shipment.
- Each shipment has its own tracking number and its own GST invoice.

## 6. Field and validation rules

| Field | Rule |
|---|---|
| `orderId` | Format `ON` followed by 12 digits, e.g. `ON202611140001` |
| `reason` (cancel) | One of the codes in §3.3 |
| `comment` (cancel) | 10 to 250 characters; required only when `reason` = `OTHER` |
| `lineItemIds` (cancel) | Optional; 1 to 50 ids; omitted means cancel the whole order |

## 7. Error handling

| Situation | HTTP | Error code |
|---|---|---|
| Order not found or not owned by the buyer | 404 | `ORDER_NOT_FOUND` |
| Cancel requested in Shipped, Delivered, Cancelled or Returned | 409 | `ORDER_CANCEL_NOT_ALLOWED` |
| Line item is personalised and order is Paid or later, or its shipment has shipped | 422 | `ORDER_ITEM_NOT_CANCELLABLE` |
| Reason `OTHER` without a valid comment | 400 | `VALIDATION_ERROR` |
| Address change in Packed or a later state | 409 | `ORDER_ADDRESS_CHANGE_NOT_ALLOWED` |
| Third address change | 409 | `ORDER_ADDRESS_CHANGE_LIMIT` |
| New PIN in a different delivery zone | 422 | `ORDER_ADDRESS_ZONE_MISMATCH` |
| New PIN not serviceable | 422 | `CHECKOUT_PIN_NOT_SERVICEABLE` |
| COD order, new PIN not COD-serviceable | 422 | `PAYMENT_COD_NOT_AVAILABLE` (`details.reason` = `PIN_NOT_COD_SERVICEABLE`) |

## 8. Notifications on transitions

| Transition | Email | SMS | Push |
|---|---|---|---|
| → Created | Yes | No | Yes |
| → Paid | Yes | Yes | No |
| → Packed | No | No | Yes |
| → Shipped | Yes | Yes | Yes (with tracking link) |
| → Delivered | No | Yes | Yes |
| → Cancelled | Yes | Yes | No |
| → Returned | Yes | No | No |
| Address changed | Yes | Yes | No |

- Notifications are sent within 5 minutes of the transition.
- For split shipments, Packed/Shipped/Delivered notifications are sent per shipment.
- No SMS is sent between 22:00 and 08:00 IST except the delivery OTP; such SMS are queued
  until 08:00.

## 9. Out of scope

- Seller order dashboard and pack-list printing.
- Courier allocation and tracking integration.
- Replacement shipments (see *Returns*).
