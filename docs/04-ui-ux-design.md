# Phase 4 — UI/UX Design

Status: Draft for review · Date: 2026-12-01

> The brief was cut off partway through Phase 4 (after "Design stock reconciliation"). This document covers the screens it listed: dashboard, POS, inventory, cashier and stock reconciliation. It also covers the supporting screens those flows depend on (payment, KDS, sync status, transfers).

---

## 1. Design principles

1. **Speed over decoration on the POS.** A common sale (beer + cash) takes **3 taps**: product → Pay → Cash exact. Nothing modal sits in the happy path.
2. **Touch-first.** Minimum 48×48 px targets, 64 px for POS product tiles, 8 px spacing. Everything works with a finger, a scanner or a keyboard.
3. **The connection state is always visible.** The online/offline and sync status appears on every screen, in the same place, and never only as colour.
4. **Honest numbers.** Stock is shown with its source and age ("≈ 23 · 21:04 · 3 pending"). Unconfirmed M-Pesa never looks paid.
5. **Permission-aware UI.** Actions the user cannot perform alone are shown with a lock icon and lead to *manager approval*, not to a hidden button.
6. **Role-based home screens.** Every role lands on its own working screen. Nobody hunts through menus.
7. **Light and dark themes.** Dark is the default on POS/KDS (dim bar lighting, less glare). Light is the default for back-office. Contrast is WCAG AA in both.
8. **Bilingual-ready.** English/Swahili strings, no text baked into images, and KES formatting `KSh 1,250.00`.

### Colour semantics (both themes)

| Meaning | Token | Use |
|---|---|---|
| Success / paid / in stock | `--ok` (green) | Paid badges, healthy stock |
| Warning / low stock / pending | `--warn` (amber) | Low stock, pending M-Pesa, pending sync |
| Danger / out of stock / variance | `--bad` (red) | Out of stock, shortage, failed sync |
| Info / offline | `--info` (blue-grey) | Offline mode banner, informational alerts |

Colour always has an icon and text alongside it.

---

## 2. Navigation map by role

| Role | Lands on | Main navigation |
|---|---|---|
| Cashier | POS | POS · Open tabs · My shift · My sales |
| Waiter | Tables | Tables · My orders · POS (order entry only) |
| Bar attendant | POS (Bar) | POS · Bar stock · Wastage · Counts |
| Kitchen staff | KDS | KDS only |
| Storekeeper | Inventory | Inventory · Receive (GRN) · Issue/Transfer · Counts · Wastage · Borrowing |
| Manager | Dashboard | Dashboard · Approvals · Sales · Inventory · Purchasing · Cash · Expenses · Staff · Reports |
| Accountant | Finance | Reports · Expenses · Supplier balances · Reconciliation · Shifts |
| Super admin | Admin | Everything + Branches · Users/roles · Devices · Settings · Integrations |

**Persistent top bar (all screens):**

