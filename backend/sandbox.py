"""NOAH Phase 3 — code sandbox.

Runs the user's Python code in a real sandbox, never on the main server
(master prompt: "Code running: safe sandbox (E2B), never on the main
server").

Local implementation: bubblewrap (`bwrap`) inside a fresh network
namespace (`unshare -n`), so the code has:

  - no network at all (socket calls fail with "Network is unreachable"),
  - no host filesystem: the system dirs are bound read-only, /etc and
    the home directory are not bound at all, and the only writable
    place is a private tmpfs work dir that is thrown away afterwards,
  - resource limits: CPU time, memory, file size and process count,
    plus a wall-clock timeout that kills the whole process group.

If `bwrap`/`unshare` are not available on the host, the tool refuses
honestly instead of running code uncontained — the sandbox is the
guarantee, so no sandbox means no run. (On the live host this is the
E2B/container step; a host without user namespaces reports the tool
as unavailable until that is wired.)

Only Python is supported in this slice. The code is the user's own
(or code NOAH generated from their ask); it runs only after the
user approves the step — `run_code` is a WRITE-class tool.
"""

import os
import resource
import shutil
import signal
import subprocess
import tempfile

from tools import ToolError

# Wall-clock seconds for one run; CPU seconds the code may burn.
SANDBOX_TIMEOUT = 15
CPU_LIMIT_SECONDS = 10
MEM_LIMIT_BYTES = 256 * 1024 * 1024  # 256 MB address space
FILE_LIMIT_BYTES = 1 * 1024 * 1024  # 1 MB of files the code may write
# Process cap for the sandboxed code. Was 64 — but the kernel charges
# user-namespace creation against RLIMIT_NPROC, and bwrap creates its
# namespaces inside this limit, so 64 broke the sandbox whenever the
# user had a browser open (Firefox's own sandbox namespaces push the
# count over the cap: 64 and 128 both fail with Firefox up, 256 works).
# 1024 keeps a real fork-bomb cap — the 15 s timeout still kills the
# whole process group — with headroom for a busy desktop.
MAX_PROCS = 1024
MAX_CODE_CHARS = 20_000
MAX_OUTPUT_CHARS = 8000

_BWRAP_DIRS = ("/usr", "/lib", "/lib64", "/bin")


def sandbox_available():
    """True when the host can run the bwrap sandbox."""
    return bool(shutil.which("bwrap")) and bool(shutil.which("unshare"))


def _limits():
    """Resource limits for the sandboxed child (preexec_fn: runs in the
    child after fork, before exec, so they are inherited into the
    sandbox). A fork bomb is bounded by the process count, and by the
    wall-clock timeout that kills the whole process group."""
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_LIMIT_SECONDS, CPU_LIMIT_SECONDS))
    resource.setrlimit(resource.RLIMIT_AS, (MEM_LIMIT_BYTES, MEM_LIMIT_BYTES))
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_LIMIT_BYTES, FILE_LIMIT_BYTES))
    resource.setrlimit(resource.RLIMIT_NPROC, (MAX_PROCS, MAX_PROCS))


def _bwrap_command(work_dir):
    """`unshare -n` makes the network namespace first: bwrap's own
    loopback setup fails on this host, but a namespace created by
    unshare first lets bwrap run inside it without touching loopback.
    Inside, only the system dirs are visible (read-only); /etc, /home
    and the host /tmp are not bound, so they do not exist for the code.
    """
    cmd = ["unshare", "-n", "bwrap", "--die-with-parent", "--unshare-ipc",
           "--unshare-uts"]
    for d in _BWRAP_DIRS:
        cmd += ["--ro-bind", d, d]
    cmd += [
        "--proc", "/proc",
        "--dev", "/dev",
        "--tmpfs", "/tmp",
        "--bind", work_dir, "/work",
        "--chdir", "/work",
        "/usr/bin/python3", "-I", "main.py",
    ]
    return cmd


def run_python_code(code, timeout=SANDBOX_TIMEOUT):
    """Run Python code in the sandbox. Returns a result dict.

    The result always carries `sandbox: "bwrap"` so the log shows what
    contained the run. A code error (traceback, non-zero exit) is a
    result, not a tool error — the run itself worked, the code failed.
    """
    if not isinstance(code, str) or not code.strip():
        raise ToolError("run_code needs code — paste the Python code to run.")
    if len(code) > MAX_CODE_CHARS:
        raise ToolError(
            f"That code is {len(code)} chars — the sandbox takes at most "
            f"{MAX_CODE_CHARS}. Split it into a smaller piece."
        )
    if not sandbox_available():
        raise ToolError(
            "The code sandbox is not available on this host (bubblewrap "
            "is missing), so code cannot run safely here. It needs a "
            "sandbox host or the E2B/container setup — code never runs "
            "on the main server uncontained."
        )
    with tempfile.TemporaryDirectory(prefix="noah-sandbox-") as work_dir:
        with open(os.path.join(work_dir, "main.py"), "w", encoding="utf-8") as f:
            f.write(code)
        env = {
            "PATH": "/usr/bin:/bin",
            "HOME": "/work",
            "TMPDIR": "/tmp",
            "PYTHONDONTWRITEBYTECODE": "1",
            "LC_ALL": "C.UTF-8",
        }
        proc = subprocess.Popen(
            _bwrap_command(work_dir),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            preexec_fn=_limits,
            start_new_session=True,  # own process group: timeout kills all of it
        )
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
            timed_out = False
        except subprocess.TimeoutExpired:
            # Kill the whole group: a fork bomb or a spinning child
            # must not survive the parent.
            os.killpg(proc.pid, signal.SIGKILL)
            stdout, stderr = proc.communicate()
            timed_out = True
        truncated = False
        for key in ("stdout", "stderr"):
            text = stdout if key == "stdout" else stderr
            if len(text) > MAX_OUTPUT_CHARS:
                text = text[:MAX_OUTPUT_CHARS] + "\n…(output truncated)"
                truncated = True
            if key == "stdout":
                stdout = text
            else:
                stderr = text
        result = {
            "language": "python",
            "sandbox": "bwrap",
            "exit_code": proc.returncode,
            "timed_out": timed_out,
            "stdout": stdout,
            "stderr": stderr,
            "truncated": truncated,
        }
        # Phase 9: bwrap's own errors (its stderr starts with
        # "bwrap:") mean the launcher never started — the code
        # never ran, so this is not a code error. Flag it so the
        # verifier says "failed" instead of "done with an error".
        _first_err = (stderr or "").strip().splitlines()
        if proc.returncode not in (0, None) and _first_err \
                and _first_err[0].startswith("bwrap:"):
            result["sandbox_error"] = _first_err[0]
        return result
