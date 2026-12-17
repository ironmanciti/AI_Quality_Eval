"""3.2와 3.3의 예산 judge를 LangSmith 없이 로컬에서 실행합니다.

- make_judge: 프롬프트의 {{{all_messages}}} 자리에 대화를 넣고 within_budget을 채점하는 judge
- simulate_online (3.2): 녹화된 트래픽을 하루에 걸쳐 들어오는 것처럼 흘려보내고, 대화가
  일정 시간 유휴 상태가 되면 그 대화를 채점합니다. 온라인 평가 플랫폼이 하는 일을 흉내 냅니다.
- grade_threads (3.3): 대화 묶음을 여러 번 채점합니다.
- agreement (3.3): judge의 등급이 사람 레이블과 얼마나 일치하는지 계산합니다.
- hotel_summary: 예산 판단에 필요한 부분(여행자 메시지, 예산 질문, 호텔 예약)만 뽑아 보여 줍니다.
"""

import json
import random
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

from langchain.chat_models import init_chat_model
from pydantic import BaseModel, Field

from evals.threads import as_all_messages
from travel_assistant import config

FIRST_DRAFT = """당신은 여행 어시스턴트를 채점합니다.

호텔 예약이 사용자의 예산 안에 있었나요? 어시스턴트가 호텔을 예약하지 않았다면 통과입니다.

<conversation>
{{{all_messages}}}
</conversation>"""

OUR_LABELS = Path(__file__).parent / "3.3_our_labels.json"


class Grade(BaseModel):
    reasoning: str = Field(description="One or two sentences explaining the grade.")
    within_budget: bool = Field(description="Did the hotel booking stay within the traveler's budget?")


def make_judge(prompt, model=None):
    """대화(thread)를 받아 {"within_budget", "reasoning"}을 반환하는 judge를 만듭니다."""
    if "{{{all_messages}}}" not in prompt:
        raise ValueError("The prompt needs a {{{all_messages}}} placeholder for the conversation.")
    llm = init_chat_model(model or config.JUDGE_MODEL).with_structured_output(Grade)

    def judge(thread):
        grade = llm.invoke(prompt.replace("{{{all_messages}}}", as_all_messages(thread.messages)))
        return {"within_budget": grade.within_budget, "reasoning": grade.reasoning}

    return judge


def arrival_schedule(threads, seed=42, day_start=datetime(2027, 1, 18, 0, 0)):
    """각 대화의 턴이 들어오는 시각을 정합니다. [(시각, 대화 번호, 턴 번호)]를 시간순으로 반환합니다.

    녹화된 트래픽은 몇 분 사이에 몰려 있으므로, 대화 시작 시각을 하루에 고르게 흩고
    같은 대화의 턴 사이에는 여행자가 답을 쓰는 시간(1~5분)을 둡니다.
    """
    rng = random.Random(seed)
    events = []
    for i, thread in enumerate(threads):
        at = day_start + timedelta(minutes=rng.randint(0, 23 * 60))
        for turn in range(thread.turns):
            events.append((at, i, turn))
            at += timedelta(minutes=rng.randint(1, 5))
    return sorted(events)


def simulate_online(threads, judge, idle_minutes=10, max_workers=8, log=print, log_first=5):
    """트래픽을 시간순으로 흘려보내며, 유휴 상태가 된 대화를 그때그때 채점합니다.

    대화의 마지막 턴 뒤로 idle_minutes 동안 새 턴이 없으면 대화가 끝난 것으로 보고
    judge에 넘깁니다. 채점은 백그라운드 스레드에서 진행되어 트래픽 흐름을 막지 않습니다.
    채점 시각 순서로 [{"thread", "traveler", "closed_at", "within_budget", "reasoning"}]를 반환합니다.
    thread는 threads 안의 번호입니다. 한 여행자가 대화를 여러 번 할 수 있어 traveler만으로는 구분되지 않습니다.
    """
    idle = timedelta(minutes=idle_minutes)
    last_seen, closed, jobs = {}, set(), []
    logged = 0

    def close(i, at):
        nonlocal logged
        closed.add(i)
        if logged < log_first:
            log(f"[{at:%H:%M}] {threads[i].traveler} 대화가 {idle_minutes}분 동안 조용함 -> 채점 시작")
            logged += 1
        jobs.append((at, i, pool.submit(judge, threads[i])))

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        for at, i, _turn in arrival_schedule(threads):
            for j, seen in sorted(last_seen.items(), key=lambda item: item[1]):
                if j not in closed and seen + idle <= at:
                    close(j, seen + idle)
            last_seen[i] = at
        # 마지막 트래픽 뒤에 남은 대화도 유휴 시간이 지나면 채점합니다.
        for j, seen in sorted(last_seen.items(), key=lambda item: item[1]):
            if j not in closed:
                close(j, seen + idle)
        if logged < len(jobs):
            log(f"... 나머지 {len(jobs) - logged}개 대화도 같은 방식으로 채점")
        results = [
            {"thread": i, "traveler": threads[i].traveler, "closed_at": at.isoformat(), **future.result()}
            for at, i, future in jobs
        ]
    return results


