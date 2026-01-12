# generator/main.py
import uuid
import json
import tempfile
import zipfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from typing import Optional
import logging

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

# import your existing orchestrator function
from orchestrator.worker import process_task_prompt

logger = logging.getLogger("ai_automation.generator.api")
app = FastAPI()

# Simple in-memory job store (persist to disk/DB if needed)
# JOBS[job_id] = {
#   "status": "pending"|"running"|"done"|"error",
#   "result": <dict or None>,
#   "error": <str or None>,
#   "job_dir": <str or None>
# }
JOBS = {}
executor = ThreadPoolExecutor(max_workers=2)

class GenerateRequest(BaseModel):
    task: str
    model: Optional[str] = None
    max_iter: Optional[int] = None


@app.post("/generate")
def generate(req: GenerateRequest):
    """
    Demo-mode synchronous generation.
    Runs the full orchestration and returns the result directly.
    """

    if len(req.task.strip()) < 5:
        raise HTTPException(status_code=400, detail="Task description too short.")

    logger.info(
        "Running synchronous generation (model=%s max_iter=%s)",
        req.model,
        req.max_iter,
    )

    try:
        result = process_task_prompt(
            task_prompt=req.task,
            model=req.model,
            max_iter=req.max_iter,
        )
    except Exception as e:
        logger.exception("Generation failed")
        raise HTTPException(status_code=500, detail=str(e))

    if not isinstance(result, dict) or "job_dir" not in result:
        raise HTTPException(
            status_code=500,
            detail="Invalid result returned from orchestrator",
        )

    return result

@app.get("/jobs/{job_id}")
def get_job(job_id: str):
    entry = JOBS.get(job_id)
    if not entry:
        raise HTTPException(status_code=404, detail="job_id not found")
    return entry

@app.get("/jobs/{job_id}/download")
def download_job(job_id: str):
    entry = JOBS.get(job_id)
    if not entry or entry.get("status") != "done" or not entry.get("job_dir"):
        raise HTTPException(status_code=404, detail="job not found or not completed")
    p = Path(entry["job_dir"])
    if not p.exists():
        raise HTTPException(status_code=404, detail="job_dir not found on disk")
    # create temp zip
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")
    tmp.close()
    zip_path = Path(tmp.name)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for file in p.rglob("*"):
            if file.is_file():
                z.write(file, arcname=str(file.relative_to(p)))
    return FileResponse(str(zip_path), filename=f"{p.name}.zip", media_type="application/zip")
