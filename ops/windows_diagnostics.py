"""Closed-set failure diagnostics shared by the launcher and its isolated child."""

from pathlib import Path

# Values below are package source locations. Never send error messages, SQL, paths or frame locals.
FAILURE_COMPONENTS = frozenset(
    {
        "backup",
        "recovery_schema",
        "migrations",
        "provision",
        "system",
        "store",
        "db",
        "restore_backup",
        "platform_io",
        "windows_initialize",
        "maintenance",
    }
)
FAILURE_TYPES = frozenset(
    {
        "BackupError",
        "RuntimeError",
        "ValueError",
        "KeyError",
        "TypeError",
        "UnicodeDecodeError",
        "PermissionError",
        "FileNotFoundError",
        "FileExistsError",
        "OSError",
        "OperationalError",
        "InternalError",
        "ProgrammingError",
        "IntegrityError",
        "DataError",
        "ModuleNotFoundError",
        "ImportError",
    }
)


def failure_location(error: Exception) -> str:
    root = Path(__file__).resolve().parents[1]
    component, line = "unknown", 0
    caller, caller_line = "", 0
    frame = error.__traceback__
    while frame:
        file = Path(frame.tb_frame.f_code.co_filename)
        if file.stem in FAILURE_COMPONENTS and file.is_relative_to(root):
            if file.stem == "platform_io" and component not in {"platform_io", "unknown"}:
                caller, caller_line = component, line
            component, line = file.stem, frame.tb_lineno
        frame = frame.tb_next
    category = type(error).__name__
    code = getattr(error, "winerror", None) or getattr(error, "errno", None)
    if (
        code is None
        and category in {"OperationalError", "InternalError", "ProgrammingError", "IntegrityError", "DataError"}
        and error.args
    ):
        code = error.args[0]
    location = "LOCAL_INIT {} {} {} {}".format(
        component,
        line,
        category if category in FAILURE_TYPES else "Other",
        code if type(code) is int and 0 <= code < 65536 else 0,
    )
    return location + (f" {caller} {caller_line}" if caller and component == "platform_io" else "")
