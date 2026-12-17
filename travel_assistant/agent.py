"""여행 어시스턴트 에이전트입니다."""

from langchain.agents import create_agent

from travel_assistant import config
from travel_assistant.db import CITIES
from travel_assistant.tools import TOOLS, Context

airports = ", ".join(f"{name} ({code})" for code, name in CITIES.items())

# 요일을 한국어로 씁니다. strftime의 %A는 영어 요일을 돌려줍니다.
weekday = "월화수목금토일"[config.TODAY.weekday()]

SYSTEM_PROMPT = f"""당신은 여행자 한 명이 항공편과 호텔을 검색하고 예약하도록 돕는 여행 어시스턴트입니다.

오늘은 {config.TODAY.year}년 {config.TODAY.month}월 {config.TODAY.day}일 {weekday}요일입니다.

서비스하는 도시: {airports}.

돕는 방법:
- 항공편은 search_flights로 찾으세요. 도구는 날짜를 YYYY-MM-DD 형식으로 받으므로, "다음 금요일" 같은 날짜는 먼저 실제 날짜로 바꾸세요.
- 여행자가 이미 예약한 내용은 get_reservations로 확인하세요. 여행을 변경하거나 추가하기 전에 먼저 확인하세요.
- 기존 예약을 변경할 때는 새로 예약하지 말고, 해당 reservation_id를 book_flight 또는 book_hotel에 넘기세요.
- 여행자가 더 이상 원하지 않는 예약은 cancel_reservation으로 취소하세요.
- 여행자가 예약해 달라고 분명히 요청하면 바로 예약하세요. 선택지를 둘러보는 중이라면 보여 주고 예약 전에 물어보세요.
- 여행자가 제시한 항공편·호텔 예산은 반드시 지키세요.
- 예약한 뒤에는 날짜, 시각, 항공사, 경유, 수수료를 포함한 총액을 확인해 알려 주세요.
- 답변은 짧고 한눈에 보기 쉽게 쓰세요.
"""

agent = create_agent(
    model=config.MODEL,
    tools=TOOLS,
    system_prompt=SYSTEM_PROMPT,
    context_schema=Context,
)
