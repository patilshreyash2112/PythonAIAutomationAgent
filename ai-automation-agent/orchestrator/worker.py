import os
import json
import shutil
import subprocess
import tempfile
import sys
from pathlib import Path
import uuid
from typing import Dict
import difflib
import logging

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from generator.llm_adapter import llm_generate_artifact, llm_debug_fix

LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()
LOG_FORMAT = os.environ.get(
    "LOG_FORMAT", "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)
_logging_configured = False

def _configure_logging():
    global _logging_configured
    if _logging_configured:
        return
    logging.basicConfig(
        level=getattr(logging, LOG_LEVEL, logging.INFO),
        format=LOG_FORMAT,
    )
    _logging_configured = True

_configure_logging()
LOGGER = logging.getLogger("ai_automation.orchestrator.worker")

SANDBOX_IMAGE = os.environ.get("SANDBOX_IMAGE", "ai-sandbox:latest")
_workdir_env = os.environ.get("WORKDIR_BASE")
if _workdir_env:
    WORKDIR_BASE = Path(_workdir_env)
else:
    WORKDIR_BASE = Path(tempfile.gettempdir()) / "ai_jobs"
WORKDIR_BASE = Path(os.path.abspath(str(WORKDIR_BASE)))
MAX_ITER = int(os.environ.get("MAX_ITER", "3"))
TIMEOUT_PER_STEP = int(os.environ.get("TIMEOUT_PER_STEP", "120"))

def write_artifact(artifact: Dict, job_dir: Path):
    """
    Write artifact['files'] to disk. Also persist artifact['manifest'] as manifest.json
    if the manifest wasn't included in files.
    """
    job_dir.mkdir(parents=True, exist_ok=True)
    # write files provided by the LLM
    for fname, content in artifact.get("files", {}).items():
        target = job_dir / fname
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8") as f:
            f.write(content)

    # if artifact has a manifest dict but didn't include it in files, write it
    manifest_obj = artifact.get("manifest")
    if manifest_obj:
        manifest_path = job_dir / "manifest.json"
        # Only write if not already written by files
        if not manifest_path.exists():
            try:
                with open(manifest_path, "w", encoding="utf-8") as mf:
                    json.dump(manifest_obj, mf, indent=2)
            except Exception:
                LOGGER.exception("Failed to write manifest.json to job dir")

def collect_workspace_files(job_dir: Path) -> list:
    artifacts = []
    for p in job_dir.rglob("*"):
        if p.is_file():
            artifacts.append(str(p.relative_to(job_dir)))
    return artifacts

def _docker_run_cmd(job_dir: Path, manifest: Dict, command: str, timeout_sec: int = TIMEOUT_PER_STEP) -> subprocess.CompletedProcess:
    container_name = f"sandbox_job_{uuid.uuid4().hex[:8]}"
    # Make Windows mounts robust: convert backslashes to forward slashes and quote paths in the command
    p = str(job_dir.resolve())
    mounts = f'-v "{p}:/work"' if os.name == "nt" else f"-v {p}:/work:Z"
    network_opt = "--network none" if not manifest.get("network_required", False) else ""
    full_cmd = f'docker run --rm --name {container_name} {mounts} {network_opt} -w /work {SANDBOX_IMAGE} /bin/bash -lc "{command}"'
    LOGGER.debug("Running docker command: %s", full_cmd)
    proc = subprocess.run(full_cmd, shell=True, capture_output=True, text=True, timeout=timeout_sec)
    return proc

def run_install_and_tests(job_dir: Path, manifest: Dict) -> Dict:
    test_cmd = 'pip install -r requirements.txt --no-input && ' + manifest.get("test", "pytest -q")
    LOGGER.info("Executing test command")
    proc = _docker_run_cmd(job_dir, manifest, test_cmd)
    return {"returncode": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}

def _fill_manifest_placeholders(run_instr: str, manifest: Dict) -> str:
    mapping = {
        "<URL>": "https://example.com/abc",
        "<INPUT>": "https://example.com/abc",
        "<OUTPUT>": "out.json",
        "<PATH>": ".",
        "<FILE>": "sample.csv",
    }
    filled = run_instr
    for key, val in mapping.items():
        filled = filled.replace(key, val)
    return filled

def ensure_manifest_run(task_prompt: str, artifact: Dict, model: str = None) -> Dict:
    manifest = artifact.get("manifest", {})
    if manifest and manifest.get("run"):
        return artifact
    LOGGER.info("Artifact missing manifest.run; requesting LLM to add a minimal run instruction.")
    prompt = (
        "The previous artifact lacks a manifest.run. Add a manifest.run that runs the entrypoint in mock mode "
        "using concrete demo inputs (https://example.com/abc) and set network_required=false. "
        "Return the full JSON artifact only."
    )
    updated = llm_debug_fix(task_prompt + "\n" + prompt, artifact, pytest_output="MISSING_MANIFEST", model=model)
    if updated and updated.get("manifest", {}).get("run"):
        LOGGER.info("LLM provided manifest.run via ensure_manifest_run.")
        return updated
    LOGGER.warning("LLM did not provide manifest.run; leaving artifact unchanged.")
    return artifact

def run_manifest_run(job_dir: Path, manifest: Dict) -> Dict:
    run_instr = manifest.get("run")
    if not run_instr:
        return {"skipped": True, "reason": "no run instruction"}
    if not manifest.get("network_required", False):
        run_instr_filled = _fill_manifest_placeholders(run_instr, manifest)
    else:
        run_instr_filled = run_instr
    # persist the run command for easy inspection
    try:
        with open(job_dir / "run_command.txt", "w", encoding="utf-8") as f:
            f.write(run_instr_filled)
    except Exception:
        LOGGER.exception("Failed to write run_command.txt")
    LOGGER.info("Executing run command from manifest: %s", run_instr_filled)
    proc = _docker_run_cmd(job_dir, manifest, run_instr_filled)
    return {"returncode": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}

def _snapshot_files(job_dir: Path, dest: Path):
    dest.mkdir(parents=True, exist_ok=True)
    skip_prefixes = []
    try:
        skip_prefixes.append(dest.relative_to(job_dir).parts)
    except ValueError:
        pass
    skip_prefixes.append(("iterations",))

    for p in job_dir.rglob("*"):
        if p.is_file():
            relative = p.relative_to(job_dir)
            if any(relative.parts[:len(prefix)] == prefix for prefix in skip_prefixes if prefix):
                continue
            target = dest / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)

