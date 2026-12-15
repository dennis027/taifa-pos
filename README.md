# Taifa Bar & Restaurant Management System

An offline-first POS and back-office for bars and restaurants. Design documents are in [docs/](docs/README.md).

This repository holds the **MVP (release R1)**: the branch hub (Django + PostgreSQL), the offline POS PWA (React + IndexedDB), and the sync engine between them.

## What works today

| Area | Implemented |
|---|---|
| **Offline POS** | Product grid with categories, search, barcode scanners, multi-size items (tot/double/bottle), table/counter/takeaway orders, hold and resume, open tabs shared across devices, discounts, complimentary items, voids, cancellations, interim bills |
| **Payments** | Cash with change, card, bank, split and partial payments. M-Pesa via STK Push, C2B till payments, or a manually entered code. A manual code stays *unverified* until Safaricom's confirmation matches it, and one M-Pesa code can only be used once. |
| **Receipts** | 58 mm, 80 mm or A4. Any number of lines. Unique numbers generated offline (`TA-P01-000123-R1`). Reprints come from a stored snapshot. |
| **Stock management** | Administrators manage items from *Stock levels* (needs the hub):<br>• **Add stock item**: name, category, unit and pack size, selling sizes and prices, location, low-stock level and opening stock.<br>• **Adjust quantity**: set what is actually on hand, with a reason; recorded as an audited adjustment.<br>• **Remove item**: deleted if never used, otherwise archived with history kept and remaining stock written off.<br>• **Restore** archived items from the Archived tab. |
| **Stock** | Immutable stock ledger. Per-product pack conversions (crate = 24/25 btl, bottle = 750 ml). Spirits tracked in ml. Recipes (BOM) with versions. Goods receiving with weighted average cost. Wastage. Blind opening/closing counts with variance review and approved adjustments. |
| **Cash** | Shifts with denomination counts, a blind close count, expected cash, the difference and an explanation, plus manager review. A shift cannot close with unpaid or unverified orders; cash payments require an open shift. Safe drops and drawer expenses require a verified approval or the actor's permission. |
| **Security** | Argon2 hashing for passwords and PINs. Registered devices only. PIN lockout. Offline PIN login through a PBKDF2 verifier cached on the device, valid 7 days; sync events carry a user/device-bound signed proof, valid 14 days and invalidated by PIN reset. Manager overrides require the hub to verify the PIN and issue a one-use approval bound to the requester and action; overrides cannot be approved offline. Sync handlers re-check branch permissions. Offline event attribution is bound to the last authenticated device session, not proof of who physically entered each action. Append-only audit log and ledger, enforced by PostgreSQL triggers. |
| **Sync** | Event outbox in IndexedDB. Idempotent push via `event_id`. Events whose dependencies haven't arrived are retried later (`retry`). Rejected events are kept on the device and alerted, never dropped. Pull feed for the catalogue, users, stock, open orders and shifts. Alerts for stale prices, negative stock, overpayments, sequence gaps, clock skew and unauthorized approvals. |
| **Analytics** | Administrator dashboard for any date range, compared with the previous period. It shows revenue, orders, average ticket, gross profit, items sold and wastage, each with its change and a sparkline. Charts: revenue by day (with a table view), busiest hours, payment mix, bar vs restaurant and categories, best sellers with margins, staff activity split into orders opened, items entered and confirmed collections, stock losses, and items needing attention. CSV export, stock movements and count variance reports are also included. |
| **Staff** | Administrators manage staff in the app under *Manage → Staff* (needs a connection):<br>• **Add staff**: name, job (Waiter, Storekeeper, Admin) and a 4–6 digit PIN. The person can log in on any till within a minute.<br>• Tap a person to **reset a forgotten PIN**, **change their job**, **unlock** them after too many wrong PINs, or **turn them off** when they leave (past sales stay in reports). A reset or turned-off PIN also stops working offline.<br>• The app won't let you remove the last administrator or turn off your own account. |
| **Back-office** | Django admin at `/admin/` for branches, locations, devices (registration codes), users and roles, products, prices, recipes and suppliers. |

### Not built yet (later releases, see the design docs)

