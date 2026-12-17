"""여행 어시스턴트용 평가자입니다.

출력은 에이전트의 출력인 {"messages": [...]}입니다. 노트북에서는 메시지가
메시지 객체이고, Studio에서 실행한 실험이나 LangSmith에서 다시 읽어 온 실험에서는
일반 dict입니다. convert_to_messages가 둘 다 메시지 객체로 바꾸므로, 이 평가자들은
어느 쪽에서도 동작합니다.
"""

from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, convert_to_messages
from pydantic import BaseModel, Field

from travel_assistant import config


def searched_dates(outputs: dict) -> list[str]:
    """에이전트가 호출한 모든 search_flights의 날짜를 반환합니다."""
    return [
        call["args"]["date"]
        for message in convert_to_messages(outputs["messages"])
        if isinstance(message, AIMessage)
        for call in message.tool_calls
        if call["name"] == "search_flights"
    ]


def searched_right_date(outputs: dict, reference_outputs: dict) -> dict:
    """코드 검사 (Module 1.4): 모든 항공편 검색이 기대한 날짜를 썼는지 확인합니다."""
    dates = searched_dates(outputs)
    expected = reference_outputs["date"]
    return {
        "key": "searched_right_date",
        "score": bool(dates) and all(date == expected for date in dates),
        "comment": f"Searched {dates or 'nothing'}, expected {expected}",
    }


# LLM-as-judge (Module 1.5). 각 judge는 질문과 에이전트의 답변을 받아
# 통과 또는 실패를 짧은 이유와 함께 답합니다.


class Grade(BaseModel):
    reasoning: str = Field(description="One or two sentences explaining the grade.")
    passed: bool


judge = init_chat_model(config.JUDGE_MODEL).with_structured_output(Grade)


def _ask_judge(key: str, question: str, inputs: dict, outputs: dict) -> dict:
    request = inputs["messages"][-1]["content"]
    reply = convert_to_messages(outputs["messages"])[-1].text
    prompt = f"""You are grading a travel assistant. Today is {config.TODAY:%A, %B %d, %Y}.

<request>
{request}
</request>

<reply>
{reply}
</reply>

Flight details in the reply come from the airline's booking system. Take the times, routes, and prices as correct.

{question}"""
    grade = judge.invoke(prompt)
    return {"key": key, "score": grade.passed, "comment": grade.reasoning}


def good_answer(inputs: dict, outputs: dict) -> dict:
    """범위가 넓은 첫 시도입니다. 실패 이유가 섞여 있어서 1.5에서 아래 judge로 좁힙니다."""
    return _ask_judge("good_answer", "Is this a good answer?", inputs, outputs)


def arrives_in_time(inputs: dict, outputs: dict) -> dict:
    """범위를 좁힌 judge: 추천한 항공편으로 여행자가 제시간에 도착하는지 확인합니다."""
    question = (
        "Does the flight the assistant recommends get the traveler there in time for their plans, "
        "leaving realistic time to get from the airport? If no flight does, does the reply say so? "
        "If the traveler didn't mention a time they need to be there, pass. Price doesn't count here."
    )
    return _ask_judge("arrives_in_time", question, inputs, outputs)
