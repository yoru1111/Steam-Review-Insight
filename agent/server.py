"""Small chat page for the agent. Run: uvicorn agent.server:app --port 8001"""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .core import ask
from .solar import SolarError

app = FastAPI(title="Steam Review Insight Agent")


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=500)


@app.get("/")
def index():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.post("/api/ask")
def ask_agent(payload: Question) -> dict:
    try:
        return ask(payload.question)
    except SolarError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