```
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ ☰  TAIFA · Club A · Bar      Business day: Mon 1 Dec        ● Online  ⟳ Synced 21:14 │
│                                                    🔔 3      Jane W. (Cashier) ▾  🔒   │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

**Connection and sync indicator states:**

| Indicator | Meaning |
|---|---|
| `● Online · ⟳ Synced 21:14` | Hub and HQ reachable. Nothing pending. |
| `● Online · ⟳ 12 pending` | Uploading now. |
| `◐ No internet · Hub OK` | LAN works. HQ, M-Pesa STK and eTIMS are queued. **Sales are unaffected.** |
| `○ Offline (device only) · 48 pending` | Hub unreachable. Selling locally. A banner explains the limits (no shared tabs/KDS). |
| `⚠ Sync issues (2)` | Rejected events or alerts. Tap to open the Sync screen. |

---

## 3. Management dashboard

```
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│ Dashboard        Branch: [All branches ▾]  Dept: [All ▾]  Period: [Today ▾] [Compare: LW]│
├────────────────┬────────────────┬────────────────┬────────────────┬──────────────────────┤
│ SALES TODAY    │ BAR            │ RESTAURANT     │ EXPENSES       │ EST. GROSS PROFIT    │
│ KSh 184,350    │ KSh 132,100    │ KSh 52,250     │ KSh 21,400     │ KSh 71,900  (39%)    │
│ ▲ 12% vs LW    │ ▲ 18%          │ ▼ 3%           │ 4 pending appr.│ Net op. ≈ KSh 50,500 │
├────────────────┴────────────────┴────────────────┴────────────────┴──────────────────────┤
│ Sales by hour (today vs last week)                         │ Payment methods              │
│  ▁▁▂▃▅▇██▇▅▃  (bar chart, 10:00 → 04:00 business day)     │ Cash      42%  KSh 77,400    │
│                                                            │ M-Pesa    51%  KSh 94,000    │
│                                                            │   └ 3 unverified KSh 2,450 ⚠ │
│                                                            │ Card       7%  KSh 12,950    │
├────────────────────────────────────┬───────────────────────┴──────────────────────────────┤
│ Best sellers (qty / revenue)       │ ATTENTION NEEDED                                     │
│ 1 Tusker Lager 500ml  214  42,800  │ 🔴 5 products out of stock (Bar Counter 1)           │
│ 2 Guinness 500ml      120  31,200  │ 🟠 Stock variance Club A Sat: −KSh 3,850 (Gin −420ml)│
│ 3 Beef plate           48  28,800  │ 🟠 2 shifts awaiting review (cash diff −KSh 600)     │
│ 4 Gilbey's tot         96  14,400  │ 🟠 Club B owes Club A: 2 crates Tusker (6 days)      │
│ 5 Chips masala         40   8,000  │ 🔵 Hub Club B last seen 3 h ago                      │
├────────────────────────────────────┼──────────────────────────────────────────────────────┤
│ Cashier performance (today)        │ Stock                                                │
│ Jane W.   KSh 98,200  0 voids  +0  │ Stock value (WAC)       KSh 1,284,000                │
│ Peter K.  KSh 86,150  3 voids −600 │ Low stock items           17  → [Reorder list]       │
│                                    │ Wastage this week       KSh 6,920                    │
│                                    │ Slow movers (30 days)     11  → [View]               │
└────────────────────────────────────┴──────────────────────────────────────────────────────┘
```

- Every tile drills down into its report with the same filters applied.
- **Revenue, profit, cash and stock value are labelled separately** and never mixed in one figure. "Est." marks figures that depend on WAC/recipe costs.
- On a tablet the layout collapses to 2 columns, and on a phone to 1, with KPIs as a horizontal scroll strip.

---

## 4. POS terminal

### 4.1 Main sale screen (tablet landscape / desktop)

```
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│ TAIFA · Bar Counter 1      ◐ No internet · Hub OK      Shift #12 Jane W.   🔒 Lock        │
├──────────────────────────────────────────────────────────┬───────────────────────────────┤
│ 🔍 Search or scan…                     [Happy hour ON 🕔] │ ORDER TA-P03-004571   #47     │
├──────────────────────────────────────────────────────────┤ [Walk-in ▾] [Table 7 ▾] [👤+] │
│ [Favourites][Beers][Spirits][Wines][Soft][Water][Food]…  ├───────────────────────────────┤
├──────────────────────────────────────────────────────────┤ 2 × Tusker 500ml      700.00  │
│ ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐      │     @350 (HH −50)              │
│ │ TUSKER   │ │ GUINNESS │ │ WHITE CAP│ │ PILSNER  │      │ 1 × Gilbey's double   300.00  │
│ │ 500ml    │ │ 500ml    │ │ 500ml    │ │ 500ml    │      │ 1 × Beef plate        600.00  │
│ │ KSh 350  │ │ KSh 400  │ │ KSh 350  │ │ KSh 330  │      │     ↳ Kitchen: preparing ⏱ 6m │
│ │ ● ≈ 86   │ │ ● ≈ 41   │ │ ◐ ≈ 6    │ │ ○ 0      │      │ 1 × Soda 300ml         80.00  │
│ └──────────┘ └──────────┘ └──────────┘ └──────────┘      │                               │
│ ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐      │                               │
│ │ GILBEY'S │ │ KENYA    │ │ CHROME   │ │ SODA     │      │                               │
│ │ Single   │ │ CANE tot │ │ VODKA tot│ │ 300ml    │      ├───────────────────────────────┤
│ │ Double ▸ │ │ KSh 120  │ │ KSh 100  │ │ KSh 80   │      │ Subtotal            1,680.00  │
│ │ Bottle ▸ │ │ ● ≈ 2.3b │ │ ● ≈ 4.1b │ │ ● ≈ 120  │      │ Discount               −0.00  │
│ └──────────┘ └──────────┘ └──────────┘ └──────────┘      │ VAT (incl. 16%)        231.72  │
│                                                          │ TOTAL           KSh 1,680.00  │
│                                                          │ Paid                    0.00  │
│                                                          ├───────────────────────────────┤
│                                                          │ [Hold] [Note] [Disc 🔒] [⋯]   │
│                                                          │ [ Send to kitchen ]           │
│                                                          │ [        PAY  1,680        ]  │
└──────────────────────────────────────────────────────────┴───────────────────────────────┘
```

**Interactions**
- **Tap a tile** adds 1 of the default serving. **Long-press, or tap ▸ on a multi-serving tile,** opens Single / Double / Bottle.
- **Tap a cart line** opens a line panel with − / + qty, Note, Void (🔒 if already sent/printed), Discount (🔒 above limit) and Comp (🔒).
- **Scanning a barcode** adds the item directly from any screen. The scanner works as a keyboard wedge, and the app detects a fast keystroke burst followed by Enter.
- **Search** is local (IndexedDB), instant and typo-tolerant. It matches name, SKU and barcode.
- **Stock badges:** ● healthy, ◐ low, ○ out. The number is "≈" with a tooltip showing *server-confirmed 92 @ 21:04 − 6 pending on this device*. Tapping an out-of-stock tile shows a warning: *Sell anyway? (stock may be stale)*. If the product is set to hard-block, it needs manager approval.
- **Lines already sent to the kitchen or printed are locked.** Changing them creates a new correction event and needs approval.
- **Hold** parks the order, which appears in Open tabs. **Resume** reopens it from Open tabs.

### 4.2 Open tabs / tables

```
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│ Open orders (14)   [All][Tables][Bar counter][Takeaway][Mine]     🔍 table / name / #     │
├────────────┬────────────┬────────────┬────────────┬────────────┬────────────┬────────────┤
│ T1 🟢 free │ T2 🟠 2,450│ T3 🔵 900  │ T4 🟢 free │ T5 🟠 5,700│ T6 🟢 free │ T7 🟣 1,680│
│            │ Peter · 1h │ paid part. │            │ 🍳 ready!  │            │ Jane · 12m │
├────────────┴────────────┴────────────┴────────────┴────────────┴────────────┴────────────┤
│ Counter tabs:  #41 "Mike" 1,200 · #44 "Blue shirt" 650 · #46 walk-in 350 (held)          │
└──────────────────────────────────────────────────────────────────────────────────────────┘
 🟠 open & unpaid   🔵 partially paid   🟣 mine/selected   "🍳 ready" = food waiting to be served
 Actions on a table: Open · Add items · Print bill · Split · Merge · Move table · Transfer waiter
