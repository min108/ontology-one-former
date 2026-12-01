"""Content-free diagnostics shared by the evaluation CLI and signed business scorers."""


class EvaluationMismatch(Exception):
    """A content-free diagnostic originating inside the scoring harness."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise EvaluationMismatch(reason)
