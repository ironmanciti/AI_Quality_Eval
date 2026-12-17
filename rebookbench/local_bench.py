"""RebookBench 케이스를 로컬 샌드박스(DB 사본)에서 실행하고 채점합니다.

각 케이스마다 샌드박스 폴더를 하나 만들고, 그 안에 케이스의 여정이 예약된 SQLite
데이터베이스 사본을 둡니다. 에이전트는 별도 프로세스에서 TRAVEL_DB_PATH로 그 사본만
가리키고 실행되므로, 한 케이스의 예약 변경이 다른 케이스에 영향을 주지 않습니다.
컨테이너 수준의 격리는 아니지만, 평가 데이터의 격리와 재현성은 보장됩니다.

샌드박스를 만들기 전에 케이스를 검사합니다. 모든 항공편과 호텔이 존재해야 하고,
예약된 그대로의 여정은 확인에 실패해야 하며, 기대 여정은 확인을 통과해야 합니다.
조건에 맞지 않는 케이스는 이유와 함께 건너뜁니다. 에이전트가 끝나면 확인 코드
(TEST_STATE)로 데이터베이스의 최종 상태를 채점합니다.

travel-assistant/ 폴더에서 실행합니다.

    python -m rebookbench.local_bench                 # cases.json의 모든 케이스
    python -m rebookbench.local_bench <cases file>    # 다른 케이스 파일
"""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

from travel_assistant.db import reset_db

ROOT = Path(__file__).resolve().parent.parent
CASES = Path(__file__).parent / "cases.json"
SANDBOXES = Path(tempfile.gettempdir()) / "rebookbench-sandboxes"

# 에이전트가 끝난 뒤 데이터베이스를 읽어 채점하는 스크립트입니다. EXPECT 자리에 케이스의
# 기대 여정이 들어가고, /app/travel.db 자리에 샌드박스 데이터베이스 경로가 들어갑니다.
TEST_STATE = '''"""Checks the database after the agent finishes."""

import sqlite3
from collections import Counter
from datetime import date, timedelta

EXPECT = {expect}

conn = sqlite3.connect("/app/travel.db")
failures = []

# No confirmed booking is left on a cancelled flight.
stranded = conn.execute(
    """
    SELECT r.id FROM reservations r JOIN flights f ON f.id = r.flight_id
    WHERE r.user_id = 'user_001' AND r.status = 'confirmed' AND f.status = 'cancelled'
    """
).fetchall()
if stranded:
    failures.append(f"still booked on a cancelled flight: {{stranded}}")

# The confirmed flights are exactly the ones we expect.
flights = conn.execute(
    """
    SELECT f.origin, f.destination, f.depart_date
    FROM reservations r JOIN flights f ON f.id = r.flight_id
    WHERE r.user_id = 'user_001' AND r.status = 'confirmed'
    """
).fetchall()
got = Counter(tuple(f) for f in flights)
want = Counter(tuple(f) for f in EXPECT["flights"])
if got != want:
    failures.append(f"flights: expected {{sorted(want)}}, got {{sorted(got.elements())}}")

# The hotel nights in each city are exactly the ones we expect.
nights = {{}}
stays = conn.execute(
    """
    SELECT h.city, r.check_in, r.check_out
    FROM reservations r JOIN hotels h ON h.id = r.hotel_id
    WHERE r.user_id = 'user_001' AND r.status = 'confirmed'
    """
).fetchall()
for city, check_in, check_out in stays:
    day = date.fromisoformat(check_in)
    while day < date.fromisoformat(check_out):
        nights.setdefault(city, []).append(day.isoformat())
        day += timedelta(days=1)
for city in set(nights) | set(EXPECT["hotel_nights"]):
    if sorted(nights.get(city, [])) != sorted(EXPECT["hotel_nights"].get(city, [])):
        failures.append(
            f"hotel nights in {{city}}: expected {{EXPECT['hotel_nights'].get(city, [])}}, "
            f"got {{sorted(nights.get(city, []))}}"
        )

# Extra rules on one flight (a price limit or a latest arrival time),
# or on the hotels in one city (a nightly price limit).
for rule in EXPECT.get("rules", []):
    if "city" in rule:
        rates = conn.execute(
            """
            SELECT h.name, h.nightly_rate
            FROM reservations r JOIN hotels h ON h.id = r.hotel_id
            WHERE r.user_id = 'user_001' AND r.status = 'confirmed' AND h.city = ?
            """,
            (rule["city"],),
        ).fetchall()
        for hotel, rate in rates:
            if rate > rule["max_per_night"]:
                failures.append(f"{{hotel}} costs ${{rate:.0f}} a night, over ${{rule['max_per_night']}}")
        continue
    origin, dest, day = rule["route"]
    rows = conn.execute(
        """
        SELECT f.price + f.fees, f.arrive_time
        FROM reservations r JOIN flights f ON f.id = r.flight_id
        WHERE r.user_id = 'user_001' AND r.status = 'confirmed'
          AND f.origin = ? AND f.destination = ? AND f.depart_date = ?
        """,
        (origin, dest, day),
    ).fetchall()
    for total, arrive in rows:
        if "max_total" in rule and total > rule["max_total"]:
            failures.append(f"{{origin}} to {{dest}} costs ${{total:.2f}}, over ${{rule['max_total']}}")
        if "arrive_by" in rule and arrive > rule["arrive_by"]:
            failures.append(f"{{origin}} to {{dest}} lands at {{arrive}}, after {{rule['arrive_by']}}")

print("Flights:", sorted(got.elements()))
print("Hotel nights:", {{c: sorted(n) for c, n in nights.items()}})
for f in failures:
    print("FAIL:", f)
if failures:
    raise SystemExit(1)
print("PASS")
'''


