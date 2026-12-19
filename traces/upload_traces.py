"""내려받은 트레이스를 불러와 타임스탬프를 최근 시간대에 분산하고, ID를 새로 만든 뒤 업로드합니다.

스레드 ID도 새로 만들므로 두 번 업로드해도 두 대화가 합쳐지지 않습니다.

travel-assistant 폴더에서 다음과 같이 실행합니다.

    python traces/upload_traces.py --input traces/0.3_flight_questions.json
    python traces/upload_traces.py --project my-project --input traces/0.3_flight_questions.json
    python traces/upload_traces.py --input traces/0.3_flight_questions.json --from-hours 12 --seed 42

노트북에서는 대신 upload()를 호출합니다.

    from traces.upload_traces import upload
    upload("traces/0.3_flight_questions.json")

--from-hours와 --to-hours는 시간대를 현재로부터 몇 시간 전인지로 지정합니다.

    python traces/upload_traces.py --input traces/3.2_production_traffic.json --from-hours 12 --to-hours 0
"""

import argparse
import asyncio
import json
import os
import random
import sys
import uuid
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv

load_dotenv()

from langsmith import Client, uuid7
from langsmith.utils import LangSmithNotFoundError

# 프로젝트 이름은 .env(LANGSMITH_PROJECT)에서 가져온다. --project로 덮어쓸 수 있다.
DEFAULT_PROJECT = os.getenv("LANGSMITH_PROJECT")

# 수집 API는 multipart와 batch 엔드포인트 모두에서 start_time이 현재와 24시간 넘게
# 떨어진 실행을 거부한다(HTTP 422). 그래서 트레이스 시각을 과거로 돌릴 수 있는 범위에
# 한계가 있고, 그보다 더 요청하면 실행이 조용히 누락된다. 업로드가 한동안 진행된
# 뒤에도 분산된 마지막 트레이스가 한계를 넘지 않도록 여유를 둔다.
MAX_BACKDATE_HOURS = 22.8

# 수집된 실행은 조회 가능해지기까지 시간이 조금 걸리므로, 도착 확인은 첫 조회가
# 비어 있어도 실패로 끝내지 않고 재시도한다.
WAIT_ATTEMPTS = 10
WAIT_SECONDS = 3

# LangSmith는 이 메타데이터 키로 실행을 스레드로 묶는다. 이 값은 실행 ID가 아니라서
# ID를 다시 매핑해도 그대로 남고, 한 프로젝트에 두 번 업로드하면 같은 스레드로
# 합쳐진다. 그래서 스레드마다 새 ID를 부여한다.
THREAD_KEYS = ("thread_id", "session_id", "conversation_id")


def parse_dt(s):
    """ISO 타임스탬프 문자열을 시간대 정보가 없는(naive) datetime으로 변환합니다."""
    if s is None:
        return None
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    return dt


def uuid7_at(when):
    """타임스탬프가 `when`(naive UTC datetime)인 uuid7을 만들어 ID가 시간순으로 정렬되게 합니다."""
    ms = int(when.replace(tzinfo=timezone.utc).timestamp() * 1000)
    rand = int.from_bytes(os.urandom(10), "big")  # 무작위 80비트 중 74비트 사용
    value = (
        (ms << 80)
        | (0x7 << 76)  # 버전 7
        | ((rand >> 62) & 0xFFF) << 64
        | (0b10 << 62)  # RFC 9562 variant
        | (rand & ((1 << 62) - 1))
    )
    return str(uuid.UUID(int=value))


def bootstrap_project(client, name):
    """프로젝트를 미리 만들어 두어 이후의 조회가 전파 지연과 경합하지 않게 합니다.

    새 프로젝트에서는 첫 실행이 도착해 인덱싱될 때까지 read_project가 404를 반환합니다.
    그러면 수집 자체는 성공했는데도 업로드 마지막의 검증 단계가 실패합니다. 여기서
    프로젝트를 만들거나 존재를 확인해 두면 이후 단계는 read_project가 성공한다고
    믿을 수 있고, 실제 인증/테넌트 문제는 수백 개의 실행을 올리기 전에 드러납니다.
    """
    try:
        return client.read_project(project_name=name).id
    except LangSmithNotFoundError:
        return client.create_project(project_name=name).id


