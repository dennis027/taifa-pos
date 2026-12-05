"""Boot step for the hosted API (Render + Neon), run by deploy/render-start.sh after migrate.

    python manage.py taifa_hosted_boot

- Seeds permissions, units and default roles (as `taifa_seed`).
- With SEED_DEMO=true, also creates the demo organization once (as `taifa_seed --demo`).
- With ADMIN_PASSWORD set, creates the ADMIN_USERNAME superuser (default "admin"), or resets its password,
  on every boot. This replaces the demo's published admin password. ADMIN_PIN, if set, resets its POS PIN.
"""
import os

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.accounts.models import User


def env_bool(name: str) -> bool:
    return os.environ.get(name, "").lower() in {"1", "true", "yes", "on"}


class Command(BaseCommand):
    help = "Seed and set the admin account from the environment (hosted deployment)"

    def handle(self, *args, **opts):
        if env_bool("SEED_DEMO"):
            call_command("taifa_seed", demo=True)
        else:
            call_command("taifa_seed")
        self.ensure_admin()

    @transaction.atomic
    def ensure_admin(self):
        username = os.environ.get("ADMIN_USERNAME", "admin").strip()
        password = os.environ.get("ADMIN_PASSWORD", "")
        pin = os.environ.get("ADMIN_PIN", "").strip()
        if not password:
            self.stdout.write("ADMIN_PASSWORD is not set: admin account left unchanged.")
            return
        user = User.objects.filter(username=username).first()
        created = user is None
        if created:
            user = User(username=username, full_name="System Admin")
        user.is_superuser = user.is_staff = user.is_active = True
        user.set_password(password)
        if pin:
            user.set_pin(pin)
        user.save()
        self.stdout.write(self.style.SUCCESS(f"Admin account '{username}' {'created' if created else 'updated'}."))
