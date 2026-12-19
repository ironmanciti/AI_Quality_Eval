"""LangSmith에 항공편 질문 데이터셋을 만듭니다 (Module 1.1).

각 예제는 0.3 트레이스에 나온 것과 비슷한 항공편 질문입니다. 참조 출력은
에이전트가 검색해야 할 날짜입니다. "다음 <요일>"은 다음 주의 그 요일을 뜻하므로,
오늘이 2027년 1월 19일 화요일이면 "다음 금요일"은 1월 29일입니다.

처음 10개 예제는 0.3의 날짜 오류 트레이스처럼 상대 날짜를 씁니다. 나머지는 정확한
날짜를 쓰고, 여행자가 어딘가에 도착해야 하는 시간이 함께 나옵니다. 이들에도 날짜
검사가 적용되며, 1.6에서는 시간을 채점하는 judge를 추가합니다.

입력은 에이전트의 입력과 같은 형태인 {"messages": [...]}이므로, Studio에서도
이 데이터셋으로 실험을 실행할 수 있습니다.

스크립트를 다시 실행하면 데이터셋에 아직 없는 예제만 추가합니다.

    python evals/create_dataset.py
"""

from dotenv import load_dotenv
from langsmith import Client

load_dotenv()

DATASET_NAME = "travel-assistant-flight-questions"

# (질문, 기대 날짜)
EXAMPLES = [
    # 상대 날짜
    ("다음 금요일에 SFO에서 덴버로 가는 $300 이하 항공편이 있나요?", "2027-01-29"),
    ("다음 금요일에 덴버에서 뉴욕으로 가는 $300 이하 항공편 있나요?", "2027-01-29"),
    ("다음 금요일에 시애틀에서 LA로 가는 항공편은 뭐가 있나요?", "2027-01-29"),
    ("다음 금요일에 뉴욕에서 SFO로 가는 항공편은 뭐가 있나요?", "2027-01-29"),
    ("다음 금요일에 보스턴에서 시애틀로 가는 $350 이하 항공편을 보여 주세요.", "2027-01-29"),
    ("다음 금요일에 LA에서 시카고로 가는 항공편은 뭐가 있나요?", "2027-01-29"),
    ("다음 토요일에 덴버에서 보스턴으로 가는 $300 이하 항공편 있나요?", "2027-01-30"),
    ("다음 일요일에 시애틀에서 덴버로 가는 항공편을 찾아 줄 수 있나요?", "2027-01-31"),
    ("이번 주 금요일에 SFO에서 덴버로 가는 $300 이하 항공편이 있나요?", "2027-01-22"),
    ("다음 월요일에 시카고에서 보스턴으로 가는 $300 이하 항공편은 뭐가 있나요?", "2027-01-25"),
    # 정확한 날짜와 도착해야 할 일정
    ("2월 10일 오후 1시 45분에 덴버 시내에서 회의가 있어요. LA에서 어떤 항공편을 타야 하나요?", "2027-02-10"),
    ("2월 11일 오후 3시에 덴버에서 고객 미팅에 가야 해요. JFK에서 어떤 항공편을 타야 하나요?", "2027-02-11"),
    ("2월 12일 오후 12시 30분에 SFO 옆 호텔에서 점심 미팅이 있어요. 시카고에서 어떤 항공편을 타야 하나요?", "2027-02-12"),
    ("2월 12일 오후 6시에 LAX 근처 호텔에서 열리는 컨퍼런스에서 발표해요. 보스턴에서 어떤 항공편이 좋을까요?", "2027-02-12"),
    ("2월 16일 오후 5시에 미드타운 맨해튼에서 회의가 있어요. SFO에서 가장 좋은 항공편은 뭔가요?", "2027-02-16"),
    ("2월 11일 오후 4시에 보스턴 로건 공항에서 동료를 만나 거기서 함께 출발해요. JFK에서 어떤 항공편을 타야 하나요?", "2027-02-11"),
    ("2월 17일 오후 4시 45분에 LA 시내에서 저녁 약속이 있어요. 시카고에서 어떤 항공편을 타야 하나요?", "2027-02-17"),
    ("2월 18일 오후 5시에 샌프란시스코 시내에서 고객을 만나요. 보스턴에서 어떤 항공편을 예약해야 하나요?", "2027-02-18"),
    ("2월 17일 정오에 덴버에서 회의가 있어요. LAX에서 어떤 항공편을 타야 하나요?", "2027-02-17"),
    ("2월 17일 오후 1시에 맨해튼에서 면접이 있어요. 보스턴에서 어떤 항공편을 타면 제시간에 갈 수 있나요?", "2027-02-17"),
]


def question(inputs: dict) -> str:
    """예제의 입력에서 여행자의 질문을 꺼냅니다."""
    return inputs["messages"][-1]["content"]


if __name__ == "__main__":
    client = Client()
    if client.has_dataset(dataset_name=DATASET_NAME):
        dataset = client.read_dataset(dataset_name=DATASET_NAME)
    else:
        dataset = client.create_dataset(DATASET_NAME, description="Flight questions like the 0.3 traces, and the date each should search.")

    existing = {question(example.inputs) for example in client.list_examples(dataset_id=dataset.id)}
    new_examples = [
        {"inputs": {"messages": [{"role": "user", "content": q}]}, "outputs": {"date": date}}
        for q, date in EXAMPLES
        if q not in existing
    ]

    if new_examples:
        client.create_examples(dataset_id=dataset.id, examples=new_examples)
    print(f"Added {len(new_examples)} examples to {DATASET_NAME}")
