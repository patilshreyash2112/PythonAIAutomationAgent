import streamlit as st
import requests
import os
import json
import zipfile
import tempfile
from pathlib import Path

# ---------------- CONFIG ----------------
BACKEND_URL = "http://localhost:8001"
GENERATE_ENDPOINT = f"{BACKEND_URL}/generate"

st.set_page_config(
    page_title="AI Python Automation Agent",
    page_icon="🤖",
    layout="wide"
)

# ---------------- SESSION STATE INIT ----------------
for key in [
    "job_result",
    "job_dir",
    "zip_bytes",
    "job_completed"
]:
    if key not in st.session_state:
        st.session_state[key] = None

# ---------------- HELPERS ----------------
def zip_job_dir(job_dir: str) -> bytes:
    buf = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")
    with zipfile.ZipFile(buf.name, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _, files in os.walk(job_dir):
            for f in files:
                full_path = os.path.join(root, f)
                rel_path = os.path.relpath(full_path, job_dir)
                z.write(full_path, rel_path)
    with open(buf.name, "rb") as f:
        return f.read()

def read_file_safe(path: str):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except Exception:
        return None

# ---------------- UI HEADER ----------------
st.title("🤖 AI Python Automation Agent")
st.caption("Autonomous script generation • Testing • Iterative fixing")

# ---------------- TASK INPUT ----------------
task = st.text_area(
    "Describe your automation task",
    height=120,
    placeholder=(
        "Example:\n"
        "Create a Python web scraper that fetches titles from a webpage.\n"
        "• Use requests + BeautifulSoup\n"
        "• Mock mode only\n"
        "• Tests must pass with pytest"
    )
)

generate_clicked = st.button("🚀 Generate")

# ---------------- RUN GENERATION ----------------
if generate_clicked:
    if len(task.strip()) < 5:
        st.error("Task description too short.")
        st.stop()

    with st.spinner("Running agent..."):
        resp = requests.post(GENERATE_ENDPOINT, json={"task": task})

    if resp.status_code != 200:
        st.error(f"Backend error: {resp.text}")
        st.stop()

    result = resp.json()

    if "job_dir" not in result:
        st.error("Invalid response from backend.")
        st.json(result)
        st.stop()

    # 🔐 Persist EVERYTHING
    st.session_state.job_result = result
    st.session_state.job_dir = result["job_dir"]
    st.session_state.zip_bytes = zip_job_dir(result["job_dir"])
    st.session_state.job_completed = True

# ---------------- RENDER RESULT (PERSISTENT) ----------------
if st.session_state.job_completed:

    result = st.session_state.job_result
    job_dir = st.session_state.job_dir
    collected_files = result.get("collected_files", [])

    # ---------------- STATUS ----------------
    st.success("✅ Job completed")
    st.code(job_dir)

    # ---------------- TIMELINE ----------------
    st.subheader("🧭 Execution Timeline")
    for step in [
        "Task received",
        "Code generated",
        "Tests executed",
        "Script executed",
        "Artifacts produced",
    ]:
        st.success(f"✔ {step}")

    # ---------------- ITERATIONS ----------------
    st.subheader("🔁 Agent Iterations")

    for iteration in result.get("iterations", []):
        it = iteration["iteration"]

        with st.expander(f"🤖 Iteration {it}", expanded=True):

            tests = iteration.get("tests", {})
            st.markdown("### 🧪 Tests")
            if tests.get("returncode") == 0:
                st.success("Tests passed")
            else:
                st.error("Tests failed")
                st.code(tests.get("stderr", ""), language="text")

            if iteration.get("patched_with"):
                st.markdown("### 🔧 Fix Applied")
                st.info("Agent modified the code to fix failing tests")

            run = iteration.get("run")
            if run:
                st.markdown("### ▶ Script Execution")
                if run.get("returncode", 0) == 0:
                    st.success("Script executed successfully")
                else:
                    st.error("Script execution failed")
                    st.code(run.get("stderr", ""), language="text")

            if iteration.get("success"):
                st.markdown("### 🎯 Result")
                st.success("Iteration successful")

    # ---------------- FILE VIEWER ----------------
    st.subheader("📂 Generated Files")

    for rel_path in collected_files:
        if rel_path.startswith("iterations"):
            continue

        full_path = os.path.join(job_dir, rel_path)
        content = read_file_safe(full_path)
        if content is None:
            continue

        with st.expander(f"📄 {rel_path}"):
            if rel_path.endswith(".py"):
                st.code(content, language="python")
            elif rel_path.endswith(".json"):
                try:
                    st.json(json.loads(content))
                except Exception:
                    st.code(content)
            else:
                st.code(content)

    # ---------------- OUTPUT JSON ----------------
    st.subheader("📤 Script Output")

    for rel_path in collected_files:
        if rel_path.endswith(".json") and not rel_path.startswith("iterations"):
            full_path = os.path.join(job_dir, rel_path)
            try:
                with open(full_path) as f:
                    st.markdown(f"**{rel_path}**")
                    st.json(json.load(f))
            except Exception:
                pass

    # ---------------- DOWNLOAD ZIP ----------------
    st.subheader("📦 Download")

    st.download_button(
        "⬇ Download Job ZIP",
        data=st.session_state.zip_bytes,
        file_name="automation_job.zip",
        mime="application/zip",
        key="download_zip"
    )
