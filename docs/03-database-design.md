# Phase 3 — Database Design

Status: Draft for review · Date: 2026-12-01
Target: PostgreSQL 17 · Django 5.2 ORM

---

## 1. Conventions

| Rule | Detail |
|---|---|
| Primary keys | `UUID` (v7, generated client-side for synced entities). Lookup tables may use small ints. |
| Tenancy | Every operational row has `organization_id`. Every branch-owned row has `branch_id`. |
| Money | `NUMERIC(14,2)` KES. Never float. |
| Quantities | `NUMERIC(18,4)` **in the product's base unit**. Packaging is converted at the edges. |
| Time | `TIMESTAMPTZ` stored in UTC. `business_day DATE` stored explicitly on transactional rows. |
| Common columns | `created_at, created_by, updated_at, updated_by, version (int, optimistic lock)`; synced rows also have `origin_device_id, origin_event_id`. |
| Deletion | **No hard delete** of business data. Reference data uses `is_active`. Financial/stock data is corrected only by reversal rows (`reverses_id`). |
| Enums | `TEXT` + `CHECK` constraint (Django `TextChoices`), which is readable in SQL and in exports. |
| Naming | snake_case tables named `<app>_<model>` (Django default). |

---

## 2. Entity-relationship diagrams

The model has about 70 tables, so it is split by domain. Entities shown in other diagrams are referenced by name only.

### 2.1 Organization, access and devices

```mermaid
erDiagram
  ORGANIZATION ||--o{ BRANCH : has
  BRANCH ||--o{ DEPARTMENT : has
  DEPARTMENT ||--o{ STOCK_LOCATION : owns
  BRANCH ||--o{ BUSINESS_DAY : trades
  BRANCH ||--o{ DEVICE : registers
  ORGANIZATION ||--o{ USER : employs
  USER ||--o| EMPLOYEE : profile
  USER ||--o{ USER_BRANCH_ROLE : assigned
  ROLE ||--o{ USER_BRANCH_ROLE : grants
  BRANCH ||--o{ USER_BRANCH_ROLE : scopes
  ROLE ||--o{ ROLE_PERMISSION : contains
  PERMISSION ||--o{ ROLE_PERMISSION : in
  USER ||--o{ LOGIN_EVENT : logs
  DEVICE ||--o{ LOGIN_EVENT : on
  USER ||--o{ APPROVAL_RECORD : requests
  USER ||--o{ AUDIT_LOG : performs
```

### 2.2 Catalogue, units and recipes

```mermaid
erDiagram
  PRODUCT_CATEGORY ||--o{ PRODUCT_CATEGORY : parent
  PRODUCT_CATEGORY ||--o{ PRODUCT : groups
  UNIT ||--o{ PRODUCT : "base unit"
  PRODUCT ||--o{ PRODUCT_PACKAGING : "pack sizes"
  UNIT ||--o{ PRODUCT_PACKAGING : unit
  PRODUCT ||--o{ PRODUCT_SERVING : "sell portions (tot, double, glass)"
  PRODUCT ||--o{ BARCODE : has
  TAX_RATE ||--o{ PRODUCT : taxes
  PRODUCT ||--o{ BRANCH_PRODUCT : "per-branch settings"
  PRICE_LIST ||--o{ PRICE_LIST_ITEM : has
  PRODUCT_SERVING ||--o{ PRICE_LIST_ITEM : priced
  PRICE_LIST ||--o{ PRICE_RULE : "happy hour / time rules"
  PRODUCT ||--o{ RECIPE : "made by"
  RECIPE ||--o{ RECIPE_VERSION : versions
  RECIPE_VERSION ||--o{ RECIPE_INGREDIENT : uses
  PRODUCT ||--o{ RECIPE_INGREDIENT : "is ingredient"
  RECIPE_INGREDIENT ||--o{ INGREDIENT_SUBSTITUTE : "allowed alternatives"
  SUPPLIER ||--o{ SUPPLIER_PRODUCT : supplies
  PRODUCT ||--o{ SUPPLIER_PRODUCT : "sourced from"
```

### 2.3 Inventory ledger

