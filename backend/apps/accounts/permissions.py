"""Permission catalogue. Roles are configurable bundles of these codes (see seed)."""

PERMISSIONS: dict[str, str] = {
    # POS / sales
    "pos.access": "Use the POS terminal",
    "sales.take_payment": "Take payments",
    "sales.discount": "Apply discounts (up to role limit %)",
    "sales.discount.unlimited": "Apply discounts above the role limit",
    "sales.void_line": "Void order lines after they were committed (printed/paid)",
    "sales.cancel_order": "Cancel orders",
    "sales.complimentary": "Mark items complimentary",
    "sales.price_override": "Sell at a price different from the price list",
    "sales.sell_unavailable": "Sell items that are out of stock / missing ingredients",
    "sales.refund": "Issue refunds",
    "sales.view_all": "View all sales (not just own)",
    # Cash
    "cash.open_shift": "Open and close own cashier shift",
    "cash.withdrawal": "Authorize cash withdrawals / drops",
    "cash.expense": "Pay expenses from the drawer",
    "cash.review_shift": "Review and approve closed shifts",
    "cash.reopen_shift": "Reopen closed shifts",
    # Inventory
    "inventory.view": "View stock levels",
    "inventory.receive": "Receive goods (GRN)",
    "inventory.wastage": "Record wastage",
    "inventory.wastage.approve": "Approve wastage",
    "inventory.count": "Perform stock counts",
    "inventory.count.approve": "Approve stock counts and post adjustments",
    "inventory.transfer": "Transfer stock between locations",
    # Catalogue / admin
    "catalog.manage": "Manage products, prices and recipes",
    "reports.view": "View management reports",
    "admin.users": "Manage users and roles",
    "admin.devices": "Register and revoke devices",
    "sync.resolve_alerts": "Resolve sync and stock alerts",
}

ALL = list(PERMISSIONS)

DEFAULT_ROLES: dict[str, dict[str, float | None]] = {
    "Super Administrator": {code: None for code in ALL},
    "Business Manager": {code: None for code in ALL if not code.startswith("admin.")}
    | {"admin.devices": None},
    "Storekeeper": {
        "inventory.view": None, "inventory.receive": None, "inventory.wastage": None,
        "inventory.count": None, "inventory.transfer": None,
    },
    "Cashier": {
        "pos.access": None, "sales.take_payment": None, "sales.discount": 5,
        "cash.open_shift": None, "inventory.view": None,
    },
    "Bar Attendant": {
        "pos.access": None, "sales.take_payment": None, "cash.open_shift": None,
        "inventory.view": None, "inventory.wastage": None, "inventory.count": None,
    },
    "Waiter": {"pos.access": None},
    "Kitchen Staff": {"inventory.view": None, "inventory.wastage": None},
    "Accountant": {
        "reports.view": None, "cash.review_shift": None, "sales.view_all": None, "inventory.view": None,
    },
}
