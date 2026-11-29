---
draft: true
drafted_by: claude-opus
feature: corpus-index
version: 1
---

# ShopNova corpus v1 (DRAFT)

**Status: draft.** Every file here was drafted by Claude Opus (see
[ADR 0003](../../../docs/adr/0003-corpus-drafted-by-claude-opus.md)) and must be reviewed and
corrected by the owner before `draft` is flipped. ShopNova, NovaPay and NovaWallet are fictional.

**No gold, no seeded answers.** These are the source documents a product team would write.
They contain no requirement IDs, no expected test conditions and no boundary-value lists.
Gold labels live only in `bench/gold/` and are written by the owner. Adversarial pages
(prompt injection, contradictions, ambiguity) are deliberately absent from this draft; they are
authored later as separate pages.

## Files

| Path | Feature | Split |
|---|---|---|
| `files/md/cart.md` | cart | dev |
| `files/md/coupons.md` | coupons | dev |
| `files/md/returns.md` | returns | dev |
| `files/md/payments.md` | payments | test |
| `files/md/order-management.md` | order-management | test |
| `files/md/checkout.md` | checkout | test |
| `files/md/prd.md` | overview (links all six) | shared |
| `files/md/glossary.md` | glossary | shared |
| `files/openapi/shopnova.openapi.yaml` | all six (14 operations) | mixed |
| `files/puml/order_lifecycle.puml` | order-management, returns | test (state diagram) |
| `files/puml/payment_lifecycle.puml` | payments | test (state diagram) |
| `files/puml/coupon_eligibility.puml` | coupons | dev (activity diagram) |
| `files/png/*.png` | rendered from `files/puml` by `make bench-render` | as source |

Split mapping comes from `bench/gold/split.yaml` (frozen): dev = cart, coupons, returns;
test = payments, order-management, checkout.

## Owner review aid: key limits per feature

> This table is a **review aid for the owner** so the draft can be checked quickly. It is
> **not** a gold file and must not be used as labels or fed to the pipeline.

| Feature | Limit | Value in the draft |
|---|---|---|
| cart | Quantity per line item | 1 to 10 inclusive; deal items at most 3 |
| cart | Distinct line items | at most 50 |
| cart | Cart subtotal / order total | at most ₹5,00,000.00 |
| cart | Saved for later | up to 100 items, kept 180 days |
| cart | Cart expiry | guest 7 days, signed-in 90 days without modification |
| coupons | Code format | `^[A-Z][A-Z0-9]{5,11}$` after trim + uppercase |
| coupons | Coupons per order | 1 discount coupon (+1 FREE_SHIPPING if the discount coupon is stackable) |
| coupons | MOV | eligible subtotal ≥ MOV |
| coupons | Percent / cap | 1 to 80 %, cap ₹1.00 to ₹10,000.00, rounded down to the paisa |
| coupons | Per-user cap | 1 to 5, default 1 |
| coupons | Validity | from `validFrom` until 23:59:59 IST on `validUntil` |
| coupons | Apply lock | 10 failed attempts in 15 min → locked 30 min |
| returns | Windows | electronics 10 d, large appliances & furniture 10 d, fashion 30 d, home & kitchen 15 d, toys & baby 15 d, beauty 7 d, books 7 d |
| returns | Photos / comment | 1 to 5 images ≤ 5 MB; comment ≤ 500 chars, ≥ 20 when required |
| returns | Pickup | day after request to +7 days; 3 slots; ≤ 2 reschedules; ≤ 3 attempts |
| returns | Pickup refund | refund ≤ ₹1,000.00 and fewer than 3 returns in 90 days |
| returns | QC / refund start | QC within 48 h of pickup; refund initiated within 24 h of QC pass |
| payments | COD limit | order total ≤ ₹50,000.00 (excl. COD fee) |
| payments | COD fee | ₹20.00 when total < ₹1,000.00 |
| payments | COD account restriction | fewer than 2 RTO COD orders in 180 days |
| payments | Attempts / window | at most 3 attempts; 15-minute window |
| payments | Attempt timeouts | UPI 5 min, card 10 min, net banking 10 min, wallet 1 min |
| payments | Partial wallet | ≥ ₹1.00 and < amount payable |
| payments | Refund SLA | wallet 2 h, UPI 2 bd, net banking 5 bd, card 7 bd, bank account 3 bd |
| payments | Refund retries | up to 3, 6 h apart, then NovaWallet |
| order-management | Cancellable states | Created, Paid, Packed |
| order-management | Address change | Created or Paid only; at most 2; same first 3 PIN digits |
| order-management | Seller pack SLA | 48 h from Paid |
| order-management | Delivery OTP | order total above ₹5,000.00 |
| order-management | Delivery attempts | at most 3 |
| order-management | Cancel comment | 10 to 250 chars when reason is OTHER |
| checkout | PIN code | `^[1-9][0-9]{5}$` |
| checkout | Phone | `^[6-9][0-9]{9}$` |
| checkout | Shipping fee | ₹40.00 below ₹499.00, free at ₹499.00 or more |
| checkout | Delivery slots | D+2 to D+8; 08–12, 12–16, 16–20 |
| checkout | GSTIN | 15-char pattern, state code 01 to 38 |
| checkout | Saved addresses | at most 20 |
| checkout | Idempotency key | UUID v4, 24 hours |
| checkout | Stock reservation | 15 minutes (prepaid) |

## Rendering

`make plantuml-jar && make bench-render` writes PNGs to `files/png/`. CI checks rendering with
`uv run python -m bench.tools.render_puml bench/corpus --engine jar --check`.