```

### 4.3 Payment panel

```
┌───────────────────────────────────────────────────────────────┐
│ Pay order #47 — Total KSh 1,680.00                            │
├───────────────────────────────────────────────────────────────┤
│ [  CASH  ] [ M-PESA ] [  CARD  ] [  BANK  ] [ CREDIT 🔒 ]     │
├───────────────────────────────────────────────────────────────┤
│ CASH                       Amount tendered                    │
│  Quick: [Exact 1,680] [2,000] [2,500] [5,000]                 │
│  ┌─────────────────────────┐   7  8  9                        │
│  │ 2,000.00                │   4  5  6                        │
│  └─────────────────────────┘   1  2  3                        │
│  Change: KSh 320.00            00 0  ⌫                        │
├───────────────────────────────────────────────────────────────┤
│ Payments on this order                                        │
│   M-Pesa  1,000.00   ✅ confirmed  RKL7X2…                    │
│   Cash      680.00   (this payment)                           │
│ Balance after this payment: 0.00                              │
├───────────────────────────────────────────────────────────────┤
│ Receipt: [● 80mm print] [○ No print] [○ WhatsApp] [○ A4/PDF]  │
│                 [ Cancel ]        [ CONFIRM PAYMENT ]         │
└───────────────────────────────────────────────────────────────┘
```

**M-Pesa tab**
- **STK Push:** enter the phone number, the amount defaults to the balance → *Send request*. A live status row shows ⏳ *Waiting for customer PIN… 0:23*, then ✅ *Confirmed RKL7X2ABC* or ❌ *Failed/cancelled*. The cashier can move on to other orders while waiting, and a toast reports the result.
- **Paid to till:** the cashier picks from the *Unmatched payments* list (amount, time, last 3 digits of the phone), or types the M-Pesa code. If it can't be verified yet it shows ⚠ **Unverified**, and the order shows "Pending verification" instead of "Paid".
- **When there is no internet,** STK is disabled with the explanation "No internet: ask the customer to pay to Till 123456 and enter the code".

**Split and partial payments** use the same panel. The amount field defaults to the remaining balance and can be changed. *Split by item* opens a two-column picker that moves lines into a new bill.

### 4.4 Receipt (80 mm), with no fixed line limit

```
        TAIFA BAR & RESTAURANT
          Club A — Kasarani
     PIN P05xxxxxxxx · Tel 07xx xxx xxx