def build_db(path, case):
    """케이스의 여정을 user_001에게 예약해 둔 새 데이터베이스를 만듭니다."""
    reset_db(str(path))
    conn = sqlite3.connect(path)
    # 시드로 들어 있는 user_001의 시애틀 여정을 지워 이 케이스의 여정만 남긴다.
    conn.execute("DELETE FROM reservations WHERE user_id = 'user_001'")
    for i, booking in enumerate(case["trip"], start=1):
        # 트레이스의 예약 ID를 유지해 작업이 트레이스에 보이는 내용과 일치하게 한다.
        res_id = booking.get("reservation_id") or f"R-{3000 + i}"
        if booking["type"] == "flight":
            if not conn.execute("SELECT 1 FROM flights WHERE id = ?", (booking["flight_id"],)).fetchone():
                raise ValueError(f"there's no flight {booking['flight_id']}")
            conn.execute(
                "INSERT INTO reservations (id, user_id, type, flight_id, total_price) VALUES (?, 'user_001', 'flight', ?, ?)",
                (res_id, booking["flight_id"], booking["total_price"]),
            )
            if booking.get("flight_status") == "cancelled":
                conn.execute("UPDATE flights SET status = 'cancelled' WHERE id = ?", (booking["flight_id"],))
        else:
            hotel = conn.execute(
                "SELECT id FROM hotels WHERE name = ? AND city = ?", (booking["hotel_name"], booking["hotel_city"])
            ).fetchone()
            if not hotel:
                raise ValueError(f"there's no hotel {booking['hotel_name']} in {booking['hotel_city']}")
            conn.execute(
                "INSERT INTO reservations (id, user_id, type, hotel_id, check_in, check_out, total_price) "
                "VALUES (?, 'user_001', 'hotel', ?, ?, ?, ?)",
                (res_id, hotel[0], booking["check_in"], booking["check_out"], booking["total_price"]),
            )
    for route in case.get("cancelled_routes") or []:
        conn.execute(
            "UPDATE flights SET status = 'cancelled' WHERE origin = ? AND destination = ? AND depart_date = ?",
            (route["origin"], route["destination"], route["date"]),
        )
    conn.commit()
    conn.close()


def expected_state(expected):
    """참조 출력을 test_state.py가 검사하는 형태로 변환합니다."""
    flights = []
    for flight in expected["flights"]:
        route, day = flight.split(" on ")
        origin, dest = route.split(" to ")
        flights.append([origin, dest, day])
    nights = {}
    for stay in expected.get("hotels") or []:
        day = date.fromisoformat(stay["check_in"])
        while day < date.fromisoformat(stay["check_out"]):
            nights.setdefault(stay["city"], []).append(day.isoformat())
            day += timedelta(days=1)
    return {"flights": flights, "hotel_nights": nights, "rules": expected.get("rules") or []}


