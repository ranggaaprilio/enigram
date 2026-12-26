"""is_temporary and fix_for: which failures make the worker try a job again, and what a failed
job tells people to do."""

import httpx
import openai
import pytest
from botocore.exceptions import ClientError, EndpointConnectionError, NoCredentialsError
from voyageai import error as voyage

from enigram.application.repo_sync import git_failure
from enigram.domain.errors import (
    FIX_NO_STORAGE_KEY,
    FIX_REFUSED,
    FIX_TEMPORARY,
    EnigramError,
    ProviderUnavailableError,
    fix_for,
    is_temporary,
)

REQUEST = httpx.Request("POST", "https://x")


def _status(code):
    return openai.APIStatusError("no", response=httpx.Response(code, request=REQUEST), body=None)


def _s3(code):
    return ClientError({"ResponseMetadata": {"HTTPStatusCode": code}}, "PutObject")


@pytest.mark.parametrize(
    ("error", "temporary"),
    [
        (TimeoutError(), True),
        (ConnectionResetError(), True),
        (httpx.ReadTimeout("slow"), True),
        (openai.APIConnectionError(request=REQUEST), True),
        (_status(429), True),
        (_status(503), True),
        (_status(400), False),
        (_status(401), False),
        (voyage.RateLimitError("slow down"), True),
        (voyage.AuthenticationError("key", http_status=401), False),
        (_s3(503), True),
        (_s3(403), False),
        (EndpointConnectionError(endpoint_url="http://s3"), True),
        (NoCredentialsError(), False),
        (EnigramError("no such file"), False),
        (ValueError("bug"), False),
    ],
)
def test_is_temporary_also_through_the_error_that_names_the_provider(error, temporary):
    assert is_temporary(error) is temporary
    try:
        raise EnigramError(f"chat failed: {error}") from error
    except EnigramError as wrapped:
        assert is_temporary(wrapped) is temporary


@pytest.mark.parametrize(
    ("stderr", "temporary"),
    [
        ("fatal: unable to access 'https://x/': Could not resolve host: x", True),
        ("fatal: unable to access 'https://x/': The requested URL returned error: 503", True),
        ("error: RPC failed\nfatal: early EOF", True),
        ("fatal: unable to access 'https://x/': The requested URL returned error: 403", False),
        ("fatal: Remote branch v9 not found in upstream origin", False),
        ("fatal: could not read Username for 'https://x'", False),
    ],
)
def test_git_failures(stderr, temporary):
    assert is_temporary(git_failure("clone", stderr, "https://x/org/app", None)) is temporary


@pytest.mark.parametrize(
    ("error", "fix"),
    [
        (_status(401), FIX_REFUSED),
        (_s3(403), FIX_REFUSED),
        (NoCredentialsError(), FIX_NO_STORAGE_KEY),
        (httpx.ConnectError("down"), FIX_TEMPORARY),
        (ProviderUnavailableError("no model"), ProviderUnavailableError.fix),
        (EnigramError("odd", fix="Do this."), "Do this."),
        (ValueError("bug"), None),
    ],
)
def test_fix_for_also_through_the_error_that_names_the_provider(error, fix):
    assert fix_for(error) == fix
    try:
        raise EnigramError(f"chat failed: {error}") from error
    except EnigramError as wrapped:
        assert fix_for(wrapped) == fix


@pytest.mark.parametrize(
    ("stderr", "token", "words"),
    [
        ("fatal: Remote branch v9 not found in upstream origin", None, "branch or tag"),
        ("fatal: could not read Username for 'https://x'", None, "private repository"),
        ("fatal: Authentication failed for 'https://x'", "secret", "access token"),
    ],
)
def test_git_failures_say_what_to_do(stderr, token, words):
    assert words in fix_for(git_failure("clone", stderr, "https://x/org/app", token))
