import json
import os
import sys
import time

from dotenv import load_dotenv

load_dotenv()

import requests

from backend.prompts import SCHEME_SYSTEM_PROMPT
from backend.schemas import SchemeResponse
from backend.search_tools import make_web_search_tool

model_name = "nvidia/nemotron-3-super-120b-a12b"

if len(sys.argv) > 1:
    model_name = sys.argv[1]

scheme_name = "Pradhan Mantri Kisan Samman Nidhi (PM-KISAN)"

search_queries = [
    f"{scheme_name} eligibility and benefits",
    f"{scheme_name} how to apply and documents required",
    f"{scheme_name} deadline helpline rejection reasons",
]

web_search = make_web_search_tool()
search_text = ""

for search_query in search_queries:
    search_result = web_search.invoke({"query": search_query})
    search_text = search_text + str(search_result) + "\n\n"

schema_text = json.dumps(SchemeResponse.model_json_schema())

user_text = (
    f"Give full details for only this one scheme: {scheme_name}\n\n"
    f"Search results:\n{search_text}\n"
    "Answer only from these search results. "
    f"Reply with only a JSON object matching this schema:\n{schema_text}"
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