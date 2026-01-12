def url_shortener_prompt(task_description: str) -> str:
    return f"""
You are CodeGen. Produce a JSON artifact with keys: files, manifest, run_instructions.
Task: {task_description}

Requirements:
- Provide "shorten.py", "requirements.txt", "tests/test_shorten.py", "manifest.json".
- shorten.py must support `--mode mock|real` and be deterministic in mock mode.
- requirements.txt must list only necessary packages.
- tests must use pytest and assert behavior for mock mode.
- manifest.json must follow the manifest schema and declare network_required: false (mock).
- Output MUST be valid JSON only. Do NOT output any additional text.
""" 
