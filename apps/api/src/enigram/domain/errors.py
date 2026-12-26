class EnigramError(Exception):
    """Base error with a message the user can act on. `code` is what a client may branch on: a
    published code never changes its meaning (docs/reference/errors.md). `fix` is one sentence on
    what to do about it, when that is known."""

    code = "failed"
    fix: str | None = None

    def __init__(self, message: str = "", *, code: str | None = None, fix: str | None = None):
        super().__init__(message)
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
