import math
from urllib.parse import parse_qs, urlparse

from pydantic import Field, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# Bedrock models checked on the workshop account (us-east-1) with a real Converse call on
# 2026-10-11. Use the id exactly as written: the Anthropic and newer OpenAI models only
# accept the cross-region "us." inference-profile form; the gpt-oss models take the bare id.
# This is documentation of what was observed, not an allow-list: BEDROCK_*_MODEL_ID accepts
# any id. Re-check after an account change (access here has flipped before).
BEDROCK_MODELS_WORKING: dict[str, tuple[str, ...]] = {
    "anthropic": (
        "us.anthropic.claude-haiku-4-5-20251001-v1:0",
        "us.anthropic.claude-sonnet-5",
        "us.anthropic.claude-sonnet-4-6",
        "us.anthropic.claude-sonnet-4-5-20250929-v1:0",
        "us.anthropic.claude-opus-5",
        "us.anthropic.claude-opus-4-8",
        "us.anthropic.claude-opus-4-7",
        "us.anthropic.claude-opus-4-6-v1",
        "us.anthropic.claude-opus-4-5-20251101-v1:0",
        "us.anthropic.claude-opus-4-1-20250805-v1:0",
    ),
    "openai": (
        "us.openai.gpt-5.6-sol",
        "us.openai.gpt-5.6-terra",
        "us.openai.gpt-5.6-luna",
        "us.openai.gpt-5.5",
        "us.openai.gpt-5.4",
        "openai.gpt-oss-120b-1:0",
        "openai.gpt-oss-20b-1:0",
        "openai.gpt-oss-safeguard-120b",
        "openai.gpt-oss-safeguard-20b",
    ),
}
# Listed in the account but refused. The newest models (Haiku 5.5, Sonnet 5.5, Opus 5.5 and the
# GPT-6 family) answered a first test call and were then refused with "AWS Marketplace
# subscription cannot be completed ... private marketplace eligibility"; BR-1 asked Allen to
# enable them. Also refused: Fable 5 / 5.1 (data-retention mode error) and Sonnet 4 May 2025
# (end of life). Untested: every non-Anthropic, non-OpenAI model.
BEDROCK_MODELS_BLOCKED: tuple[str, ...] = (
    "us.anthropic.claude-haiku-5-5",
    "us.anthropic.claude-sonnet-5-5",
    "us.anthropic.claude-opus-5-5",
    "us.openai.gpt-6.1-sol",
    "us.openai.gpt-6-sol",
    "us.openai.gpt-6-luna",
    "us.openai.gpt-6-astra",
    "anthropic.claude-fable-5",
    "anthropic.claude-fable-5-1",
    "anthropic.claude-sonnet-4-20250514-v1:0",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    aws_default_region: str = "us-east-1"
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    aws_session_token: str | None = None
    # Newer Claude models on Bedrock require a cross-region inference
    # profile ID ("us." prefix), not the raw model ID -- confirmed via a
    # live invoke_model call against this account.
    # Two models, one per job (each checked against this account with a live Converse call):
    # the cheap, fast one assigns the summary and metadata to every ingested record;
    # the stronger one writes the fuller cited briefing. The 5.5 models are blocked here
    # (Marketplace subscription), so these are the newest that work.
    bedrock_tagging_model_id: str = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
    bedrock_synthesis_model_id: str = "us.anthropic.claude-sonnet-5"

    # Single server-only connection string per the DB configuration contract
    # (accepted -- see conversation record): one DATABASE_URL, not split
    # host/port/name/user/password fields, so there's no app-level default
    # (e.g. a hardcoded port or a non-enforcing sslmode) to drift from the
    # real provisioned instance. Never log, commit, or expose this value.
    allow_insecure_local_database: bool = False
    database_url: str | None = None

    @field_validator("database_url")
    @classmethod
    def _require_tls_for_non_local_hosts(
        cls, v: str | None, info: ValidationInfo
    ) -> str | None:
        if not v:
            return v
        host = urlparse(v).hostname
        if host in ("localhost", "127.0.0.1") or (
            host == "database" and info.data.get("allow_insecure_local_database")
        ):
            return v  # local Docker stand-in has no TLS cert configured
        sslmode = parse_qs(urlparse(v).query).get("sslmode", [None])[0]
        if sslmode != "require":
            raise ValueError(
                f"DATABASE_URL must set sslmode=require for non-local hosts (got sslmode={sslmode!r})"
            )
        return v

    akamai_inference_base_url: str | None = None
    akamai_inference_api_key: str | None = None
    akamai_embedding_model: str | None = None
    akamai_chat_model: str | None = None
    akamai_image_model: str | None = None

    reddit_user_agent: str = "scraper-analysis/0.1 (hackathon research demo)"

    news_api_key: str | None = None
    # CoinGecko paid-plan key for crypto figures. Blank uses CoinGecko's keyless public API, which is
    # for local development only; the hosted stack sets crypto_requires_key so it never does that.
    coingecko_api_key: str | None = None
    crypto_requires_key: bool = False
    # Yahoo Finance quotes for stocks on any exchange: unofficial data, for closed testing (docs/COMPLIANCE.md).
    # False switches the quote routes off. Nothing else here reads it.
    yahoo_quotes_enabled: bool = True
    # Web search for chat questions Folio's data cannot answer (sources/web.py). Blank searxng_url
    # switches it off; blank crawl4ai_url means pages that need JavaScript are skipped. A closed test.
    searxng_url: str = ""
    crawl4ai_url: str = ""
    crawl4ai_api_token: str | None = None
    web_searches_per_day: int = 500
    # Exa is an optional, bounded article-research provider. Its key is read
    # only by the agentic-search package from EXA_API_KEY; this flag prevents
    # accidental provider calls in environments that merely carry a key.
    enable_exa_search: bool = False
    exa_lookback_days: int = Field(default=30, ge=1, le=30)
    exa_allowed_domains: str = ""
    noaa_cdo_token: str | None = None
    sec_edgar_user_agent: str = "hackmidwest-scraper-analysis <set-contact-email>"

    # Jev (TypeSafe System One) via the shared microservices/jev-tool package.
    # Off unless JEV_ENABLED=true; adds details["jev"] to news/social evidence.
    jev_enabled: bool = False
    typesafe_api_key: str | None = None
    jev_model: str = "jev-1.13.0"
    # Opt-in on top of JEV_ENABLED: when the tagging agent left sentiment
    # empty (Bedrock off or failed), fill it from Jev's direction.
    jev_fill_sentiment: bool = False
    # Records Jev scores below this for relevance to the symbol are graded
    # "off_topic" (kept and labelled, never dropped). See pipeline/grade.py.
    jev_relevance_gate: float = 0.3

    enable_x_scraper: bool = False
    # Unofficial public .json scraping (no OAuth) -- off by default, see
    # sources/reddit_unofficial.py docstring for the accepted risk tradeoff.
    enable_reddit_scraper: bool = False

    # Background ingestion (scheduler.py). Off by default: it writes to the
    # configured database unattended. Always strict (never persists fixtures).
    enable_scheduler: bool = False
    scheduler_symbols: str = "AAPL"  # comma-separated
    scheduler_interval_minutes: float = 30
    scheduler_offhours_factor: float = 4
    scheduler_tag: bool = True  # run the Bedrock tagging agent on new items
    # 0: every symbol on every run. N: only the N symbols attempted longest ago, so a long
    # list is refreshed a slice at a time (SCHEDULER_BATCH_SIZE).
    scheduler_batch_size: int = Field(default=0, ge=0)

    @field_validator("scheduler_interval_minutes", "scheduler_offhours_factor")
    @classmethod
    def _finite_positive(cls, v: float) -> float:
        # nan/inf would break the loop's sleep/timestamp math; <=0 would spin it.
        if not math.isfinite(v) or v <= 0:
            raise ValueError(f"must be a finite number greater than 0 (got {v!r})")
        return v

    @property
    def exa_allowed_domains_list(self) -> list[str]:
        return [domain.strip() for domain in self.exa_allowed_domains.split(",") if domain.strip()]

    @property
    def akamai_db_configured(self) -> bool:
        return bool(self.database_url)

    @property
    def akamai_inference_configured(self) -> bool:
        return bool(self.akamai_inference_base_url and self.akamai_inference_api_key)

    @property
    def jev_configured(self) -> bool:
        return bool(self.jev_enabled and self.typesafe_api_key)

    @property
    def bedrock_configured(self) -> bool:
        return bool(self.aws_access_key_id and self.aws_secret_access_key)


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
