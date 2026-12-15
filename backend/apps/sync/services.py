import hashlib
import logging
from datetime import datetime

from django.conf import settings
from django.core.signing import BadSignature, SignatureExpired, loads as load_signed
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.accounts.models import User
from apps.core.models import Device
from apps.sales.services import Ctx, SalesError
from apps.inventory.services import StockError

from .alerts import collect_alerts, raise_alert
from .handlers import HANDLERS, EventDeferred, EventRejected
from .models import SyncAlert, SyncInboundEvent

log = logging.getLogger(__name__)


def _parse_time(value) -> datetime:
    dt = parse_datetime(value) if isinstance(value, str) else value
    if dt is None:
        raise EventRejected("occurred_at is missing or invalid")
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt)
    return dt


def process_push(device: Device, events: list[dict], sent_at=None) -> dict:
    max_batch = settings.TAIFA["SYNC_MAX_BATCH"]
    if len(events) > max_batch:
        events = events[:max_batch]
    now = timezone.now()
    if sent_at:
        sent = parse_datetime(sent_at) if isinstance(sent_at, str) else sent_at
        if sent and abs((sent - now).total_seconds()) > settings.TAIFA["CLOCK_SKEW_ALERT_SECONDS"]:
            raise_alert(device.branch, SyncAlert.Kind.CLOCK_SKEW,
                        f"Device {device} clock differs from server by {int((sent - now).total_seconds())}s",
                        subject=device, device=device)

    batch_seqs = {int(e.get("device_seq", 0)) for e in events}
    results = []
    for event in sorted(events, key=lambda e: int(e.get("device_seq", 0))):
        results.append(_apply_one(device, event, batch_seqs))

    Device.objects.filter(pk=device.pk).update(last_seen_at=now)
    return {"results": results, "server_time": now.isoformat()}


def _apply_one(device: Device, event: dict, batch_seqs: set[int]) -> dict:
    event_id = event.get("event_id")
    if not event_id:
        return {"event_id": None, "status": "rejected", "reason": "event_id missing"}
    existing = SyncInboundEvent.objects.filter(event_id=event_id).first()
    if existing:
        if existing.device_id != device.pk:
            return {"event_id": event_id, "status": "rejected", "reason": "event_id belongs to another device"}
        return {"event_id": event_id, "status": "duplicate", "original_status": existing.status,
                "alerts": existing.result.get("alerts", [])}

    seq = int(event.get("device_seq") or 0)
    etype = event.get("type", "")
    payload = event.get("payload") or {}
    try:
        occurred_at = _parse_time(event.get("occurred_at"))
        raw_proof = event.get("actor_token")
        if not isinstance(raw_proof, str):
            raise EventRejected("Missing, invalid or expired actor authentication proof")
        try:
            proof = load_signed(raw_proof, salt="taifa.offline-event", max_age=14 * 24 * 3600)
        except (BadSignature, SignatureExpired, TypeError, ValueError):
            raise EventRejected("Missing, invalid or expired actor authentication proof")
        if (not isinstance(proof, dict) or proof.get("user_id") != str(event.get("actor_user_id"))
            or proof.get("device_id") != str(device.pk)):
            raise EventRejected("Actor authentication proof does not match this user and device")
        actor = User.objects.filter(pk=event.get("actor_user_id"), organization=device.branch.organization).first()
        if actor is None:
            raise EventRejected("Unknown actor")
        expected_stamp = hashlib.sha256(actor.pin_hash.encode()).hexdigest()[:12] if actor.pin_hash else ""
        if proof.get("pin_stamp") != expected_stamp:
            raise EventRejected("Actor proof was invalidated by a PIN reset")
        handler = HANDLERS.get(etype)
        if handler is None:
            raise EventRejected(f"Unknown event type {etype}")
        ctx = Ctx(branch=device.branch, actor=actor, device=device, occurred_at=occurred_at, event_id=event_id)
        with collect_alerts() as alerts, transaction.atomic():
            if not actor.is_active:
                ctx.alert(SyncAlert.Kind.REVOKED_USER_ACTION, f"{etype} by deactivated user {actor}", actor,
                          SyncAlert.Severity.CRITICAL)
            handler(ctx, payload)
            _check_gap(device, seq, batch_seqs)
            status = SyncInboundEvent.Status.ACCEPTED_WITH_ALERT if alerts else SyncInboundEvent.Status.ACCEPTED
            SyncInboundEvent.objects.create(
                event_id=event_id, device=device, device_seq=seq, type=etype, actor=actor, payload=payload,
                occurred_at=occurred_at, status=status, result={"alerts": alerts},
            )
            Device.objects.filter(pk=device.pk, last_device_seq__lt=seq).update(last_device_seq=seq)
        return {"event_id": event_id, "status": status, "alerts": alerts}
    except EventDeferred as e:
        return {"event_id": event_id, "status": "retry", "reason": str(e)}
    except (EventRejected, SalesError, StockError, IntegrityError, KeyError, ValueError, ArithmeticError) as e:
        reason = f"{type(e).__name__}: {e}" if not isinstance(e, EventRejected) else str(e)
        return _reject(device, event_id, seq, etype, payload, event, reason)


def _reject(device, event_id, seq, etype, payload, event, reason) -> dict:
    try:
        with transaction.atomic():
            SyncInboundEvent.objects.create(
                event_id=event_id, device=device, device_seq=seq, type=etype or "?",
                actor_id=None, payload=payload, occurred_at=_safe_time(event.get("occurred_at")),
                status=SyncInboundEvent.Status.REJECTED, result={"reason": reason},
            )
            raise_alert(device.branch, SyncAlert.Kind.REJECTED_EVENT, f"{etype} from {device} rejected: {reason}",
                        device=device, event_id=event_id, severity=SyncAlert.Severity.CRITICAL)
            Device.objects.filter(pk=device.pk, last_device_seq__lt=seq).update(last_device_seq=seq)
    except IntegrityError:
        log.exception("could not store rejected event %s", event_id)
    return {"event_id": event_id, "status": "rejected", "reason": reason}


def _safe_time(value):
    try:
        return _parse_time(value)
    except EventRejected:
        return timezone.now()


def _check_gap(device: Device, seq: int, batch_seqs: set[int]):
    device.refresh_from_db(fields=["last_device_seq"])
    last = device.last_device_seq
    if seq <= last + 1:
        return
    candidates = set(range(last + 1, min(seq, last + 1001))) - batch_seqs
    if not candidates:
        return
    known = set(SyncInboundEvent.objects.filter(device=device, device_seq__in=candidates)
                .values_list("device_seq", flat=True))
    missing = sorted(candidates - known)
    if missing:
        raise_alert(device.branch, SyncAlert.Kind.SEQUENCE_GAP,
                    f"Device {device} skipped event numbers {missing[0]}–{missing[-1]} ({len(missing)} missing)",
                    subject=device, device=device)