```mermaid
erDiagram
  STOCK_LOCATION ||--o{ INVENTORY_BALANCE : holds
  PRODUCT ||--o{ INVENTORY_BALANCE : "balance of"
  STOCK_LOCATION ||--o{ STOCK_MOVEMENT : "ledger of"
  PRODUCT ||--o{ STOCK_MOVEMENT : moves
  STOCK_BATCH ||--o{ STOCK_MOVEMENT : "batch (optional)"
  PRODUCT ||--o{ STOCK_BATCH : lots
  STOCK_LOCATION ||--o{ OPEN_CONTAINER : "opened bottles"
  STOCK_LOCATION ||--o{ STOCK_SESSION : counted
  STOCK_SESSION ||--o{ STOCK_COUNT_LINE : lines
  STOCK_COUNT_LINE ||--o| STOCK_ADJUSTMENT : "approved variance"
  STOCK_ADJUSTMENT ||--o{ STOCK_MOVEMENT : posts
  WASTAGE ||--o{ WASTAGE_LINE : lines
  WASTAGE_LINE ||--o{ STOCK_MOVEMENT : posts
  INTERNAL_TRANSFER ||--o{ INTERNAL_TRANSFER_LINE : lines
  INTERNAL_TRANSFER_LINE ||--o{ STOCK_MOVEMENT : posts
  PRODUCTION_RUN ||--o{ STOCK_MOVEMENT : "consumes / produces"
  RECIPE_VERSION ||--o{ PRODUCTION_RUN : follows
```

### 2.4 Sales, payments and cash

```mermaid
erDiagram
  BRANCH ||--o{ DINING_TABLE : has
  CASHIER_SHIFT ||--o{ ORDER : "rung on"
  DINING_TABLE ||--o{ ORDER : seats
  CUSTOMER ||--o{ ORDER : places
  ORDER ||--o{ ORDER_LINE : contains
  ORDER_LINE ||--o{ ORDER_LINE_EVENT : "change history"
  ORDER_LINE ||--o{ STOCK_MOVEMENT : deducts
  ORDER_LINE ||--o{ KITCHEN_TICKET_ITEM : "sent to"
  KITCHEN_TICKET ||--o{ KITCHEN_TICKET_ITEM : groups
  ORDER ||--o{ PAYMENT : "paid by"
  PAYMENT_METHOD ||--o{ PAYMENT : type
  PAYMENT ||--o| MPESA_TRANSACTION : "verified by"
  ORDER ||--o{ RECEIPT : issues
  RECEIPT ||--o{ RECEIPT_PAYMENT : covers
  PAYMENT ||--o{ RECEIPT_PAYMENT : "shown on"
  RECEIPT ||--o| FISCAL_INVOICE : "eTIMS"
  ORDER ||--o{ REFUND : refunds
  REFUND ||--o{ REFUND_LINE : lines
  USER ||--o{ CASHIER_SHIFT : works
  DEVICE ||--o{ CASHIER_SHIFT : on
  CASHIER_SHIFT ||--o{ CASH_MOVEMENT : "cash in/out"
  CASHIER_SHIFT ||--o{ SHIFT_DENOMINATION_COUNT : "close count"
  CUSTOMER ||--o| CREDIT_ACCOUNT : has
  CREDIT_ACCOUNT ||--o{ CREDIT_ENTRY : ledger
```

### 2.5 Purchasing, inter-branch, expenses, sync