def _diff_text(a: str, b: str) -> str:
    ad = a.splitlines(keepends=True)
    bd = b.splitlines(keepends=True)
    return "".join(difflib.unified_diff(ad, bd, fromfile="before", tofile="after"))

def process_task_prompt(task_prompt: str, model: str = None, max_iter: int = None) -> Dict:
    """
    Top-level orchestrator loop:
      - call llm_generate_artifact
      - write files
      - run tests
      - if fail: call llm_debug_fix and iterate up to effective_max_iter

    Accepts per-call model and max_iter to avoid mutating global env.
    Returns final result dict containing job_dir, iteration info, collected_files, tests and run results.
    """
    # Resolve model and effective max iterations from arguments or environment/defaults
    model = model or os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
    try:
        effective_max_iter = int(max_iter) if max_iter is not None else int(os.environ.get("MAX_ITER", MAX_ITER))
    except Exception:
        effective_max_iter = MAX_ITER

    job_dir = WORKDIR_BASE / uuid.uuid4().hex
    LOGGER.info("Creating job dir: %s", job_dir)

    # initial generation (pass model and max_iterations explicitly)
    artifact = llm_generate_artifact(task_prompt, model=model, max_iterations=effective_max_iter)
    iterations = []
    # write initial files
    write_artifact(artifact, job_dir)
    manifest = artifact.get("manifest", {})

    for iter_n in range(0, effective_max_iter + 1):
        iter_id = f"iter-{iter_n}"
        iter_dir = job_dir / "iterations" / iter_id
        _snapshot_files(job_dir, iter_dir / "before")
        LOGGER.info("Running tests (iteration %s)...", iter_n)
        test_res = run_install_and_tests(job_dir, manifest)
        LOGGER.info("Tests returncode=%s", test_res["returncode"])
        iterations.append({"iteration": iter_n, "tests": test_res})
        if test_res["returncode"] == 0:
            # success: run manifest 'run' instruction to produce artifacts
            run_res = run_manifest_run(job_dir, manifest)
            _snapshot_files(job_dir, iter_dir / "after")
            iterations[-1]["run"] = run_res
            iterations[-1]["success"] = True
            LOGGER.info("Iteration %s succeeded", iter_n)
            break
        else:
            # save failing pytest output
            pytest_output = test_res["stdout"] + "\n---stderr---\n" + test_res["stderr"]
            # ask LLM for a fix
            LOGGER.warning("Requesting debug fix from LLM (iteration %s)...", iter_n)
            new_artifact = llm_debug_fix(task_prompt, artifact, pytest_output, model=model)
            # create diff snapshots
            _snapshot_files(job_dir, iter_dir / "after_patch_candidate")
            # apply new artifact files (overwrite)
            iter_dir.mkdir(parents=True, exist_ok=True)
            for fname, content in new_artifact.get("files", {}).items():
                target = job_dir / fname
                target.parent.mkdir(parents=True, exist_ok=True)
                before = ""
                if target.exists():
                    try:
                        before = target.read_text(encoding="utf-8")
                    except Exception:
                        before = ""
                target.write_text(content, encoding="utf-8")
                after = content
                diff = _diff_text(before, after)
                # record diff - sanitize filename by replacing path separators
                safe_fname = fname.replace("\\", "_").replace("/", "_")
                diff_path = iter_dir / f"diff__{safe_fname}.patch"
                with open(diff_path, "w", encoding="utf-8") as df:
                    df.write(diff)
            # update artifact and manifest for next iteration
            artifact = new_artifact
            manifest = artifact.get("manifest", manifest)
            iterations[-1]["patched_with"] = {"note": "LLM-supplied artifact applied"}
            # continue loop (will attempt tests again)
    else:
        # loop exhausted without success
        LOGGER.error("Max iterations exhausted without success for job %s", job_dir)
        iterations.append({"iteration": "exhausted", "success": False})

    collected = collect_workspace_files(job_dir)
    result = {
        "job_dir": str(job_dir),
        "iterations": iterations,
        "collected_files": collected
    }
    LOGGER.info("Completed job %s with %d iterations", job_dir, len(iterations))
    return result

    
if __name__ == "__main__":
    prompt = "Create a URL shortener Python script with mock mode and pytest tests. Minimal deps."
    res = process_task_prompt(prompt)
    print(json.dumps(res, indent=2))