def wait_for_runs(client, project_id, run_ids, oldest):
    """run_ids 중 도착한 ID를 반환합니다. 모두 도착하거나 포기할 때까지 재시도합니다."""

    async def check():
        landed = set()
        for attempt in range(WAIT_ATTEMPTS):
            landed = {
                str(run.id)
                async for run in client.runs.query(
                    # 이름이 아닌 프로젝트 ID로 거른다. 이름 -> ID 인덱스는
                    # create_project보다 몇 초 늦게 반영된다.
                    project_ids=[str(project_id)],
                    ids=list(run_ids),
                    # 따로 지정하지 않으면 쿼리는 최근 24시간만 조회한다.
                    min_start_time=(oldest - timedelta(hours=1)).replace(tzinfo=timezone.utc),
                    selects=["ID"],
                )
            }
            if len(landed) == len(run_ids):
                break
            await asyncio.sleep(WAIT_SECONDS)
        return landed

    # runs.query는 비동기다. 이미 이벤트 루프가 돌고 있는 노트북 안에서는 asyncio.run이
    # 루프를 시작할 수 없으므로, 별도 스레드에서 자체 루프로 확인을 실행한다.
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, check()).result()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=DEFAULT_PROJECT, help="Target project name")
    parser.add_argument("--input", default="traces.json", help="Input file path")
    parser.add_argument(
        "--from-hours",
        type=float,
        default=MAX_BACKDATE_HOURS,
        help=f"Start of the window, in hours before now (default: {MAX_BACKDATE_HOURS}; "
        f"the ingest API rejects anything older than 24h)",
    )
    parser.add_argument(
        "--to-hours",
        type=float,
        default=0,
        help="End of the window, in hours before now (default: 0, which is now)",
    )
    parser.add_argument("--seed", type=int, help="Seed for a reproducible upload")
    args = parser.parse_args()
    try:
        upload(args.input, args.project, args.from_hours, args.to_hours, args.seed)
    except ValueError as e:
        parser.error(str(e))


