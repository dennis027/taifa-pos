# Phase 2 — Architecture

Status: Draft for review · Date: 2026-12-01

> **Target design only, not the current release.** This document describes the planned two-tier hub/HQ system and future services. The implemented release currently supports one API/branch hub and device↔API sync only; HQ relay, branch consolidation, Redis/Celery jobs, KDS, eTIMS and inter-branch workflows are not implemented. See the repository README's “Not built yet” list for the current boundary.

---

## 1. Key architectural decision: "Branch Hub + Cloud HQ"

The brief says the system must never depend on the internet. A plain *PWA + cloud backend* design meets that only partly. Each tablet would hold its own private copy of stock and orders, and the tablets could not see each other's orders while the internet is down. In a bar that happens several times a week, and waiters, cashiers and the kitchen would stop sharing tables, tabs and KDS tickets.

**Recommendation:** run a small **branch hub** server on the LAN in each club, and keep the **HQ** server in the cloud.

```mermaid
flowchart LR
  subgraph Branch_A["Club A (LAN — works without internet)"]
    POS1[POS tablet<br/>PWA + IndexedDB]
    POS2[Cashier PC<br/>PWA + IndexedDB]
    KDS[Kitchen display<br/>PWA]
    HUB[(Branch Hub<br/>Django + PostgreSQL<br/>+ Redis + Celery<br/>+ Print agent)]
    PRN[ESC/POS printers]
    POS1 <-->|sync over LAN| HUB
    POS2 <-->|sync over LAN| HUB
    KDS <-->|WebSocket| HUB
    HUB --> PRN
  end
  subgraph Branch_B["Club B (LAN)"]
    HUBB[(Branch Hub)]
  end
  subgraph Cloud["HQ (cloud)"]
    HQ[(HQ API<br/>Django + PostgreSQL)]
    MP[M-Pesa Daraja<br/>callbacks]
    ET[KRA eTIMS]
    MGMT[Management<br/>dashboard]
  end
  HUB <-->|store-and-forward sync<br/>when internet available| HQ
  HUBB <-->|sync| HQ
  MP --> HQ
  HQ <--> ET
  MGMT --> HQ
```

| Layer | Works without internet? | Role |
|---|---|---|
| **Device (PWA)** | Yes, even without the hub | UI, local cache of catalogue/prices/users, **outbox** of events not yet acknowledged. Can sell alone for days. |
| **Branch hub** | Yes | Branch's operational source of truth. All devices share orders, tables, KDS, stock and shifts in real time over the LAN. Prints. Generates reports locally. |
| **HQ** | — | Consolidation across branches, master data (catalogue, users, price lists), inter-branch borrowing, M-Pesa callbacks, eTIMS gateway, management dashboards, backups. |

**Why not cloud-only + PWA:** multi-device sharing would break during outages, and offline stock conflicts would grow from per-branch to per-device. Printing and KDS would also have to work without a server. The hub removes most of these problems.

**Why not hub-only (no cloud):** it gives no consolidated multi-branch view, no off-site backup and no public HTTPS endpoint for M-Pesa callbacks, and borrowing between branches becomes awkward.

**Cost of this choice:** each branch needs one mini PC plus a UPS, and the deployment becomes two-tier. We limit the complexity by running **one Django codebase in two modes** (`SITE_ROLE=hub|hq`) and using **one sync protocol for both hops** (device↔hub and hub↔HQ).

**Fallback:** if a branch cannot host a hub, its devices sync straight to HQ. Every offline guarantee still holds because the device layer is fully offline-capable. Real-time sharing between devices then needs the internet.

---

## 2. Final technology stack

