import hashlib
import json

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models
from django.utils import timezone

from apps.core.ids import uuid7


class ImmutableError(Exception):
    pass


class ImmutableModel(models.Model):
    """Rows can be inserted, never updated or deleted (also enforced by DB trigger on PostgreSQL)."""

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableError(f"{type(self).__name__} rows are immutable")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableError(f"{type(self).__name__} rows are immutable")


class AuditLog(ImmutableModel):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    branch = models.ForeignKey("core.Branch", on_delete=models.PROTECT, null=True, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    device = models.ForeignKey("core.Device", on_delete=models.PROTECT, null=True, blank=True)
    action = models.CharField(max_length=80, db_index=True)
    entity_type = models.CharField(max_length=60)
    entity_id = models.CharField(max_length=64)
    before = models.JSONField(null=True, blank=True, encoder=DjangoJSONEncoder)
    after = models.JSONField(null=True, blank=True, encoder=DjangoJSONEncoder)
    reason = models.CharField(max_length=300, blank=True)
    reference = models.CharField(max_length=64, blank=True, help_text="Origin event id / document number")
    occurred_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)
    hash = models.CharField(max_length=64, editable=False)

    class Meta:
        indexes = [
            models.Index(fields=["branch", "occurred_at"]),
            models.Index(fields=["entity_type", "entity_id"]),
            models.Index(fields=["user", "occurred_at"]),
        ]

    def save(self, *args, **kwargs):
        if self._state.adding and not self.hash:
            body = json.dumps(
                [str(self.id), self.action, self.entity_type, self.entity_id, self.before, self.after,
                 str(self.user_id), str(self.occurred_at)],
                cls=DjangoJSONEncoder, sort_keys=True,
            )
            self.hash = hashlib.sha256(body.encode()).hexdigest()
        super().save(*args, **kwargs)


def audit(action: str, entity, *, user=None, device=None, branch=None, before=None, after=None,
          reason: str = "", reference: str = "", occurred_at=None, entity_type: str | None = None):
    return AuditLog.objects.create(
        action=action,
        entity_type=entity_type or type(entity).__name__,
        entity_id=str(getattr(entity, "pk", entity)),
        user=user if getattr(user, "pk", None) else None,
        device=device,
        branch=branch,
        before=before,
        after=after,
        reason=reason[:300],
        reference=str(reference)[:64],
        occurred_at=occurred_at or timezone.now(),
    )
