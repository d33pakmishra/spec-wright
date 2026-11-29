---
draft: true
drafted_by: claude-opus
feature: payments
split: test
version: 1
title: Payments
space: ShopNova Commerce / Payments
---

# Payments

> Status: Approved · Version 6 · Owner: Payments squad · Last updated: 09 Nov 2026

ShopNova collects payment through **NovaPay**, its in-house payment gateway, or as cash on
delivery (COD). This page covers payment methods, COD eligibility, payment attempts and
retries, partial wallet use, refunds and payment statuses.

## 1. Overview

- Each order has one **payment**. A payment can have up to 3 **attempts**. The payment status
  follows its latest attempt until the payment is captured.
- At place-order the buyer chooses a payment mode: `PREPAID` or `COD`.
  - `PREPAID` orders are created in order state **Created** and the buyer then initiates
    payment with one of the prepaid methods.
  - `COD` orders are confirmed at place-order: the order moves to **Paid** immediately
    ("COD confirmed"), and cash is collected at delivery.
- All amounts are in ₹ with paise precision.

## 2. Payment methods

| Method code | Description | Attempt timeout |
|---|---|---|
| `UPI` | UPI intent or collect request via NovaPay | 5 minutes |
| `CARD` | Credit or debit card, with 3-D Secure authentication | 10 minutes |
| `NET_BANKING` | Redirect to the buyer's bank | 10 minutes |
| `WALLET` | NovaWallet balance pays the full amount | 1 minute |
| `COD` | Cash on delivery (chosen at place-order, not an attempt method) | n/a |

- An attempt that gets no final result from NovaPay within its timeout becomes `EXPIRED`.
- Saved cards are tokenised by NovaPay; ShopNova never stores card numbers or CVV.

## 3. Cash on delivery (COD)

COD is offered at place-order only when **all** of the following are true:

1. The order total is at most ₹50,000.00. The order total for this check includes shipping
   and is taken after coupon discounts, but excludes the COD fee.
2. The delivery PIN code is marked COD-serviceable.
3. No item in the order is a gift card or a gold & silver coin.
4. The buyer's account has fewer than 2 COD orders returned to origin (refused or
   undeliverable) in the last 180 days.

- When COD is not available, the response gives one reason: `LIMIT_EXCEEDED`,
  `PIN_NOT_COD_SERVICEABLE`, `CATEGORY_EXCLUDED` or `ACCOUNT_RESTRICTED`, checked in that order.
- A **COD fee** of ₹20.00 is added to COD orders whose order total (before the COD fee) is
  below ₹1,000.00. COD orders of ₹1,000.00 or more have no COD fee.
- NovaWallet cannot be combined with COD.

## 4. Partial wallet usage

- On a prepaid order, the buyer can use part of their NovaWallet balance together with `UPI`,
  `CARD` or `NET_BANKING`.
- The wallet amount must be at least ₹1.00 and less than the amount payable, and cannot be
  more than the wallet balance.
- If the wallet balance covers the full amount payable, the buyer uses method `WALLET` with
  a wallet amount equal to the amount payable.
- The wallet amount is blocked when the attempt starts. It is debited only when the other
  method's attempt is captured, and released if the attempt fails, expires or is voided.

## 5. Payment window and retries

- A prepaid order has a **payment window of 15 minutes** from order creation. Stock for the
  order is reserved for the same 15 minutes.
- An order allows at most 3 payment attempts: the first attempt (*initiate payment*) and up to
  2 retries (*retry payment*).
- A retry is allowed only when **all** hold:
  - the order is still in state **Created**;
  - the latest attempt is `FAILED`, `EXPIRED` or `VOIDED`;
  - fewer than 3 attempts have been made;
  - the payment window has not ended.
- A retry may use a different prepaid method and a different wallet amount. A retry cannot
  switch the order to COD.
- New attempts cannot start after the window ends. An attempt that is still `PENDING` when
  the window ends is allowed to finish (up to its own timeout).
- The order is cancelled automatically, with reason `PAYMENT_NOT_COMPLETED`, when the payment
  window has ended and no attempt is `PENDING`, or when the 3rd attempt ends as `FAILED`,
  `EXPIRED` or `VOIDED`. Reserved stock is released and any blocked wallet amount is released.

## 6. Payment statuses

