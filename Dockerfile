FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
# Phase 4: Playwright browser + its system libraries, so browser_read
# can render JavaScript pages. (Render's native build in render.yaml
# needs the same step added to its buildCommand; and a headless
# browser wants more than the 512 MB free tier really offers — if
# render_page cannot launch there, it reports itself unavailable
# instead of pretending the page was read.)
RUN playwright install --with-deps chromium firefox
COPY backend/ ./backend/
COPY frontend/ ./frontend/
WORKDIR /app/backend
ENV PORT=8000
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
