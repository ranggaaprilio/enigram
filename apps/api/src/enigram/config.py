import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

from enigram.domain.budget import (
    DEFAULT_DAILY_TOKEN_BUDGET,
    DEFAULT_MAX_TOKENS_PER_JOB,
    DEFAULT_PER_KEY_DAILY_TOKENS,
)
from enigram.domain.errors import EnigramError

# LightRAG re-chunks anything longer than this. Docling chunks are capped at
# CHUNK_MAX_TOKENS and both Docling and LightRAG count with tiktoken (cl100k_base), so the
# 1.5x margin is only a safety net that keeps one Docling chunk == one LightRAG chunk.
LIGHTRAG_CHUNK_TOKEN_SIZE = 1200

# off sends thinking.type=disabled to a DeepSeek endpoint; on leaves its thinking on. Other
# endpoints get no thinking parameter either way.
THINKING_MODES = ("off", "on")

# Chat completions: any /v1/chat/completions endpoint (DeepSeek, OpenAI, OpenRouter, Ollama,
# vLLM, ...) at <PREFIX>_BASE_URL with <PREFIX>_MODEL; what the model must support:
# docs/getting-started/model-providers.md. Embeddings come from EMBED_PROVIDER (DeepSeek serves
# no embedding model). The provider name is derived from the base URL (provider_name).
DEEPSEEK_HOST = "api.deepseek.com"
# Settings from before DeepSeek became one OpenAI-compatible endpoint; from_env refuses them.
LEGACY_LLM_VARS = {
    "DEEPSEEK_API_KEY": (
        "renamed to LLM_API_KEY; also set LLM_BASE_URL=https://api.deepseek.com and LLM_MODEL"
    ),
    "LLM_PROVIDER": "no longer used; the provider follows LLM_BASE_URL",
    "JUDGE_PROVIDER": "no longer used; the judge's provider follows JUDGE_BASE_URL",
}
# The OpenAI SDK refuses an empty key; local servers (Ollama, vLLM) accept any value.
NO_API_KEY = "unused"
# voyage, or openai-compatible: any /v1/embeddings endpoint at EMBED_BASE_URL. The Voyage
# model defaults do not apply there, so EMBED_MODEL, EMBED_DIM, CODE_EMBED_MODEL and
# CODE_EMBED_DIM must be set.
EMBED_PROVIDERS = ("voyage", "openai-compatible")
DEFAULT_EMBED_MODEL = "voyage-4-lite"
# Code text (flow summaries, symbols) for the semantic part of search_code.
DEFAULT_CODE_EMBED_MODEL = "voyage-code-4"
# search_code reranks its candidates with this Voyage model (plans/retrieval-accuracy.md, R2a);
# CODE_RERANK_MODEL=off turns it off. openai-compatible embeddings have no reranker.
DEFAULT_CODE_RERANK_MODEL = "rerank-2.5"
# The Docling chunker's tokenizer, recorded in the manifest by guard_chunk_settings.
CHUNK_TOKENIZER = "tiktoken:cl100k_base"

# The index, manifest and chunks live in PostgreSQL (pgvector) only: nothing durable on local
# disk (plans/stateless.md, S7). STORAGE_BACKEND chose between files and Postgres before that.
STORAGE_BACKEND_GONE = "STORAGE_BACKEND is no longer used (Postgres is the only storage)."

# The decision layer: Jev (TypeSafe System One) with the LLM judge as automatic fallback,
# or the judge alone (the default when DECISION_PROVIDER is empty).
DECISION_PROVIDERS = ("jev", "llm_judge")
JEV_BASE_URL = "https://api.typesafe.ai/v1"
JEV_DEFAULT_MODEL = "jev-latest"

MIN_API_KEY_LENGTH = 16

# Hosts `index_repo` may clone from (https only), so a key holder cannot make the worker fetch
# from the private network.
DEFAULT_REPO_HOSTS = ("github.com", "gitlab.com", "bitbucket.org", "codeberg.org")
DEFAULT_CODE_MAX_FILES = 2000  # the v1 repository size of the code graph PRD
DEFAULT_CODE_MAX_LOC = 50_000


