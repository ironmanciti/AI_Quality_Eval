"""실험을 실행한 직후 다시 읽는 노트북을 위한 보조 코드입니다.

evaluate()가 반환된 직후에는 LangSmith가 아직 모든 실행을 저장하지 못했을 수
있습니다. 그러면 실험을 다시 읽는 코드(pairwise 비교 등)가 실제보다 적은
실행을 보게 됩니다. wait_for_runs는 실행이 모두 저장될 때까지 기다립니다.
"""

import time

from langsmith import Client


def wait_for_runs(experiment_name: str, count: int, timeout: float = 120) -> None:
    client = Client()
    deadline = time.time() + timeout
    while True:
        project = client.read_project(project_name=experiment_name, include_stats=True)
        if (project.run_count or 0) >= count:
            return
        if time.time() > deadline:
            raise TimeoutError(f"{experiment_name} has {project.run_count} of {count} runs after {timeout} seconds")
        time.sleep(3)
