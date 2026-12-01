from contextvars import ContextVar

from .models import SyncAlert

# Alerts raised while applying one event are collected here so the push response can report them.
_collector: ContextVar[list | None] = ContextVar("alert_collector", default=None)


def raise_alert(branch, kind, message, *, subject=None, severity=SyncAlert.Severity.WARNING, event_id=None,
                device=None) -> SyncAlert:
    alert = SyncAlert.objects.create(
        branch=branch, kind=kind, message=message[:400], severity=severity,
        subject_type=type(subject).__name__ if subject is not None else "",
        subject_id=str(getattr(subject, "pk", "")) if subject is not None else "",
        event_id=event_id, device=device,
    )
    bucket = _collector.get()
    if bucket is not None:
        bucket.append({"kind": kind, "message": alert.message})
    return alert


class collect_alerts:
    def __enter__(self):
        self.alerts: list = []
        self._token = _collector.set(self.alerts)
        return self.alerts

    def __exit__(self, *exc):
        _collector.reset(self._token)
