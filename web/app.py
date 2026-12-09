"""Web frontend: a local server that streams each agent's work to the browser.

Run:   python -m web.app        then open http://127.0.0.1:8000
Listens on 127.0.0.1 only, so it is reachable from this computer and nowhere else.

POST /api/ask {"question": "..."} returns NDJSON: one JSON event per line, as the agents work
(see orchestrator.answer_question). The browser reads the lines as they arrive.
"""

import json
import queue
import threading
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

import config
from orchestrator import answer_question

STATIC = Path(__file__).parent / "static"
MAX_QUESTION_CHARS = 500

app = FastAPI(title="Web Search Assistant")


class Ask(BaseModel):
    question: str


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/info")
def info() -> dict:
    return {
        "model": config.LLM_MODEL,
        "limits": {
            "max_queries": config.MAX_QUERIES_PER_ROUND,
            "max_candidates": config.MAX_CANDIDATES,
            "max_pages": config.MAX_PAGES_FETCHED,
            "max_tokens": config.MAX_TOKENS_PER_RUN,
        },
    }


@app.post("/api/ask")
def ask(body: Ask) -> StreamingResponse:
    question = body.question.strip()
    if not question or len(question) > MAX_QUESTION_CHARS:
        raise HTTPException(400, f"Question must be 1-{MAX_QUESTION_CHARS} characters.")

    events: queue.Queue = queue.Queue()

    def worker() -> None:
        # The agents run in a background thread and drop events into the queue...
        try:
            answer_question(question, on_event=events.put, meta={"source": "web"})
        except Exception as e:
            events.put({"type": "run_done", "error": f"{type(e).__name__}: {e}"})
        finally:
            events.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def stream():
        # ...and the response sends each one to the browser the moment it arrives.
        while (event := events.get()) is not None:
            yield json.dumps(event, ensure_ascii=False) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


if __name__ == "__main__":
    print("Open http://127.0.0.1:8000 in your browser (Ctrl+C to stop).")
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
