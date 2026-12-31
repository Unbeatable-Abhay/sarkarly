import logging

from .config import Config
from .database import (
    get_cached_scheme_by_name,
    save_scheme,
    search_cached_schemes,
)
from .llm_providers import get_llms
from .nvidia_agent import run_nvidia_agent
from .rate_limiter import check_rate_limit
from datetime import datetime, timedelta, timezone

from .prompts import (
    DIRECTORY_SYSTEM_PROMPT,
    LEGAL_SYSTEM_PROMPT,
    SCHEME_LIST_SYSTEM_PROMPT,
    SCHEME_SYSTEM_PROMPT,
)
from .schemas import LegalResponse, SchemeListResponse, SchemeResponse
from .search_tools import make_web_search_tool

logger = logging.getLogger(__name__)


def make_agents(llm, tools):
    from langchain.agents import create_agent

    agent_scheme = create_agent(
        llm,
        tools=tools,
        system_prompt=SCHEME_SYSTEM_PROMPT,
        response_format=SchemeResponse,
    )

    agent_legal = create_agent(
        llm,
        tools=tools,
        system_prompt=LEGAL_SYSTEM_PROMPT,
        response_format=LegalResponse,
    )

    agent_directory = create_agent(
        llm,
        tools=tools,
        system_prompt=DIRECTORY_SYSTEM_PROMPT,
        response_format=SchemeResponse,
    )

    agent_scheme_list = create_agent(
        llm,
        tools=tools,
        system_prompt=SCHEME_LIST_SYSTEM_PROMPT,
        response_format=SchemeListResponse,
    )

    return agent_scheme, agent_legal, agent_directory, agent_scheme_list


def run_groq_agent(llm, tools, agent_type, message_content):
    from langchain.agents import create_agent

    system_prompt = SCHEME_SYSTEM_PROMPT
    schema = SchemeResponse

    if agent_type == "legal":
        system_prompt = LEGAL_SYSTEM_PROMPT
        schema = LegalResponse
    elif agent_type == "directory":
        system_prompt = DIRECTORY_SYSTEM_PROMPT
    elif agent_type == "list":
        system_prompt = SCHEME_LIST_SYSTEM_PROMPT
        schema = SchemeListResponse

    agent = create_agent(
        llm,
        tools=tools,
        system_prompt=system_prompt,
    )

    user_message = {"role": "user", "content": message_content}
    response = agent.invoke({"messages": [user_message]})
    draft = response["messages"][-1].content

    formatter = llm.with_structured_output(schema, method="json_schema")
    format_prompt = (
        "Convert the draft below into the required format. "
        "Use only facts that are in the draft.\n\n"
        f"Question: {message_content}\n\n"
        f"Draft:\n{draft}"
    )
    structured = formatter.invoke(format_prompt)

    return {"structured_response": structured}


def extract_structured_response(response):
    """
    Pulls the validated Pydantic object LangChain builds when response_format
    is set, and converts it to a plain dict.
    Returns None if structuring didn't happen (e.g. model doesn't support it),
    so the caller can fall back to the next model.
    """
    structured = response.get("structured_response")

    if structured is None:
        return None

    if hasattr(structured, "model_dump"):
        return structured.model_dump()

    if isinstance(structured, dict):
        return structured

    return None


def _model_name(llm) -> str:
    return getattr(llm, "model_name", getattr(llm, "model", "unknown"))


def _build_user_message(agent_type: str, user_query: str, exclude_names: list) -> str:
    """Adds exclude context to the query sent to the agent, only when relevant."""
    if agent_type not in ("directory", "list") or not exclude_names:
        return user_query

    excluded_list = ", ".join(exclude_names)
    return (
        f"{user_query}\n\n"
        f"The user has already been shown these schemes — find DIFFERENT, "
        f"additional relevant schemes, not these: {excluded_list}"
    )


def _run_live_agent(agent_type: str, user_query: str, exclude_names: list = None):
    """The live agent+search flow. agent_type is one of:
    'scheme', 'legal', 'directory' (all full-detail, unchanged),
    'list' (light preview, used by scheme_match/scheme_directory),
    'details' (full-detail for exactly one named scheme)."""
    if not Config.has_any_llm_key():
        return (
            {"error": "No AI models configured. Please set GROQ_API_KEY or NVIDIA_API_KEY."},
            503,
        )

    web_search = make_web_search_tool()
    tools = [web_search]

    message_content = _build_user_message(agent_type, user_query, exclude_names or [])

    if (
            Config.NVIDIA_API_KEY
            and check_rate_limit("llm:nvidia:rpm", window_seconds=60, max_requests=Config.NVIDIA_RPM)
            and check_rate_limit("llm:nvidia:rpd", window_seconds=86400, max_requests=Config.NVIDIA_RPD)
    ):
        try:
            response = run_nvidia_agent(agent_type, message_content)
            data = extract_structured_response(response)
            return data, 200
        except Exception as exc:
            logger.warning("Error using NVIDIA: %s — trying fallback model...", exc)

    from langchain_groq import ChatGroq

    for llm in get_llms():
        model_name = _model_name(llm)
        try:
            if isinstance(llm, ChatGroq):
                response = run_groq_agent(llm, tools, agent_type, message_content)
            else:
                agent_scheme, agent_legal, agent_directory, agent_scheme_list = make_agents(llm, tools)

                if agent_type in ("scheme", "details"):
                    agent = agent_scheme
                elif agent_type == "legal":
                    agent = agent_legal
                elif agent_type == "directory":
                    agent = agent_directory
                else:  # "list"
                    agent = agent_scheme_list

                response = agent.invoke({
                    "messages": [
                        {"role": "user", "content": message_content}
                    ]
                })

            logger.debug("Raw response from %s: %r", model_name, response)

            data = extract_structured_response(response)

            if data is None:
                logger.warning("No structured_response from %s, trying fallback model...", model_name)
                continue

            return data, 200

        except Exception as exc:  # noqa: BLE001 - deliberately broad: any provider failure should fall through
            logger.warning("Error using model %s: %s — trying fallback model...", model_name, exc)
            continue

    return {"error": "All AI models are currently unavailable."}, 503


