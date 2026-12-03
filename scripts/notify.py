"""Notifications are disabled. Password handover uses protected state files only."""
def send_notification(subject, body):
    raise RuntimeError("Email notifications are not configured in this beta")
