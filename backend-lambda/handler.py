import os
import subprocess
import tempfile

LANGUAGES = {
    "python": {"file": "main.py", "cmd": ["python3", "-I", "main.py"]},
    "javascript": {"file": "main.js", "cmd": ["node", "main.js"]},
}

MAX_CODE_CHARS = 10_000
MAX_OUTPUT_CHARS = 2_000
WALL_TIMEOUT_S = 10

CHILD_ENV_PATH = "/var/lang/bin:/usr/local/bin:/usr/bin:/bin"

def handler(event, context):
    if not isinstance(event, dict):
        return {"error": "payload must be a JSON object"}

    language = event.get("language")
    code = event.get("code")

    if language not in LANGUAGES:
        return {"error": f"unsupported language: {language!r}"}
    if not isinstance(code, str):
        return {"error": "code must be a string"}
    if len(code) > MAX_CODE_CHARS:
        return {"error": f"code exceeds {MAX_CODE_CHARS} characters"}

    # placeholder until code can be ran
    return {"stdout": f"would run {len(code)} chars of {language}",
            "stderr": "", "exitCode": 0, "timedOut": False}

def run_code(spec, code):
    with tempfile.TemporaryDirectory(dir="/tmp") as workdir, \
         tempfile.TemporaryFile(dir="/tmp") as out, \
         tempfile.TemporaryFile(dir="/tmp") as err:

        with open(os.path.join(workdir, spec["file"]), "w", encoding="utf-8") as f:
            f.write(code)

        try:
            proc = subprocess.run(
                spec["cmd"],
                cwd=workdir,
                env={"PATH": CHILD_ENV_PATH, "HOME": workdir, "LANG": "C.UTF-8"},
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                timeout=WALL_TIMEOUT_S,
            )
            exit_code, timed_out = proc.returncode, False
        except subprocess.TimeoutExpired:
            exit_code, timed_out = -1, True

        return {
            "stdout": read_capped(out),
            "stderr": read_capped(err),
            "exitCode": exit_code,
            "timedOut": timed_out,
        }

def read_capped(f):
    size = os.fstat(f.fileno()).st_size
    f.seek(0)
    max_bytes = MAX_OUTPUT_CHARS * 4
    text = f.read(max_bytes).decode("utf-8", errors="replace")

    if len(text) > MAX_OUTPUT_CHARS or size > max_bytes:
        return text[:MAX_OUTPUT_CHARS] + "\n... [output truncated]"
    return text