def provider_name(base_url: str) -> str:
    """The provider name for an endpoint: deepseek for DeepSeek's API (which needs its thinking
    switch), else openai-compatible. Recorded in the index manifest, so it keeps the value the
    old LLM_PROVIDER setting had."""
    return "deepseek" if urlparse(base_url).hostname == DEEPSEEK_HOST else "openai-compatible"


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise EnigramError(f"{name} is not set. Copy .env.example to .env and fill it in.")
    return value


def _code_rerank_model(embed_provider: str) -> str:
    """CODE_RERANK_MODEL, DEFAULT_CODE_RERANK_MODEL on Voyage when unset, "" when off or not on
    Voyage (the reranker is a Voyage endpoint)."""
    raw = os.environ.get("CODE_RERANK_MODEL", "").strip()
    if embed_provider != "voyage" or raw.lower() == "off":
        return ""
    return raw or DEFAULT_CODE_RERANK_MODEL


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as e:
        raise EnigramError(f"{name} must be an integer, got {raw!r}") from e


def _on_off(name: str) -> bool:
    value = os.environ.get(name, "").strip().lower() or "off"
    if value not in ("on", "off"):
        raise EnigramError(f"{name} must be on or off, got {value!r}")
    return value == "on"


def _shutdown_grace_secs() -> int:
    value = _int("SHUTDOWN_GRACE_SECS", 30)
    if value < 0:
        raise EnigramError(f"SHUTDOWN_GRACE_SECS must be 0 or more, got {value}")
    return value


def _blob_url() -> str:
    value = os.environ.get("BLOB_URL", "").strip().rstrip("/")
    if not value:
        raise EnigramError(
            "BLOB_URL is required: s3://bucket[/prefix] on an S3-compatible store "
            "(source files are no longer kept in DATA_DIR/books)"
        )
    if not (value.startswith("s3://") and value[len("s3://") :].split("/")[0]):
        raise EnigramError(f"BLOB_URL must be s3://bucket[/prefix], got {value!r}")
    return value


def _verify_answers() -> bool:
    return _on_off("VERIFY_ANSWERS")


BADGE_ORIGINS = ("code", "summary", "human", "document")


def _verify_badges() -> tuple[str, ...]:
    names = tuple(
        n.strip().lower() for n in os.environ.get("VERIFY_BADGES", "").split(",") if n.strip()
    )
    unknown = [n for n in names if n not in BADGE_ORIGINS]
    if unknown:
        raise EnigramError(
            f"VERIFY_BADGES takes {', '.join(BADGE_ORIGINS)}, got {', '.join(unknown)}"
        )
    return names


@dataclass(frozen=True)
class OidcConfig:
    issuer: str  # https://accounts.google.com, https://login.microsoftonline.com/<tenant>/v2.0
    client_id: str
    client_secret: str = field(repr=False)
    redirect_url: str  # https://<web host>/api/auth/callback, registered at the provider
    # Email domains that may sign in (lowercase); ("*",) lets every account of the issuer in,
    # for a provider that is already one organisation's (an Entra tenant, Keycloak).
    allowed_domains: tuple[str, ...]
    session_days: int


def _oidc() -> OidcConfig | None:
    issuer = os.environ.get("OIDC_ISSUER", "").strip().rstrip("/")
    if not issuer:
        return None
    values = {
        name: os.environ.get(name, "").strip()
        for name in ("OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET", "OIDC_REDIRECT_URL")
    }
    missing = [name for name, value in values.items() if not value]
    domains = tuple(
        d.strip().lower().lstrip("@")
        for d in os.environ.get("OIDC_ALLOWED_DOMAINS", "").split(",")
        if d.strip()
    )
    if not domains:
        missing.append("OIDC_ALLOWED_DOMAINS")
    if missing:
        raise EnigramError(f"OIDC_ISSUER is set, so set {', '.join(missing)} too")
    days = int(os.environ.get("SESSION_DAYS", "").strip() or 7)
    if days < 1:
        raise EnigramError("SESSION_DAYS must be at least 1")
    return OidcConfig(
        issuer=issuer,
        client_id=values["OIDC_CLIENT_ID"],
        client_secret=values["OIDC_CLIENT_SECRET"],
        redirect_url=values["OIDC_REDIRECT_URL"],
        allowed_domains=domains,
        session_days=days,
    )


