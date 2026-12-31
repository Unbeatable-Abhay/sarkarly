import json
from datetime import date

import requests
from langchain_tavily import TavilySearch

from .config import Config
from .prompts import (
    DIRECTORY_SYSTEM_PROMPT,
    LEGAL_SYSTEM_PROMPT,
    SCHEME_LIST_SYSTEM_PROMPT,
    SCHEME_SYSTEM_PROMPT,
)
from .schemas import LegalResponse, SchemeListResponse, SchemeResponse

NVIDIA_URL = "https://integrate.api.nvidia.com/v1/chat/completions"


def search_government_sites(search_queries, search_depth):
    search_tool = TavilySearch(
        max_results=5,
        search_depth=search_depth,
        include_domains=["gov.in", "nic.in"],
    )
    search_text = ""

    for search_query in search_queries:
        response_data = search_tool.invoke({"query": search_query})
        results = response_data.get("results", [])

        for result in results:
            url_used = result.get("url", "")
            content = result.get("content", "")
            search_text = search_text + url_used + "\n" + content + "\n\n"

    if not search_text:
        raise ValueError("Search returned no results")

    return search_text


def run_nvidia_agent(agent_type, message_content):
    system_prompt = SCHEME_SYSTEM_PROMPT
    schema = SchemeResponse
    search_depth = "basic"
    topic = message_content.split("\n")[0][:300]
    search_queries = [
        f"{topic} latest",
        f"{topic} revised replaced repealed",
    ]

    if agent_type == "legal":
        system_prompt = LEGAL_SYSTEM_PROMPT
        schema = LegalResponse
        search_depth = "advanced"
    elif agent_type == "directory":
        system_prompt = DIRECTORY_SYSTEM_PROMPT
    elif agent_type == "list":
        system_prompt = SCHEME_LIST_SYSTEM_PROMPT
        schema = SchemeListResponse
    elif agent_type == "details":
        search_depth = "advanced"
        search_queries = [
            f"{topic} eligibility and benefits latest",
            f"{topic} how to apply and documents required latest",
            f"{topic} deadline helpline rejection reasons latest",
            f"{topic} eligibility change revised amendment cabinet decision",
        ]

    search_text = search_government_sites(search_queries, search_depth)
    schema_text = json.dumps(schema.model_json_schema())
    today_text = date.today().strftime("%d %B %Y")

    user_text = (
        f"Question: {message_content}\n\n"
        f"Search results:\n{search_text}\n"
        f"Today's date is {today_text}. "
        "Answer only from these search results. "
        "Some results may describe old rules. Check for later changes and state only the rules in force today. "
        "If a scheme has been repealed or replaced, say so first, name the new one, "
        "and do not tell the user to apply under the old one. "
    )

    if agent_type == "details":
        user_text = user_text + "Return only the one scheme that was asked for. "

    user_text = user_text + f"Reply with only a JSON object matching this schema:\n{schema_text}"

    system_message = {"role": "system", "content": system_prompt}
    user_message = {"role": "user", "content": user_text}

    headers = {"Authorization": f"Bearer {Config.NVIDIA_API_KEY}"}
    body = {
        "model": Config.NVIDIA_MODEL,
        "messages": [system_message, user_message],
        "max_tokens": 8000,
        "temperature": 0.2,
    }

    response = requests.post(NVIDIA_URL, headers=headers, json=body, timeout=60)
    response.raise_for_status()

    data = response.json()
    answer = data["choices"][0]["message"]["content"]

    start_index = answer.find("{")
    end_index = answer.rfind("}") + 1
    json_text = answer[start_index:end_index]

    structured = schema.model_validate_json(json_text)

    return {"structured_response": structured}