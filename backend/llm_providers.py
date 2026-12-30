import logging

from .config import Config
from .rate_limiter import check_rate_limit

logger = logging.getLogger(__name__)


def _build_groq():
    from langchain_groq import ChatGroq

    if not Config.GROQ_API_KEY:
        logger.debug("GROQ_API_KEY not set — skipping Groq.")
        return None

    return ChatGroq(
        model="openai/gpt-oss-120b",
        api_key=Config.GROQ_API_KEY,
        reasoning_effort="low",
        max_retries=2,
        max_tokens=3000,
        timeout=30,
    )


def _build_gemini():
    from langchain_google_genai import ChatGoogleGenerativeAI

    if not Config.GEMINI_API_KEY:
        logger.debug("GEMINI_API_KEY not set — skipping Gemini.")
        return None

    return ChatGoogleGenerativeAI(
        model="gemini-3.5-flash",
        google_api_key=Config.GEMINI_API_KEY,
        max_retries=0,
        max_output_tokens=5000,
        timeout=60,
    )


def _within_provider_limits(name: str, rpm: int, rpd: int) -> bool:
    if rpm and not check_rate_limit(f"llm:{name}:rpm", window_seconds=60, max_requests=rpm):
        logger.info("%s at self-imposed RPM limit (%d/min) — skipping.", name, rpm)
        return False
    if rpd and not check_rate_limit(f"llm:{name}:rpd", window_seconds=86400, max_requests=rpd):
        logger.info("%s at self-imposed RPD limit (%d/day) — skipping.", name, rpd)
        return False
    return True


def get_llms():
    groq = _build_groq()
    if groq is not None and _within_provider_limits("groq", Config.GROQ_RPM, Config.GROQ_RPD):
        yield groq

    gemini = _build_gemini()
    if gemini is not None and _within_provider_limits("gemini", Config.GEMINI_RPM, Config.GEMINI_RPD):
        yield gemini