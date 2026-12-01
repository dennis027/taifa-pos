from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Organization


@receiver(post_save, sender=Organization)
def organization_created(sender, instance, created, raw=False, **kwargs):
    if created and not raw:
        from .seeding import seed_organization_defaults

        transaction.on_commit(lambda: seed_organization_defaults(instance))