- Purchase orders and supplier invoices or balances. Goods receipt works without a PO.
- Inter-branch borrowing and lending, and the HQ consolidation server and hub→HQ sync.
- Kitchen display, table map and reservations.
- KRA eTIMS fiscalisation.
- Refunds after payment. Today the options are a void with approval, or an overpayment alert.
- Expenses outside the cash drawer.
- Celery jobs (M-Pesa status polling, scheduled reports), Excel/PDF exports and WhatsApp receipts.
- The ESC/POS print agent. Printing currently goes through the browser to an OS-installed printer.

## Quick start (development)

Requirements: Python 3.10+, and Docker for Node (or a local Node 22).

```bash
# Backend (SQLite by default)
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements.txt
cd backend
../.venv/bin/python manage.py migrate
../.venv/bin/python manage.py taifa_seed --demo     # prints demo logins + a device registration code
../.venv/bin/python manage.py taifa_demo_sales --days 30   # optional: 30 days of demo sales so Analytics has data
../.venv/bin/python manage.py runserver 0.0.0.0:8000

# Frontend (second terminal) — proxies /api to :8000
cd frontend
npm install && npm run dev                          # or: docker run --rm -it --network host -v $PWD:/app -w /app node:22-alpine sh -c "npm i && npm run dev"
```

Open http://localhost:5173, enter the registration code, then sign in with **Jane's PIN (1111)**; the app identifies the staff member automatically, with no username selection. Go to *My shift* → open the shift, then sell.

Demo users created by `taifa_seed --demo` (**demo credentials only — change them before real use**):

| User | Role | POS PIN | Back-office (`/admin/`) login |
|---|---|---|---|
| Jane W. | Waiter | 1111 | — |
| Peter K. | Waiter | 2222 | — |
| Sam O. | Storekeeper | 3333 | — |
| System Admin | Administrator | 9999 | `admin` / `taifa-admin-123` |

### Roles

There are three roles. Each is a set of permissions an administrator can edit in `/admin/` → Roles.

| Role | Can do |
|---|---|
| **Waiter** | Take orders and payments at the POS, open and close their own cash shift, give discounts up to 5%, view stock. |
| **Storekeeper** | Record stock: receive deliveries, record wastage, do stock counts and transfers. |
| **Administrator** | Everything, including approvals. The administrator enters their PIN on the waiter's device to approve voids after payment, discounts above 5%, complimentary items, cash drops and sales of out-of-stock items. They also review closed shifts, wastage and stock counts, and see reports and the back-office. |

Upgrading from a version with the older roles (Cashier, Business Manager…)? Run `python manage.py taifa_seed --consolidate-roles` to move users onto the three roles and remove the old ones.

Upgrading from a version with several stock locations (Main Store, Bar Counter 1, Kitchen…)? Run `python manage.py taifa_seed --single-locations` to merge them into one *Bar* and one *Restaurant* per branch. Stock is moved across with transfer movements, so the ledger keeps its history.

## Running a branch hub (Docker)

```bash
cp .env.example .env          # set POSTGRES_PASSWORD, DJANGO_SECRET_KEY and DJANGO_CSRF_TRUSTED_ORIGINS (below)
docker compose up -d --build
docker compose exec api python manage.py createsuperuser
```

Set `DJANGO_CSRF_TRUSTED_ORIGINS` in `.env` to the exact address staff will type, including the port, e.g. `http://192.168.1.10:8080` (or `https://hub.taifa.local`). Separate several with commas. Without it, the admin login form is rejected with "CSRF verification failed".

Then open `http://<hub-ip>:8080/admin/`:
1. Create the **organization**. The three roles (Administrator, Waiter, Storekeeper), a **VAT 16%** tax rate and the standard units (btl, crate, carton, ml, l, g, kg, pc, pack, plate) are created automatically. For an organization created before this existed, run `docker compose exec api python manage.py taifa_seed`.
2. Create the **branch**, its **departments** (Bar, Restaurant) and one **stock location** for each: *Bar* (kind counter) and *Restaurant* (kind kitchen). The app switches between them with the Bar | Restaurant toggle on the POS and stock screens.
3. Create **users**: give each one a POS PIN and assign a role for the branch (inline at the bottom of the user form).
4. Create **product categories** (Beers, Spirits, Meals…), then **products** with their packaging (e.g. crate = 24 btl), servings (Bottle, Single tot…) and per-branch settings (sale location). Then add a **price list** for the branch with a price per serving. Menu items need a **recipe version**, activated from the recipe versions list.
5. Under **Devices**, add each tablet, use the *Issue registration code* action and enter the code on the tablet.