| Concern | Choice | Rationale |
|---|---|---|
| Backend language/framework | **Python 3.12, Django 5.2 LTS, Django REST Framework 3.16** | As requested. LTS support to 2028, mature ORM, admin and auth. |
| API schema | **drf-spectacular** (OpenAPI 3) | Typed client generation for the frontend. |
| Realtime (KDS, order updates on LAN) | **Django Channels 4** + Redis channel layer | WebSocket push from the hub to KDS/POS. |
| Main database | **PostgreSQL 17** (hub and HQ) | Strong transactions, row-level locking, partial indexes, JSONB for event payloads. |
| Background jobs | **Celery 5.5 + Redis 7** | Sync to HQ, M-Pesa status polling, eTIMS submission, report generation, backups. `celery-beat` for schedules. |
| Frontend | **React 19 + TypeScript + Vite** | The offline ecosystem (Dexie, Workbox) is mature, there is a large hiring pool, and it renders quickly on low-end tablets. Angular would also work. React has the edge for offline libraries. |
| PWA | **vite-plugin-pwa (Workbox)** | App shell precache, versioned updates, Background Sync where supported. |
| Local database | **IndexedDB via Dexie 4** | Indexed queries, transactions, live queries for reactive UI. |
| Client state | TanStack Query (server cache) + Zustand (UI/cart state) | Clear split between local DB state and ephemeral UI state. |
| UI kit | Tailwind CSS + Radix-based components (shadcn/ui) | Accessible primitives, dark/light theming, touch-friendly sizing. |
| Charts | Apache ECharts | Fast and handles dashboards with many series. |
| i18n | i18next | English + Swahili. |
| PDF | WeasyPrint (server), browser print (client) | HTML/CSS → PDF for A4 invoices and reports. |
| Excel/CSV | openpyxl / csv | Report exports. |
| Printing | **Print agent** on the hub (Python, `python-escpos`) | Raw ESC/POS to network/USB printers: thermal 58/80 mm, kitchen printers, cash-drawer kick. Browser `window.print()` is the fallback when the hub is down. |
| Auth | Django auth + **Argon2** hashing, JWT (SimpleJWT) for devices, PIN quick-login | See §7. |
| Containers | **Docker + Docker Compose** | Same images on hub and HQ. `compose.dev.yml`, `compose.hub.yml`, `compose.hq.yml`. |
| Reverse proxy | **Nginx** (TLS, static, WebSocket upgrade) | Also on the hub (self-signed/internal CA for LAN HTTPS, since PWAs need a secure context). |
| Observability | Sentry (errors), Prometheus + Grafana (HQ), structured JSON logs | Hub health is reported to HQ via heartbeat. |
| CI | GitHub Actions: lint (ruff, eslint), type-check (mypy, tsc), tests (pytest, vitest, Playwright) | |

> **Note on HTTPS on the LAN.** Service workers need a secure context. The hub serves `https://hub.taifa.local` using a certificate from an internal CA installed on each device during device registration. Alternatively, use a real subdomain certificate (DNS-01) that resolves to the hub's LAN IP. This is a known deployment step and is documented in the runbook.

---

## 3. System modules (Django apps)

```
backend/
  core/            organization, branch, department, stock location, business day, settings
  accounts/        users, employees, roles, permissions, PINs, devices, login history, sessions
  approvals/       generic approval requests & manager overrides (used by every module)
  audit/           append-only audit log
  catalog/         products, categories, units, conversions, price lists, taxes, barcodes
  inventory/       stock ledger (movements), balances, sessions/counts, adjustments, wastage,
                   internal transfers, open-bottle pools, batches/expiry
  recipes/         recipes (versioned), ingredients, production runs
  sales/           orders, order lines, tables, receipts, refunds, discounts, promotions
  payments/        payments, payment methods, M-Pesa (Daraja), card, reconciliation
  cash/            cashier shifts, cash movements, denominations
  purchasing/      suppliers, POs, GRNs, supplier invoices, returns, supplier payments
  interbranch/     borrowing/lending requests, dispatch, receipt, returns, inter-branch ledger
  expenses/        expense categories, expenses, attachments
  customers/       customers, credit accounts, (later) loyalty
  kitchen/         KDS tickets, stations, routing
  fiscal/          KRA eTIMS integration, fiscal invoice queue
  sync/            device registry, event intake, change feed, sync logs, conflict alerts
  reporting/       report queries, materialized summaries, exports
  printing/        receipt templates, print jobs, print agent API
frontend/
  apps/pos, apps/backoffice, apps/kds   (one PWA, role-based route sets)
  lib/db (Dexie schema), lib/sync (outbox, pull), lib/printing, lib/money (decimal maths)
```