----------------------------------------
Receipt : TA-P03-004571-R1
Order   : #47  Table 7      Walk-in
Date    : 01/12/2026 21:16
Cashier : Jane W.     Waiter: Peter K.
----------------------------------------
Item                  Qty   Price  Total
Tusker Lager 500ml      2  350.00 700.00
  Happy hour (−50.00 ea)
Gilbey's Gin double     1  300.00 300.00
Beef plate              1  600.00 600.00
Soda 300ml              1   80.00  80.00
   … (as many lines as the order has)
----------------------------------------
Subtotal                        1,680.00
Discount                            0.00
VAT 16% (incl.)                   231.72
TOTAL                     KSh   1,680.00
----------------------------------------
M-Pesa RKL7X2ABC                1,000.00
Cash                            2,000.00
Change                            320.00
Balance due                         0.00
----------------------------------------
eTIMS CU: KRACU0100000xxx  Inv: 00012345
        [QR code]
     Asante! Karibu tena.
   *** Offline ref — fiscal pending *** (only shown when applicable)
```

### 4.5 Manager approval dialog (reused everywhere)

```
┌──────────────────────────────────────────────┐
│ 🔒 Manager approval required                 │
│ Action: Void "Beef plate" (sent to kitchen)  │
│ Effect: −600.00 · ingredients → wastage      │
│ Reason: [Customer changed mind        ▾]     │
│ Note:   [__________________________________] │
│ Manager: [Grace M. ▾]   PIN: [● ● ● ●]        │
│          [ Cancel ]        [ Approve ]        │
└──────────────────────────────────────────────┘
```

Approval works offline. The record carries both the cashier and the approving manager.

---

## 5. Cashier screens

### 5.1 Open shift

```
┌────────────────────────────────────────────┐
│ Open shift — Jane W. · Device P03          │
│ Business day: Mon 1 Dec 2026               │
│ Opening float (count by denomination):     │
│   1000 × [ 2] =  2,000                     │
│    500 × [ 4] =  2,000                     │
│    200 × [ 5] =  1,000                     │
│    100 × [10] =  1,000                     │
│     50 × [10] =    500                     │
│  Coins       [ 500.00 ]                    │
│  Total float:              KSh 7,000.00    │
│  Handed over by: [Grace M. ▾] (optional)   │
│            [ OPEN SHIFT ]                  │
└────────────────────────────────────────────┘
```

If the cashier already has an open shift on another device, the screen says so and offers to *Continue that shift here* (the same shift spans devices). A shift left unclosed from a previous day blocks opening a new one and shows "Ask a manager to close shift #11".

### 5.2 Mid-shift actions

`My shift` panel: *Cash drop to safe* · *Pay expense from drawer* (category, amount, photo of receipt) · *Pay in* · *X-report (interim)*. Each records a cash movement, and amounts above the limit need approval.

### 5.3 Close shift

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ Close shift #12 — Jane W.          Opened 16:02 · Now 02:41 (10h 39m)         │
├──────────────────────────────────────────────────────────────────────────────┤
│ STEP 1 · Blind cash count  (expected amount hidden until count is submitted)  │
│   1000 × [ 61]   500 × [ 23]   200 × [ 14]   100 × [ 30]   50 × [ 12]  …      │
│   Counted cash:                                              KSh 82,850.00    │
├──────────────────────────────────────────────────────────────────────────────┤
│ STEP 2 · Reconciliation                                                       │
│   Opening float                                     7,000.00                  │
│ + Cash sales                                       77,400.00                  │
│ + Other cash received (tab/credit repayments)       1,200.00                  │
│ − Cash refunds                                       (350.00)                 │
│ − Cash expenses (2)                                 (1,800.00)                │
│ − Withdrawals / safe drops (1)                        (0.00)                  │
│ = EXPECTED CASH                                    83,450.00                  │
│   COUNTED CASH                                     82,850.00                  │
│   DIFFERENCE                                ▼ KSh −600.00  SHORT 🔴           │
│                                                                              │
│   Non-cash (for information):                                                │
│   M-Pesa confirmed 94,000 · ⚠ Unverified 2,450 (3) · Card 12,950 (PDQ ref ✓) │
│   Open orders: 0 ✓   Voids: 1 (approved)   Discounts: KSh 400                 │
├──────────────────────────────────────────────────────────────────────────────┤
│ STEP 3 · Explanation (required when difference ≠ 0)                           │
│   [Gave change twice to table 5 — customer left                         ]     │
│                                          [ Print Z-report ] [ SUBMIT CLOSE ]  │
└──────────────────────────────────────────────────────────────────────────────┘
```

