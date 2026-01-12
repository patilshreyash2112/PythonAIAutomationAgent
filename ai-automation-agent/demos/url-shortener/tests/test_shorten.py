import json, subprocess, sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "shorten.py"

def run_cmd(args):
    proc = subprocess.run([sys.executable, str(SCRIPT)] + args, capture_output=True, text=True, timeout=10)
    return proc

def test_mock_shortener_creates_json(tmp_path):
    out = tmp_path / "out.json"
    proc = run_cmd(["--mode","mock","--url","https://example.com/abc","--output",str(out)])
    assert proc.returncode == 0, f"stderr={proc.stderr}"
    data = json.loads(out.read_text())
    assert data["original"] == "https://example.com/abc"
    assert data["mode"] == "mock"
    assert data["short"].startswith("https://short.example/")