def _api_keys(raw: str) -> tuple[tuple[str, str], ...]:
    """`name:key,name2:key2` -> ((name, key), ...); errors name the item, never the key."""
    keys: list[tuple[str, str]] = []
    for pos, item in enumerate((i.strip() for i in raw.split(",")), start=1):
        if not item:
            continue
        name, sep, key = (part.strip() for part in item.partition(":"))
        if not sep or not name or not key:
            raise EnigramError(f"ENIGRAM_API_KEYS item {pos} must be name:key")
        if len(key) < MIN_API_KEY_LENGTH:
            raise EnigramError(
                f"ENIGRAM_API_KEYS key {name!r} is shorter than {MIN_API_KEY_LENGTH} characters"
            )
        if any(name == n for n, _ in keys):
            raise EnigramError(f"ENIGRAM_API_KEYS has the name {name!r} twice")
        if any(key == k for _, k in keys):
            raise EnigramError(f"ENIGRAM_API_KEYS key {name!r} repeats an earlier key")
        keys.append((name, key))
    return tuple(keys)


@dataclass(frozen=True)
class Config:
    llm_provider: str
    llm_base_url: str
    llm_api_key: str = field(repr=False)
    llm_model: str
    embed_model: str
    embed_dim: int
    embed_max_tokens: int
    code_embed_model: str
    code_embed_dim: int
    code_rerank_model: str  # "" = no reranking
    embed_provider: str
    embed_base_url: str  # "" for voyage
    embed_api_key: str = field(repr=False)  # "" for voyage
    voyage_api_key: str = field(repr=False)  # "" unless EMBED_PROVIDER=voyage
    chunk_max_tokens: int
    llm_max_async: int
    llm_max_tokens: int
    judge_provider: str
    judge_base_url: str
    judge_api_key: str = field(repr=False)
    judge_model: str
    judge_max_tokens: int
    max_parallel_insert: int
    thinking_mode: str
    postgres_database: str
    workspace: str
    # (name, key) pairs from ENIGRAM_API_KEYS; empty means the API is open.
    api_keys: tuple[tuple[str, str], ...] = field(repr=False)
    repo_hosts: tuple[str, ...]
    # API key names that may verify, reject or reassign any annotation (ANNOTATION_VERIFIERS);
    # a note's owner always may.
    annotation_verifiers: tuple[str, ...]
    # Seconds between `git ls-remote` checks of indexed repositories by the worker; 0 = off.
    repo_poll_secs: int
    # Largest repository the code graph indexes, TypeScript and JavaScript files together
    # (CODE_MAX_FILES, CODE_MAX_LOC; 0 = off); a larger one fails before the sidecar runs. Cost
    # and memory grow with the repository.
    code_max_files: int
    code_max_loc: int
    # Fernet key that encrypts the access tokens of private repositories (REPO_CREDENTIALS_KEY);
    # empty: only public repositories can be indexed.
    repo_credentials_key: str = field(repr=False)
    # Per-person login for the web UI (plans/rbac.md, R4): an OpenID Connect provider. Empty
    # issuer: no login, the UI uses ENIGRAM_WEB_KEY as before.
    oidc: "OidcConfig | None"
    # Token caps counted from every provider call (0 = off): per worker job, per day for the
    # whole workspace (jobs and queries), and per API key per day on the query path.
    max_tokens_per_job: int
    daily_token_budget: int
    per_key_daily_tokens: int
    # The decision layer (DECISION_PROVIDER): jev = TypeSafe System One (TYPESAFE_API_KEY,
    # JEV_MODEL, JEV_BASE_URL) with the LLM judge as automatic fallback; llm_judge (the
    # default) = the judge only.
    decision_provider: str
    jev_api_key: str = field(repr=False)
    jev_model: str
    jev_base_url: str
    data_dir: Path
    # Bare partial clones the code agent reads source from (application/repo_store.py).
    repo_store: Path
    log_level: str
    # The ts-morph sidecar (tools/ts-graph) that parses TypeScript repositories.
    ts_graph_dir: Path
    # CODE_JAVASCRIPT=on: a repository with a package.json or jsconfig.json and JavaScript files
    # (no tsconfig.json needed) gets a code graph too; the sidecar runs with --javascript
    # (plans/javascript-support.md). Off by default until it is measured (J5).
    code_javascript: bool = False
    # VERIFY_ANSWERS=on: every answer's claim sentences are judged against the text of their
    # citations by the decision layer, recorded in extra["verification"] only (off by default:
    # it sends that text to the decision provider and costs a call per answer).
    verify_answers: bool = False
    # PII_LLM=on: at index, the chat model judges the SQL columns the PII name rules leave open,
    # one call per table, reused while the table is unchanged (plans/ontology-features.md, D2b).
    # Off by default: it spends index tokens and its umami measurement uses draft labels.
    pii_llm: bool = False
    # VERIFY_BADGES=code,document: the origins whose sentences may show their verdict (web, API,
    # CLI, MCP). Empty (default): verdicts stay in the trace. Name an origin only after its
    # measurement passed (plans/answer-verification.md).
    verify_badges: tuple[str, ...] = ()
    # Where uploaded and repository-synced source files live (plans/stateless.md, S2):
    # s3://bucket[/prefix] on any S3-compatible store (AWS_* credentials, AWS_ENDPOINT_URL for
    # MinIO or SeaweedFS). Required: nothing durable on local disk (plans/stateless.md, S7).
    blob_url: str = ""
    # Seconds the API waits on shutdown (SIGTERM) for open connections, then again for chat
    # answers still running, before it exits (plans/stateless.md, S6); 0 = no wait.
    shutdown_grace_secs: int = 30

    @classmethod
    def from_env(cls, dotenv_path: Path | None = None) -> "Config":
        load_dotenv(dotenv_path)
        data_dir = Path(os.environ.get("DATA_DIR", "./data")).expanduser()
        thinking_mode = os.environ.get("THINKING_MODE", "off").strip() or "off"
        if thinking_mode not in THINKING_MODES:
            raise EnigramError(
                f"THINKING_MODE must be one of {THINKING_MODES}, got {thinking_mode!r}"
            )
        legacy = [f"{k} {why}" for k, why in LEGACY_LLM_VARS.items() if os.environ.get(k)]
        if legacy:
            raise EnigramError("Update .env:\n" + "\n".join(f"  - {line}" for line in legacy))

        def endpoint(
            prefix: str, fallback: tuple[str, str, str] = ("", "", "")
        ) -> tuple[str, str, str]:
            """(base_url, api_key, model) for <prefix>_*; `fallback` fills what is unset."""
            base_fallback, key_fallback, model_fallback = fallback
            base_url = os.environ.get(f"{prefix}_BASE_URL", "").strip().rstrip("/")
            base_url = base_url or base_fallback
            if not base_url:
                raise EnigramError(f"{prefix}_BASE_URL is not set.")
            model = os.environ.get(f"{prefix}_MODEL", "").strip() or model_fallback
            if not model:
                raise EnigramError(f"{prefix}_MODEL is not set.")
            api_key = os.environ.get(f"{prefix}_API_KEY", "").strip() or key_fallback
            if not api_key and provider_name(base_url) == "deepseek":
                raise EnigramError(f"{prefix}_API_KEY is not set ({base_url} needs one).")
            return base_url, api_key or NO_API_KEY, model

        llm_base_url, llm_api_key, llm_model = endpoint("LLM")
        llm_provider = provider_name(llm_base_url)
        # The judge defaults to the generator; set JUDGE_* so a model never grades its own answers.
        # Another JUDGE_BASE_URL does not inherit the generator's key.
        judge_base = os.environ.get("JUDGE_BASE_URL", "").strip().rstrip("/")
        same = judge_base in ("", llm_base_url)
        judge_base_url, judge_api_key, judge_model = endpoint(
            "JUDGE",
            (llm_base_url, llm_api_key if same else "", llm_model),
        )
        judge_provider = provider_name(judge_base_url)
        llm_max_tokens = _int("LLM_MAX_TOKENS", 2048)
        embed_provider = os.environ.get("EMBED_PROVIDER", "voyage").strip() or "voyage"
        if embed_provider not in EMBED_PROVIDERS:
            raise EnigramError(
                f"EMBED_PROVIDER must be one of {EMBED_PROVIDERS}, got {embed_provider!r}"
            )
        if embed_provider == "voyage":
            embed_base_url, embed_api_key = "", ""
            voyage_api_key = _required("VOYAGE_API_KEY")
        else:
            for name in (
                "EMBED_BASE_URL",
                "EMBED_MODEL",
                "EMBED_DIM",
                "CODE_EMBED_MODEL",
                "CODE_EMBED_DIM",
            ):
                if not os.environ.get(name, "").strip():
                    raise EnigramError(f"{name} is not set (EMBED_PROVIDER={embed_provider}).")
            embed_base_url = os.environ["EMBED_BASE_URL"].strip().rstrip("/")
            embed_api_key = os.environ.get("EMBED_API_KEY", "").strip() or NO_API_KEY
            voyage_api_key = ""
        if os.environ.get("STORAGE_BACKEND", "").strip():
            raise EnigramError(STORAGE_BACKEND_GONE)
        # LightRAG reads the POSTGRES_* variables itself; check them here for a clear error.
        for name in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DATABASE"):
            _required(name)
        repo_poll_secs = _int("REPO_POLL_SECS", 120)
        if repo_poll_secs < 0:
            raise EnigramError(f"REPO_POLL_SECS must be 0 (off) or more, got {repo_poll_secs}")
        code_limits = {
            "CODE_MAX_FILES": _int("CODE_MAX_FILES", DEFAULT_CODE_MAX_FILES),
            "CODE_MAX_LOC": _int("CODE_MAX_LOC", DEFAULT_CODE_MAX_LOC),
        }
        for name, value in code_limits.items():
            if value < 0:
                raise EnigramError(f"{name} must be 0 (off) or more, got {value}")
        caps = {
            "MAX_TOKENS_PER_JOB": _int("MAX_TOKENS_PER_JOB", DEFAULT_MAX_TOKENS_PER_JOB),
            "DAILY_TOKEN_BUDGET": _int("DAILY_TOKEN_BUDGET", DEFAULT_DAILY_TOKEN_BUDGET),
            "PER_KEY_DAILY_TOKENS": _int("PER_KEY_DAILY_TOKENS", DEFAULT_PER_KEY_DAILY_TOKENS),
        }
        for name, value in caps.items():
            if value < 0:
                raise EnigramError(f"{name} must be 0 (off) or more, got {value}")
        decision_provider = os.environ.get("DECISION_PROVIDER", "").strip() or "llm_judge"
        if decision_provider not in DECISION_PROVIDERS:
            raise EnigramError(
                f"DECISION_PROVIDER must be one of {DECISION_PROVIDERS}, got {decision_provider!r}"
            )
        jev_api_key = (
            _required("TYPESAFE_API_KEY")
            if decision_provider == "jev"
            else os.environ.get("TYPESAFE_API_KEY", "").strip()
        )
        if os.environ.get("POSTGRES_WORKSPACE", "").strip():
            # LightRAG lets it override the workspace passed in code, which would put the
            # `index --pages` dev run into the main index.
            raise EnigramError("Use WORKSPACE instead of POSTGRES_WORKSPACE.")
        return cls(
            llm_provider=llm_provider,
            llm_base_url=llm_base_url,
            llm_api_key=llm_api_key,
            llm_model=llm_model,
            embed_model=os.environ.get("EMBED_MODEL", "").strip() or DEFAULT_EMBED_MODEL,
            embed_dim=_int("EMBED_DIM", 1024),
            # Voyage takes 32k tokens; OpenAI's embedding models 8191.
            embed_max_tokens=_int(
                "EMBED_MAX_TOKENS", 32000 if embed_provider == "voyage" else 8191
            ),
            code_embed_model=os.environ.get("CODE_EMBED_MODEL", "").strip()
            or DEFAULT_CODE_EMBED_MODEL,
            code_embed_dim=_int("CODE_EMBED_DIM", 1024),
            code_rerank_model=_code_rerank_model(embed_provider),
            embed_provider=embed_provider,
            embed_base_url=embed_base_url,
            embed_api_key=embed_api_key,
            voyage_api_key=voyage_api_key,
            chunk_max_tokens=_int("CHUNK_MAX_TOKENS", 800),
            llm_max_async=_int("LLM_MAX_ASYNC", 2),
            # Extraction answers run 600-1000 tokens; the cap stops runaway repetition well
            # before LightRAG's 240 s per-call timeout (~18 tok/s with two parallel calls).
            llm_max_tokens=llm_max_tokens,
            judge_provider=judge_provider,
            judge_base_url=judge_base_url,
            judge_api_key=judge_api_key,
            judge_model=judge_model,
            # A reasoning judge spends max_tokens on its reasoning too.
            judge_max_tokens=_int("JUDGE_MAX_TOKENS", llm_max_tokens),
            max_parallel_insert=_int("MAX_PARALLEL_INSERT", 2),
            thinking_mode=thinking_mode,
            postgres_database=os.environ.get("POSTGRES_DATABASE", "").strip(),
            workspace=os.environ.get("WORKSPACE", "").strip() or "default",
            api_keys=_api_keys(os.environ.get("ENIGRAM_API_KEYS", "")),
            repo_hosts=tuple(
                h.strip().lower() for h in os.environ.get("REPO_HOSTS", "").split(",") if h.strip()
            )
            or DEFAULT_REPO_HOSTS,
            annotation_verifiers=tuple(
                n.strip()
                for n in os.environ.get("ANNOTATION_VERIFIERS", "").split(",")
                if n.strip()
            ),
            repo_poll_secs=repo_poll_secs,
            code_max_files=code_limits["CODE_MAX_FILES"],
            code_max_loc=code_limits["CODE_MAX_LOC"],
            repo_credentials_key=os.environ.get("REPO_CREDENTIALS_KEY", "").strip(),
            oidc=_oidc(),
            max_tokens_per_job=caps["MAX_TOKENS_PER_JOB"],
            daily_token_budget=caps["DAILY_TOKEN_BUDGET"],
            per_key_daily_tokens=caps["PER_KEY_DAILY_TOKENS"],
            decision_provider=decision_provider,
            jev_api_key=jev_api_key,
            jev_model=os.environ.get("JEV_MODEL", "").strip() or JEV_DEFAULT_MODEL,
            jev_base_url=(os.environ.get("JEV_BASE_URL", "").strip() or JEV_BASE_URL).rstrip("/"),
            data_dir=data_dir,
            repo_store=Path(
                os.environ.get("REPO_STORE", "").strip() or data_dir / "repos"
            ).expanduser(),
            log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
            # parents[4] of apps/api/src/enigram/config.py: the repository root (/app in Docker).
            ts_graph_dir=Path(
                os.environ.get("TS_GRAPH_DIR", "").strip()
                or Path(__file__).resolve().parents[4] / "tools" / "ts-graph"
            ).expanduser(),
            code_javascript=_on_off("CODE_JAVASCRIPT"),
            verify_answers=_verify_answers(),
            pii_llm=_on_off("PII_LLM"),
            verify_badges=_verify_badges(),
            blob_url=_blob_url(),
            shutdown_grace_secs=_shutdown_grace_secs(),
        )

    @property
    def judge(self) -> "Config":
        """This config with the judge as its chat LLM, for code that calls `cfg.llm_*`."""
        return replace(
            self,
            llm_provider=self.judge_provider,
            llm_base_url=self.judge_base_url,
            llm_api_key=self.judge_api_key,
            llm_model=self.judge_model,
            llm_max_tokens=self.judge_max_tokens,
        )

    def for_workspace(self, workspace: str) -> "Config":
        """This config for another workspace, with its files in data/workspaces/<name>/; the
        process workspace keeps data_dir. Bare clones (repo_store) stay shared: keyed by URL."""
        if workspace == self.workspace:
            return self
        return replace(self, workspace=workspace, data_dir=self.data_dir / "workspaces" / workspace)

    @property
    def parsed_dir(self) -> Path:
        return self.data_dir / "parsed"

    @property
    def rag_dir(self) -> Path:
        """LightRAG's working_dir: it creates the folder, its Postgres storages leave it empty."""
        return self.data_dir / "rag_storage"

    @property
    def index_location(self) -> str:
        """Where the index lives, for messages that tell the user what to delete."""
        return (
            f"the LIGHTRAG_* rows of workspace {self.workspace!r} "
            f"in database {self.postgres_database!r}"
        )

    @property
    def manifest_location(self) -> str:
        """Where the manifest and parsed chunks live (IndexState), for the same messages."""
        return (
            "the enigram_index_settings, enigram_documents and enigram_chunks rows of "
            f"workspace {self.workspace!r}"
        )

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"

    @property
    def eval_dir(self) -> Path:
        return self.data_dir / "eval"