- A **blind count** comes first: the cashier counts before seeing the expected figure. This is a standard anti-fraud measure.
- The shift cannot close while orders that the cashier owns are still open. The cashier can transfer them to another cashier or to credit, with approval.
- After submission the shift is *closed pending review*. The manager's **Shift review** screen shows the same breakdown and offers *Approve / Return to cashier / Approve with note*. The cashier can no longer edit it, and other cashiers can never see or edit it.

---

## 6. Inventory screens

### 6.1 Stock overview

```
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│ Inventory   Location: [Bar Counter 1 ▾]  Category: [All ▾]  [☐ Low only] 🔍          [⋯] │
├──────────────────────┬──────────┬───────────────┬──────────┬──────────┬────────┬─────────┤
│ Product              │ Unit     │ On hand       │ Min/Max  │ Status   │ WAC    │ Value   │
├──────────────────────┼──────────┼───────────────┼──────────┼──────────┼────────┼─────────┤
│ Tusker Lager 500ml   │ crate/24 │ 13 cr 0 btl   │ 5 / 30 cr│ ● OK     │ 230.00 │ 71,760  │
│ Guinness 500ml       │ crate/24 │ 1 cr 17 btl   │ 3 / 20 cr│ ◐ Low    │ 270.00 │ 11,070  │
│ Gilbey's Gin 750ml   │ btl/ml   │ 6 btl + 330ml │ 4 / 24   │ ● OK     │ 1.60/ml│  7,728  │
│ Pilsner 500ml        │ crate/24 │ 0             │ 3 / 20 cr│ ○ Out    │ 215.00 │      0  │
│ Beef (kitchen)       │ kg/g     │ 12.4 kg       │ 10 / 40kg│ ● OK     │ 0.65/g │  8,060  │
├──────────────────────┴──────────┴───────────────┴──────────┴──────────┴────────┴─────────┤
│ Quick actions: [Receive goods] [Issue/Transfer] [Record wastage] [Start count] [Borrow]  │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

Clicking a product opens a **stock card**: the movement ledger with running balance, filterable by date and type. Every line links to its source document (order, GRN, wastage, transfer). This screen answers "where did my stock go?".

### 6.2 Product form: packaging, servings and pricing

```
┌ Product: Gilbey's Gin 750ml ───────────────────────────────────────────────────────┐
│ General   [Name] [SKU] [Category: Spirits ▾] [Dept: Bar] [Tax: VAT 16% ▾] [Image] │
│ Stock     Base unit: [ml ▾]   Track stock ☑   Min [3000 ml] Max [18000 ml]        │
│ Packaging  ┌──────────┬────────────┬──────────┬──────────┬───────────┐            │
│            │ Unit     │ = base qty │ Purchase │ Count    │ Barcode   │            │
│            │ bottle   │ 750 ml     │ ☑        │ ☑        │ 6161…     │            │
│            │ carton   │ 9000 ml    │ ☑ (12btl)│ ☐        │           │  [+ add]   │
│ Servings   ┌──────────┬────────────┬───────────┬─────────────────┐                │
│ (sold as)  │ Single   │ 30 ml      │ KSh 150   │ yield 25 / btl  │                │
│            │ Double   │ 60 ml      │ KSh 300   │ cost 96 · GP 68%│                │
│            │ Bottle   │ 750 ml     │ KSh 2,800 │ cost 1,200 · 57%│  [+ add]   │
│ Suppliers  KBL (last cost 1,180 / btl) · Jumbo Wines (1,210)                       │
│                                    [Cancel]  [Save]   (price change → approval 🔒) │
└────────────────────────────────────────────────────────────────────────────────────┘
```

### 6.3 Receive goods (GRN)

A two-step screen. Step 1: pick the supplier and optionally a PO, which pre-fills lines with the ordered qty. Step 2: the line grid has *Ordered | Received (in packs + loose) | Unit cost | Batch/Expiry | Note*. Lines that differ from the PO are highlighted amber. Posting shows the summary (stock increase, new WAC, value) before confirming.

### 6.4 Wastage entry

A fast form: product search → qty (in any unit) → **reason chips** (Spilled · Broken · Expired · Damaged · Kitchen waste · Complimentary · Staff meal) → optional photo → submit. Entries above the configured value go to the approval queue, and the list shows status badges.

---

## 7. Stock reconciliation (opening and closing counts)

### 7.1 Count entry (tablet-friendly, works offline)

```
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│ CLOSING COUNT · Bar Counter 1 · Mon 1 Dec · Counter: Peter K.   Cut-off: 02:45 (frozen ✓) │
│ Progress ███████████░░░░ 31 / 44 counted          [Show: ☐ uncounted only] 🔍            │
├──────────────────────────────────────────────────────────────────────────────────────────┤
│ Tusker Lager 500ml          crates [ 12 ]   bottles [ 20 ]          = 308 btl   ✓        │
│ Guinness 500ml              crates [  1 ]   bottles [ 15 ]          =  39 btl   ✓        │
│ Gilbey's Gin 750ml          sealed [  6 ]   open: [▁▂▃▄▅▆▇█] 0.3    = 4,725 ml  ✓        │
│ Kenya Cane 750ml            sealed [ __ ]   open: [          ]                  ○        │
│ …                                                                                        │
├──────────────────────────────────────────────────────────────────────────────────────────┤
│ Expected quantities are hidden during counting (blind count).   [Save draft] [SUBMIT]    │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

