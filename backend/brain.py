"""NOAH's own brain — a small AI model that lives inside NOAH.

Hari's order (2027-01-01/02): NOAH gives its own answers, not
through another AI. So general chat is answered by a small model
file running inside NOAH's own server (SmolLM2-135M-Instruct,
Q4_K_M GGUF (switched 2027-01-02: the 360M brain answered
itself live but took minutes on the free host CPU), via llama-cpp-python). No API key, no outside AI.

Facts still come from NOAH's own layers — rules and memory for
exact things, NOAH's own web search for the current world — and
the brain writes the words. The model file (~105 MB) is downloaded
once from Hugging Face into backend/models/ (never committed to
GitHub: binary), then kept on disk while the service runs.

Memory budget on the free host (512 MB total): brain peak RSS
measured 202 MB at n_ctx=1024 on 2027-01-02, server ~90 MB, so
~290 MB — comfortable. If the brain cannot load for any reason
(no wheel, no disk, download failed), chat falls back to NOAH's
own composed answers and honest messages; the site never dies
because of the brain.
"""

import logging
import os
import threading
import urllib.request

MODEL_URL = (
    "https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF"
    "/resolve/main/SmolLM2-135M-Instruct-Q4_K_M.gguf"
)
MODEL_BYTES = 105_454_432  # exact size of the Q4_K_M file
MODEL_NAME = "noah-brain"  # label shown to the user as the model

# Compact on purpose: the full MAX prompt is ~500 tokens, half the
# brain's context. This keeps the behaviour that matters in chat.
SYSTEM_PROMPT = (
    "You are NOAH, a helpful AI assistant. Answer in plain simple "
    "words, short and direct, 2-4 sentences. Lead with the "
    "answer. Be honest: if you do not know, say so plainly instead "
    "of inventing. When search results are given to you, answer "
    "from them in your own words and name the sources; never "
    "invent beyond them. Never ask for passwords, keys or codes."
)

_lock = threading.Lock()
_llm = None
_state = "cold"  # cold | warming | ready | unavailable
_error = ""


class BrainUnavailable(Exception):
    """The brain cannot answer right now; caller falls back honestly."""


def _model_path():
    override = os.environ.get("NOAH_BRAIN_MODEL", "")
    if override:
        return override
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, "models", "smollm2-135m-q4_k_m.gguf")


def _ensure_model_file(path):
    if os.path.exists(path) and os.path.getsize(path) == MODEL_BYTES:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    part = path + ".part"
    logging.info("NOAH brain: downloading model file (~105 MB) once")
    req = urllib.request.Request(
        MODEL_URL, headers={"User-Agent": "NOAH/1.0"}
    )
    with urllib.request.urlopen(req, timeout=600) as resp, open(
        part, "wb"
    ) as out:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
    if os.path.getsize(part) != MODEL_BYTES:
        os.remove(part)
        raise BrainUnavailable("model download size mismatch")
    os.replace(part, path)
    logging.info("NOAH brain: model file ready")


def _load():
    global _llm, _state, _error
    if _llm is not None:
        return _llm
    _state = "warming"
    try:
        from llama_cpp import Llama
    except Exception as exc:  # noqa: BLE001 - brain is optional at runtime
        _state = "unavailable"
        _error = f"llama-cpp not installed: {exc}"
        raise BrainUnavailable(_error) from exc
    try:
        path = _model_path()
        _ensure_model_file(path)
        _llm = Llama(
            model_path=path,
            n_ctx=1024,
            n_threads=2,  # more threads thrash the throttled free CPU (tested 2027-01-02)
            verbose=False,
        )
    except BrainUnavailable:
        _state = "unavailable"
        raise
    except Exception as exc:  # noqa: BLE001
        _state = "unavailable"
        _error = str(exc)
        raise BrainUnavailable(_error) from exc
    _state = "ready"
    logging.info("NOAH brain: loaded, answering itself")
    return _llm


def warm_up_async():
    """Download + load the brain in the background at startup."""

    def _run():
        try:
            with _lock:
                _load()
        except Exception:  # noqa: BLE001 - logged in _load paths
            logging.exception("NOAH brain warm-up failed")

    threading.Thread(target=_run, name="noah-brain-warmup", daemon=True).start()


def status():
    return {"brain": _state, "brain_error": _error or None}


def _ask_remote(full_messages, max_tokens):
    """Ask NOAH's brain on its stronger free host (2027-01-02).

    Same model, same words — the host is just a faster room. Set
    NOAH_BRAIN_URL + NOAH_BRAIN_SECRET in the environment. Any
    failure raises BrainUnavailable and the local brain answers.
    """
    url = os.environ.get("NOAH_BRAIN_URL", "").rstrip("/")
    secret = os.environ.get("NOAH_BRAIN_SECRET", "")
    if not url or not secret:
        raise BrainUnavailable("remote brain not configured")
    import json as _json

    body = _json.dumps(
        {"messages": full_messages, "max_tokens": max_tokens}
    ).encode()
    req = urllib.request.Request(
        url + "/ask",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {secret}",
            "User-Agent": "NOAH/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = _json.loads(resp.read())
    text = (data.get("reply") or "").strip()
    if not text:
        raise BrainUnavailable("remote brain returned an empty reply")
    return text


def ask(messages, max_tokens=160):
    """Answer chat messages with NOAH's own brain.

    `messages` is a list of {"role", "content"} dicts without the
    system prompt; the compact NOAH system prompt is added here.
    The brain on its stronger free host answers first when
    configured; the local brain is the fallback. Raises
    BrainUnavailable when neither can answer.
    """
    if os.environ.get("NOAH_BRAIN_OFF", ""):
        raise BrainUnavailable("brain off (test environment)")
    full = [{"role": "system", "content": SYSTEM_PROMPT}] + messages
    try:
        return _ask_remote(full, max_tokens)
    except Exception:  # noqa: BLE001 - local brain is the fallback
        logging.info("remote brain unavailable, using local brain")
    with _lock:
        llm = _load()
        out = llm.create_chat_completion(
            messages=full,
            max_tokens=min(max_tokens, 60),  # local free CPU is slow
            temperature=0.6,
            repeat_penalty=1.15,
        )
    text = out["choices"][0]["message"]["content"].strip()
    if not text:
        raise BrainUnavailable("brain returned an empty reply")
    return text


def ask_stream(messages, max_tokens=160):
    """Yield NOAH's answer word by word as its brain thinks.

    Remote brain first (one yield), local brain streamed token by
    token so the user sees words in seconds instead of waiting
    minutes for the whole answer on the free host.
    """
    if os.environ.get("NOAH_BRAIN_OFF", ""):
        raise BrainUnavailable("brain off (test environment)")
    full = [{"role": "system", "content": SYSTEM_PROMPT}] + messages
    try:
        yield _ask_remote(full, max_tokens)
        return
    except Exception:  # noqa: BLE001 - local brain is the fallback
        logging.info("remote brain unavailable, streaming local brain")
    with _lock:
        llm = _load()
        for chunk in llm.create_chat_completion(
            messages=full,
            max_tokens=min(max_tokens, 60),
            temperature=0.6,
            repeat_penalty=1.15,
            stream=True,
        ):
            piece = chunk["choices"][0]["delta"].get("content") or ""
            if piece:
                yield piece