Each module has one **service layer** (`services.py`), and that layer is the only code allowed to write that module's tables. Views/serializers/sync handlers call services, never the ORM directly. This keeps the business rules in one place for both API calls and synced offline events.

---

## 4. Offline-first design

### 4.1 Three kinds of data, three sync strategies

| Kind | Examples | Owner | Direction | Conflict approach |
|---|---|---|---|---|
| **Reference data** | Products, prices, recipes, users, roles, tables, payment methods, settings | HQ (some branch-level overrides at the hub) | Pulled **down** | Server wins. Versioned rows. |
| **Business events** | Sale line added, payment taken, order closed, wastage, count recorded, GRN, shift opened/closed | Whoever created them (device) | Pushed **up** | **Never overwritten.** Events are immutable facts. Problems become *alerts*, not rejections. |
| **Derived state** | Stock balances, order totals, shift expected cash, report summaries | Computed by the server | Pulled down for display | Always recomputed from events. |

This split is what makes offline sync tractable. The system does not merge "rows" between devices. **Facts** are appended, and the state is recomputed from them.

### 4.2 Device local database (Dexie)

```ts
// lib/db/schema.ts  (illustrative)
products        '&id, sku, barcode, categoryId, departmentId, updatedAt'
prices          '&id, productId, priceListId, [productId+priceListId]'
recipes         '&id, productId, version'
users           '&id, username'            // includes offline PIN verifier (see §7)
tables          '&id, areaId'
orders          '&id, status, tableId, shiftId, businessDay, syncState'
orderLines      '&id, orderId'
payments        '&id, orderId, method, status'
shifts          '&id, cashierId, status'
stockSnapshot   '&[productId+locationId]'  // server-confirmed balance + cursor
outbox          '++seq, &eventId, status, createdAt'   // pending events
syncMeta        '&key'                     // cursors, device sequence, last contact
```

Every write in the POS runs **one Dexie transaction** that:
1. updates the local projection (e.g. `orders`, `orderLines`) so the UI responds instantly, and
2. appends an **event** to `outbox`.

Both happen or neither does.

### 4.3 Event envelope

```json
{
  "event_id": "0193b2c4-7e1a-7c3e-9a51-6c2f0e8d4b11",   // UUIDv7 — globally unique, time-ordered
  "device_id": "dev_01HZX…",
  "device_seq": 18342,                                  // strictly increasing per device, no gaps
  "type": "order.line_added",
  "occurred_at": "2026-12-01T21:14:07.311+03:00",       // device clock
  "actor_user_id": "usr_…",
  "branch_id": "br_A",
  "business_day": "2026-12-01",
  "shift_id": "shf_…",
  "aggregate": { "type": "order", "id": "ord_…" },
  "basis": { "catalog_version": 812, "price_list_version": 57 },
  "payload": { "line_id": "oln_…", "product_id": "…", "qty": "2", "unit_price": "350.00", "price_rule": "happy_hour" },
  "approval": { "approval_id": "apr_…", "approved_by": "usr_mgr" }     // when an override was used
}
```

### 4.4 Sync protocol (same shape for device→hub and hub→HQ)

**Push:** `POST /api/sync/push`
```
request : { device_id, events: [ …up to 500, ordered by device_seq… ] }
response: { results: [ { event_id, status: accepted | duplicate | accepted_with_alert | rejected,
                         server_seq, alerts: [...], reason? } ], last_contiguous_seq }
```