**HTTPS on the LAN is required for tablets.** Browsers only run service workers and WebCrypto on `https://` or `localhost`. Put a certificate on the `web` service, either from an internal CA installed on each tablet or a real subdomain certificate pointing at the hub's LAN IP. Then set `SECURE_COOKIES=1` and `DJANGO_CSRF_TRUSTED_ORIGINS=https://…`.

**Backups.** The `backup` service writes a daily `pg_dump` (custom format) into `./backups/`. Copy that folder off the machine (USB or HQ) and remove old dumps on your own schedule.

**Restoring** replaces the whole database, so restore into an empty one. The ledger tables are append-only, so restoring over existing data would fail:

```bash
docker compose stop api web backup                    # nothing may write while restoring
docker compose exec db dropdb -U taifa taifa          # ⚠ deletes the current database
docker compose exec db createdb -U taifa taifa
docker compose exec db pg_restore -U taifa -d taifa --no-owner /backups/taifa-YYYY-MM-DD-HHMM.dump
docker compose start api web backup
```

The dump must be in `./backups/` on the hub, which is mounted read-only at `/backups` in the `db` container. Tablets then push any sales they recorded after the backup, and duplicates are ignored.

**M-Pesa.** Daraja callbacks need a public HTTPS URL. Set the `MPESA_*` variables on a server reachable from the internet (the HQ role in the design) and register these URLs with Safaricom:
- STK Push `CallBackURL` (sent automatically with each request): `…/api/payments/mpesa/callback/<MPESA_CALLBACK_SECRET>/`
- C2B RegisterURL `ValidationURL`: `…/api/payments/mpesa/c2b/validate/<MPESA_CALLBACK_SECRET>/`
- C2B RegisterURL `ConfirmationURL`: `…/api/payments/mpesa/c2b/confirm/<MPESA_CALLBACK_SECRET>/`

Without internet, cashiers record the M-Pesa code by hand. It stays *unverified* until a matching confirmation arrives.

## Hosting online (GitHub Pages + Render + Neon)

The POS app can also be served from GitHub Pages, with the API and back-office on Render and the database on Neon,
all on free plans. Pushes to `main` build and publish the app (`.github/workflows/pages.yml`); CI runs the tests and
then releases the API through a Render deploy hook (`.github/workflows/ci.yml`). The API runs as a Render Web
Service (Docker). Step-by-step setup and the trade-offs (cold starts, no persistent disk for uploads):
[docs/deploy-render.md](docs/deploy-render.md).

## Tests

Run from the repository root:

```bash
(cd backend && ../.venv/bin/python -m pytest)                                    # SQLite
(cd backend && DATABASE_URL=postgres://user:pw@localhost:5432/db ../.venv/bin/python -m pytest)   # PostgreSQL (also tests the immutability triggers)
(cd frontend && npm test && npm run typecheck)
```

The backend tests cover:
- the stock maths (the crate example, spirits in ml, recipe deduction, voids and wastage);
- blind counts and adjustments;
- split and M-Pesa payments, including STK callbacks, C2B and duplicate codes;
- shift cash reconciliation;
- discount and void approvals;
- sync idempotency, deferred and rejected events, conflict alerts, pull, PIN lockout, and permission checks on reports.

## Layout

```
backend/                Django 5.2 + DRF
  apps/core             organization, branch, departments, locations, devices, business day
  apps/accounts         users, roles, permissions, PIN auth, approvals
  apps/catalog          products, packaging conversions, servings, prices, recipes
  apps/inventory        stock ledger, balances, GRN, wastage, counts
  apps/sales            orders, lines, payments, receipts, M-Pesa
  apps/cash             shifts, cash movements, expenses
  apps/sync             push/pull, event handlers, alerts
  apps/reports          dashboard and sales reports
  apps/audit            append-only audit log
frontend/src
  lib/db.ts             IndexedDB schema (Dexie)
  lib/events.ts         outbox: local change + event in one transaction
  lib/sync.ts           push/pull loop
  lib/orders.ts         order domain logic (offline)
  lib/auth.ts           online/offline PIN login
  screens/              POS, payment, open orders, shift, stock, wastage, receive, counts, reports, sync
```
# taifa-pos
