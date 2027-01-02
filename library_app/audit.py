from library_app.models import LibraryAuditEvent


def record_library_event(
    *,
    actor=None,
    category,
    action,
    description,
    subject=None,
    object_type="",
    object_id="",
    metadata=None,
):
    """Create a minimal operational audit event; callers must never pass secrets or private payloads."""
    return LibraryAuditEvent.objects.create(
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        subject=subject,
        category=category,
        action=action,
        description=description[:500],
        object_type=object_type[:80],
        object_id=str(object_id)[:80] if object_id is not None else "",
        metadata=metadata or {},
    )
