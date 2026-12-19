# 여행 어시스턴트

LangChain Academy 에이전트 평가 과정에서 평가할 에이전트와 실습 노트북입니다. 에이전트는 LangChain으로 만든 여행 어시스턴트로, 여행자 한 명을 위해 항공편과 호텔을 검색하고 예약합니다. 예약은 작은 SQLite 데이터베이스(`travel.db`)에 저장됩니다.

모듈 0~2.2는 LangSmith(트레이스, 데이터셋, 실험)를 씁니다. 2.4 RebookBench와 3.2·3.3 온라인 평가는 LangSmith 없이 로컬에서 실행합니다.

## 설정

Python 3.12 이상, [uv](https://docs.astral.sh/uv/), OpenAI API 키, LangSmith API 키가 필요합니다. LangSmith는 무료 개발자 요금제로 충분합니다.

1. `travel-assistant` 폴더에서 의존성을 설치합니다.

    ```bash
    uv sync
    ```

    OneDrive처럼 하드링크가 막힌 폴더에서는 복사 모드로 설치하세요. Jupyter 커널이 실행 중이면 `.venv` 파일이 잠겨 설치가 실패하므로 커널을 먼저 종료하세요.

    ```powershell
    $env:UV_LINK_MODE = "copy"; uv sync     # PowerShell
    ```

    ```bash
    UV_LINK_MODE=copy uv sync              # bash
    ```

2. 예시 env 파일을 `.env`로 복사하고 키를 넣습니다 (PowerShell은 `copy .env.example .env`).

    ```bash
    cp .env.example .env
    ```

    ```
    OPENAI_API_KEY=sk-...
    LANGSMITH_API_KEY=lsv2_...
    LANGSMITH_TRACING=true
    LANGSMITH_PROJECT=travel-assistant
    ```

    에이전트와 judge가 쓸 모델도 `.env`에서 바꿀 수 있습니다. 아래 [설정값](#설정값)을 보세요.

3. 에이전트를 한 번 실행합니다.

    ```bash
    uv run python run.py '다음 금요일에 SFO에서 덴버로 가는 $300 이하 항공편 예약해 줘'
    ```

    터미널에 메시지와 도구 호출이 하나씩 출력됩니다. LangSmith에서 `travel-assistant` 프로젝트를 열면 트레이스를 볼 수 있습니다.

## 저장소 구성

| 폴더 | 내용 |
| --- | --- |
| `travel_assistant/` | 에이전트: 프롬프트, 도구, 데이터베이스 |
| `notebooks/` | 코드가 있는 강의마다 노트북 하나 |
| `evals/` | 평가자, judge, 노트북이 채점하는 기록된 에이전트 출력 |
| `traces/` | 녹화된 트레이스와, 이를 LangSmith에 업로드하는 스크립트 |
| `rebookbench/` | 2.4의 RebookBench: 케이스 20개(`cases.json`)와, 케이스마다 DB 사본 샌드박스에서 에이전트를 실행하고 채점하는 `local_bench.py` |
| `tests/` | `evals/live_trips.py`, `evals/budget.py`, `rebookbench/local_bench.py`의 pytest 테스트 |
| `results/` | 노트북이 저장하는 결과. 0.3의 품질 기준표(`quality_criteria.yaml`)는 1.4가, 3.2의 채점 결과는 3.3이 읽습니다. 실행하면 생기며 git에 올리지 않습니다. |

## 강의 노트북

`notebooks/`의 노트북을 번호 순서대로, 셀도 위에서부터 실행하세요. 커널은 `.venv`의 Python을 고릅니다. 각 노트북의 첫 셀은 `travel-assistant` 폴더로 이동하므로 `.env`, `travel.db`, `traces/`의 파일을 찾을 수 있습니다. 첫 셀은 `.env`에서 읽은 모델도 출력합니다.

편집기 대신 브라우저에서 열려면 `travel-assistant` 폴더에서 다음을 실행하세요. Jupyter는 프로젝트 의존성에 들어 있습니다.

```bash
uv run jupyter notebook notebooks/
```

| 노트북 | 하는 일 | LangSmith |
| --- | --- | --- |
| `0.1_setup` | 키를 확인하고 에이전트를 한 번 실행합니다 | 사용 |
| `0.2_langchain_overview` | LangChain의 모델·도구·`create_agent`를 익히고, `agent.py`·`tools.py`를 옮겨 에이전트를 직접 생성합니다 | 선택 |
| `0.3_read_traces` | 트레이스 20개를 업로드해 읽고 분류한 뒤, 메모로 품질 기준표 초안을 생성해 검토·저장합니다 | 사용 |
| `1.1_datasets` | 항공편 질문 데이터셋을 만듭니다 | 사용 |
| `1.3_experiments` | 데이터셋으로 에이전트를 실행합니다 | 사용 |
| `1.4_code_evaluators` | 날짜 검사를 추가하고, 프롬프트를 고치고, 비교합니다 | 사용 |
| `1.5_groundedness` | 기록된 답변이 도구 결과에 근거하는지 값 대조 코드와 주장 단위 judge로 채점합니다 | 사용 |
| `1.6_llm_as_judge` | 기록된 답변을 넓은 judge로 채점한 다음 좁은 judge로 채점합니다 | 사용 |
| `1.7_decision_models` | 답만 받는 의사결정 judge를 만들어 시간 judge와 비교합니다(선택) | 사용 |
| `2.1_pairwise` | `.env`의 에이전트 모델과 gpt-5.6-luna를 실제로 실행하고 쌍대 judge로 비교합니다 | 사용 |
| `2.2_multimodal` | 에이전트가 결항 스크린샷을 어떻게 처리하는지 채점합니다 | 사용 |
| `2.4_rebookbench` | 케이스마다 DB 사본 샌드박스를 만들어 RebookBench를 실행합니다 | 로컬 |
| `3.2_online_evaluators` | 예산 judge를 만들고, 녹화된 트래픽을 흘려보내며 대화가 끝날 때마다 채점합니다 | 로컬 |
| `3.3_align_your_judge` | 호텔 대화 20개에 레이블을 달고, judge가 레이블과 맞도록 프롬프트를 정렬합니다 | 로컬 |

LangSmith를 쓰는 노트북은 실험 결과 링크를 출력합니다. 비교 화면 같은 일부 내용은 LangSmith UI에서 확인합니다.

## 에이전트 사용하기

### 명령줄에서

`run.py`는 메시지 하나를 보내고 대화 전체를 출력합니다.

```bash
uv run python run.py "앞으로 예정된 여행이 뭐가 있어?"
```

실행할 때마다 새 대화입니다. 에이전트는 이전 메시지를 기억하지 못하지만, 이전에 한 예약은 데이터베이스에 저장되어 있으므로 볼 수 있습니다.

### Python이나 노트북에서

```python
from dotenv import load_dotenv
load_dotenv()

from travel_assistant.agent import agent

result = agent.invoke({"messages": [{"role": "user", "content": "2월 10일 SFO에서 시애틀 가는 항공편 찾아 줘"}]})
print(result["messages"][-1].text)
```

대화를 이어 가려면 이전 메시지에 새 메시지를 붙여서 다시 넘깁니다.

```python
messages = result["messages"] + [{"role": "user", "content": "가장 싼 직항으로 예약해 줘"}]
result = agent.invoke({"messages": messages})
print(result["messages"][-1].text)
```

## 해 볼 만한 요청

- "다음 금요일에 SFO에서 덴버로 가는 $300 이하 항공편 예약해 줘"
- "앞으로 예정된 여행이 뭐가 있어?"
- "시애틀 호텔 체크아웃을 하루 늦춰 줘"
- "시애틀에서 돌아오는 항공편 취소해 줘"
- "2월 12일부터 14일까지 시카고 호텔이 필요해요. 1박에 $200 이하로요"

## 알아 둘 점

**"오늘"은 고정되어 있습니다.** 언제 실행하든 에이전트는 오늘을 2027년 1월 19일 화요일로 생각합니다. 그래서 모두가 같은 날짜 검사 결과를 얻습니다. "다음 금요일"은 여러분의 달력이 아니라 에이전트 달력의 날짜입니다.

**도시.** 에이전트는 7개 도시만 압니다: 샌프란시스코(SFO), 로스앤젤레스(LAX), 시애틀(SEA), 덴버(DEN), 시카고(ORD), 뉴욕(JFK), 보스턴(BOS). 항공편은 2027년 1월 12일부터 3월 20일까지 운항합니다.

**예약은 초기화할 때까지 남습니다.** 데이터베이스는 에이전트가 처음 도구를 호출할 때 만들어집니다. 모든 예약, 변경, 취소는 바로 `travel.db`에 저장되고 에이전트가 멈춘 뒤에도 남습니다. 이것저것 시험해 본 뒤 깨끗하게 다시 시작하려면 초기화하세요.

```bash
uv run python -m travel_assistant.db --reset
```

노트북에서는 다음과 같이 합니다.

```python
from travel_assistant.db import reset_db
reset_db()
```

모듈 1의 평가는 초기화가 필요 없습니다. 데이터셋의 질문은 항공편을 검색만 하고 예약은 하지 않습니다.

**`travel-assistant` 폴더에서 실행하세요.** 데이터베이스 경로는 실행 위치를 기준으로 합니다. 다른 폴더에서 실행하면 별도의 두 번째 데이터베이스가 생겨 예약이 사라진 것처럼 보입니다.

**처음부터 예약된 여행이 하나 있습니다.** 기본 여행자(`user_001`)는 시애틀 여행이 있습니다: 2월 2일 SFO에서 SEA, 2월 2일부터 5일까지 호텔, 2월 5일 SEA에서 SFO. 항공사가 그 귀국 항공편을 결항시켰습니다. 두 번째 여행자(`user_002`)는 1월 24일 JFK에서 BOS로 가는 항공편이 있습니다. 에이전트는 두 번째 여행자의 예약을 보거나 바꿀 수 없습니다.

모든 수강생이 같은 항공편, 호텔, 가격을 봅니다.

**여행자 고르기.** 실행할 때 다른 여행자를 넘기지 않으면 에이전트는 `user_001`을 돕습니다. 도구는 그 여행자의 예약만 읽고 바꿉니다.

```python
from travel_assistant.tools import Context

agent.invoke({"messages": [...]}, context=Context(user_id="user_042"))
```

시드 데이터에 없는 여행자는 예약 없이 시작합니다. 여러 턴 대화에서는 매 턴 같은 여행자를 넘기세요. 그렇지 않으면 에이전트가 앞에서 한 예약을 보지 못합니다.

## 동작 방식

| 파일 | 하는 일 |
| --- | --- |
| `travel_assistant/agent.py` | 시스템 프롬프트와 `create_agent`로 만든 에이전트 |
| `travel_assistant/tools.py` | 에이전트의 도구와, 어떤 여행자를 돕는지 정하는 `Context` |
| `travel_assistant/db.py` | 데이터베이스 스키마, 시드 데이터, `reset_db()` |
| `travel_assistant/config.py` | 설정. 각 값은 환경 변수로 바꿀 수 있습니다. |
| `langgraph.json` | 에이전트를 `travel_assistant` 그래프로 노출합니다(LangGraph Studio용). |
| `run.py` | 메시지 하나로 에이전트를 실행합니다. |
| `evals/create_dataset.py` | 1.1의 항공편 질문 데이터셋을 명령줄에서 만듭니다. |
| `evals/evaluators.py` | 검색한 날짜를 확인하는 코드 검사(1.4)와 1.6의 judge |
| `evals/1.5_recorded_outputs.json` | 날짜 수정 전후로 이전 버전 에이전트가 데이터셋 예제마다 한 일. 1.5·1.6·1.7의 평가자가 채점합니다. |
| `evals/experiments.py` | 실험 결과가 LangSmith에 저장될 때까지 기다려 노트북이 다시 읽을 수 있게 합니다(1.7, 2.1). |
| `evals/live_trips.py` | 2.1에서 모델별로 에이전트를 실제로 실행하고, 새 여행자로 예약한 항공편·호텔과 답변을 돌려줍니다. |
| `evals/2.1_pairwise_outputs.json` | 2.1의 여행 요청 목록 |
| `evals/2.2_screenshot_outputs.json` | 2.2의 스크린샷마다 에이전트가 예약하고 답한 내용 |
| `evals/screenshots/` | 2.2의 결항 안내 이메일 스크린샷 2장 |
| `evals/budget.py` | 3.2·3.3의 예산 judge, 온라인 평가 시뮬레이션, 레이블 일치율 계산 |
| `evals/budget_judge.md` | 3.2 예산 judge 프롬프트의 우리 초안 |
| `evals/3.3_our_labels.json` | 3.3에서 레이블을 직접 달지 않을 때 쓰는 우리 레이블과 판단 근거 |
| `evals/threads.py` | 녹화된 트래픽에서 대화(스레드)를 읽는 도우미(3.2, 3.3) |
| `traces/upload_traces.py` | 저장된 트레이스 파일을 LangSmith 프로젝트에 업로드합니다(0.3). |
| `traces/0.3_flight_questions.json` | 0.3에서 읽는 트레이스 20개 |
| `traces/2.4_rebooking_requests.json` | 2.4를 시작할 때 읽는 재예약 대화 3개 |
| `traces/3.2_production_traffic.json` | 3.2·3.3의 프로덕션 트래픽: 대화 58개 |

### 도구

| 도구 | 하는 일 |
| --- | --- |
| `search_flights` | 한 날짜에 두 도시 사이의 항공편을 찾습니다. 최대 가격(운임과 수수료 합계)을 선택적으로 줄 수 있습니다. |
| `book_flight` | 항공편을 예약합니다. `reservation_id`를 넘기면 기존 항공편 예약을 변경합니다. |
| `book_hotel` | 1박 예산에 맞는 도시 내 최고 평점 호텔을 예약합니다. `reservation_id`를 넘기면 기존 호텔 예약을 변경합니다. |
| `cancel_reservation` | 예약을 취소합니다. 예약은 삭제되지 않고 `cancelled`로 표시됩니다. |
| `get_reservations` | 여행자의 확정된 예약을 나열합니다. |

도구는 같은 항공편을 두 번 예약하거나, 같은 도시에서 날짜가 겹치는 호텔 두 곳을 예약하지 않습니다.

### 데이터베이스

데이터베이스에는 세 테이블이 있습니다.

- `flights`: 노선별 하루 4편, 약 11,000편. 각각 항공사, 시각, 경유 횟수, 경유 공항, 운임, 수수료, 상태가 있습니다. 하나는 결항입니다: 2월 5일 시애틀에서 돌아오는 여행자의 항공편.
- `hotels`: 도시마다 호텔 3곳. 각각 1박 요금과 평점이 있습니다.
- `reservations`: 모든 예약. 사용자, 항공편 또는 호텔, 날짜, 총액, 상태(`confirmed` 또는 `cancelled`)가 있습니다.

직접 들여다보려면 (sqlite3 명령이 없는 Windows에서도 동작합니다):

```bash
uv run python -c "import sqlite3; [print(r) for r in sqlite3.connect('travel.db').execute('SELECT * FROM reservations')]"
```

## 설정값

`.env`나 환경 변수로 바꿀 수 있습니다. 기본값은 `.env`에 값이 없을 때 쓰입니다. `.env.example`은 두 모델을 `openai:gpt-6-luna`로 지정합니다.

| 환경 변수 | 기본값 | 하는 일 |
| --- | --- | --- |
| `TRAVEL_TODAY` | `2027-01-19` | 에이전트가 오늘로 여기는 날짜 |
| `TRAVEL_DB_PATH` | `travel.db` | 데이터베이스 파일 위치 |
| `TRAVEL_USER_ID` | `user_001` | 실행에서 여행자를 넘기지 않을 때 에이전트가 돕는 여행자 |
| `TRAVEL_MODEL` | `openai:gpt-6.1-terra` | 에이전트가 쓰는 모델 |
| `JUDGE_MODEL` | `openai:gpt-6.1-terra` | `evals/`와 노트북의 LLM judge가 쓰는 모델 |
| `DECISION_MODEL` | `openai:gpt-6-luna` | 1.7 의사결정 judge가 쓰는 모델 |

## 테스트

API를 호출하지 않는 단위 테스트입니다.

```bash
uv run --with pytest pytest -q tests
```
