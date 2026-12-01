# Phase 1 — Requirements Analysis

Taifa Bar & Restaurant Management System
Status: Draft for review · Date: 2026-12-01

---

## 1. Purpose and scope

This system runs the whole daily operation of one or more Taifa clubs. That covers the bar, the restaurant, stock, the POS, cash, purchasing, borrowing between branches, expenses, staff and reporting. It must keep working **without internet**.

The analysis below turns the brief into workflows we can build. It also lists what is missing or ambiguous, names the operational risks, states our assumptions and lists the edge cases the design must handle.

---

## 2. Glossary (shared vocabulary)

Using these terms consistently avoids most of the confusion that usually shows up later in this kind of project.

| Term | Meaning |
|---|---|
| **Organization** | The business (Taifa). Owns all branches. |
| **Branch** | One physical club/site (e.g. Taifa Club A). Has its own stock, cashiers, shifts, expenses. |
| **Department** | Operational division inside a branch: **Bar**, **Restaurant** (extensible: e.g. Lounge, Rooms). |
| **Stock location** | A physical place stock sits: *Main Store*, *Bar Counter 1*, *Kitchen*, *Cold Room*. A department owns one or more locations. **Inventory is held per location**, and the department/branch figures are totals of their locations. |
| **Base unit** | The smallest unit a product is counted in (bottle, ml, g, piece). All stock maths happens in base units. |
| **Pack unit** | A purchase/count unit made of base units (crate = 24 bottles, carton = 12 packs, bottle = 750 ml). |
| **Business day** | The trading day, which does **not** end at midnight. With a cut-off of 06:00, a sale at 02:30 on Saturday belongs to Friday's business day. |
| **Shift** | One cashier's cash accountability period (open float → close count). |
| **Stock session** | An opening count → closing count cycle for a location (usually per business day, sometimes per shift). |
| **Order / Tab** | A customer's running order (table, bar counter, takeaway). It can stay open and grow, and it can be partially paid. |
| **Receipt** | The printed/issued document for a payment event against an order. One order can have several receipts (partial payments). |
| **Stock movement** | One immutable ledger line that changes stock at a location (sale, receipt, wastage, transfer…). |
| **Device** | A registered terminal (POS tablet, cashier PC, KDS screen) with its own ID and transaction number series. |
| **Branch hub** | The on-site server in a branch (see Architecture). |
| **HQ** | The central cloud server that consolidates all branches. |

---

## 3. End-to-end business workflows

### 3.1 The daily operating cycle (per branch)

```
 ┌─────────────────────────────────────────────────────────────────────────┐
 │ BEFORE OPENING                                                          │
 │  1. Storekeeper/bar lead opens STOCK SESSION per location               │
 │     → physical opening count vs previous closing → discrepancies flagged │
 │  2. Storekeeper ISSUES stock Main Store → Bar Counter / Kitchen         │
 │  3. Cashier(s) OPEN SHIFT with counted opening float                    │
 ├─────────────────────────────────────────────────────────────────────────┤
 │ TRADING                                                                 │
 │  4. Waiters/bar staff take ORDERS (table / counter / takeaway)          │
 │  5. Food items → KITCHEN (KDS) → preparing → ready → served             │
 │  6. Orders grow (add items), get PAID (cash/M-Pesa/card/split/partial)  │
 │  7. Each sale line deducts stock (bar: bottles/ml; food: recipe BOM)    │
 │  8. Wastage, breakage, comps, staff meals recorded as they happen       │
 │  9. Deliveries received (GRN) / borrowed stock received or lent         │
 │ 10. Expenses & cash withdrawals recorded against the cashier's shift     │
 ├─────────────────────────────────────────────────────────────────────────┤
 │ CLOSING                                                                 │
 │ 11. Open tabs must be paid, moved to customer credit, or carried over   │
 │     (with manager approval)                                             │
 │ 12. Cashier CLOSES SHIFT: counts cash → system computes difference      │
 │     → cashier explains → manager reviews & approves                     │
 │ 13. Closing STOCK COUNT per location → expected vs actual → variance    │
 │     → explanations → manager authorizes adjustments                     │
 │ 14. Business day closed → daily summary generated → synced to HQ        │
 └─────────────────────────────────────────────────────────────────────────┘
```

