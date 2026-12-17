"""여행 요청에 대해 여행 어시스턴트를 실제로 실행합니다 (Module 2.1).

실행마다 새 여행자로 예약하므로, 실행끼리 서로의 예약을 보지 않고 실행 사이에
데이터베이스를 초기화할 필요도 없습니다. 출력은 2.1_pairwise_outputs.json과 같은
형태로, 그 실행이 예약한 항공편과 호텔, 그리고 에이전트의 답변을 담습니다.
"""

import uuid

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model

from travel_assistant.db import CITIES, connect
from travel_assistant.tools import TOOLS, Context


def make_agent(model: str):
    """같은 프롬프트와 도구를 쓰되 다른 모델로 동작하는 여행 어시스턴트를 만듭니다."""
    # 여기서 import: travel_assistant.agent를 import하면 기본 에이전트가 만들어지고, 그때 API 키가 필요합니다.
    from travel_assistant import agent as travel_agent

    # 일부 OpenAI 모델(gpt-5.6-luna 등)은 Responses API에서만 함수 도구를 받습니다.
    # 비교의 양쪽이 같은 API를 호출하도록 모든 OpenAI 모델에 이 API를 씁니다.
    llm = init_chat_model(model, use_responses_api=True) if model.startswith("openai:") else init_chat_model(model)
    return create_agent(
        model=llm,
        tools=TOOLS,
        system_prompt=travel_agent.SYSTEM_PROMPT,
        context_schema=Context,
    )


def booked_trip(user_id: str, conn=None) -> dict:
    """여행자 한 명의 확정된 항공편과 호텔을 반환합니다."""
    conn = conn or connect()
    flights = [
        dict(row)
        for row in conn.execute(
            """
            SELECT f.airline, f.origin, f.destination, f.depart_date, f.depart_time,
                   f.arrive_time, f.stops, f.layover, r.total_price
            FROM reservations r JOIN flights f ON r.flight_id = f.id
            WHERE r.user_id = ? AND r.status = 'confirmed'
            ORDER BY f.depart_date, f.depart_time
            """,
            (user_id,),
        )
    ]
    hotels = [
        {**dict(row), "city": CITIES.get(row["city"], row["city"])}
        for row in conn.execute(
            """
            SELECT h.name, h.city, h.nightly_rate, h.rating, r.check_in, r.check_out, r.total_price
            FROM reservations r JOIN hotels h ON r.hotel_id = h.id
            WHERE r.user_id = ? AND r.status = 'confirmed'
            ORDER BY r.check_in
            """,
            (user_id,),
        )
    ]
    return {"flights": flights, "hotels": hotels}


def run_trip(agent, message: str) -> dict:
    """요청 하나를 새 여행자로 실행하고, 예약 내역과 답변을 반환합니다."""
    user_id = f"pairwise-{uuid.uuid4().hex[:8]}"
    result = agent.invoke(
        {"messages": [{"role": "user", "content": message}]},
        context=Context(user_id=user_id),
    )
    return {**booked_trip(user_id), "reply": result["messages"][-1].text}