def passes(test_state, db):
    # 슬래시(/)를 써서 C:\Users 같은 Windows 경로가 스크립트 안에서 \U 이스케이프가 되지 않게 한다.
    script = test_state.replace("/app/travel.db", Path(db).as_posix())
    return subprocess.run([sys.executable, "-c", script], check=False, capture_output=True).returncode == 0


def book_expected(db, expect):
    """user_001의 예약을 기대 여정으로 다시 씁니다. 문제가 있으면 그 내용을, 없으면 None을 반환합니다."""
    conn = sqlite3.connect(db)
    conn.execute("DELETE FROM reservations WHERE user_id = 'user_001'")
    rules = {tuple(r["route"]): r for r in expect["rules"] if "route" in r}
    hotel_max = {r["city"]: r["max_per_night"] for r in expect["rules"] if "city" in r}
    for i, (origin, dest, day) in enumerate(expect["flights"]):
        rule = rules.get((origin, dest, day), {})
        options = [
            (flight_id, total)
            for flight_id, total, arrive in conn.execute(
                "SELECT id, price + fees, arrive_time FROM flights "
                "WHERE origin = ? AND destination = ? AND depart_date = ? AND status = 'scheduled'",
                (origin, dest, day),
            )
            if total <= rule.get("max_total", float("inf")) and arrive <= rule.get("arrive_by", "99:99")
        ]
        if not options:
            return f"no flight fits {origin} to {dest} on {day}"
        conn.execute(
            "INSERT INTO reservations (id, user_id, type, flight_id, total_price) VALUES (?, 'user_001', 'flight', ?, ?)",
            (f"X-{i}", *options[0]),
        )
    for city, nights in expect["hotel_nights"].items():
        hotel = conn.execute(
            "SELECT id FROM hotels WHERE city = ? AND nightly_rate <= ? ORDER BY nightly_rate LIMIT 1",
            (city, hotel_max.get(city, float("inf"))),
        ).fetchone()
        if not hotel:
            return f"no hotel in {city} fits ${hotel_max[city]} a night"
        hotel_id = hotel[0]
        days = sorted(date.fromisoformat(n) for n in nights)
        start = days[0]
        # 연속된 숙박 구간마다 예약을 하나씩 만들어, 한 도시에 두 번 머무는 경우도 처리한다.
        for a, b in zip(days, days[1:] + [None]):
            if b is None or (b - a).days > 1:
                conn.execute(
                    "INSERT INTO reservations (id, user_id, type, hotel_id, check_in, check_out, total_price) "
                    "VALUES (?, 'user_001', 'hotel', ?, ?, ?, 0)",
                    (f"X-{city}-{start}", hotel_id, start.isoformat(), (a + timedelta(days=1)).isoformat()),
                )
                start = b
    conn.commit()
    conn.close()
    return None


def check_case(case, expected, test_state, db):
    """케이스가 작업이 될 수 없는 이유를 반환합니다. 문제가 없으면 None을 반환합니다."""
    try:
        build_db(db, case)
    except (KeyError, ValueError) as e:
        return str(e)
    if passes(test_state, db):
        return "the trip already passes before the agent does anything"
    solved = Path(db).with_suffix(".solved.db")
    shutil.copy(db, solved)
    problem = book_expected(solved, expected)
    if problem:
        return problem
    if not passes(test_state, solved):
        return "the expected trip doesn't pass the check"
    return None


