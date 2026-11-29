---
draft: true
drafted_by: claude-opus
feature: cart
split: dev
version: 1
title: Cart
space: ShopNova Commerce / Buyer Experience
---

# Cart

> Status: Approved · Version 3 · Owner: Buyer Experience squad · Last updated: 14 Oct 2026

The cart holds the items a buyer intends to purchase. It is the input to Checkout
(see the *Checkout* page) and is where quantity limits, stock checks and price recalculation
are enforced before an order is placed.

## 1. Overview

- Every buyer, signed in or guest, has exactly one active cart.
- A **line item** is identified by the pair *(SKU, seller)*. The same SKU from two different
  sellers is two line items.
- The cart does **not** reserve stock. Stock is reserved only when an order is placed
  (see *Checkout* §7 and *Payments* §5).
- All amounts are in Indian Rupees (₹) with paise precision (two decimal places). Selling
  prices are GST-inclusive.

### 1.1 Related pages

| Page | Why it matters here |
|---|---|
| Coupons & Offers | Coupons are applied to the cart; discount is recomputed on every cart change |
| Checkout | Place-order revalidates price, stock and serviceability |
| Payments | Stock reservation window for prepaid orders |

## 2. Business rules

### 2.1 Quantity

- The quantity of a line item must be between 1 and 10 inclusive.
- Items flagged as **deal items** during a sale event (for example *Nova Big Sale Days*) are
  limited to no more than 3 units per line item. The deal flag is shown on the product card.
- Adding a SKU that is already in the cart from the same seller increases the existing line
  item's quantity instead of creating a new line. The resulting quantity must still respect
  the limits above; if it would not, the add is rejected and the existing quantity is unchanged.
- Setting the quantity to 0 through the update operation is not allowed; buyers must use
  *Remove* instead.

### 2.2 Line items and cart value

- A cart can hold at most 50 distinct line items. Unavailable (out-of-stock) lines count
  towards this limit until they are removed.
- The cart subtotal must not exceed ₹5,00,000.00. An add or update that would take the
  subtotal above ₹5,00,000.00 is rejected. A subtotal of exactly ₹5,00,000.00 is allowed.
- The subtotal is the sum of *quantity × current unit selling price* over all available lines.
  Unavailable lines are excluded from the subtotal.

### 2.3 Stock checks

- On add and on quantity update, the requested quantity is compared with the seller's
  available stock for that SKU. If the requested quantity is greater than the available
  stock, the request is rejected and the response reports the available quantity.
- When a line that is already in the cart goes out of stock, it is moved to the
  **Unavailable** section of the cart. It is not deleted. The buyer can remove it or move it
  to *Saved for later*.
- If stock drops below the line quantity but is still above zero, the line stays available
  and shows "Only N left"; the quantity is not reduced automatically. Place-order will fail
  for that line until the buyer lowers the quantity (see *Checkout* §7).

### 2.4 Price recalculation

- Prices are recalculated from the catalogue on every cart view, on every cart change
  (add, update, remove, coupon apply or removal) and at place-order.
- Each line stores the unit price at the time it was added. If the current price differs,
  the line shows a badge: **Price dropped by ₹X** or **Price increased by ₹X**.
- Applied coupons are re-evaluated on every recalculation. A coupon that is no longer
  eligible is removed from the cart with an inline message (see *Coupons & Offers* §6).
- Prices in the cart are indicative. The price charged is the price at place-order.

### 2.5 Saved for later

- A buyer can move any line item to *Saved for later*. Saved items do not count towards the
  50-line limit or the subtotal, and do not reserve stock.
- The saved list holds up to 100 items. Moving a 101st item is rejected.
- Moving an item back to the cart applies all cart rules again (quantity, deal limit,
  line limit, cart value, stock).
- Saved items are kept for 180 days from the date they were saved, then removed silently.
- Guest carts cannot use *Saved for later*; the buyer is asked to sign in.

### 2.6 Cart expiry and merge

| Cart type | Expires after | What happens on expiry |
|---|---|---|
| Guest cart | 7 days without any modification | Cart and its lines are deleted |
| Signed-in cart | 90 days without any modification | Lines are deleted; saved list is not affected |

- Viewing a cart does not count as a modification; add, update, remove and coupon actions do.
- When a guest signs in, the guest cart is merged into the account cart:
  - Lines with the same *(SKU, seller)* are combined and their quantities summed. If the sum
    is more than 10 (or more than 3 for deal items), the quantity is capped at the limit and
    the buyer sees "Quantity adjusted to the maximum allowed".
  - If the merged cart would exceed 50 lines, the most recently added guest lines are kept in
    the cart up to 50 and the rest are moved to *Saved for later*.
  - Coupons applied to the guest cart are dropped and must be re-applied.

## 3. Field and validation rules

| Field | Type | Rule |
|---|---|---|
| `sku` | string | Required. 8 to 20 characters, uppercase letters, digits and hyphens |
| `sellerId` | string | Required. Format `SEL` followed by 6 digits, e.g. `SEL004211` |
| `quantity` | integer | Required. 1 to 10 inclusive (deal items: 1 to 3) |
| `lineItemId` | string (UUID) | Assigned by the server on add |

- Requests with missing required fields or wrong types are rejected with HTTP 400
  `VALIDATION_ERROR`.
- Requests that are well-formed but break a business limit get the specific error codes
  in §4.

## 4. Error handling

| Situation | HTTP | Error code | Buyer-facing message |
|---|---|---|---|
| Quantity below 1 or above 10 | 422 | `CART_QTY_OUT_OF_RANGE` | "You can buy 1 to 10 units of this item." |
| Deal item quantity above 3 | 422 | `CART_DEAL_QTY_LIMIT` | "Deal items are limited to 3 units." |
| Adding a 51st distinct line item | 409 | `CART_LINE_LIMIT` | "Your cart is full. Remove an item to add more." |
| Subtotal would exceed ₹5,00,000.00 | 422 | `CART_VALUE_LIMIT` | "Cart value cannot exceed ₹5,00,000." |
| Requested quantity greater than available stock | 409 | `CART_INSUFFICIENT_STOCK` | "Only N units available." |
| SKU / seller combination not found or delisted | 404 | `PRODUCT_NOT_FOUND` | "This item is no longer available." |
| Line item id not in this cart | 404 | `CART_ITEM_NOT_FOUND` | "This item is not in your cart." |
| Moving a 101st item to *Saved for later* | 409 | `SAVED_LIST_FULL` | "Your saved list is full." |
| Malformed request | 400 | `VALIDATION_ERROR` | Generic message, field named in `details` |

- Error responses use the common error body: `code`, `message`, and optional `details`.
- A rejected add or update never changes the cart.

## 5. Notifications

| Trigger | Channel | Limit |
|---|---|---|
| Price of a saved-for-later item drops by 10% or more | Push | At most one alert per item per 24 hours |
| Signed-in cart not modified for 24 hours, buyer opted in to reminders | Push | At most 2 reminders per calendar week |
| A cart line goes out of stock | In-app banner on next cart view | No push or SMS |

- Guest carts never trigger notifications.

## 6. Non-functional notes

- Add-to-cart and update-quantity: p95 latency at most 300 ms at peak sale load.
- The cart count badge in the header may lag the cart by up to 5 seconds.
- Cart operations must be safe to retry: repeating an *update quantity* request with the same
  quantity leaves the cart unchanged.

## 7. Out of scope

- Wishlists (separate feature, not the same as *Saved for later*).
- Gift wrapping and gift messages.
- Buying for multiple delivery addresses in one cart.
- Seller-side inventory management.
