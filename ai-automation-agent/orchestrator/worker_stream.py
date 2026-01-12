import json
from pathlib import Path
from typing import Generator
from orchestrator.worker import (
    write_artifact,
    run_install_and_tests,
    run_manifest_run,
    collect_workspace_files,
)
from generator.llm_adapter import llm_generate_artifact
import uuid
import tempfile


def process_task_prompt_stream(
    task_prompt: str,
    model: str = "deepseek-chat",
) -> Generator[dict, None, None]:

    job_dir = Path(tempfile.gettempdir()) / "ai_jobs" / uuid.uuid4().hex
    job_dir.mkdir(parents=True, exist_ok=True)

    iteration = 0

    # ---------------- STAGE: TASK RECEIVED ----------------
    yield {
        "type": "stage",
        "name": "task_received",
        "iteration": iteration,
        "job_dir": str(job_dir),
    }

    # ---------------- STAGE: GENERATE CODE ----------------
    yield {
        "type": "stage",
        "name": "generating_code",
        "iteration": iteration,
    }

    artifact = llm_generate_artifact(task_prompt, model=model)

    write_artifact(artifact, job_dir)
    manifest = artifact.get("manifest", {})

    yield {
        "type": "artifact",
        "iteration": iteration,
        "files": list(artifact["files"].keys()),
    }

    # ---------------- STAGE: RUN TESTS ----------------
    yield {
        "type": "stage",
        "name": "running_tests",
        "iteration": iteration,
    }

    test_res = run_install_and_tests(job_dir, manifest)

    yield {
        "type": "log",
        "iteration": iteration,
        "source": "pytest",
        "stdout": test_res.get("stdout", ""),
        "stderr": test_res.get("stderr", ""),
        "returncode": test_res.get("returncode"),
    }

    if test_res.get("returncode") != 0:
        yield {
            "type": "error",
            "iteration": iteration,
            "message": "Tests failed",
        }
        return

    yield {
        "type": "stage",
        "name": "tests_passed",
        "iteration": iteration,
    }

    # ---------------- STAGE: RUN SCRIPT ----------------
    if manifest.get("run"):
        yield {
            "type": "stage",
            "name": "running_script",
            "iteration": iteration,
        }

        run_res = run_manifest_run(job_dir, manifest)

        yield {
            "type": "log",
            "iteration": iteration,
            "source": "script",
            "stdout": run_res.get("stdout", ""),
            "stderr": run_res.get("stderr", ""),
            "returncode": run_res.get("returncode"),
        }

    # ---------------- FINAL ----------------
    collected_files = collect_workspace_files(job_dir)

    yield {
        "type": "done",
        "iteration": iteration,
        "job_dir": str(job_dir),
        "files": collected_files,
    }