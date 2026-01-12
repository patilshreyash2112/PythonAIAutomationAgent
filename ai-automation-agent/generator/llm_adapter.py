# generator/llm_adapter.py
import os
import json
import time
import textwrap
import requests
from typing import Dict, Optional
from pathlib import Path
import re
import logging
from dotenv import load_dotenv

# load .env (repo root)
load_dotenv()
env_path = Path(__file__).resolve().parents[1] / ".env"
if env_path.exists():
    load_dotenv(dotenv_path=str(env_path))
else:
    load_dotenv()

LOGGER = logging.getLogger("ai_automation.generator.llm_adapter")
DEEPSEEK_BASE = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
API_KEY = "sk-153c4decdf4e4a79995c685af7fad5c8"
DEFAULT_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
RETRY_SLEEP = float(os.environ.get("RETRY_SLEEP", "1.0"))

# Demo fallback path
DEMO_ARTIFACT_BASE = Path(__file__).parent.parent / "demos" / "url-shortener"

def _extract_json(text: str) -> Optional[dict]:
    if not text:
        return None
    cleaned = re.sub(r"```(?:json|python)?", "", text, flags=re.IGNORECASE)
    start = cleaned.find("{")
    if start == -1:
        return None
    depth = 0
    end = None
    for i, ch in enumerate(cleaned[start:], start):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    if end is None:
        try:
            return json.loads(cleaned)
        except Exception:
            return None
    snippet = cleaned[start:end]
    try:
        return json.loads(snippet)
    except Exception:
        # last-resort: try to find a JSON-like substring by balancing braces further
        try:
            return json.loads(snippet + "}")
        except Exception:
            return None

def _load_demo_artifact() -> Dict:
    LOGGER.info("Using demo artifact fallback (DEMO_ARTIFACT_BASE=%s)", DEMO_ARTIFACT_BASE)
    files = {}
    for fname in ["shorten.py", "requirements.txt", "manifest.json", "tests/test_shorten.py"]:
        p = DEMO_ARTIFACT_BASE / fname
        with open(p, "r", encoding="utf-8") as f:
            files[fname] = f.read()
    return {
        "files": files,
        "manifest": json.loads(files["manifest.json"]),
        "run_instructions": {
            "run_script": "python shorten.py --mode mock --url https://example.com --output out.json",
            "run_tests": "pytest -q"
        },
        "metadata": {"source": "demo"}
    }

def _call_deepseek(prompt: str, model: str = None, max_tokens: int = 4096, temperature: float = 0.0) -> str:
    model = model or DEFAULT_MODEL
    if not API_KEY:
        raise RuntimeError("No DEEPSEEK_API_KEY provided.")
    url = f"{DEEPSEEK_BASE}/chat/completions"
    headers = {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "You are CodeGen. Return a single JSON object (files, manifest, run_instructions, metadata)."},
            {"role": "user", "content": prompt}
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    try:
        LOGGER.debug("Calling DeepSeek model=%s", model)
        resp = requests.post(url, json=payload, headers=headers, timeout=120)
        resp.raise_for_status()
        j = resp.json()
        if "choices" in j and len(j["choices"]) > 0:
            text = j["choices"][0].get("message", {}).get("content") or j["choices"][0].get("text", "")
            return text
        return str(j)
    except Exception as e:
        LOGGER.exception("DeepSeek call failed")
        raise

