LANGUAGES = {
    "python": {"file": "main.py", "cmd": ["python3", "-I", "main.py"]},
    "javascript": {"file": "main.js", "cmd": ["node", "main.js"]},
}

MAX_CODE_CHARS = 10_000
MAX_OUTPUT_CHARS = 2_000
WALL_TIMEOUT_S = 10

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