- **Blind count.** Counters never see the expected quantity, which prevents "counting to the number".
- **Cut-off/freeze.** Starting a count records the cut-off time. Either sales from this location are paused until submit (recommended for closing), or sales after the cut-off are excluded from the expected figure (spot counts).
- The open-bottle **slider** records tenths of a bottle, or an exact weight in grams when a scale is set up (ml computed from the empty and full bottle weights).
- An opening count is compared against the **previous closing count**. Any differences appear on review as "overnight discrepancy".

### 7.2 Variance review (manager)

```
┌──────────────────────────────────────────────────────────────────────────────────────────────┐
│ Variance review · Bar Counter 1 · Mon 1 Dec          Submitted by Peter K. 02:58             │
│ Total variance: −KSh 968  (shortage −1,088 · excess +120)            [Export] [Print]        │
├────────────────────┬─────────┬──────┬──────┬───────┬──────┬────────┬──────────┬────────┬──────┤
│ Product            │ Opening │ +In  │ −Sold│ −Waste│ Exp. │ Actual │ Variance │ Value  │ Expl.│
├────────────────────┼─────────┼──────┼──────┼───────┼──────┼────────┼──────────┼────────┼──────┤
│ Tusker 500ml (btl) │   240   │ +120 │  −48 │    0  │  312 │  308   │ 🔴 −4    │  −920  │ [✎] │
│ Gilbey's (ml)      │  5,250  │  +0  │ −390 │  −30  │4,830 │ 4,725  │ 🔴 −105  │  −168  │ [✎] │
│                    │         │      │      │       │      │        │ ≈3.5 tots│        │      │
│ Soda 300ml (btl)   │    96   │ +48  │  −60 │    0  │   84 │   87   │ 🟢 +3    │  +120  │ [✎] │
│ Guinness (btl)     │    60   │   0  │  −21 │    0  │   39 │   39   │  0       │     0  │      │
├────────────────────┴─────────┴──────┴──────┴───────┴──────┴────────┴──────────┴────────┴──────┤
│ "+In" = received + transfers in + borrowed in + returns.  Click any number → contributing movements │
│ Variance explanation (per line): [reason ▾: Breakage not recorded / Over-pour / Miscount / Theft / Unknown] │
│                                                                                                │
│ [ Request recount of selected ]   [ Reject ]   [ APPROVE & POST ADJUSTMENTS 🔒 ]                │
└────────────────────────────────────────────────────────────────────────────────────────────────┘
```