1. The server opens a DB transaction **per event**, or per small batch.
2. It inserts the event into `sync_inbound_event` with a **UNIQUE(event_id)** constraint. On conflict the result is `duplicate`, which makes the endpoint **idempotent**, so a retry is always safe.
3. It dispatches the event to the owning module's service (e.g. `sales.services.apply_line_added`), which writes business rows, stock movements and audit entries in the **same transaction**.
4. If the device skipped a `device_seq`, the server reports the gap and the device resends.
5. The device deletes the outbox entry only on `accepted | duplicate | accepted_with_alert`. A `rejected` event (malformed or impossible, e.g. an unknown product) is kept, shown in the Sync Issues screen and escalated to a manager. **A rejected event is never silently dropped.**

**Pull:** `GET /api/sync/pull?cursor=<server_change_seq>&scopes=catalog,users,orders_open,stock`
- The server keeps a `change_log` with a monotonic `BIGSERIAL` sequence per site. Every reference-data or projection change appends a row (entity, id, op, version).
- The device fetches changes after its cursor and upserts them locally. The response includes the next cursor.
- On the LAN the hub also pushes a "changes available" ping over WebSocket, so devices pull right away instead of polling.

**Retry policy:** exponential backoff with jitter (2 s → 5 min cap). Retries are triggered by `online` events, by Workbox Background Sync where supported, by a 15-s heartbeat when the tab is open, and by a manual "Sync now" button.

**Hub → HQ:** the hub runs the same push/pull as a Celery task. Hub events are pushed upward with their original `event_id`, so HQ deduplicates across all hops. HQ's change feed sends catalogue/user changes downward.

### 4.5 Conflict rules (explicit business rules)

| Situation | Rule |
|---|---|
| Same event received twice | Ignored (`duplicate`), with the original result returned. |
| Two devices add lines to the same order offline | Both kept. Lines are separate entities, so nothing is overwritten. |
| Two devices pay the same order offline | Both payments kept (money changed hands). The order becomes **overpaid**, raising an alert and a refund/credit workflow. |
| Order closed on device A while device B adds a line | The line is accepted. The order reopens as *partially paid* with an alert ("item added after close"). |
| Sale of a product deactivated at HQ | Accepted, because it physically happened, with an alert. |
| Sale at an outdated price | Accepted at the device price. A **stale price alert** is raised if `price_list_version` is older than the version in effect at `occurred_at`. |
| Stock goes negative after merge | Accepted. **Negative stock alert** goes to the storekeeper/manager. |
| Action by a user whose permission was revoked before `occurred_at` | Accepted (to keep the books true) and **flagged for review**. |
| Reference data edited on a device (not allowed) | Rejected. Reference data is edited only at hub/HQ, online. |
| Device clock skew > 5 min vs server | The server records `received_at`. The business day is derived from the *shift* (a server-known entity), not just the device clock, and a skew alert is raised. |
| Order edited at two hubs (impossible by design) | Orders belong to exactly one branch. Only that branch's hub accepts writes to them. |

### 4.6 Multi-device offline stock: what we show, and why

Disconnected devices **cannot** keep a perfectly synchronized real-time stock figure, and the UI must not pretend they do. For each product/location we track:

| Figure | Meaning | Where shown |
|---|---|---|
| **Server-confirmed stock** | Balance on the hub (or HQ) as of the last sync, with a timestamp | Inventory screens, POS tooltip |
| **Pending movements (this device)** | Sum of this device's unsynced outbox events affecting the product | POS (badge), sync screen |
| **Locally available stock** | Confirmed − this device's pending deductions (+ local allocation, if any) | POS stock indicator |
| **Unresolved discrepancies** | Negative balances, count variances and transfer shortfalls awaiting resolution | Manager dashboard, alerts |