def _mark_unverified(scheme: dict):
    scheme["status"] = "not_verified"
    scheme["updated_at"] = datetime.now(timezone.utc).isoformat()
    return scheme


def _is_complete(scheme: dict):
    has_description = bool(scheme.get("description"))
    has_eligibility = bool(scheme.get("eligibility"))
    has_benefits = bool(scheme.get("benefits"))
    has_steps = bool((scheme.get("how_to_apply") or {}).get("steps"))
    has_link = bool(scheme.get("official_link"))
    return has_description and has_eligibility and has_benefits and has_steps and has_link


def refresh_scheme(scheme_name: str, user_id: str):
    cached = get_cached_scheme_by_name(scheme_name)

    if cached:
        scheme_name = cached["scheme_name"]
        updated_at = cached.get("updated_at")
        if updated_at:
            updated_time = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
            if datetime.now(timezone.utc) - updated_time < timedelta(days=1):
                return {"error": "This scheme was already updated in the last 24 hours."}, 429

    user_allowed = check_rate_limit(f"fresh:user:{user_id}", window_seconds=86400, max_requests=Config.FRESH_COPY_USER_LIMIT)
    if not user_allowed:
        return {"error": "You have used all your fresh copies for today."}, 429

    scheme_allowed = check_rate_limit(f"fresh:scheme:{scheme_name.lower()}", window_seconds=86400, max_requests=1)
    if not scheme_allowed:
        return {"error": "Someone already asked for a fresh copy of this scheme today."}, 429

    data, status = _run_live_agent("details", scheme_name)

    if status != 200 or not data.get("schemes"):
        return {"error": "Could not get a fresh copy. The saved one is unchanged."}, 503

    scheme = data["schemes"][0]
    scheme["scheme_name"] = scheme_name

    if not _is_complete(scheme):
        return {"error": "The fresh copy was incomplete, so the saved one was kept."}, 503

    save_scheme(scheme)
    return _mark_unverified(scheme), 200

def handle_request(agent_type: str, user_query: str, exclude_names: list = None):
    """Run the query through the DB cache first where applicable, falling
    back to the live agent+search chain on a cache miss.

    agent_type:
      'scheme' / 'directory' — full-detail list requests (legacy path, still
        used if the frontend calls the old endpoints directly)
      'list' — light preview list (new default for scheme_match/scheme_directory)
      'legal' — never cached, always live (see AGENTS.md)
      'details' — full detail for exactly one named scheme

    exclude_names: scheme names already shown to the user, used by
    "load more" to avoid repeating results.

    Returns a (payload, status_code) tuple.
    """
    exclude_names = exclude_names or []

    if agent_type == "list":
        data, status = _run_live_agent("list", user_query, exclude_names=exclude_names)
        return data, status

    if agent_type == "details":
        cached_scheme = get_cached_scheme_by_name(user_query)
        if cached_scheme:
            logger.info("Serving scheme details from cache for: %r", user_query)
            return cached_scheme, 200

        data, status = _run_live_agent("details", user_query, exclude_names=None)
        if status == 200 and "schemes" in data and data["schemes"]:
            scheme = data["schemes"][0]
            scheme["scheme_name"] = user_query
            save_scheme(scheme)
            return _mark_unverified(scheme), 200
        return data, status

    if agent_type in ("scheme", "directory"):
        cached = search_cached_schemes(user_query, exclude_names=exclude_names)
        if cached:
            logger.info("Serving %d scheme(s) from cache for query: %r", len(cached), user_query)
            return {
                "schemes": cached,
                "disclaimer": "This information is for awareness purposes only. Please verify through official government portals before applying.",
            }, 200

        data, status = _run_live_agent(agent_type, user_query, exclude_names=exclude_names)
        if status == 200 and "schemes" in data:
            for scheme in data["schemes"]:
                save_scheme(scheme)
        return data, status

    # "legal" — always live, never cached
    return _run_live_agent(agent_type, user_query, exclude_names=None)
