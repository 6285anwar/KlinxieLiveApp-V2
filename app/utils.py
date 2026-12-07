from app.models import ActivityLog_db


def log_activity(
    actor_name,
    action,
    module,
    comment,
    source=None,
):
    try:
        ActivityLog_db.objects.create(
            actor_name=str(actor_name or "System"),
            action=action,
            module=module or "General",
            comment=comment,
            source=source or "Unknown",
        )
    except Exception as e:
        print(f"Activity log failed: {e}")