**Mitigations:**
1. **The hub makes this rare.** On the LAN all devices write to one place, so true device-level partition only happens when a device loses the hub.
2. **Location allocation.** Each POS sells from a stock location (e.g. *Bar Counter 1*). Two counters do not share a pool, so concurrent devices rarely compete for the same bottles.
3. **Optional device allocation** for high-value items. While offline from the hub, a device may sell only up to its allocated quota before it warns.
4. **Reconciliation:** after sync, the hub recomputes balances from the ledger. Negative balances create discrepancy alerts with the contributing events listed.
5. **Stock indicators are honest.** The UI shows "≈ 23 (as of 21:04, 3 pending)" instead of a falsely exact "23".

### 4.7 IDs and document numbers (unique offline)

- **Primary keys:** UUIDv7, generated on the device for anything it creates (orders, lines, payments, events). They sort by time, so B-tree inserts stay efficient.
- **Human-facing numbers:** `{BRANCH}-{DEVICE}-{SEQ}`, e.g. `TA-P03-004571`. The device code comes from device registration and the sequence is a per-device counter kept in IndexedDB and confirmed by the server. These numbers stay unique with no coordination.
- **Order number on screen:** a short daily number for calling out orders (e.g. `#47`), unique per device per business day. It is shown alongside the full reference.
- **Fiscal number:** assigned by eTIMS when submitted. The receipt shows it with its QR code if it is available at print time. Otherwise the receipt is marked "Fiscal receipt pending" and the fiscal copy can be reprinted or sent later.

### 4.8 What works offline (from the device, without the hub)