```mermaid
erDiagram
  SUPPLIER ||--o{ PURCHASE_ORDER : receives
  PURCHASE_ORDER ||--o{ PURCHASE_ORDER_LINE : lines
  PURCHASE_ORDER ||--o{ GOODS_RECEIVED_NOTE : "delivered via"
  GOODS_RECEIVED_NOTE ||--o{ GRN_LINE : lines
  PURCHASE_ORDER_LINE ||--o{ GRN_LINE : fulfils
  GRN_LINE ||--o{ STOCK_MOVEMENT : posts
  SUPPLIER ||--o{ SUPPLIER_INVOICE : bills
  SUPPLIER_INVOICE }o--o{ GOODS_RECEIVED_NOTE : matches
  SUPPLIER ||--o{ SUPPLIER_PAYMENT : paid
  SUPPLIER ||--o{ PURCHASE_RETURN : "returned to"
  SUPPLIER ||--o{ SUPPLIER_LEDGER_ENTRY : balance

  BRANCH ||--o{ INTERBRANCH_TRANSACTION : "borrower / lender"
  INTERBRANCH_TRANSACTION ||--o{ INTERBRANCH_LINE : lines
  INTERBRANCH_LINE ||--o{ INTERBRANCH_SHIPMENT_LINE : "dispatched / received / returned"
  INTERBRANCH_SHIPMENT ||--o{ INTERBRANCH_SHIPMENT_LINE : contains
  INTERBRANCH_TRANSACTION ||--o{ INTERBRANCH_LEDGER_ENTRY : ledger
  INTERBRANCH_TRANSACTION ||--o{ INTERBRANCH_STATUS_EVENT : history

  EXPENSE_CATEGORY ||--o{ EXPENSE : classifies
  EXPENSE ||--o{ ATTACHMENT : evidence
  CASHIER_SHIFT ||--o{ EXPENSE : "paid from drawer"

  DEVICE ||--o{ SYNC_INBOUND_EVENT : pushes
  DEVICE ||--o{ SYNC_LOG : sessions
  SYNC_INBOUND_EVENT ||--o{ SYNC_ALERT : raises
```

---

## 3. Model definitions

Field lists are condensed. Every model also has the common columns from §1.

### 3.1 core / accounts

| Model | Key fields | Notes |
|---|---|---|
| **Organization** | name, kra_pin, vat_registered, base_currency='KES', timezone | |
| **Branch** | organization, code (`TA`), name, address, phone, mpesa_shortcode, business_day_cutoff (time, default 06:00), is_active | UNIQUE(organization, code) |
| **Department** | branch, kind (`bar`,`restaurant`,`other`), name | |
| **StockLocation** | department, name, kind (`store`,`counter`,`kitchen`,`transit`,`virtual`), allows_sales, is_active | A hidden `transit` location exists per branch for in-transit stock. |
| **BusinessDay** | branch, date, status (`open`,`closing`,`closed`), opened_by/at, closed_by/at | UNIQUE(branch, date) |
| **User** (custom AbstractUser) | organization, username, full_name, phone, password (argon2), pin_hash (argon2), is_active, must_change_password, locked_until, failed_attempts | |
| **Employee** | user, staff_no, national_id (encrypted), hire_date, department, phone | |
| **Role** | organization, name, is_system | |
| **Permission** | code (`sales.void_line`), description, module, is_sensitive | Seeded catalogue. |
| **RolePermission** | role, permission, limit_value (nullable, e.g. max discount %) | |
| **UserBranchRole** | user, branch (null = all branches), role | UNIQUE(user, branch, role) |
| **Device** | branch, code (`P03`), kind (`pos`,`backoffice`,`kds`,`hub`), name, token_hash, registered_by, last_seen_at, last_device_seq, status (`active`,`revoked`), default_location | UNIQUE(branch, code) |
| **LoginEvent** | user (nullable for unknown username), device, method (`password`,`pin`,`offline_pin`), success, reason, ip, occurred_at | |
| **ApprovalRecord** | branch, permission_code, requested_by, approved_by, decision, reason, subject_type, subject_id, before (jsonb), after (jsonb), occurred_at, origin_event_id | One generic record for all manager overrides. |
| **AuditLog** | organization, branch, user, device, action, entity_type, entity_id, before (jsonb), after (jsonb), reason, reference, occurred_at, received_at, prev_hash, hash | Append-only, protected by trigger. **Partitioned by month.** |

### 3.2 catalog