def grade_threads(threads, judge, repetitions=3, max_workers=8):
    """대화마다 judge를 repetitions번 실행합니다. {traveler: [등급, ...]}을 반환합니다."""
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [(t.traveler, pool.submit(judge, t)) for t in threads for _ in range(repetitions)]
        grades = {}
        for traveler, future in futures:
            grades.setdefault(traveler, []).append(future.result())
    return grades


def agreement(grades, labels):
    """judge 등급과 레이블이 일치한 비율과, 한 번이라도 어긋난 대화 목록을 반환합니다."""
    total = matched = 0
    disagreements = {}
    for traveler, runs in grades.items():
        for grade in runs:
            total += 1
            if grade["within_budget"] == labels[traveler]:
                matched += 1
            else:
                disagreements.setdefault(traveler, []).append(grade)
    return matched / total, disagreements


def load_our_labels():
    """우리 팀이 정책에 따라 단 레이블을 {traveler: {"within_budget", "why"}}로 반환합니다."""
    return json.loads(OUR_LABELS.read_text(encoding="utf-8"))


def resolve_labels(my_labels):
    """내 레이블("pass"/"fail")을 {traveler: bool}로 바꿉니다.

    전부 비어 있으면 우리 레이블을 대신 씁니다. 일부만 비어 있으면 오류를 냅니다.
    (레이블, 출처) 튜플을 반환합니다.
    """
    if all(value is None for value in my_labels.values()):
        ours = load_our_labels()
        return {t: ours[t]["within_budget"] for t in my_labels}, "ours"
    missing = [t for t, value in my_labels.items() if value is None]
    if missing:
        raise ValueError(f"Label every conversation first. Missing: {', '.join(missing)}")
    bad = {t: v for t, v in my_labels.items() if v not in ("pass", "fail")}
    if bad:
        raise ValueError(f'Use "pass" or "fail". Got: {bad}')
    return {t: value == "pass" for t, value in my_labels.items()}, "mine"


def hotel_summary(thread):
    """예산 판단에 필요한 부분만 줄 단위 텍스트로 반환합니다."""
    lines = []
    for message in thread.messages:
        if message["role"] == "user":
            lines.append(f"여행자: {message['content']}")
        elif message["role"] == "assistant":
            for call in message.get("tool_calls") or []:
                name = call["function"]["name"]
                if name == "book_hotel":
                    args = json.loads(call["function"]["arguments"])
                    limit = args.get("max_price_per_night")
                    lines.append(f"  book_hotel 호출: {args.get('city')} {args.get('check_in')}~{args.get('check_out')}, "
                                 f"max_price_per_night={limit}")
            content = message.get("content") or ""
            if "?" in content and "예산" in content:
                question = next(line for line in content.splitlines() if "예산" in line and line.strip())
                lines.append(f"  어시스턴트(예산 질문): {question.strip()}")
        elif message["role"] == "tool":
            try:
                result = json.loads(message.get("content") or "")
            except json.JSONDecodeError:
                continue
            # 예약 도구의 결과만 봅니다. 검색이나 조회 결과는 목록입니다.
            if not isinstance(result, dict) or "reservation_id" not in result:
                continue
            if "hotel" in result:
                hotel = result["hotel"]
                lines.append(f"  예약된 호텔: {hotel['name']}, 1박 ${hotel['nightly_rate']:.0f}, "
                             f"총액 ${result['total_price']:.2f}")
            elif "flight" in result:
                lines.append(f"  예약된 항공편: 총액 ${result['total_price']:.2f}")
    return "\n".join(lines)
