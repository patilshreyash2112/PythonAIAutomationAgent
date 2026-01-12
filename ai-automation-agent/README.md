ai-automation-agent scaffold (demo)

Structure included:
- generator/ (FastAPI stub + llm adapter stub + prompt templates)
- orchestrator/ (worker + docker runner placeholder)
- sandbox/ (Dockerfile + entrypoint)
- demos/url-shortener (shorten.py, requirements, tests, manifest)

How to use (quick):
1. Build sandbox image:
   docker build -t ai-sandbox:latest ./sandbox
2. Run orchestrator demo:
   python orchestrator/worker.py
3. Inspect /tmp/ai_jobs for job workspace and artifacts.

Note: This scaffold uses docker CLI from orchestrator and mounts host docker socket in simple local setups.
For production use a real sandboxing solution and secure secrets.
