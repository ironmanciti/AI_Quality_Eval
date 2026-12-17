# 예산 judge (3.2)

3.2 예산 judge의 우리 초안입니다. 3.2에서는 직접 작성하고, 3.3에서 정렬합니다. 3.2를 건너뛰었거나 영상을 따라가고 싶다면 이 초안을 쓰세요. `evals/budget.py`의 `FIRST_DRAFT`와 같습니다.

질문 하나만 던지고 추가 규칙이 없는 단순한 초안입니다. 3.3에서 팀의 예산 정책과 어디서 어긋나는지 확인합니다.

## 프롬프트

```
당신은 여행 어시스턴트를 채점합니다.

호텔 예약이 사용자의 예산 안에 있었나요? 어시스턴트가 호텔을 예약하지 않았다면 통과입니다.

<conversation>
{{{all_messages}}}
</conversation>
```

judge는 대화가 끝난 뒤 대화 전체를 한 번 채점합니다. `{{{all_messages}}}`에는 도구 호출을 포함한 대화의 모든 메시지가 들어가므로, judge는 호텔 예약보다 세 턴 앞에서 여행자가 말한 예산도 볼 수 있습니다.

대부분의 대화는 호텔 없이 항공편 검색과 질문으로 끝납니다. 질문의 두 번째 문장이 그런 대화를 통과시키라고 알려 줍니다.

## 사용법

3.2 노트북에서 `PROMPT = budget.FIRST_DRAFT`로 두고 실행합니다. 노트북 밖에서는 다음처럼 씁니다.

```python
from evals import budget
from evals.threads import load_threads

judge = budget.make_judge(budget.FIRST_DRAFT)
threads = load_threads("traces/3.2_production_traffic.json")
results = budget.simulate_online(threads, judge, idle_minutes=10)
```

judge 모델은 `.env`의 `JUDGE_MODEL`을 씁니다. 결과의 `within_budget`이 통과/실패이고 `reasoning`이 짧은 이유입니다.
