class ToolError(Exception):
    """Expected error that is safe to expose in a structured tool result."""

    code = "tool_error"
    retryable = False

    def __init__(self, message: str, *, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class ToolNotFoundError(ToolError):
    code = "resource_not_found"


class ToolAuthorizationError(ToolError):
    code = "forbidden"


class ToolConflictError(ToolError):
    code = "idempotency_conflict"


class ToolTransientError(ToolError):
    code = "temporarily_unavailable"
    retryable = True


class ToolTimeoutError(ToolError):
    code = "tool_timeout"
    retryable = True
