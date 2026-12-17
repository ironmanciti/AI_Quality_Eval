"""Module 3 노트북용 스레드 도우미 함수입니다.

load_threads (3.2, 3.3)는 저장된 트래픽 파일에서 스레드를 읽으며, LangSmith가 코드
스레드 평가자에 넘기는 것과 같은 형태로 반환합니다. as_all_messages는 메시지 목록을
온라인 judge가 받는 all_messages 텍스트로 바꿉니다.
"""

import json
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace


def _openai_message(message):
    """메시지 하나를 LangSmith가 all_messages에 보여 주는 OpenAI 채팅 형식으로 바꿉니다."""
    role = {"human": "user", "ai": "assistant", "tool": "tool"}[message["type"]]
    out = {"role": role, "content": message.get("content")}
    if message.get("tool_calls"):
        out["tool_calls"] = [
            {"type": "function", "function": {"name": call["name"], "arguments": json.dumps(call["args"])}}
            for call in message["tool_calls"]
        ]
    if role == "tool":
        out["tool_call_id"] = message["tool_call_id"]
    return out


def as_all_messages(messages):
    """메시지 목록을 LangSmith가 스레드 평가자에 넘기는 all_messages 텍스트로 바꿉니다.

    각 메시지는 들여쓰기한 JSON이고, 메시지 사이에는 빈 줄이 들어갑니다. 온라인
    judge의 {{all_messages}}에 채워지는 값이자, 코드 스레드 평가자가
    ctx.all_messages로 받는 값입니다.
    """
    return "\n\n".join(json.dumps(message, indent=2) for message in messages)


def load_threads(path):
    """저장된 트래픽 파일의 모든 스레드를 읽습니다.

    각 스레드에는 traveler, turns, request(첫 메시지), booked_hotel, messages,
    all_messages가 있습니다. messages는 대화를 채팅 메시지 목록으로 담습니다.
    all_messages는 같은 대화를 LangSmith가 코드 스레드 평가자에 ctx.all_messages로
    넘기는 텍스트로 담으므로, 스레드를 평가자에 바로 넘길 수 있습니다.
    """
    turns = defaultdict(list)
    for run in json.loads(Path(path).read_text(encoding="utf-8")):
        if run["parent_run_id"] is None:
            turns[run["extra"]["metadata"]["thread_id"]].append(run)

    threads = []
    for runs in turns.values():
        runs.sort(key=lambda run: run["start_time"])
        # 마지막 턴의 출력에 대화 전체가 들어 있습니다.
        messages = [_openai_message(m) for m in runs[-1]["outputs"]["messages"]]
        threads.append(SimpleNamespace(
            traveler=runs[0]["extra"]["metadata"].get("user_id"),
            turns=len(runs),
            request=messages[0]["content"],
            booked_hotel=any(call["function"]["name"] == "book_hotel" for m in messages for call in m.get("tool_calls") or []),
            messages=messages,
            all_messages=as_all_messages(messages),
        ))
    return threads
