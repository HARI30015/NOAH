"""NOAH - Step 1 backend skeleton.

FastAPI + Gemini chat. No API key is stored in this repo.
Set GEMINI_API_KEY in your environment (Render / local .env, never commit it).
If no key is set, /chat returns a clear message instead of failing silently.
"""
import os

from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="NOAH", description="NOAH - public AI assistant, Step 1: login + chat")


class ChatRequest(BaseModel):
    message: str


class ChatResponse(BaseModel):
    reply: str
    model: str


@app.get("/health")
def health():
    return {"status": "ok", "service": "NOAH", "step": "1-login-chat"}


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        return ChatResponse(
            reply=(
                "NOAH backend is running, but no GEMINI_API_KEY is set yet. "
                f"You said: {req.message}"
            ),
            model="no-key-yet",
        )
    # Gemini call goes here in the next step, via google-genai.
    # Kept as a stub on purpose: Step 1 is proving the server + route work.
    return ChatResponse(
        reply=f"Gemini key is set. Chat wiring is next - you said: {req.message}",
        model="gemini-stub",
    )