| Model | Key fields | Notes |
|---|---|---|
| **Unit** | code (`btl`,`ml`,`g`,`kg`,`pc`,`crate`…), name, dimension (`count`,`volume`,`mass`) | |
| **UnitConversion** (global, physical) | from_unit, to_unit, factor | kg→g = 1000, L→ml = 1000. Physical constants only. |
| **ProductCategory** | organization, parent, name, department_kind | Tree. Seeded with Beers, Spirits, Meat, Spices… |
| **Product** | organization, category, sku, name, description, kind (`stock_item`,`ingredient`,`menu_item`,`prepared`,`service`,`container`), base_unit, track_stock, tax_rate, image, is_active, min_stock, max_stock, reorder_qty, is_returnable_container, deposit_product (FK self, for empties) | UNIQUE(organization, sku) |
| **ProductPackaging** | product, unit (`crate`,`carton`,`bottle`), qty_in_base (e.g. crate → 24 btl; bottle(spirit) → 750 ml), is_purchase_unit, is_count_unit, barcode | **Per-product conversion**, so a 500 ml crate can be 25 bottles. |
| **ProductServing** | product, name (`Single tot`,`Double`,`Bottle`,`Plate`), qty_in_base (30 ml / 60 ml / 750 ml / 1 pc), is_default | What the POS sells. Each serving is priced separately. |
| **Barcode** | product, packaging (nullable), code | UNIQUE(code) per organization |
| **TaxRate** | organization, name, code (eTIMS class A/B/E…), rate, is_inclusive | |
| **BranchProduct** | branch, product, is_available, location_for_sales (default deduction location), min_stock, max_stock, allow_negative (bool), avg_cost | WAC lives here. |
| **PriceList** | branch, name, is_default, valid_from, valid_to, version | |
| **PriceListItem** | price_list, serving, price, wholesale_price | UNIQUE(price_list, serving) |
| **PriceRule** | price_list, name (`Happy hour`), days_of_week, start_time, end_time, kind (`fixed`,`percent_off`), value, applies_to (category/product) | |
| **PriceHistory** | serving, branch, old_price, new_price, changed_by, approval, effective_at | Auto-written on price change. |

### 3.3 recipes

| Model | Key fields | Notes |
|---|---|---|
| **Recipe** | product (menu_item or prepared), name, department | |
| **RecipeVersion** | recipe, version_no, yield_qty (portions), effective_from, effective_to, status (`draft`,`active`,`retired`), approved_by, cost_snapshot | Old versions are kept. Order lines reference the version used. |
| **RecipeIngredient** | recipe_version, ingredient (product), qty_in_base (250 g), waste_factor (%), is_optional | |
| **IngredientSubstitute** | recipe_ingredient, substitute_product, ratio, requires_approval | |
| **ProductionRun** | branch, location, recipe_version, planned_qty, produced_qty, produced_by, occurred_at, status | Consumes ingredients and produces `prepared` stock. |

### 3.4 inventory (the core ledger)

| Model | Key fields | Notes |
|---|---|---|
| **StockMovement** | id, organization, branch, location, product, batch (nullable), **movement_type**, **qty_in_base (signed)**, unit_cost, total_cost, business_day, occurred_at, received_at, source_type, source_id, source_line_id, actor, device, origin_event_id, reverses (FK self, nullable), note | **Immutable.** It is the only way stock changes. Partitioned by month. |
| **InventoryBalance** | location, product, qty_on_hand, qty_reserved, last_movement_at, last_movement_id, version | Projection. UNIQUE(location, product). Updated in the same transaction as the movement. |
| **StockBatch** | product, branch, lot_no, expiry_date, received_grn_line, unit_cost | R3 batch/expiry. |
| **OpenContainer** | location, product, opened_at, opened_by, initial_qty (750 ml), remaining_expected_ml, closed_at | Spirits: one row per opened bottle (or a pooled row per product/location; see §5.3). |
| **StockSession** | branch, location, business_day, kind (`opening`,`closing`,`spot`), status (`counting`,`submitted`,`approved`,`rejected`), counted_by, count_cutoff_at, submitted_at, approved_by, approved_at | UNIQUE(location, business_day, kind) for opening/closing. |
| **StockCountLine** | session, product, counted_qty_in_base, counted_breakdown (jsonb: `{crate:13, btl:0}` or `{btl:3, open_ml:420}`), expected_qty_in_base (frozen at cut-off), variance_qty, variance_value, previous_closing_qty (for opening sessions), explanation, reason_code | |
| **StockAdjustment** | branch, location, reason (`count_variance`,`correction`,`theft`,`found`), status, requested_by, approved_by, approval | Posts a `adjustment` movement only once approved. |
| **Wastage** | branch, location, business_day, recorded_by, status (`pending`,`approved`,`rejected`), approved_by | |
| **WastageLine** | wastage, product, qty_in_base, reason (`spillage`,`breakage`,`expired`,`damaged`,`kitchen_waste`,`complimentary`,`staff_consumption`,`void_after_prep`), order_line (nullable), cost_value, note | Never a sale. |
| **InternalTransfer** | branch, from_location, to_location, status (`requested`,`issued`,`received`,`cancelled`), issued_by, received_by | Store → counter, bar ↔ kitchen. |
| **InternalTransferLine** | transfer, product, qty_requested, qty_issued, qty_received | |