| Status (API) | Diagram state | Meaning |
|---|---|---|
| `PENDING` | Pending | Attempt started, waiting for NovaPay; also COD before delivery |
| `AUTHORISED` | Authorised | Card authorised, not yet captured |
| `CAPTURED` | Captured | Money received (or COD cash collected) |
| `FAILED` | Failed | Attempt declined or errored |
| `EXPIRED` | Expired | Attempt timed out |
| `VOIDED` | Voided | Card authorisation released, or COD order cancelled before delivery |
| `PARTIALLY_REFUNDED` | PartiallyRefunded | Some, but not all, of the captured amount refunded |
| `REFUNDED` | Refunded | The full captured amount refunded |

Rules (see the *payment_lifecycle* state diagram):

- `UPI`, `NET_BANKING` and `WALLET` attempts go from `PENDING` straight to `CAPTURED`.
- `CARD` attempts go `PENDING` → `AUTHORISED` → `CAPTURED`. NovaPay captures automatically
  within 60 seconds of authorisation. If the capture fails, the authorisation is voided
  (`VOIDED`) and the buyer may retry under §5.
- COD payments are `PENDING` until cash is collected at delivery (`CAPTURED`). If the COD
  order is cancelled or returned to origin, the payment becomes `VOIDED`.
- The order moves from **Created** to **Paid** only when the payment is `CAPTURED`
  (prepaid) or when COD is confirmed at place-order.
- `PARTIALLY_REFUNDED` and `REFUNDED` are reached only from `CAPTURED` (or from
  `PARTIALLY_REFUNDED` for further refunds), when a refund completes.

## 7. Refunds

- Refunds are triggered by order cancellation (see *Order Management*) and by returns
  (see *Returns, Refunds & Replacement*).
- A payment can receive several partial refunds. The sum of completed and in-progress refunds
  can never exceed the captured amount.
- By default a refund goes back to the original source. A prepaid payment that used
  NovaWallet partly is refunded proportionally: the wallet share goes back to NovaWallet and the
  rest to the original method.
- Refund statuses: `INITIATED`, `PROCESSING`, `COMPLETED`, `FAILED`.
- A refund to source that fails is retried up to 3 times, 6 hours apart. If it is still
  failing, the amount is credited to NovaWallet and the refund completes with
  `destination = NOVA_WALLET`.

| Refund destination | Completed within (from initiation) |
|---|---|
| NovaWallet | 2 hours |
| UPI | 2 business days |
| Net banking | 5 business days |
| Card | 7 business days |
| Bank account (COD orders) | 3 business days |

## 8. Error handling

| Situation | HTTP | Error code |
|---|---|---|
| COD chosen but not available (reason in `details.reason`) | 422 | `PAYMENT_COD_NOT_AVAILABLE` |
| Order is not in state Created (already paid, cancelled) | 409 | `PAYMENT_ORDER_NOT_PAYABLE` |
| *Initiate payment* called when an attempt already exists | 409 | `PAYMENT_ALREADY_INITIATED` |
| Retry while latest attempt is not `FAILED`/`EXPIRED`/`VOIDED` | 409 | `PAYMENT_RETRY_NOT_ALLOWED` |
| 3 attempts already made | 409 | `PAYMENT_ATTEMPTS_EXHAUSTED` |
| Payment window has ended | 409 | `PAYMENT_WINDOW_EXPIRED` |
| Wallet amount below ₹1.00, not less than payable (non-`WALLET`), or not equal to payable (`WALLET`) | 422 | `PAYMENT_WALLET_AMOUNT_INVALID` |
| Wallet amount more than wallet balance | 422 | `PAYMENT_WALLET_INSUFFICIENT` |
| Method `COD` sent to *initiate payment* or *retry payment* | 400 | `VALIDATION_ERROR` |
| Refund id not found | 404 | `REFUND_NOT_FOUND` |
| Order id not found | 404 | `ORDER_NOT_FOUND` |

- A declined attempt is not an API error: *initiate payment* and *retry payment* return
  HTTP 201 with the attempt, and the attempt's final status arrives later via the order's
  payment status.

## 9. Notifications

| Event | Channels |
|---|---|
| Payment captured | Email, SMS (with order number and amount) |
| Attempt failed or expired, retries left | Push: "Payment failed. Retry within N minutes." |
| Order cancelled for `PAYMENT_NOT_COMPLETED` | Email, SMS |
| Refund initiated / completed | See *Returns* §5 |

## 10. Non-functional notes

- NovaPay callbacks are processed exactly once per attempt; duplicate callbacks are ignored.
- Payment service availability target: 99.95% per calendar month.
- Initiate payment: p95 at most 500 ms excluding the time spent at the buyer's bank.

## 11. Out of scope

- EMI, pay-later and gift-card redemption as payment methods.
- Seller settlement and payout schedules.
- Chargeback handling.