def llm_generate_artifact(prompt: str, model: str = None, max_iterations: int = 3) -> Dict:
    """
    Relaxed-generation flow:
    - shorter deterministic system prompt
    - tolerant parsing + relaxed schema checks
    - retries up to max_iterations (defaults to 3)
    - fallback to demo artifact if model cannot produce workable artifact
    """
    if not API_KEY:
        LOGGER.warning("DEEPSEEK_API_KEY not configured; returning demo artifact.")
        return _load_demo_artifact()

    model = model or DEFAULT_MODEL
    # Short, explicit system prompt (keeps it deterministic)
    system = textwrap.dedent("""
    You are CodeGen. Return exactly one valid JSON object (no extra text).
    JSON keys required: files, manifest, run_instructions, metadata.

    Requirements (concise):
    - files: a mapping filename -> file content. Include one main Python script (entrypoint).
    - The entry script should accept a CLI. Accept either:
        * argparse flags: --input, --output, --mode  OR
        * flags named --url/--output/--mode (both acceptable).
      In mock mode (--mode mock) the script should write a JSON file to --output (deterministic).
    - tests/: include pytest tests that exercise mock mode (they can run via subprocess or import the main).
    - manifest: must include at least "run" (a concrete command using example values) and "test" (pytest command).
    - Avoid network in mock mode.

    Keep code minimal and dependencies light. Respond with JSON only.
    """).strip()

    full_prompt = f"{system}\n\nTask: {prompt}"
    LOGGER.info("Requesting artifact from LLM (model=%s)", model)

    attempts = max(1, int(max_iterations or 3))
    for attempt in range(attempts):
        try:
            text = _call_deepseek(full_prompt, model=model)
            parsed = _extract_json(text)
            if parsed and isinstance(parsed, dict) and "files" in parsed and "manifest" in parsed:
                # Relaxed validation:
                # - Confirm there is at least one .py file (non-test) as entry
                files = parsed.get("files", {})
                entry = None
                for fname in files.keys():
                    if fname.endswith(".py") and not fname.startswith("tests/") and not fname.startswith("test_"):
                        entry = fname
                        break
                # Accept either explicit manifest.entrypoint or inferred
                if not entry:
                    entry = parsed.get("manifest", {}).get("entrypoint")
                # Basic check: manifest.run should be present (may be filled by orchestrator if missing)
                manifest = parsed.get("manifest", {})
                run_cmd = manifest.get("run", "") or parsed.get("run_instructions", {}).get("run_script", "")
                tests_present = any(k.startswith("tests/") or k.startswith("test_") for k in files.keys())
                # Accept artifact if entry exists, manifest.run/test exists, and tests present OR fallback to allow orchestrator to add run
                if entry and (run_cmd or tests_present):
                    LOGGER.info("LLM produced usable artifact on attempt %s", attempt + 1)
                    # ensure manifest has run_instructions key for orchestrator convenience
                    if "run_instructions" not in parsed:
                        parsed["run_instructions"] = {"run_script": run_cmd or "", "run_tests": manifest.get("test", "pytest -q")}
                    return parsed
                else:
                    LOGGER.warning("Artifact from LLM is missing runnable bits (entry=%s run=%s tests=%s). Attempt %s", entry, bool(run_cmd), tests_present, attempt + 1)
            else:
                LOGGER.warning("Unable to parse JSON artifact from LLM on attempt %s", attempt + 1)
        except Exception as e:
            LOGGER.warning("LLM generate attempt %s failed: %s", attempt + 1, e, exc_info=True)
        # gentle backoff
        time.sleep(RETRY_SLEEP * (attempt + 1))

    LOGGER.error("Failed to obtain valid artifact from LLM after %s attempts; using demo artifact.", attempts)
    return _load_demo_artifact()

def llm_debug_fix(original_prompt: str, artifact: Dict, pytest_output: str, model: str = None) -> Dict:
    """
    If tests fail, ask LLM for a fix. This uses a shorter debug prompt and returns the parsed JSON if valid.
    """
    if not API_KEY:
        LOGGER.info("No API key configured; returning original artifact during debug fix.")
        return artifact

    debug_template = textwrap.dedent("""
    You are CodeGen. The previous artifact failed tests. Return a corrected JSON artifact (files, manifest, run_instructions, metadata).
    Include only the JSON object; no explanation.
    Pytest output:
    {pyout}

    Files (truncated):
    {files_snippets}

    Make only minimal necessary changes to make tests pass.
    """).strip()

    snippet_parts = []
    for fname, content in artifact.get("files", {}).items():
        snippet = content if len(content) < 3000 else content[:3000] + "\n...TRUNCATED..."
        snippet_parts.append(f"--- {fname} ---\n{snippet}\n")
    files_snippets = "\n".join(snippet_parts)

    full_prompt = debug_template.format(pyout=pytest_output, files_snippets=files_snippets)
    LOGGER.info("Requesting debug fix from LLM (model=%s)", model or DEFAULT_MODEL)
    attempts = 2
    for attempt in range(attempts):
        try:
            text = _call_deepseek(full_prompt, model=model)
            parsed = _extract_json(text)
            if parsed and "files" in parsed and "manifest" in parsed:
                LOGGER.info("Received debug artifact on attempt %s", attempt + 1)
                return parsed
        except Exception as e:
            LOGGER.warning("LLM debug attempt %s failed: %s", attempt + 1, e, exc_info=True)
        time.sleep(RETRY_SLEEP * (attempt + 1))
    LOGGER.error("Failed to receive valid debug artifact; returning previous artifact.")
    return artifact
