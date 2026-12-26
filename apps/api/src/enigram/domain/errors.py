class EnigramError(Exception):
    """Base error with a message the user can act on. `code` is what a client may branch on: a
    published code never changes its meaning (docs/reference/errors.md). `fix` is one sentence on
    what to do about it, when that is known. `temporary`: it may well pass by itself, so the
    worker tries the job again (is_temporary)."""

    code = "failed"
    fix: str | None = None

    def __init__(
        self,
        message: str = "",
        *,
        code: str | None = None,
        fix: str | None = None,
        temporary: bool = False,
    ):
        super().__init__(message)
        self.temporary = temporary
        self.code = code or self.code
        self.fix = fix or self.fix


class ProviderUnavailableError(EnigramError):
    """A model provider is unreachable, rejected the API key, or lacks a configured model."""

    code = "provider_unavailable"
    fix = "Try again later; if it stays, an admin checks the provider's address, key and models."


class Forbidden(EnigramError):
    """The caller's API key may not make this change."""

    code = "not_allowed"


class NotFound(EnigramError):
    """The thing asked for does not exist."""

    code = "not_found"


class WorkspaceNotFound(NotFound):
    """No such workspace, or the caller is no member of it (the two look the same)."""

    code = "workspace_not_found"
    fix = "Use one of your workspaces: GET /workspaces, or the MCP tool list_workspaces."


class RoleTooLow(Forbidden):
    """The caller's role in the workspace is below the one this needs."""

    code = "role_too_low"
    fix = "Ask an admin of the workspace for that role."


class InvalidArgument(EnigramError):
    """An argument is outside what this accepts; the message says what it accepts."""

    code = "invalid_argument"


class RepoNotIndexed(EnigramError):
    """The repository (or this ref of it) is not in the workspace's index."""

    code = "repo_not_indexed"
    fix = "Use an indexed repository, or have a maintainer index this one (POST /repos)."


class NotConfigured(EnigramError):
    """The server runs without the part this needs; asking again does not help."""

    code = "not_configured"


# Failures of the network or a busy service, by class name: the domain cannot import the SDKs
# that raise them (httpx, openai, voyageai, botocore, asyncpg).
_TEMPORARY_ERRORS = frozenset(
    {
        "TransportError",
        "APIConnectionError",
        "Timeout",
        "TryAgain",
        "RateLimitError",
        "ServerError",
        "ServiceUnavailableError",
        "EndpointConnectionError",
        "ConnectionClosedError",
        "HTTPClientError",
        "PostgresConnectionError",
        "CannotConnectNowError",
    }
)


def temporary_status(status: object) -> bool:
    """An HTTP status that may differ on the next try: a timeout, a rate limit, a server error."""
    return isinstance(status, int) and (status in (408, 429) or 500 <= status <= 599)


def is_temporary(error: BaseException | None) -> bool:
    """`error` or one it was raised from is a timeout, a lost connection, a 429 or a 5xx, or was
    marked `temporary` where it was raised. Anything else would fail the same way again."""
    while error is not None:
        response = getattr(error, "response", None)  # botocore's ClientError: a dict
        meta = response.get("ResponseMetadata", {}) if isinstance(response, dict) else {}
        statuses = (
            getattr(error, "status_code", None),
            getattr(error, "http_status", None),
            meta.get("HTTPStatusCode"),
        )
        if (
            getattr(error, "temporary", False)
            or isinstance(error, TimeoutError | ConnectionError)
            or any(temporary_status(s) for s in statuses)
            or any(c.__name__ in _TEMPORARY_ERRORS for c in type(error).__mro__)
        ):
            return True
        error = error.__cause__
    return False
