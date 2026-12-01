"""Generate realistic past sales for the demo branch so analytics have something to show.

    python manage.py taifa_demo_sales --days 30

Everything goes through the normal services (orders, payments, stock movements, wastage, GRNs),
so the numbers are consistent with the ledger. Demo use only.
"""
import random
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import User
from apps.catalog.models import BranchProduct, ProductServing, price_for
from apps.core.ids import uuid7
from apps.core.models import NAIROBI, Branch
from apps.inventory.models import InventoryBalance
from apps.inventory.services import post_grn, record_wastage
from apps.sales.mpesa import handle_c2b_confirmation
from apps.sales.services import Ctx, add_line, add_payment, open_order

HOURS = [12, 13, 14, 16, 17, 18, 19, 19, 20, 20, 21, 21, 21, 22, 22, 22, 23, 23, 0, 0, 1]
METHODS = ["cash"] * 4 + ["mpesa"] * 5 + ["card"]


class Command(BaseCommand):
    help = "Create past demo sales for analytics (demo branch only)"

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=30)
        parser.add_argument("--branch", default="TA")
        parser.add_argument("--seed", type=int, default=7)

    def handle(self, *args, days, branch, seed, **opts):
        rnd = random.Random(seed)
        br = Branch.objects.filter(code=branch, organization__name="Taifa Demo").first()
        if br is None:
            raise CommandError("Demo branch not found — run `taifa_seed --demo` first. This command only touches demo data.")
        staff = list(User.objects.filter(username__in=["jane", "peter"], is_active=True))
        store = User.objects.filter(username__in=["sam", "admin"]).first()
        servings = [s for s in ProductServing.objects.select_related("product").filter(
            product__organization=br.organization, is_active=True) if s.product.kind in ("stock_item", "menu_item")
            and price_for(s, br)]
        weights = [6 if "Tusker" in s.product.name else 3 if s.product.kind == "menu_item" else
                   1 if s.qty_in_base >= 750 else 2 for s in servings]
        today = br.business_day_for()
        made = 0
        for back in range(days, 0, -1):
            day = today - timedelta(days=back)
            weekend = day.weekday() >= 4
            n_orders = rnd.randint(18, 28) if weekend else rnd.randint(8, 16)
            with transaction.atomic():
                self._restock(br, day, store, rnd)
                for _ in range(n_orders):
                    hour = rnd.choice(HOURS)
                    d = day + timedelta(days=1) if hour < 6 else day
                    at = datetime.combine(d, time(hour, rnd.randint(0, 59)), tzinfo=NAIROBI)
                    ctx = Ctx(branch=br, actor=rnd.choice(staff), occurred_at=at)
                    order = open_order(ctx, order_id=uuid7(), number=f"{br.code}-DEMO-{uuid7().hex[-8:].upper()}",
                                       order_type=rnd.choice(["walk_in", "table", "bar_counter"]))
                    for s in rnd.choices(servings, weights=weights, k=rnd.randint(1, 4)):
                        add_line(ctx, order, line_id=uuid7(), serving=s, qty=rnd.choice([1, 1, 1, 2, 2, 3]))
                    order.refresh_from_db()
                    if order.total > 0:
                        method = rnd.choice(METHODS)
                        ref = f"DEMO{uuid7().hex[-6:].upper()}"
                        if method == "mpesa":  # simulate Safaricom's C2B confirmation arriving first
                            handle_c2b_confirmation({"TransID": ref, "TransAmount": str(order.total)}, branch=br)
                        add_payment(ctx, order, payment_id=uuid7(), method=method, amount=order.total, reference=ref)
                    made += 1
                if rnd.random() < 0.35:
                    self._wastage(br, day, rnd, staff)
        self.stdout.write(self.style.SUCCESS(f"Created {made} demo orders over {days} days for {br.name}."))

    def _restock(self, br, day, user, rnd):
        """Receive goods for anything running low, as a storekeeper would."""
        lines = []
        for bp in BranchProduct.objects.filter(branch=br, product__kind__in=["stock_item", "ingredient"]).select_related(
                "product", "sale_location"):
            bal = InventoryBalance.objects.filter(location=bp.sale_location, product=bp.product).first()
            on_hand = bal.qty_on_hand if bal else Decimal(0)
            target = max(bp.product.min_stock * 3, Decimal(48))
            if on_hand < target and bp.avg_cost > 0:
                qty = (target * 2 - on_hand).quantize(Decimal("1"))
                lines.append((bp, qty))
        by_loc = {}
        for bp, qty in lines:
            by_loc.setdefault(bp.sale_location, []).append(
                {"product": bp.product, "qty": qty, "unit_cost": (bp.avg_cost * Decimal(rnd.uniform(.97, 1.05))).quantize(Decimal("0.0001"))})
        at = datetime.combine(day, time(10, 30), tzinfo=NAIROBI)
        for loc, ls in by_loc.items():
            post_grn(grn_id=uuid7(), branch=br, location=loc, number=f"DEMO-GRN-{uuid7().hex[-8:].upper()}",
                     received_by=user, lines=ls, occurred_at=at)

    def _wastage(self, br, day, rnd, staff):
        bp = rnd.choice(list(BranchProduct.objects.filter(branch=br, product__kind="stock_item").select_related("product", "sale_location")))
        qty = Decimal(rnd.choice([1, 1, 2])) * (Decimal(30) if bp.product.base_unit.code == "ml" else Decimal(1))
        record_wastage(wastage_id=uuid7(), branch=br, location=bp.sale_location, recorded_by=rnd.choice(staff),
                       lines=[{"product": bp.product, "qty": qty, "reason": rnd.choice(["breakage", "spillage", "complimentary"])}],
                       occurred_at=datetime.combine(day, time(22, 15), tzinfo=NAIROBI))
