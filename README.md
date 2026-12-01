# Taifa Bar & Restaurant Management System

An offline-first POS and back-office for bars and restaurants. Design documents are in [docs/](docs/README.md).

This repository holds the **MVP (release R1)**: the branch hub (Django + PostgreSQL), the offline POS PWA (React + IndexedDB), and the sync engine between them.

## What works today

| Area | Implemented |
|---|---|
| **Offline POS** | Product grid with categories, search, barcode scanners, multi-size items (tot/double/bottle), table/counter/takeaway orders, hold and resume, open tabs shared across devices, discounts, complimentary items, voids, cancellations, interim bills |
| **Payments** | Cash with change, card, bank, split and partial payments. M-Pesa via STK Push, C2B till payments, or a manually entered code. A manual code stays *unverified* until Safaricom's confirmation matches it, and one M-Pesa code can only be used once. |
| **Receipts** | 58 mm, 80 mm or A4. Any number of lines. Unique numbers generated offline (`TA-P01-000123-R1`). Reprints come from a stored snapshot. |
| **Stock** | Immutable stock ledger. Per-product pack conversions (crate = 24/25 btl, bottle = 750 ml). Spirits tracked in ml. Recipes (BOM) with versions. Goods receiving with weighted average cost. Wastage. Blind opening/closing counts with variance review and approved adjustments. |
| **Cash** | Shifts with denomination counts, a blind close count, expected cash, the difference and an explanation, plus manager review. Safe drops and drawer expenses need approval. One open shift per cashier. |
| **Security** | Argon2 hashing for passwords and PINs. Registered devices only. PIN lockout. Offline PIN login through a PBKDF2 verifier cached on the device, valid 7 days. Manager approvals that work offline and are re-checked by the server. Append-only audit log and ledger, enforced by PostgreSQL triggers. |
| **Sync** | Event outbox in IndexedDB. Idempotent push via `event_id`. Events whose dependencies haven't arrived are retried later (`retry`). Rejected events are kept on the device and alerted, never dropped. Pull feed for the catalogue, users, stock, open orders and shifts. Alerts for stale prices, negative stock, overpayments, sequence gaps, clock skew and unauthorized approvals. |
| **Reports** | Dashboard, sales summary (revenue, VAT, estimated cost of sales and gross/net profit, by department, payment method, cashier and product), CSV export, stock movements, count variance. |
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
../.venv/bin/python manage.py runserver 0.0.0.0:8000

# Frontend (second terminal) — proxies /api to :8000
cd frontend
npm install && npm run dev                          # or: docker run --rm -it --network host -v $PWD:/app -w /app node:22-alpine sh -c "npm i && npm run dev"
```

Open http://localhost:5173, enter the registration code, then log in as **Jane (PIN 1111)**. Go to *My shift* → open the shift, then sell.

Demo users: Jane 1111 (cashier), Peter 2222 (bar attendant), Grace 1234 (manager), Sam 3333 (storekeeper). Back-office logins: `admin / taifa-admin-123` and `grace / taifa-manager-123`. **These are demo credentials only.**

## Running a branch hub (Docker)

```bash
cp .env.example .env          # set POSTGRES_PASSWORD and DJANGO_SECRET_KEY
docker compose up -d --build
docker compose exec api python manage.py createsuperuser
```

Then open `http://<hub-ip>:8080/admin/`:
1. Create the organization, branch, departments and stock locations.
2. Create the users and their roles.
3. Add products and the price list.
4. Under **Devices**, use the *Issue registration code* action and enter the code on each tablet.

**HTTPS on the LAN is required for tablets.** Browsers only run service workers and WebCrypto on `https://` or `localhost`. Put a certificate on the `web` service, either from an internal CA installed on each tablet or a real subdomain certificate pointing at the hub's LAN IP. Then set `SECURE_COOKIES=1` and `DJANGO_CSRF_TRUSTED_ORIGINS=https://…`.

**Backups.** The `backup` service writes a daily `pg_dump` into `./backups/`. Copy that folder off the machine (USB or HQ) and remove old dumps on your own schedule. Restore with `pg_restore -d taifa <file>`.

**M-Pesa.** Daraja callbacks need a public HTTPS URL. Set the `MPESA_*` variables on a server reachable from the internet (the HQ role in the design) and register these URLs with Safaricom:
- `…/api/payments/mpesa/callback/<MPESA_CALLBACK_SECRET>/`
- `…/api/payments/mpesa/c2b/confirm/<MPESA_CALLBACK_SECRET>/`

Without internet, cashiers record the M-Pesa code by hand. It stays *unverified* until a matching confirmation arrives.

## Tests

```bash
cd backend && ../.venv/bin/python -m pytest                     # SQLite
DATABASE_URL=postgres://user:pw@localhost:5432/db ../.venv/bin/python -m pytest   # PostgreSQL (also tests the immutability triggers)
cd frontend && npm test && npm run typecheck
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