### 3.2 Bar sale

1. The attendant/cashier selects products (tap, search or barcode). Spirits are sold as *tot/shot*, *double* or *bottle*. Beer is sold per bottle.
2. Order → payment → receipt.
3. Stock movement: −N bottles, or −N × serving ml from the open-bottle pool of the bar-counter location.
4. A cocktail is a recipe (BOM) of bar ingredients, so it deducts like food does.

### 3.3 Restaurant sale

1. The waiter takes a table order and the items go to the KDS/kitchen printer.
2. Kitchen status: *Confirmed → Preparing → Ready → Served*.
3. **Ingredient deduction happens when the item is fired to the kitchen (Confirmed/Preparing), not when it is paid.** Food that has been cooked has used its ingredients even if the customer later walks out. If an item is cancelled *after* preparation started, the ingredients are recorded as wastage and not reversed.
4. A ready-made meal or a prepared batch (e.g. a pot of pilau = 20 portions) is handled as a **production** event. Ingredients go out, and *N* portions of a "prepared product" come into kitchen stock.

### 3.4 Purchasing (procure-to-stock)

```
Reorder alert → Purchase Order (draft → approved → sent)
            → Delivery → GRN (counted qty, actual unit cost, batch/expiry)
            → partial delivery leaves PO "partially received"
            → Supplier invoice matched to GRN(s) (3-way: PO / GRN / invoice)
            → Supplier balance ↑ → Supplier payment ↓ → statement
            → Returns to supplier = purchase return (stock out, balance ↓)
```

### 3.5 Inter-branch borrowing (Club A borrows 2 crates Tusker from Club B)

```
A: REQUESTED ──► B: APPROVED / REJECTED
B: DISPATCHED (stock −48 bottles at B; 48 "in transit" owned by B)
A: RECEIVED / PARTIALLY RECEIVED (stock +qty at A; short-delivery = discrepancy)
   ledger: A owes B 48 bottles Tusker (valued at B's cost on dispatch date)
A: RETURN dispatched ──► B: return received
   PARTIALLY RETURNED … SETTLED
   (settlement may also be: like-for-like other product, or cash/value — needs approval)
```

Borrowed stock is **not** a purchase or a sale. It is a stock movement plus an entry in the inter-branch ledger (a quantity/value liability between branches).

### 3.6 Cashier shift

Open (float counted) → trade → close (count by denomination) → system calculates:

```
Expected cash = Opening float + Cash sales + Other cash received (tab settlements, credit repayments)
                − Cash refunds − Cash expenses − Authorized cash withdrawals (drops to safe)
Difference     = Counted cash − Expected cash
```

Non-cash methods (M-Pesa, card) are reconciled separately against provider statements.

### 3.7 Stock session (open/close)

```
Expected closing = Opening + Received (GRN) + Returned (customer/bottle) + Transferred in
                   + Produced − Sold − Wastage − Transferred out − Consumed (recipes)
Variance          = Actual counted closing − Expected closing
```

> **Note on the example in the brief.** It says 10 crates opening + 5 crates received − 48 bottles sold = 7 crates closing. That arithmetic is wrong. With 1 crate = 24 bottles:
> 240 + 120 − 48 = **312 bottles = 13 crates exactly**. The system will display 13 crates (0 loose bottles). Seven crates would mean 144 bottles are missing, which the variance report should flag. We use the corrected figures in test cases.

---

## 4. Missing or ambiguous requirements — questions with proposed defaults

Each item has a **proposed default** so work can continue. The owner should confirm or change these before the related module is built.