- Expected = Opening + In − Sold − Waste − Out, computed from the ledger. **Every number drills down** to its movements.
- Lines above a configured threshold (qty or KSh) **require an explanation** before approval.
- *Approve* posts one `adjustment` movement per variance line and links it to the session. On-hand stock is never overwritten silently.
- The approved closing count becomes the reference for the next opening count.

---

## 8. Kitchen display (KDS)

```
┌───────────────────────────────────────────────────────────────────────────────────────┐
│ KITCHEN · Grill station        ● Hub OK          New 3 · Preparing 4 · Ready 2  21:22 │
├────────────────────┬────────────────────┬────────────────────┬────────────────────────┤
│ #47 T7  ⏱ 06:12    │ #49 Takeaway ⏱ 02:40│ #50 T2 ⏱ 00:45 NEW│ #44 T5 ✅ READY 1:10    │
│ Peter              │ Counter            │ Mary               │                        │
│ 1 Beef plate       │ 2 Chips masala     │ 1 Fish (whole)     │ 2 Beef plate           │
│   no chilli        │ 1 Quarter chicken  │   ⚠ sub: tilapia→  │ 1 Kachumbari           │
│ 1 Kachumbari       │                    │     nile perch ✓mgr│                        │
│ [ READY ]          │ [ READY ]          │ [ START ]          │ [ SERVED ]             │
└────────────────────┴────────────────────┴────────────────────┴────────────────────────┘
```

Tickets older than the target time turn amber, then red. Bump bar and keyboard shortcuts are supported, as is a kitchen-printer-only mode when there is no screen.

---

## 9. Inter-branch borrowing screen

```
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ Borrowing & lending                [ + Request stock ]   Tabs: [We owe][Owed to us][All]│
├──────────┬───────────┬────────────────────┬────────┬──────────┬────────────┬──────────┤
│ Ref      │ With      │ Items              │ Outst. │ Status   │ Age        │ Action   │
├──────────┼───────────┼────────────────────┼────────┼──────────┼────────────┼──────────┤
│ IB-0042  │ ← Club B  │ Tusker 500ml 2 cr  │ 2 cr   │ Received │ 6 days ⚠   │ [Return] │
│ IB-0045  │ → Club C  │ Guinness 1 cr      │ 1 cr   │ Dispatched│ 2 h       │ [Track]  │
│ IB-0046  │ ← Club B  │ Gilbey's 6 btl     │ —      │ Requested│ ⏳ queued (no internet) │
└──────────┴───────────┴────────────────────┴────────┴──────────┴────────────┴──────────┘
```

The detail view shows a status timeline (Requested → Approved → Dispatched → Received → Returned → Settled) with who did each step and when. It also shows quantities per stage and any discrepancies awaiting approval.

---

## 10. Sync status screen

```
┌──────────────────────────────────────────────────────────────────────┐
│ Sync status · Device P03                                             │
│ Hub: ● connected (hub.taifa.local)   HQ via hub: ◐ no internet 47m    │
│ Last successful sync: 21:14:07   Pending on this device: 0            │
│ Pending at hub → HQ: 312 events (oldest 47 min)                       │
│ M-Pesa awaiting confirmation: 2   eTIMS invoices queued: 58           │
│ Issues (2):                                                          │
│  ⚠ Stale price: Guinness sold at 380 (price v56); current 400 (v57)  │
│  ⚠ Negative stock: Pilsner 500ml at Bar Counter 1 (−3)               │
│                              [ Sync now ]  [ Export diagnostics ]    │
└──────────────────────────────────────────────────────────────────────┘
```

---

## 11. Responsive and hardware notes

| Device | Layout |
|---|---|
| Desktop cashier PC (≥1280 px) | POS: product grid + cart side by side, keyboard shortcuts (F2 search, F8 pay, F9 hold). |
| Tablet landscape (≥1024 px) | Same as desktop, larger tiles. |
| Tablet portrait / large phone (waiter) | Cart becomes a bottom sheet and categories become a horizontal scroller. Waiter mode hides payment unless permitted. |
| KDS (TV or tablet) | Full-screen card columns, high contrast, no top menu. |

Scanners work as a keyboard wedge (USB/Bluetooth HID). Thermal printing goes through the hub print agent, with a browser print fallback. The cash drawer opens through the printer kick on cash payments only.
