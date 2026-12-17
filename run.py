"""명령줄에서 받은 메시지로 여행 어시스턴트를 실행합니다.

    python run.py "Find me a flight from SFO to Denver next Friday under $300"
"""

import sys

from dotenv import load_dotenv

load_dotenv()

from travel_assistant.agent import agent  # noqa: E402

message = " ".join(sys.argv[1:]) or "What trips do I have coming up?"
result = agent.invoke({"messages": [{"role": "user", "content": message}]})
for msg in result["messages"]:
    msg.pretty_print()
