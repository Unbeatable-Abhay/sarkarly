import json
import os
import sys
import time

from dotenv import load_dotenv
from datetime import date

load_dotenv()

import requests
from langchain_tavily import TavilySearch

from backend.prompts import SCHEME_SYSTEM_PROMPT
from backend.schemas import SchemeResponse

model_name = "nvidia/nemotron-3-ultra-550b-a55b"

if len(sys.argv) > 1:
    model_name = sys.argv[1]

scheme_name = "Mahatma Gandhi National Rural Employment Guarantee Act (MGNREGA)"

search_queries = [
    f"{scheme_name} eligibility and benefits",
    f"{scheme_name} how to apply and documents required",
    f"{scheme_name} deadline helpline rejection reasons",
    f"{scheme_name} eligibility change revised amendment cabinet decision",
]

search_tool = TavilySearch(
    max_results=5,
    search_depth="advanced",
    include_domains=["gov.in", "nic.in"],
)

search_text = ""

for search_query in search_queries:
    response_data = search_tool.invoke({"query": f"{search_query} latest"})
    results = response_data.get("results", [])

    for result in results:
        url_used = result.get("url", "")
        content = result.get("content", "")
        print("Source:", url_used)
        search_text = search_text + url_used + "\n" + content + "\n\n"

schema_text = json.dumps(SchemeResponse.model_json_schema())

user_text = (
    f"Give full details for only this one scheme: {scheme_name}\n\n"
    f"Search results:\n{search_text}\n"
    "Answer only from these search results. "
    f"Reply with only a JSON object matching this schema:\n{schema_text}"
)

today_text = date.today().strftime("%d %B %Y")

user_text = user_text + (
    f"\nToday's date is {today_text}. "
    "Treat any change dated before today as already in force. "
    "If this scheme has been repealed or replaced, say so in the first sentence of the description, "
    "name the new scheme, and do not tell the user to apply under the old one."
)

system_message = {"role": "system", "content": SCHEME_SYSTEM_PROMPT}
user_message = {"role": "user", "content": user_text}

url = "https://integrate.api.nvidia.com/v1/chat/completions"
api_key = os.getenv("NVIDIA_API_KEY")
headers = {"Authorization": f"Bearer {api_key}"}
body = {
    "model": model_name,
    "messages": [system_message, user_message],
    "max_tokens": 8000,
    "temperature": 0.2,
}

start_time = time.time()
response = requests.post(url, headers=headers, json=body, timeout=180)
seconds = time.time() - start_time

print("Model:", model_name)
print("Status:", response.status_code)
print("Seconds:", round(seconds, 1))

if response.status_code != 200:
    print(response.text)
    sys.exit()

data = response.json()
answer = data["choices"][0]["message"]["content"]

start_index = answer.find("{")
end_index = answer.rfind("}") + 1
json_text = answer[start_index:end_index]

try:
    result = SchemeResponse.model_validate_json(json_text)
    print("Format: PASSED")
    print(result.model_dump_json(indent=2))
except Exception as error:
    print("Format: FAILED")
    print(error)
    print(answer)