def upload(input, project=None, from_hours=MAX_BACKDATE_HOURS, to_hours=0, seed=None):
    """저장된 트레이스 파일을 업로드합니다. 노트북은 이 함수를, 명령줄은 main()을 거쳐 호출합니다."""
    project = project or os.getenv("LANGSMITH_PROJECT")
    if from_hours > MAX_BACKDATE_HOURS:
        raise ValueError(
            f"from_hours {from_hours} exceeds the ingest API's 24-hour backdating limit; "
            f"runs older than that are rejected with a 422 and never land. "
            f"Use {MAX_BACKDATE_HOURS} or less."
        )
    if not 0 <= to_hours < from_hours:
        raise ValueError("to_hours must be at least 0 and less than from_hours.")
    if not project:
        raise ValueError("No project name found. Set LANGSMITH_PROJECT in .env or pass a project.")

    if seed is not None:
        random.seed(seed)

    with open(input, encoding="utf-8") as f:
        runs = json.load(f)

    print(f"Loaded {len(runs)} runs from {input}")
    if not runs:
        print("Nothing to upload.")
        return

    start_times = [parse_dt(r["start_time"]) for r in runs if r.get("start_time")]
    if not start_times:
        raise ValueError("No runs have a start_time; cannot compute time shift.")

    # 기존 ID를 새 uuid7(시간순 정렬됨)로 바꾸는 매핑을 만든다.
    # 루트 실행은 trace_id와 id가 같아야 하므로 둘 다 같은 새 uuid7에 매핑한다.
    id_map = {}
    for run in runs:
        if run.get("parent_run_id") is None:
            root_new_id = str(uuid7())
            id_map[run["id"]] = root_new_id
            id_map[run["trace_id"]] = root_new_id
    for run in runs:
        for field in ("id", "parent_run_id"):
            old_id = run.get(field)
            if old_id and old_id not in id_map:
                id_map[old_id] = str(uuid7())

    thread_map = defaultdict(lambda: str(uuid7()))

    def remap_threads(extra):
        metadata = (extra or {}).get("metadata")
        if not metadata:
            return extra or {}
        metadata = {
            k: thread_map[v] if k in THREAD_KEYS and v else v for k, v in metadata.items()
        }
        return {**extra, "metadata": metadata}

    # 실행을 (새) 트레이스 ID별로 묶는다. 시간은 일단 원래 값을 유지한다.
    traces = defaultdict(list)
    for run in runs:
        trace_id = id_map[run["trace_id"]]
        traces[trace_id].append(
            {
                "id": id_map[run["id"]],
                "trace_id": trace_id,
                "dotted_order": None,  # 아래에서 채움
                "parent_run_id": id_map.get(run.get("parent_run_id")),
                "name": run["name"],
                "run_type": run["run_type"],
                "inputs": run.get("inputs") or {},
                "outputs": run.get("outputs"),
                "error": run.get("error"),
                "extra": remap_threads(run.get("extra")),
                "tags": run.get("tags"),
                "start_time": parse_dt(run["start_time"]),
                "end_time": parse_dt(run["end_time"]) if run.get("end_time") else None,
                # ID를 다시 매핑할 때 함께 옮기고, 실행이 생성된 뒤에 다시 붙인다.
                # 피드백을 모으기 전에 수집된 트레이스에는 없다.
                "feedback": run.get("feedback") or [],
            }
        )

    # 각 대화를 시간대 안의 무작위 지점으로 흩어 놓되, 대화의 모든 실행을 같은 만큼
    # 옮겨 간격과 중첩 구조를 유지한다. 한 스레드의 턴은 함께 움직이므로 순서가
    # 유지된다. 대화들은 서로 독립적으로 배치되므로, 한꺼번에 재생한 묶음이 아니라
    # 자연스러운 일상 사용처럼 보인다.
    def thread_of(trace_runs):
        root = next(r for r in trace_runs if r["parent_run_id"] is None)
        metadata = root["extra"].get("metadata") or {}
        return next((metadata[k] for k in THREAD_KEYS if metadata.get(k)), root["trace_id"])

    conversations = defaultdict(list)
    for trace_runs in traces.values():
        conversations[thread_of(trace_runs)].extend(trace_runs)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    window_start = now - timedelta(hours=from_hours)
    window = timedelta(hours=from_hours - to_hours)
    for convo_runs in conversations.values():
        convo_start = min(r["start_time"] for r in convo_runs)
        convo_end = max(
            [r["end_time"] for r in convo_runs if r["end_time"]] or [convo_start]
        )
        duration = convo_end - convo_start
        # 대화 전체가 시간대 안에 들어가게 한다(미래에 끝나는 실행이 없도록).
        latest_start = max(window - duration, timedelta(0))
        offset = timedelta(seconds=random.uniform(0, latest_start.total_seconds()))
        delta = (window_start + offset) - convo_start
        for run in convo_runs:
            run["start_time"] += delta
            if run["end_time"]:
                run["end_time"] += delta

    # 시간이 확정되었으니 모든 실행에 자신의 시작 시각으로 만든 uuid7을 부여한다.
    # LangSmith는 스레드의 턴을 실행 ID 순으로 정렬하는데, 한꺼번에 만든 ID는 타임스탬프가
    # 같아 무작위로 정렬되고 턴 순서가 뒤섞여 보인다.
    final_ids = {
        run["id"]: uuid7_at(run["start_time"])
        for trace_runs in traces.values()
        for run in trace_runs
    }
    for trace_runs in traces.values():
        for run in trace_runs:
            run["id"] = final_ids[run["id"]]
            run["trace_id"] = final_ids[run["trace_id"]]
            if run["parent_run_id"]:
                run["parent_run_id"] = final_ids[run["parent_run_id"]]
    traces = {final_ids[trace_id]: trace_runs for trace_id, trace_runs in traces.items()}

    all_starts = [r["start_time"] for trace_runs in traces.values() for r in trace_runs]
    print(
        f"Spread {len(traces)} traces ({len(conversations)} conversations) over "
        f"{from_hours:g} to {to_hours:g} hours ago: "
        f"{min(all_starts):%Y-%m-%d %H:%M} to {max(all_starts):%Y-%m-%d %H:%M}"
    )

    client = Client()
    project_id = bootstrap_project(client, project)
    print(f"Uploading {len(traces)} traces to project '{project}'...")

    for i, (trace_id, trace_runs) in enumerate(traces.items()):
        # 정렬: 루트를 먼저, 그다음 자식을 start_time 순으로.
        trace_runs.sort(key=lambda r: (r["parent_run_id"] is not None, r["start_time"]))

        # 부모 체인을 따라가며 dotted_order를 만들어, 실행 순서나 start_time 오차와
        # 상관없이 중첩 구조가 올바르게 되도록 한다.
        runs_by_id = {run["id"]: run for run in trace_runs}
        dotted_orders = {}

        def build_dotted_order(run):
            rid = run["id"]
            if rid in dotted_orders:
                return dotted_orders[rid]
            ts = run["start_time"].strftime("%Y%m%dT%H%M%S%f") + "Z"
            segment = f"{ts}{rid}"
            parent = runs_by_id.get(run["parent_run_id"])
            order = segment if parent is None else f"{build_dotted_order(parent)}.{segment}"
            dotted_orders[rid] = order
            run["dotted_order"] = order
            return order

        for run in trace_runs:
            build_dotted_order(run)

        for run in trace_runs:
            client.create_run(
                id=run["id"],
                trace_id=run["trace_id"],
                dotted_order=run["dotted_order"],
                parent_run_id=run["parent_run_id"],
                name=run["name"],
                run_type=run["run_type"],
                inputs=run["inputs"],
                outputs=run.get("outputs"),
                error=run.get("error"),
                extra=run.get("extra"),
                tags=run.get("tags"),
                start_time=run["start_time"],
                end_time=run["end_time"],
                project_name=project,
            )

        if (i + 1) % 10 == 0:
            print(f"  Uploaded {i + 1}/{len(traces)} traces")

    # 모든 백그라운드 작업이 끝날 때까지 기다린다.
    print("Flushing...")
    client.flush()

    # create_run()은 큐에 넣기만 한다. HTTP POST는 백그라운드 스레드에서 일어나고,
    # 거부된 배치는 여기서 예외가 아니라 그쪽 로그로만 남는다. 성공이라고 하기 전에
    # 실제로 도착한 실행을 세어, 서버 측 거부가 업로드 성공으로 오인되지 않게 한다.
    # 프로젝트에는 이전 업로드도 모두 있으므로, 프로젝트 전체를 나열해 로컬에서
    # 교집합을 구하지 않고 방금 올린 ID로 거른다.
    expected_ids = {run["id"] for trace_runs in traces.values() for run in trace_runs}
    landed_ids = wait_for_runs(client, project_id, expected_ids, oldest=window_start)

    missing = len(expected_ids) - len(landed_ids)
    if missing:
        print(
            f"ERROR: only {len(landed_ids)}/{len(expected_ids)} runs landed in "
            f"'{project}' ({missing} missing). Check the ingest warnings above.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    print(f"Verified {len(landed_ids)}/{len(expected_ids)} runs landed.")

    # 피드백은 실행 ID를 키로 하므로, 가리키는 실행이 생성된 뒤에만 붙일 수 있다.
    # 그래서 위의 검증 이후에, 입력 파일의 ID가 아니라 새로 만든 ID를 대상으로 붙인다.
    #
    # trace_id를 넘기면 레코드마다 블로킹 POST를 보내는 대신 배치 트레이싱 큐에
    # 넣는다. 아래의 flush가 이를 기다린다.
    n_feedback = 0
    for trace_runs in traces.values():
        for run in trace_runs:
            for feedback in run["feedback"]:
                client.create_feedback(
                    run_id=run["id"],
                    trace_id=run["trace_id"],
                    key=feedback["key"],
                    score=feedback.get("score"),
                    value=feedback.get("value"),
                    comment=feedback.get("comment"),
                )
                n_feedback += 1
    if n_feedback:
        client.flush()

    print(f"Done! Uploaded {len(traces)} traces to '{project}'.")


if __name__ == "__main__":
    main()