| Operation | Without internet (hub up) | Without hub (device alone) |
|---|---|---|
| PIN/password login | ✅ | ✅ (cached verifiers, users who logged in on that device within 7 days) |
| POS sale, cash payment, receipt | ✅ | ✅ (browser print / Bluetooth/USB printer fallback) |
| Open tabs shared across devices | ✅ | ❌ (only this device's orders) |
| KDS | ✅ | ❌ (kitchen printer via this device only if directly connected) |
| M-Pesa STK Push | ❌ queued / manual code | ❌ manual code (unverified) |
| Stock receive, wastage, counts | ✅ | ✅ |
| Shift open/close | ✅ | ✅ (close finalizes on sync) |
| Local reports | ✅ (full branch) | ✅ (this device's data) |
| Inter-branch borrow request | Queued to HQ | Queued |

---

## 5. Payments architecture

### 5.1 M-Pesa (Daraja)

```mermaid
sequenceDiagram
  participant POS
  participant Hub
  participant HQ
  participant Daraja
  POS->>Hub: payment.mpesa_requested (event_id, order, phone, amount)
  Hub->>HQ: forward STK request (idempotency = event_id)
  HQ->>Daraja: STK Push (AccountReference = receipt ref)
  Daraja-->>HQ: CheckoutRequestID
  Daraja-->>HQ: Callback (ResultCode, MpesaReceiptNumber)
  HQ-->>Hub: payment.mpesa_confirmed / failed (change feed + WS)
  Hub-->>POS: status update → print receipt
  Note over HQ: If no callback in 60s → Transaction Status query (Celery)
```

- **States:** `initiated → pending_confirmation → confirmed | failed | cancelled | expired | unverified_manual`.
- **The order is only `paid` for amounts that are `confirmed`.** An unconfirmed M-Pesa amount never counts as paid.
- **Duplicate prevention:** UNIQUE(`mpesa_receipt_number`) and UNIQUE(`checkout_request_id`). Callbacks are idempotent.
- **C2B (customer pays the till directly):** register C2B confirmation/validation URLs at HQ. Incoming C2B payments land in an **unmatched payments pool**. The cashier enters the M-Pesa code (or picks from the pool by amount/time/phone) to match it to the order.
- **Offline:** the cashier can record "M-Pesa (manual code)". It stays `unverified_manual` and is reconciled automatically when the C2B confirmation or statement arrives. If it stays unmatched after N hours, it goes on a manager exception report. The cashier's shift report shows unverified M-Pesa separately.
- **Reversals/refunds:** recorded as refund records referencing the original receipt number, using the Daraja Reversal API where the account supports it.
- **Callbacks need a public HTTPS endpoint, so they always terminate at HQ.** Hubs receive the results through sync.

### 5.2 Split and partial payments

A payment is its own entity linked to an order (and to a receipt). One order can have any number of payments, by any methods, at any times. `order.balance = order.total − Σ confirmed payments + Σ refunds`.

### 5.3 Cards

Card terminals stay standalone in R1. The cashier records the card payment with the terminal reference, and the PDQ settlement report is reconciled at shift close. Integrated card payments can come later.

---

## 6. Multi-branch design

- Every operational table carries `organization_id` and `branch_id`, and branch scoping is **enforced in a base queryset/manager plus a permission class**, not left to each view.
- Users get **role assignments per branch** (a manager at Club A can be a viewer at Club B). HQ roles are organization-wide.
- **The catalogue is organization-wide.** Price lists, stock, tax overrides and product availability are per branch.
- **Hub data scope:** a hub stores its own branch's data plus the reference data it needs. It does not store other branches' sales.
- **HQ stores everything** and serves consolidated reports.
- **Inter-branch borrowing** runs through HQ. Each branch's hub records its own side (dispatch at B, receipt at A). HQ holds the **inter-branch ledger** and relays requests and status changes between hubs. If one branch is offline, its side is queued.

---

## 7. Security architecture

### 7.1 Authentication

| Factor | Where | Notes |
|---|---|---|
| Username + password | Back-office (managers, accountants, admins) | Argon2id. Lockout after 5 failures for 15 min. Optional TOTP 2FA for admin/HQ roles. |
| **PIN (4–6 digits) + selected user tile** | POS quick-login and switching between users | PIN is only valid on **registered devices**. Argon2id hashed. Rate-limited per device. |
| Device credential | Each registered device | Device registration by a manager (QR code from back-office). The device gets a long-lived **device token**. User sessions = device token + user JWT. |
| Offline login | Devices without the hub | The device caches an Argon2id **verifier** of the PIN only for users who logged in on that device within the last 7 days, scoped to that device. The cache is purged on revocation sync. |

**Sessions:** short-lived access JWT (15 min) + refresh (12 h, rotated), bound to the device. **Auto-lock** after N minutes idle on the POS returns to the user-select screen with the cart preserved. Login history and failed attempts are recorded, and offline attempts are synced as events.

### 7.2 Authorization

- **Permission-based** (not role-hardcoded): a permission catalogue (`sales.void_line`, `sales.discount.above_limit`, `inventory.adjust`, `cash.reopen_shift`, …). Roles are named bundles of permissions. Users have roles per branch, and both roles and permissions are fully configurable by the admin.
- **Limits as data:** e.g. `max_discount_percent` per role.
- **Manager override:** when a cashier lacks a permission, the POS shows a "Manager approval" dialog. The manager enters their PIN on the same device, and the system records an `ApprovalRecord` (who, what, before/after, reason) referenced by the event. This **works offline** using the manager's cached verifier.
- **Separation of duties:** a cashier cannot approve their own shift close, a user cannot approve their own expense, and nobody can edit another cashier's completed shift.

### 7.3 Data protection and integrity

- **The audit log is append-only:** the app DB role has only INSERT/SELECT on `audit_log`, and a trigger blocks UPDATE/DELETE. HQ stores a hash chain (`prev_hash`) per branch for tamper evidence.
- **Financial records are never deleted.** There is no DELETE permission at the app level on financial tables (enforced via DB grants plus model managers). Corrections are made with reversal/adjustment records.
- **Local device data:** IndexedDB is not encrypted by the browser. Mitigations: cache the minimum PII, run devices under managed accounts with OS disk encryption where possible, purge the cache on device revocation, and avoid storing card data at all.
- **Transport:** TLS everywhere (LAN included). HSTS at HQ.
- **Secrets:** environment variables via Docker secrets. Daraja/eTIMS credentials live only at HQ (hubs never hold them).

### 7.4 Security boundaries

```
[Device] ──(TLS, device token + user JWT)──► [Hub API]  : branch-scoped, no other-branch data
[Hub]    ──(TLS, mutual-auth hub credential)──► [HQ API] : can push only its own branch's events
[Daraja/eTIMS] ──(TLS, IP allow-list, callback secret)──► [HQ callback endpoints] : isolated app
[Management browser] ──(TLS, password + 2FA)──► [HQ back-office]
```

---

## 8. Transactions and consistency

The completion of a sale is applied in **one PostgreSQL transaction** (on the hub, or when a synced event is applied):

```
BEGIN
  insert sync_inbound_event (UNIQUE event_id)            -- idempotency guard
  upsert order / order_lines / payments
  for each line: resolve recipe/conversion → insert stock_movement(s)
  update inventory_balance … (SELECT … FOR UPDATE on balance rows, ordered by id to avoid deadlocks)
  insert cash_movement (if cash)
  insert audit_log
  append change_log rows
COMMIT
```

`inventory_balance` is a **projection** of `stock_movement`. A nightly job recomputes the balances from the ledger and alerts on any drift.

---

## 9. Fiscal compliance (KRA eTIMS)

- The `fiscal` module builds the eTIMS invoice payload on receipt issue and queues it.
- Submission goes through **HQ (OSCU, online)**, or a **VSCU** on the hub when invoices must be signed without internet. The choice depends on KRA onboarding and is confirmed with the accountant.
- Queue states: `pending → submitted → accepted | rejected`. The dashboard flags rejected or old pending invoices.
- Credit notes for refunds and voids after fiscalization.

---

## 10. Printing

- The hub **print agent** receives print jobs (`POST /print/jobs`, with template id and data). It renders ESC/POS for 58/80 mm, supports kitchen/bar ticket routing per station, cash drawer kick and reprint with a "REPRINT" marker.
- Receipts have **no line limit**. Thermal paper is continuous, and the A4/PDF templates paginate with a repeated header and carried-forward totals.
- Fallback when the hub is unreachable: browser print with a CSS `@page` template sized for 80 mm/58 mm (USB/Bluetooth printers installed as OS printers).
- PDF via WeasyPrint (hub/HQ). WhatsApp/email sharing is queued and sent by HQ when online.

---

## 11. Backups and recovery

| Site | Method | Retention |
|---|---|---|
| Hub | `pg_basebackup` + continuous WAL archive pushed to HQ object storage (when online, queued otherwise); nightly `pg_dump` to local disk (USB) | 7 days local, 30 days remote |
| HQ | Managed PostgreSQL PITR or WAL-G to S3-compatible storage | 30 days PITR, 12 monthly snapshots |
| Devices | Outbox events are the backup until the hub acks them | until acknowledged |

**Hub replacement runbook:** provision the new mini PC, then `docker compose -f compose.hub.yml up`, restore from the latest HQ copy of the branch data, re-register the devices, and the devices push any unacknowledged events, which are deduplicated by `event_id`. Restores are tested every quarter.

---

## 12. Environments and configuration

| File | Purpose |
|---|---|
| `compose.dev.yml` | Django runserver, Vite dev server, Postgres, Redis, Mailpit, a fake Daraja/eTIMS mock |
| `compose.hub.yml` | nginx, api (gunicorn + uvicorn workers for Channels), worker, beat, postgres, redis, print-agent |
| `compose.hq.yml` | nginx, api, worker, beat, redis (Postgres managed or containerised), callback service |
| `settings/base.py`, `dev.py`, `hub.py`, `hq.py` | `SITE_ROLE`, feature flags, integrations enabled per role |

Release flow: tagged Docker images → HQ deploys first (backward-compatible API) → hubs auto-update overnight (watchtower-style pull, with health check and rollback) → PWAs update on the next idle moment (never mid-sale).

**Sync API versioning:** event types are versioned (`order.line_added.v1`), and servers accept old versions for ≥ 2 releases.