| # | Question | Proposed default |
|---|---|---|
| Q1 | **KRA eTIMS.** Is the business VAT-registered? Must every receipt be a KRA-validated fiscal invoice? | Assume **yes**, since eTIMS is mandatory for most businesses. Build an eTIMS integration module (OSCU/VSCU) with offline queuing. Fiscal numbering/QR come from eTIMS when it is available. |
| Q2 | Are prices VAT-inclusive? Which taxes apply (VAT 16%, excise in purchase cost, catering/tourism levy)? | Prices are **tax-inclusive** (normal in Kenyan retail). Tax rates are configurable per product. The accountant confirms the levies. |
| Q3 | **Business day cut-off** time? | 06:00 local time (Africa/Nairobi), configurable per branch. |
| Q4 | Stock sessions per **day** or per **shift**? | Per business day per location. Optional per-shift counts on the bar counter for high-shrinkage branches. |
| Q5 | **Empties and crate deposits** (beer bottles/crates returned to distributor). Track them? | **Yes.** Empties are a real asset/liability. Track empty bottles and crates as returnable containers with deposit values. |
| Q6 | Stock valuation method? | **Weighted average cost (WAC)** per product per branch, recalculated on each GRN. FIFO only for batch/expiry selection, not for costing. |
| Q7 | Is selling into **negative stock** allowed? | **Allowed with a warning** at the POS (stock data may be stale offline). A negative balance creates a discrepancy alert. Hard-block mode is configurable per product (e.g. recipes with an override). |
| Q8 | Opened-spirit tracking granularity? | Track **ml** in the open-bottle pool per location. Physical count is in tenths of a bottle (visual estimate) or by weight if a scale is used. |
| Q9 | Serving size for spirits (tot) per product? | Configurable per product. Common: single 25/30 ml, double = 2×. |
| Q10 | **Credit customers / tabs carried over** to another day? | Supported with a credit limit and manager approval. Unpaid balances move to a Customer Credit account. |
| Q11 | M-Pesa: **Till (Buy Goods) or Paybill**? One per branch or shared? | One Till/shortcode per branch. Also handle **C2B direct payments** (customer pays the till and shows the SMS), not just STK Push. |
| Q12 | Who approves **inter-branch borrowing**? Can a branch manager approve alone? | Lending branch manager approves. HQ sees everything. Value above a configurable limit requires HQ approval. |
| Q13 | How are borrowings **settled**? Same product only? | Same product by default. Like-for-like substitution or value settlement allowed with approval of both managers. |
| Q14 | Service charge / tips? | Optional service charge per branch. Tips recorded per waiter, kept out of revenue. |
| Q15 | Room/service orders. Does any branch have rooms? | Model the order type now, with no room management in the MVP. |
| Q16 | Hardware inventory (printers, scanners, tablets, cash drawers)? | 80 mm ESC/POS network printers, USB HID barcode scanners, Android tablets/Windows PCs with Chrome. |
| Q17 | Loyalty, reservations, attendance, commissions: MVP or later? | **Later phases** (see §9). |
| Q18 | Data residency and the Kenya Data Protection Act 2019? | Customer PII is kept to the minimum (name, phone). The organization registers with the ODPC as a data controller if required. Hosting and backups are documented. |
| Q19 | Licensed trading hours for alcohol? | Configurable sale windows per branch/category. The POS warns or blocks outside them. |
| Q20 | How many branches and devices at launch? | 1 branch, 3–6 devices. Designed for 10+ branches × 10+ devices. |

---

## 5. Operational risks and mitigations

