"""Wire examples for sign-in administration and operations."""

INTRANET = {"user.import": ("L3", "admin.users", {"action": "preview", "format": "csv", "content": "YQ=="})}

INTRANET["user.handoff"] = ("L3", "admin.users", {"action": "list", "user_id": "workforce-user"})
