"""여행 어시스턴트 설정.

모든 값은 환경 변수로 덮어쓸 수 있어서, 같은 코드가 로컬, 노트북,
컨테이너에서 그대로 동작합니다.
"""

import os
from datetime import date
from pathlib import Path

# travel-assistant 폴더. 노트북은 상대 경로가 동작하도록 이 폴더로 이동합니다.
ROOT = Path(__file__).resolve().parent.parent

# "오늘"을 고정해 두어 언제 실행해도 날짜 검사 결과가 같습니다.
# 2027-01-19는 화요일이라 "이번 금요일"(1월 22일)과 "다음 금요일"(1월 29일)이 확실히 다릅니다.
TODAY = date.fromisoformat(os.getenv("TRAVEL_TODAY", "2027-01-19"))

# 항공편, 호텔, 예약 정보를 담은 SQLite 파일 경로.
DB_PATH = os.getenv("TRAVEL_DB_PATH", "travel.db")

# 어시스턴트가 돕는 여행자. 도구는 이 사용자의 예약만 읽고 씁니다.
USER_ID = os.getenv("TRAVEL_USER_ID", "user_001")

# 에이전트가 쓰는 모델.
MODEL = os.getenv("TRAVEL_MODEL", "openai:gpt-6.1-terra")

# evals/와 노트북의 LLM judge가 에이전트를 채점할 때 쓰는 모델.
JUDGE_MODEL = os.getenv("JUDGE_MODEL", "openai:gpt-6.1-terra")