| Risk | Impact | Mitigation in design |
|---|---|---|
| **Internet outages** (common) | Sales stop, causing lost revenue and manual books | Branch hub on the LAN plus offline-capable PWA. Internet is needed only for HQ sync, M-Pesa STK and eTIMS. |
| **Power outages** | Devices/hub go down mid-transaction | UPS on the hub, router and printer. Atomic DB transactions. Device IndexedDB outbox survives a reload. |
| **Hub hardware failure** | Branch loses its local server | Devices keep selling offline from their local cache. Nightly and continuous backups to HQ. Documented hub-replacement runbook (restore from HQ). |
| **Staff theft: unrecorded sales** (selling stock without ringing it up) | Stock loss | Strict stock sessions per shift/location, variance reports per attendant, wastage needs approval, kitchen only prepares from KDS tickets ("no ticket, no food/drink"). |
| **Staff theft: void/discount abuse** | Revenue loss | Approval rules, void-after-print requires a manager, all overrides audited, per-cashier exception reports. |
| **Over-pouring / dilution of spirits** | Hidden margin loss | Expected vs actual ml per bottle, theoretical serving yield, variance per shift. |
| **Fake M-Pesa confirmations** (doctored SMS) | Cash loss | Only Daraja callback/transaction status confirms a payment. A manually entered code stays *unverified* until matched. Duplicate code detection. |
| **Duplicate transactions from retries** | Inflated sales/stock deductions | Idempotency keys (UUID event IDs) everywhere. |
| **Concurrent offline devices** selling the same stock | Negative stock, wrong availability | Ledger-based stock (no lost updates), location allocation, reconciliation alerts. The four stock figures are clearly distinguished. |
| **Device clock wrong** | Wrong business day, fraud | Record device time, hub receive time and server time. Detect clock skew at sync and alert. |
| **Lost/stolen device with unsynced data** | Lost transactions | Sync frequently over the LAN (seconds). Per-device sequence gaps are detected. Remote revoke. |
| **Price changes not reaching offline devices** | Wrong prices charged | Each sale carries the price-list version used. Stale price alerts after sync. |
| **Tax non-compliance (eTIMS)** | Penalties | eTIMS module with an offline queue and a monitoring dashboard of unsubmitted invoices. |
| **Low computer literacy** | Errors, workarounds | Touch-first UI, PIN login, minimal steps, Swahili/English UI strings. |

---

## 6. Assumptions

1. Each branch has a reliable **local network** (Wi-Fi/LAN router on UPS), even when the internet is down.
2. Each branch can host a small on-site server (mini PC, ≈ KSh 40–80k) for the **branch hub**. If that is impossible, the system falls back to device-only offline mode (see Architecture §4.6).
3. Currency is **KES** only, with no multi-currency.
4. Timezone is **Africa/Nairobi**. All timestamps are stored in UTC.
5. A cashier works one shift at a time, on one or more devices in the same branch.
6. Products are defined centrally (organization catalogue), while prices, stock and active status can differ per branch.
7. Stock is valued at weighted average cost.
8. Chrome/Edge (Chromium) is the supported browser for POS devices.
9. Staff can be trained on PIN-based login and the POS in under an hour.
10. Interfaces ship in **English first**, with Swahili translation-ready (i18n built in).

---

## 7. Edge cases (the design must handle all of these)

### Sales and orders
- An item is added to an order *after* a partial payment. The balance is recalculated and the next receipt shows the full order history with previous payments.
- A customer pays more than the balance in cash, so **change** is calculated. If the M-Pesa amount is too high, record an overpayment and settle it as a credit or a refund.
- **Split bill**: one table becomes 3 receipts by item or by amount. **Merge**: two tables combine into one bill. **Transfer**: an order moves to another table or waiter.
- An order is opened on device A, items are added on device B, and it is paid on device C, possibly while offline. Order changes are line-level events, so they merge without overwrites (see sync rules).
- **Void after print** needs a manager. **Void after kitchen start** records the ingredients as wastage.
- **Refund** after shift close is posted to the *current* shift and never edits the closed one.
- **Happy hour** ends while the order is open. Price is fixed when the *line is added*, not at payment.
- An item price changes during an open order. Existing lines keep their price.
- A 100-line receipt prints on a thermal printer with no truncation, and pagination works on A4.
- Two cashiers take M-Pesa at once and the same customer pays twice. Duplicate detection runs on the M-Pesa receipt code, and the overpayment workflow handles the second payment.
- A business day crosses midnight. Sales at 01:00 belong to the previous business day.
- A customer walks out without paying. The bill is written off as a loss, needs approval, and the stock movement stays.

### Stock
- 1 crate = 24 bottles, but a 500 ml crate = 25 bottles. Conversions are **per product**, never global.
- Opening count ≠ previous closing count. This flags an *overnight discrepancy* (possible theft after close).
- A count is entered while sales continue. The count records a timestamp, and sales after that timestamp are excluded from the variance (cut-off logic), or the location is frozen during counting.
- A spirit bottle is opened mid-shift. One sealed bottle becomes 750 ml in the open pool.
- Partial bottle at close: estimated in tenths or weighed.
- A GRN quantity differs from the PO (short delivery, over delivery, damaged items).
- A supplier changes the cost, so WAC is recalculated. A supplier price increase raises an alert on margin.
- An expired batch is wasted with an expiry reason.
- A recipe changes mid-day. Sales use the recipe **version** that was active when the line was fired.
- An ingredient substitution (beef out, so goat used) needs authorization, and the substitution is recorded on the line.
- Stock is transferred bar → kitchen (e.g. wine for cooking) as an internal transfer, not a sale.