**`movement_type` values and sign:**

| Type | Sign | Source |
|---|---|---|
| `opening_balance` | + | initial load only |
| `purchase_receipt` | + | GRN line |
| `purchase_return` | − | purchase return |
| `sale` | − | order line (bottle or serving) |
| `recipe_consumption` | − | order line via recipe version |
| `sale_reversal` | + | void before prep / refund with stock return |
| `customer_return` | + | returned item / returned empties |
| `wastage` | − | wastage line |
| `transfer_out` / `transfer_in` | − / + | internal transfer |
| `interbranch_out` / `interbranch_in` | − / + | borrow/lend shipment |
| `transit_in` / `transit_out` | + / − | branch transit location |
| `production_consumption` / `production_output` | − / + | production run |
| `open_container` | − sealed / + ml pool | opening a spirit bottle |
| `adjustment` | ± | approved stock adjustment |

### 3.5 sales

| Model | Key fields | Notes |
|---|---|---|
| **DiningTable** | branch, area, code, seats, status (projection) | |
| **Order** | id, branch, department, business_day, number (`TA-P03-004571`), short_no (#47), order_type (`walk_in`,`table`,`takeaway`,`bar_counter`,`restaurant`,`room`), table, customer, waiter, opened_by, shift, device, **status**, subtotal, discount_total, tax_total, service_charge, total, paid_total, balance, note, opened_at, closed_at, cancelled_reason, cancel_approval | Totals are a projection of lines and payments. |
| **OrderLine** | id, order, line_no, product, serving, qty, unit_price, price_rule_applied, discount_amount, discount_approval, tax_rate, tax_amount, line_total, recipe_version, deduct_location, kitchen_status (`new`,`sent`,`preparing`,`ready`,`served`), status (`active`,`voided`), voided_reason, void_approval, substitutions (jsonb), added_by, added_at, device, note, is_complimentary | A line is never edited in place for qty/price. Changes are new events and history rows. |
| **OrderLineEvent** | order_line, type (`added`,`qty_changed`,`voided`,`discounted`,`sent_to_kitchen`,`status_changed`,`transferred`), before, after, actor, approval, occurred_at, origin_event_id | Full change history. |
| **KitchenTicket** / **KitchenTicketItem** | branch, station (`grill`,`bar`), order, status, fired_at / order_line, qty, status timestamps | KDS. |
| **Receipt** | id, branch, order, number, kind (`sale`,`interim_bill`,`refund`,`reprint`), issued_by, issued_at, device, totals snapshot (jsonb, so the receipt is reproducible exactly), reprint_of, print_count | One order can have several receipts. |
| **Refund** / **RefundLine** | order, original_receipt, reason, method, amount, approval, return_to_stock (bool), shift / order_line, qty, amount | |

### 3.6 payments and cash

| Model | Key fields | Notes |
|---|---|---|
| **PaymentMethod** | organization, code (`cash`,`mpesa`,`card`,`bank`,`credit`, custom), name, is_cash, requires_reference, is_active | |
| **Payment** | id, branch, order, shift, method, amount, tendered, change_given, status (`pending`,`confirmed`,`failed`,`unverified`,`reversed`), reference, received_by, occurred_at, confirmed_at, device, origin_event_id | Only `confirmed` counts as paid. |
| **MpesaTransaction** | branch, kind (`stk`,`c2b`), merchant_request_id, checkout_request_id (UNIQUE nullable), mpesa_receipt_number (UNIQUE nullable), phone (masked + hash), amount, result_code, result_desc, raw_callback (jsonb), payment (nullable), matched_by, matched_at, status | Unmatched C2B rows form the pool for cashier matching. |
| **ReceiptPayment** | receipt, payment, amount_applied | |
| **CashierShift** | id, branch, device, cashier, number, status (`open`,`closing`,`closed_pending_review`,`approved`,`reopened`), opened_at, opening_float, closed_at, expected_cash, counted_cash, difference, cashier_explanation, reviewed_by, reviewed_at, review_note, reopened_by, reopen_reason | Partial UNIQUE(cashier) WHERE status='open' (one open shift per cashier). |
| **CashMovement** | shift, kind (`float_in`,`cash_sale`,`cash_refund`,`expense`,`withdrawal`,`drop_to_safe`,`pay_in`,`credit_repayment`), amount (signed), reference_type/id, approval, actor, occurred_at | Expected cash = Σ amount. |
| **ShiftDenominationCount** | shift, denomination (1000, 500, 200, 100, 50, coins…), count | |
| **Customer** / **CreditAccount** / **CreditEntry** | name, phone / credit_limit, balance / entry type (`charge`,`payment`,`writeoff`), amount, order, payment | |

### 3.7 purchasing

| Model | Key fields | Notes |
|---|---|---|
| **Supplier** | organization, name, kra_pin, contact_person, phone, email, payment_terms_days, is_active | |
| **SupplierProduct** | supplier, product, supplier_sku, last_cost, packaging | Supports price comparison. |
| **PurchaseOrder** / **PurchaseOrderLine** | branch, supplier, number, status (`draft`,`approved`,`sent`,`partially_received`,`received`,`closed`,`cancelled`), expected_date, approved_by / product, packaging, qty_ordered (packs), qty_in_base, unit_cost, qty_received_in_base | |
| **GoodsReceivedNote** / **GRNLine** | branch, location, supplier, purchase_order (nullable), number, delivery_note_no, received_by, received_at, status (`draft`,`posted`) / product, packaging, qty_packs, qty_in_base, unit_cost (actual), batch, expiry, po_line, discrepancy_note | Posting writes `purchase_receipt` movements and updates WAC. |
| **SupplierInvoice** | supplier, branch, invoice_no, date, due_date, amount, tax, status (`unpaid`,`partially_paid`,`paid`), grns (M2M) | UNIQUE(supplier, invoice_no) |
| **SupplierPayment** | supplier, amount, method, reference, paid_at, allocations (to invoices) | |
| **PurchaseReturn** / lines | supplier, grn, reason, approved_by | `purchase_return` movements. |
| **SupplierLedgerEntry** | supplier, branch, kind (`invoice`,`payment`,`return`,`adjustment`), amount (signed), reference | Balance = Σ. |

### 3.8 interbranch

| Model | Key fields | Notes |
|---|---|---|
| **InterbranchTransaction** | id, organization, number, kind (`borrow`,`transfer`), borrower_branch, lender_branch, status (`requested`,`approved`,`rejected`,`dispatched`,`in_transit`,`partially_received`,`received`,`partially_returned`,`settled`,`cancelled`), is_emergency, requested_by, approved_by, settlement_mode (`same_product`,`substitute`,`value`), note | `transfer` = permanent move, no return expected. |
| **InterbranchLine** | transaction, product, qty_requested, qty_approved, qty_dispatched, qty_received, qty_returned, qty_return_received, unit_cost_at_dispatch | Outstanding = received − return_received (for borrow). |
| **InterbranchShipment** / lines | transaction, direction (`lend`,`return`), from_branch, to_branch, dispatched_by/at, received_by/at, status / line, qty_sent, qty_received, discrepancy_qty, discrepancy_reason, discrepancy_approval | |
| **InterbranchLedgerEntry** | transaction, debtor_branch, creditor_branch, product, qty (signed), value (signed), kind (`borrowed`,`returned`,`substituted`,`value_settled`,`writeoff`) | Inter-branch ledger. Settled when net qty/value = 0. |
| **InterbranchStatusEvent** | transaction, from_status, to_status, actor, branch, occurred_at, note | |

### 3.9 expenses, fiscal, sync

| Model | Key fields | Notes |
|---|---|---|
| **ExpenseCategory** | organization, name (Electricity, Water, Rent, Salaries, Transport, Repairs, Cleaning, Entertainment, Other), gl_code | |
| **Expense** | branch, category, amount, description, payment_method, paid_from_shift (nullable), payee, incurred_on, recorded_by, status (`pending`,`approved`,`rejected`,`paid`), approved_by, reverses | |
| **Attachment** | owner_type, owner_id, file, content_type, sha256, uploaded_by | Stored in object storage at HQ. The hub keeps a local copy until synced. |
| **FiscalInvoice** | receipt (or refund), branch, status (`pending`,`submitted`,`accepted`,`rejected`), etims_invoice_no, cu_serial, qr_payload, signature, attempts, last_error, submitted_at | |
| **SyncInboundEvent** | event_id (PK, UUID), device, device_seq, type, payload (jsonb), occurred_at, received_at, processed_at, status, result (jsonb), server_seq | UNIQUE(device, device_seq). Partitioned by month. |
| **ChangeLog** | seq (BIGSERIAL PK), branch (nullable = global), entity_type, entity_id, op, version, changed_at | Pull cursor. |
| **SyncLog** | device, direction, started_at, finished_at, events_sent, events_accepted, events_rejected, error | |
| **SyncAlert** | branch, kind (`negative_stock`,`stale_price`,`overpaid_order`,`revoked_user_action`,`clock_skew`,`sequence_gap`,`rejected_event`), severity, subject_type/id, event, status (`open`,`acknowledged`,`resolved`), resolved_by, resolution_note | Manager alert inbox. |

---

## 4. Key constraints

```sql
-- Idempotency / uniqueness
UNIQUE (event_id)                              ON sync_inbound_event
UNIQUE (device_id, device_seq)                 ON sync_inbound_event
UNIQUE (branch_id, number)                     ON sales_order, sales_receipt, purchasing_grn, cash_cashiershift
UNIQUE (mpesa_receipt_number) WHERE NOT NULL   ON payments_mpesatransaction
UNIQUE (checkout_request_id)  WHERE NOT NULL   ON payments_mpesatransaction
UNIQUE (supplier_id, invoice_no)               ON purchasing_supplierinvoice
UNIQUE (location_id, product_id)               ON inventory_inventorybalance
UNIQUE (location_id, business_day, kind) WHERE kind IN ('opening','closing') ON inventory_stocksession
UNIQUE (cashier_id) WHERE status = 'open'      ON cash_cashiershift      -- one open shift per cashier
UNIQUE (recipe_id) WHERE status = 'active'     ON recipes_recipeversion  -- one active version

-- Sanity checks
CHECK (qty_in_base <> 0)                                   ON inventory_stockmovement
CHECK (amount > 0)                                         ON payments_payment, expenses_expense
CHECK (qty > 0)                                            ON sales_orderline
CHECK (qty_in_base > 0)                                    ON catalog_productpackaging
CHECK (borrower_branch_id <> lender_branch_id)             ON interbranch_interbranchtransaction
CHECK (status IN (...))                                    ON every status column

-- Immutability (trigger)
BEFORE UPDATE OR DELETE ON inventory_stockmovement, audit_auditlog, sync_syncinboundevent
  → RAISE EXCEPTION 'immutable';
-- Financial tables: app DB role has no DELETE grant.
```

FK `ON DELETE` is **PROTECT/RESTRICT** everywhere on business data. CASCADE is used only for pure child rows of drafts (e.g. lines of a draft PO).

---

## 5. Important indexes

| Table | Index | Serves |
|---|---|---|
| stock_movement | (location_id, product_id, occurred_at) | Stock movement report, expected-stock calculation per session |
| stock_movement | (branch_id, business_day, movement_type) | Daily wastage/sales/receipt totals |
| stock_movement | (source_type, source_id) | Drill down from document to ledger |
| sales_order | (branch_id, business_day, status) | POS open orders, daily reports |
| sales_order | (branch_id, status) WHERE status IN ('pending','confirmed','preparing','ready','served','partially_paid') | Open tabs screen (partial index) |
| sales_orderline | (order_id), (product_id, added_at) | Order view, product sales report |
| payments_payment | (shift_id, method_id, status) | Shift close |
| payments_payment | (branch_id, occurred_at) | Payment method breakdown |
| payments_mpesatransaction | (branch_id, status) WHERE payment_id IS NULL | Unmatched C2B pool |
| audit_auditlog | (branch_id, occurred_at), (entity_type, entity_id), (user_id, occurred_at) | Audit report |
| sync_inboundevent | (device_id, device_seq) | Gap detection |
| change_log | (branch_id, seq) | Pull |
| interbranch_ledgerentry | (debtor_branch_id, creditor_branch_id, product_id) | Outstanding borrowings |
| catalog_barcode | (code) | Scanner lookup |
| catalog_product | GIN trigram on name | Fast fuzzy search (back-office). POS searches locally in IndexedDB. |

**Partitioning** (monthly, native PostgreSQL declarative): `stock_movement`, `audit_log`, `sync_inbound_event`. Old partitions can be detached to cheaper storage at HQ.

**Reporting:** daily summary tables (`report_daily_sales`, `report_daily_stock`) are filled by Celery after business-day close and incrementally during the day, so dashboards never scan raw ledgers.

---

## 6. Worked examples (these become test cases)

### 6.1 Crate/bottle conversion

`ProductPackaging(Tusker 500ml): crate → 24 btl`. Base unit = bottle.

| Event | Movement (btl) | Balance (btl) | Display |
|---|---|---|---|
| Opening count 10 crates | (count) | 240 | 10 crates |
| GRN 5 crates | +120 | 360 | 15 crates |
| Sold 48 bottles | −48 | 312 | **13 crates 0 btl** |
| Closing count 12 crates 20 btl = 308 | — | — | Variance **−4 btl** (−KSh 4 × cost) |

Display rule: `crates = floor(qty / 24)`, `loose = qty mod 24`. Counts can be entered in any combination of packaging units.

### 6.2 Spirits by the tot

`Product(Gilbey's Gin)`: base unit **ml**. Packaging `bottle = 750 ml`. Servings: `Single = 30 ml`, `Double = 60 ml`, `Bottle = 750 ml`.

- Theoretical yield = 750 / 30 = **25 tots** per bottle.
- Selling 1 single tot gives a `sale` movement of −30 ml at the bar-counter location.
- Stock is still one number (ml), but the count UI splits it into *sealed bottles* + *open bottle remaining*. Example: 4,830 ml = 6 sealed (4,500) + 330 ml open (≈ 0.44 bottle, ≈ 11 tots).
- At close the attendant counts 6 sealed bottles plus the open bottle visually estimated at 0.3 (225 ml), or weighs it if a scale is used. Variance = 4,725 − 4,830 = **−105 ml ≈ 3.5 tots unexplained**. This is flagged per shift and attendant.

### 6.3 Recipe deduction

`Beef plate v3`: beef 250 g, rice 150 g, cooking oil 20 ml, spices 10 g.
Selling 3 plates fires these `recipe_consumption` movements at the *Kitchen* location: beef −750 g, rice −450 g, oil −60 ml, spices −30 g, each with `source_line_id` = the order line and `recipe_version = v3`.
Cost of sale = Σ qty × WAC of each ingredient. It is stored on the line for margin reporting.

---

## 7. Transaction boundaries

| Operation | Single DB transaction contains |
|---|---|
| Add line(s) to order | order line + line event + (if fired) kitchen ticket + stock/recipe movements + balance updates + audit |
| Take payment | payment + cash movement (if cash) + order totals/status + receipt + receipt-payment links + fiscal queue row + audit |
| Void line | line status + line event + approval record + reversal movements (or wastage if prepared) + totals + audit |
| Post GRN | GRN status + movements + balances + WAC update + PO line received qty + PO status + supplier ledger (if invoiced) + audit |
| Approve count session | session status + adjustment + adjustment movements + balances + audit |
| Dispatch interbranch shipment | shipment + `interbranch_out` (lender location) + `transit_in` + transaction status + status event + audit |
| Receive interbranch shipment | shipment received qty + `transit_out` + `interbranch_in` (borrower location) + ledger entry + discrepancy + status + audit |
| Close shift | shift status/expected/counted/difference + denomination counts + audit |

Balance rows are locked with `SELECT … FOR UPDATE`, **always in ascending (location_id, product_id) order** to prevent deadlocks when several orders touch the same products.
