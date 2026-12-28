import os
import subprocess
import tempfile
import resource

MB = 1024 * 1024

LANGUAGES = {
    "python": {"file": "main.py", "cmd": ["python3", "-I", "-u", "main.py"], "mem_bytes": 256 * MB},
    "javascript": {"file": "main.js", "cmd": ["node", "--max-old-space-size=128", "main.js"], "mem_bytes": 1280 * MB},
}

MAX_CODE_CHARS = 10_000
MAX_OUTPUT_CHARS = 2_000
WALL_TIMEOUT_S = 10
CPU_LIMIT_S = 5
MAX_PROCS = 64
MAX_FILE_BYTES = 1 * MB
MAX_OPEN_FILES = 64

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

    return run_code(LANGUAGES[language], code)

def make_limiter(mem_bytes):
    def apply_limits():
        resource.setrlimit(resource.RLIMIT_CPU, (CPU_LIMIT_S, CPU_LIMIT_S + 1))
        resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))
        resource.setrlimit(resource.RLIMIT_NPROC, (MAX_PROCS, MAX_PROCS))
        resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_FILE_BYTES, MAX_FILE_BYTES))
        resource.setrlimit(resource.RLIMIT_NOFILE, (MAX_OPEN_FILES, MAX_OPEN_FILES))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    return apply_limits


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
                preexec_fn=make_limiter(spec["mem_bytes"]),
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
