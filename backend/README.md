# NOAH backend — Step 1

Python + FastAPI. Chat route only for now.

Run locally:

```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Check: http://localhost:8000/health

Chat: POST http://localhost:8000/chat with `{"message": "hello"}`

Set `GEMINI_API_KEY` in your environment to enable Gemini. Never commit a key.