### Borrowing
- Club B dispatches 2 crates but Club A receives 1 crate + 23 bottles. The 1-bottle discrepancy is assigned to *transit loss* and must be approved.
- Club A returns a different product (Tusker Lager returned as Tusker Malt). This substitution needs approval from both sides.
- The borrower closes or deactivates with an outstanding balance. The open borrowing blocks branch deactivation.
- Both clubs are offline when the request is made. The request needs a connection to HQ (or between hubs) to reach the other club. Until then it is queued and marked **"not yet delivered to lender"**. Dispatch and receipt are recorded locally and reconciled later.

### Cash and shifts
- A cashier forgets to close the shift. The next shift opening is blocked on that device, and a manager force-closes the old shift with a reason.
- A shift is reopened after close. Only a manager can do this, it is audited, and corrections are posted as new adjusting entries.
- A cash expense is paid from the drawer, so it reduces expected cash.
- A cash drop to the safe mid-shift is recorded as an authorized withdrawal.

### Sync
- A device is offline for 3 days and then reconnects. Thousands of events are pushed in order and processed in batches with idempotency.
- Two devices both "close" the same order offline with different payments. Both payments are kept (money really changed hands). The order becomes overpaid and gets an alert.
- A product is deactivated at HQ while a device is offline and sells it. The sale is still accepted because it happened, and an alert is raised.
- A user's access is revoked while a device is offline. The revocation applies on next sync, and the user's offline actions after the revocation time are flagged.

---

## 8. Non-functional requirements

| Area | Target |
|---|---|
| POS responsiveness | Add item < 100 ms. Complete cash sale incl. receipt print < 2 s, **online or offline**. |
| Offline endurance | A device works ≥ 7 days without reaching the hub/HQ. The hub works indefinitely without internet. |
| Sync latency | Device → hub < 5 s on the LAN. Hub → HQ < 1 min when internet is up. |
| Data integrity | Zero lost or duplicated transactions. Every stock change has a ledger line. |
| Availability | Branch operations do not depend on HQ or internet availability. |
| Scale | 50 branches, 500 devices, 5 M order lines/year with no redesign. |
| Security | OWASP ASVS L2 practices. Argon2 password hashing. TLS everywhere off-device. |
| Auditability | Every sensitive action records who/what/when/device/before/after/reason. |
| Backups | Hub: continuous WAL archive to HQ plus nightly dump. HQ: PITR with 30-day retention. RPO ≤ 15 min, RTO ≤ 4 h. |
| Usability | A new cashier completes a sale unaided after a 15-min demo. Touch targets ≥ 48 px. |

---

## 9. Proposed delivery scope (phased)

| Release | Scope |
|---|---|
| **MVP (R1)** | Org/branch/department/locations, users/roles/permissions, PIN login, products/units/conversions, POS (bar and restaurant), orders/tabs, payments (cash, M-Pesa STK + manual/C2B, card manual), receipts (thermal + PDF), shifts, stock movements, GRN (without PO), wastage, opening/closing stock sessions, recipes/BOM, offline PWA + branch hub + sync, audit log, core reports (daily sales, shift, stock movement, variance). |
| **R2** | Purchase orders, supplier invoices/payments/balances, inter-branch borrowing and transfers, HQ consolidation dashboard, expenses with approvals, KDS, table management, eTIMS integration, Excel/PDF exports for all reports. |
| **R3** | Customer credit accounts, promotions/happy hour, loyalty, batch/expiry tracking, barcode label printing, stock-take scheduling, WhatsApp/email receipts and notifications. |
| **R4** | Reservations, attendance, commissions, supplier price comparison, advanced analytics. |

> eTIMS may need to move into the MVP if the business is already VAT-registered and must issue compliant receipts from day one (see Q1).