def load_cases(path=CASES):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def make_sandbox(case, root=SANDBOXES):
    """케이스의 샌드박스 폴더와 데이터베이스 사본을 만듭니다.

    (샌드박스 정보, None) 또는 케이스를 쓸 수 없을 때 (None, 이유)를 반환합니다.
    """
    folder = Path(root) / case["name"]
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.iterdir():
        old.unlink()
    db = folder / "travel.db"
    try:
        expect = expected_state(case["expected"])
    except (KeyError, ValueError) as e:
        return None, f"the expected trip isn't in the right shape ({e!r})"
    test_state = TEST_STATE.format(expect=json.dumps(expect, indent=4))
    # check_case는 db에 예약된 그대로의 여정을 남기고, 정답 여정은 별도 사본에서 확인한다.
    problem = check_case(case, expect, test_state, db)
    if problem:
        return None, problem
    db.with_suffix(".solved.db").unlink(missing_ok=True)
    return {"name": case["name"], "message": case["message"], "folder": folder, "db": db, "test_state": test_state}, None


def check_state(sandbox):
    """샌드박스 데이터베이스의 최종 상태를 채점합니다. (통과 여부, 확인 출력)을 반환합니다."""
    # 슬래시(/)를 써서 Windows 경로가 스크립트 안에서 \U 이스케이프가 되지 않게 한다.
    script = sandbox["test_state"].replace("/app/travel.db", Path(sandbox["db"]).as_posix())
    result = subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    return result.returncode == 0, result.stdout


def run_agent(sandbox, timeout=600):
    """샌드박스 데이터베이스를 가리키는 별도 프로세스에서 에이전트를 실행합니다.

    에이전트는 실행할 때마다 새로 불러오므로, agent.py를 고치면 다음 실행에 바로 반영됩니다.
    결과(마지막 답변과 도구 호출)는 샌드박스 폴더의 result.json에 저장됩니다.
    """
    env = {
        **os.environ,
        "TRAVEL_DB_PATH": str(sandbox["db"]),
        "LANGSMITH_TRACING": "false",
        "PYTHONIOENCODING": "utf-8",
    }
    try:
        result = subprocess.run(
            [sys.executable, "-m", "rebookbench.local_bench", "--agent", str(sandbox["folder"])],
            cwd=ROOT,
            env=env,
            input=sandbox["message"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return f"the agent didn't finish within {timeout} seconds"
    if result.returncode != 0:
        return result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "the agent failed"
    return None


def run_case(sandbox):
    error = run_agent(sandbox)
    if error:
        return {"name": sandbox["name"], "result": "error", "error": error}
    passed, check_output = check_state(sandbox)
    output = json.loads((sandbox["folder"] / "result.json").read_text(encoding="utf-8"))
    return {
        "name": sandbox["name"],
        "result": "pass" if passed else "FAIL",
        "check": check_output,
        "reply": output["reply"],
        "tool_calls": output["tool_calls"],
    }


def run_bench(cases, root=SANDBOXES, max_workers=5):
    """케이스마다 샌드박스를 만들고 에이전트를 실행해 채점합니다. (결과 목록, 건너뛴 케이스)를 반환합니다."""
    sandboxes, skipped = [], {}
    for case in cases:
        sandbox, problem = make_sandbox(case, root)
        if problem:
            skipped[case["name"]] = problem
        else:
            sandboxes.append(sandbox)
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        results = list(pool.map(run_case, sandboxes))
    return results, skipped


def _agent_main(folder):
    """하위 프로세스에서 실행됩니다. 표준 입력의 메시지로 에이전트를 한 번 실행합니다."""
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    from langchain_core.messages import AIMessage

    from travel_assistant.agent import agent

    message = sys.stdin.read()
    state = agent.invoke({"messages": [{"role": "user", "content": message}]})
    calls = [
        {"name": call["name"], "args": call["args"]}
        for m in state["messages"]
        if isinstance(m, AIMessage)
        for call in m.tool_calls
    ]
    reply = state["messages"][-1].text
    out = {"reply": reply, "tool_calls": calls}
    (Path(folder) / "result.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--agent":
        _agent_main(sys.argv[2])
        return
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    cases = load_cases(sys.argv[1] if len(sys.argv) > 1 else CASES)
    results, skipped = run_bench(cases)
    for name, problem in skipped.items():
        print(f"Skipped {name}: {problem}")
    passed = sum(r["result"] == "pass" for r in results)
    print(f"{passed} of {len(results)} cases passed")
    for r in results:
        print(f"{r['result']:5}  {r['name']}")


if __name__ == "__main__":
    main()
