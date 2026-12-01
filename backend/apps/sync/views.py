from django.utils import timezone
from rest_framework import permissions
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.core.api import branch_for, require_perm
from apps.core.devices import DeviceAuthentication

from .models import SyncAlert
from .pull import build_pull
from .services import process_push


@api_view(["POST"])
@authentication_classes([DeviceAuthentication])
@permission_classes([permissions.IsAuthenticated])
def push(request):
    events = request.data.get("events")
    if not isinstance(events, list):
        raise ValidationError({"events": "list required"})
    return Response(process_push(request.device, events, request.data.get("sent_at")))


@api_view(["GET"])
@authentication_classes([DeviceAuthentication])
@permission_classes([permissions.IsAuthenticated])
def pull(request):
    return Response(build_pull(request.device, request.query_params.get("since")))


@api_view(["GET"])
@authentication_classes([])
@permission_classes([permissions.AllowAny])
def health(request):
    return Response({"ok": True, "time": timezone.now().isoformat()})


@api_view(["GET", "POST"])
@permission_classes([permissions.IsAuthenticated, require_perm("sync.resolve_alerts")])
def alerts(request):
    branch = branch_for(request)
    if request.method == "POST":
        ids = request.data.get("ids") or []
        n = SyncAlert.objects.filter(branch=branch, pk__in=ids, resolved=False).update(
            resolved=True, resolved_by=request.user, resolved_at=timezone.now(),
            resolution_note=str(request.data.get("note", ""))[:300])
        return Response({"resolved": n})
    qs = SyncAlert.objects.filter(branch=branch)
    if request.query_params.get("all") != "1":
        qs = qs.filter(resolved=False)
    return Response([
        {"id": str(a.pk), "kind": a.kind, "kind_label": a.get_kind_display(), "severity": a.severity,
         "message": a.message, "subject_type": a.subject_type, "subject_id": a.subject_id,
         "created_at": a.created_at.isoformat(), "resolved": a.resolved, "device": str(a.device) if a.device else None}
        for a in qs[:300]
    ])
