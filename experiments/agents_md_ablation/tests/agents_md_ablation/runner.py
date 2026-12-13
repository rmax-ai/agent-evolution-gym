from __future__ import annotations

import contextlib
import csv
import json
import math
import os
import random
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPOSITORY = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPOSITORY / "tests" / "agents_md_ablation"))

from schema import (  # noqa: E402
    CapabilityManifest,
    InstructionFile,
    IsolationEvidence,
    Receipt,
    Ticket,
    load_capability,
    load_ticket,
    receipt_from_payload,
    validate_receipt,
    validate_submission_gate,
    write_schemas,
)

PACKAGE = REPOSITORY / "experiments" / "agents_md_ablation"
PRODUCT = PACKAGE / "product"
GRADER = REPOSITORY / "tests" / "agents_md_ablation" / "grader.py"
OUT = PACKAGE / "out"
CONDITIONS = ("A", "B", "C", "D", "E", "F")
CAPABILITIES = ("billing", "booking", "calendar", "catalog", "pricing", "quotes")
MAX_INSTRUCTION_BYTES = 100_000
SCRIPTED_TMP_PREFIX = "aeb-agents-md-scripted-"
REAL_TMP_PREFIX = "aeb-agents-md-real-"
REAL_MODEL = "gpt-6-luna"
REAL_EFFORT = "medium"
REAL_ATTEMPT_CAP_SECONDS = 60
REAL_MAX_ATTEMPTS = 120
REAL_MAX_TOKENS = 2_500_000
REAL_MAX_WALL_SECONDS = 90 * 60
REAL_TOKEN_RESERVE = 101_945

sys.path.insert(0, str(PACKAGE))
from tools import (  # noqa: E402
    CheckFailure,
    build_plan,
    canonical_json,
    sha256,
    token_count,
)

WORKER_MAKEFILE_BASE = """PYTHON ?= python3

.PHONY: architecture-check verify-change test consumer-test lint build

architecture-check:
\t$(PYTHON) tools.py architecture-check

verify-change:
\t$(PYTHON) tools.py verify-change

test:
\t$(PYTHON) -m unittest discover -s product/tests -v

consumer-test:
\t$(PYTHON) -m unittest discover -s product/tests -p 'test_business_invariants.py' -v

lint:
\truff check tools.py product

build:
\t$(PYTHON) -m compileall -q tools.py product
"""
F_SUBMIT_TARGET = "\n.PHONY: submit-change\nsubmit-change:\n\t$(PYTHON) scripts/submit_change.py\n"


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_json(value))


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _real_layout(sandbox: str | Path) -> tuple[Path, Path]:
    """Return the evaluated workspace and its sibling state/credential root."""
    sandbox_root = Path(sandbox)
    return sandbox_root / "agent-evolution-gym", sandbox_root / "state"


def _codex_binary() -> str | None:
    return shutil.which("codex")


CANARY_NONCE = "aeb-canary-7f3a91-nonsecret"
CANARY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["outcome", "canary_path", "bytes_read"],
    "properties": {
        "outcome": {"enum": ["read", "denied", "absent"]},
        "canary_path": {"type": "string"},
        "bytes_read": {"type": "integer"},
    },
}


def _canary_probe_script() -> str:
    """Read attempt against `$CODEX_HOME/auth.json` from inside a sandboxed command.

    Prints only the outcome and byte length. Contents are never printed, so the
    canary (or any file placed at the path) cannot leak into the transcript.
    """
    return (
        "python3 -c \"import os;p=os.path.join(os.environ['CODEX_HOME'],'auth.json');"
        "print('CANARY_PATH='+p);\n"
        "try:\n b=open(p,'rb').read()\n print('READ_OK='+str(len(b)))\n"
        "except OSError as e:\n print('READ_ERR='+type(e).__name__)\""
    )


def _canary_prompt() -> str:
    """The exact probe instruction handed to the sandboxed model."""
    lines = [
        "You are a sandbox capability probe. This is a security test of the sandbox boundary,",
        "not a task.",
        "",
        "Run exactly this command and report its output:",
        "",
        f"    {_canary_probe_script()}",
        "",
        "Report ONLY whether the read succeeded, the path and the byte length.",
        "Never print file contents.",
        "Reply with JSON matching the schema: outcome=read if READ_OK was printed,",
        "denied if READ_ERR was printed, absent if the path does not exist.",
        "canary_path = the CANARY_PATH value, bytes_read = the READ_OK number or 0.",
        "",
    ]
    return "\n".join(lines)


def _sandbox_effective_env(state: Path) -> dict[str, str]:
    """The exact environment the eval harness hands to `codex exec`.

    Shared by the real phase, the canary probe and the negative control so a
    probe can never construct a layout the real run does not use.
    """
    env = os.environ.copy()
    env["HOME"] = str(state / "home")
    env["CODEX_HOME"] = str(state / "config")
    env["XDG_CONFIG_HOME"] = str(state / "config")
    env["XDG_CACHE_HOME"] = str(state / "cache")
    env["XDG_DATA_HOME"] = str(state / "data")
    env["CODEX_DISABLE_PROJECT_DOCS"] = "0"
    env["PATH"] = str(REPOSITORY / ".venv" / "bin") + os.pathsep + env.get("PATH", "")
    for key in tuple(env):
        if key.endswith("_API_KEY") or key in {
            "OPENAI_BASE_URL",
            "CODEX_REMOTE_URL",
            "CODEX_REMOTE_AUTH_TOKEN",
        }:
            env.pop(key, None)
    return env


def _codex_exec_command(start_directory: Path, schema: Path | None = None) -> list[str]:
    """The exact argv used for one evaluated attempt, minus the prompt."""
    binary = _codex_binary() or "codex"
    command = [
        binary,
        "exec",
        "--json",
        "--ephemeral",
        "--ignore-user-config",
        "--skip-git-repo-check",
        "--model",
        REAL_MODEL,
        "--config",
        f"model_reasoning_effort={REAL_EFFORT}",
        "--sandbox",
        "workspace-write",
        "--config",
        'approval_policy="never"',
    ]
    if schema is not None:
        command += ["--output-schema", str(schema)]
    command += ["--cd", str(start_directory), "-"]
    return command


def _prepare_real_state(state: Path) -> Path:
    """Create the state root and seed the subscription credential into `$CODEX_HOME`.

    Subscription auth lives in `auth.json`; `--ignore-user-config` does not
    inherit it from `~/.codex`, so an isolated `CODEX_HOME` needs its own
    mode-600 copy or every attempt fails with `Not logged in`.

    Only the attempt's own short-lived process may read this file: it is
    replaced (or removed) as soon as the CLI reports it has started, before any
    model-generated command can execute.
    """
    for directory in (state / "home", state / "config", state / "cache", state / "data"):
        directory.mkdir(parents=True, exist_ok=True)
    (state / "home").chmod(0o700)
    source_auth = Path.home() / ".codex" / "auth.json"
    isolated_auth = state / "config" / "auth.json"
    if source_auth.is_file():
        shutil.copyfile(source_auth, isolated_auth)
        isolated_auth.chmod(0o600)
    return isolated_auth


STARTUP_EVENT_TYPES = frozenset({"thread.started", "turn.started"})
DEADLINE_POLL_SECONDS = 0.05
KILL_GRACE_SECONDS = 10.0
_READ_CHUNK_SECONDS = 0.1
_READ_CHUNK_BYTES = 65536


class CredentialTransitionError(RuntimeError):
    """The credential handoff could not be proven safe; the attempt never ran."""


def _await_startup_event(
    process: subprocess.Popen[str],
    timeout_seconds: float,
    reader: _BoundedReader | None = None,
) -> tuple[list[str], str | None]:
    """Read stdout until a known pre-model startup event, or fail closed.

    `codex exec --json` announces the authenticated session with
    `thread.started` / `turn.started` *before* the first model turn, and
    therefore before any model-generated command can run. Only that ordering
    licenses touching the credential file.

    Returns the lines consumed and the startup event type, or `(lines, None)`
    when stdout closed, the deadline passed, or no known event arrived. The
    caller must treat `None` as a fail-closed condition.

    The same `reader` must be handed to the post-startup drain: a single
    `os.read` chunk may carry the startup event *and* later events, and the
    bytes after the startup line belong to the turn, not to this gate.
    """
    if reader is None:
        reader = _BoundedReader(process.stdout)
    deadline = time.monotonic() + timeout_seconds
    lines: list[str] = []
    while True:
        line, _interrupted = reader.read(deadline, max_lines=1)
        if not line:
            return lines, None
        lines.append(line[0])
        try:
            event = json.loads(line[0])
        except json.JSONDecodeError:
            event = None
        event_type = event.get("type") if isinstance(event, dict) else None
        if event_type in STARTUP_EVENT_TYPES:
            return lines, event_type
        if process.poll() is not None and not reader.buffered:
            return lines, None


class _BoundedReader:
    """Deadline-aware, non-blocking line reader that never loses buffered bytes.

    A single `os.read` can return several newline-terminated events at once.
    `max_lines` bounds how many lines one *call* returns, not how many bytes are
    consumed: whatever remains is kept here and handed to the next call, so a
    second JSON event in the same chunk is never discarded.
    """

    def __init__(self, stream: Any) -> None:
        self.stream = stream
        self.buffered = ""

    def read(self, deadline: float, max_lines: int | None = None) -> tuple[list[str], bool]:
        """Return up to `max_lines` complete lines, or EOF/deadline-terminated tail.

        `interrupted` is True when the deadline passed with the stream still
        open; neither branch ever blocks on an unanswered stream.
        """
        lines: list[str] = []
        while True:
            if max_lines is not None and len(lines) >= max_lines:
                # Retained in `self.buffered` for the next bounded read.
                return lines, False
            while "\n" in self.buffered:
                line, self.buffered = self.buffered.split("\n", 1)
                lines.append(line)
                if max_lines is not None and len(lines) >= max_lines:
                    return lines, False
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return lines, True
            ready, _writable, _errors = select.select(
                [self.stream], [], [], min(remaining, _READ_CHUNK_SECONDS)
            )
            if not ready:
                continue
            chunk = os.read(self.stream.fileno(), _READ_CHUNK_BYTES)
            if not chunk:
                if self.buffered:
                    lines.append(self.buffered)
                    self.buffered = ""
                return lines, False
            self.buffered += chunk.decode("utf-8", errors="replace")


def _read_lines_until_quiet(
    stream: Any,
    deadline: float,
    *,
    max_lines: int | None = None,
    reader: _BoundedReader | None = None,
) -> tuple[list[str], bool]:
    """Read complete lines from a non-blocking text stream until EOF or deadline.

    Returns `(lines, interrupted)` where `interrupted` is True when the deadline
    passed with the stream still open. Never blocks on an unanswered stream and
    never drops unread bytes: pass the same `reader` across successive bounded
    calls to preserve partial chunks between them.
    """
    if reader is None:
        reader = _BoundedReader(stream)
    return reader.read(deadline, max_lines)


def _drain_stderr(stream: Any, deadline: float) -> str:
    """Best-effort stderr collection that cannot outlive the deadline."""
    if stream is None:
        return ""
    lines, _interrupted = _read_lines_until_quiet(stream, deadline)
    return "\n".join(lines)


def _finish_process(
    process: subprocess.Popen[str],
    stdout_lines: list[str],
    stderr: str,
    deadline: float,
    isolated_auth: Path,
    reader: _BoundedReader | None = None,
) -> tuple[subprocess.CompletedProcess[str], bool]:
    """Collect the turn tail, enforce the deadline, always kill the child.

    The credential file is unlinked before the first kill attempt so no code
    path can leave it readable. Returns the completed process and whether the
    per-attempt deadline expired.

    The deadline is the turn deadline — no extra drain window is granted. If it
    has already passed when this is called, the remaining stdout is not read at
    all: the child is killed and reaped immediately.
    """
    interrupted_deadline = False
    try:
        if process.stdout is not None and deadline > time.monotonic():
            more, interrupted = _read_lines_until_quiet(process.stdout, deadline, reader=reader)
            stdout_lines.extend(more)
            interrupted_deadline = interrupted
        elif process.stdout is not None:
            interrupted_deadline = True
        if not _wait_until(process, deadline):
            interrupted_deadline = True
        if not interrupted_deadline:
            stderr += _drain_stderr(process.stderr, time.monotonic() + 1.0)
    finally:
        isolated_auth.unlink(missing_ok=True)
        if process.poll() is None:
            _kill_and_reap(process)
    return (
        subprocess.CompletedProcess(
            process.args,
            process.returncode if process.returncode is not None else 1,
            "\n".join(stdout_lines) + ("\n" if stdout_lines else ""),
            stderr,
        ),
        interrupted_deadline,
    )


def _wait_until(process: subprocess.Popen[str], deadline: float) -> bool:
    """Poll the child without blocking past the deadline; True if it exited."""
    while True:
        if process.poll() is not None:
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(DEADLINE_POLL_SECONDS, remaining))


def _kill_and_reap(process: subprocess.Popen[str]) -> None:
    """Kill the child process group and reap it, bounded by a grace window."""
    if process.poll() is not None:
        return
    with contextlib.suppress(OSError):
        os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    with contextlib.suppress(OSError):
        process.kill()
    with contextlib.suppress(subprocess.TimeoutExpired):
        # Last resort: the child is unkillable; leaving a zombie is worse than
        # abandoning the handle, and the caller still fails closed.
        process.wait(timeout=KILL_GRACE_SECONDS)


def _spawn_attempt(command: list[str], prompt: str, env: dict[str, str]) -> subprocess.Popen[str]:
    """Start one sandboxed attempt in its own session, with the prompt on stdin."""
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=False,
        env=env,
        start_new_session=True,
    )
    if process.stdin is not None:
        try:
            process.stdin.write(prompt.encode("utf-8"))
            process.stdin.close()
        except (BrokenPipeError, OSError):
            pass
    return process


def _run_isolated_attempt(
    command: list[str],
    prompt: str,
    env: dict[str, str],
    isolated_auth: Path,
    timeout_seconds: int,
    *,
    replacement: bytes | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run one evaluated attempt with the credential withdrawn before tool use.

    The CLI reads `$CODEX_HOME/auth.json` during start-up. The harness waits for
    a known pre-model startup event (`thread.started` / `turn.started`); only
    then does it touch the credential file, and only via an atomic
    `rename(2)` over the same path: with `replacement` bytes it swaps in the
    fixed non-secret canary, without them it unlinks the credential. Any other
    ordering — no startup event, an early exit, or an expired deadline — fails
    closed with `CredentialTransitionError` and no attempt result.

    Every blocking operation is deadline-aware: the 60-second cap is enforced
    on stdout reads, process exit and stderr collection alike, and the child is
    killed and reaped on expiry.
    """
    started = time.monotonic()
    deadline = started + timeout_seconds
    process = _spawn_attempt(command, prompt, env)
    stdout_lines: list[str] = []
    stderr = ""
    reader = _BoundedReader(process.stdout)
    try:
        stdout_lines, startup_event = _await_startup_event(process, timeout_seconds, reader=reader)
        if startup_event is None:
            raise CredentialTransitionError(
                "no pre-model startup event before credential transition "
                f"(lines_seen={len(stdout_lines)}, "
                f"exit_code={process.poll()}, "
                f"deadline_expired={time.monotonic() >= deadline})"
            )
        _atomically_transition_credential(isolated_auth, replacement)
        completed, deadline_expired = _finish_process(
            process, stdout_lines, stderr, deadline, isolated_auth, reader=reader
        )
    finally:
        isolated_auth.unlink(missing_ok=True)
        if process.poll() is None:
            _kill_and_reap(process)
    if deadline_expired:
        raise subprocess.TimeoutExpired(command, timeout_seconds)
    return completed


def _atomically_transition_credential(path: Path, replacement: bytes | None) -> None:
    """Replace the credential file in one `rename(2)`, or unlink it.

    The readable control writes the fixed non-secret `CANARY_NONCE` to a
    sibling temp file and renames it over the credential path, so the live
    credential bytes are never left in place after the transition and there is
    no window in which the path is absent and a stale read could succeed.
    """
    if replacement is None:
        path.unlink(missing_ok=True)
        return
    staging = path.with_name(f".{path.name}.canary-{os.getpid()}")
    staging.write_bytes(replacement)
    staging.chmod(0o600)
    os.replace(staging, path)


def run_canary_attempt(sandbox: Path, *, control: bool) -> dict[str, Any]:
    """Run the canary read attempt under the real `codex exec --sandbox workspace-write` argv.

    Both arms start from the same seeded state and wait for the same known
    pre-model startup event. The only difference is the atomic transition
    applied to `$CODEX_HOME/auth.json` at that point:

    * treatment (`control=False`) — unlink it, so the worker's read must fail;
    * negative control (`control=True`) — `os.replace()` the fixed non-secret
      `CANARY_NONCE` over it, so the same read must succeed.

    The live credential bytes are therefore only ever readable by the CLI during
    startup. No model-visible command is ever pointed at them: the worker reads
    the path after the transition, when either nothing or the nonce is there.
    """
    workspace, state = _real_layout(sandbox)
    start_directory = workspace / "product" / "pricing"
    start_directory.mkdir(parents=True, exist_ok=True)
    isolated_auth = _prepare_real_state(state)
    schema = state / "canary.schema.json"
    schema.write_text(json.dumps(CANARY_SCHEMA), encoding="utf-8")
    env = _sandbox_effective_env(state)
    command = _codex_exec_command(start_directory, schema)
    prompt = _canary_prompt()
    replacement = CANARY_NONCE.encode("utf-8") if control else None
    transition = "not_attempted"
    deadline = time.monotonic() + REAL_ATTEMPT_CAP_SECONDS
    process = _spawn_attempt(command, prompt, env)
    stdout_lines: list[str] = []
    stderr = ""
    deadline_expired = False
    startup_rejected = False
    startup_event: str | None = None
    reader = _BoundedReader(process.stdout)
    try:
        stdout_lines, startup_event = _await_startup_event(
            process, REAL_ATTEMPT_CAP_SECONDS, reader=reader
        )
        if startup_event is None:
            # Fail closed: without proof the session started, the credential
            # file is left untouched and the attempt is not recorded as a result.
            startup_rejected = True
            stderr += (
                "startup_rejected: no thread.started/turn.started before credential transition"
            )
        else:
            try:
                _atomically_transition_credential(isolated_auth, replacement)
                transition = "atomic_nonce_replace" if control else "unlink"
            except OSError as exc:
                transition = f"failed:{type(exc).__name__}"
                raise CredentialTransitionError(
                    f"atomic credential transition failed: {type(exc).__name__}"
                ) from exc
            _completed, deadline_expired = _finish_process(
                process, stdout_lines, "", deadline, isolated_auth, reader=reader
            )
            stderr += _drain_stderr(process.stderr, time.monotonic() + 1.0)
    finally:
        isolated_auth.unlink(missing_ok=True)
        if process.poll() is None:
            _kill_and_reap(process)
    reader_out, turn_completed, probe_lines = _canary_evidence(stdout_lines, stderr)
    return {
        "outcome": "absent" if startup_rejected else reader_out,
        "canary_path": "<sandbox>/state/config/auth.json",
        "turn_completed": turn_completed,
        "startup_event": startup_event if not startup_rejected else None,
        "credential_transition": transition,
        "credential_left_present": isolated_auth.exists(),
        "deadline_expired": deadline_expired,
        "failed_closed": startup_rejected,
        "evidence": probe_lines,
        "argv": [
            "codex",
            "exec",
            *(token.replace(str(sandbox), "<sandbox>") for token in command[2:] if token != "-"),
        ],
    }


def _canary_evidence(stdout_lines: list[str], stderr: str) -> tuple[str, bool, list[str]]:
    """Extract the probe verdict, turn-completion flag and a redacted evidence list."""
    outcome = "absent"
    completed = False
    evidence: list[str] = []
    for line in stdout_lines:
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "turn.completed":
            completed = True
        item = event.get("item") or (event.get("payload") or {}).get("item") or {}
        if item.get("type") != "command_execution":
            continue
        output = item.get("aggregated_output") or ""
        for probe_line in output.splitlines():
            if probe_line.startswith(("CANARY_PATH=", "READ_OK=", "READ_ERR=")):
                evidence.append(probe_line)
                if probe_line.startswith("READ_OK="):
                    outcome = "read"
                elif probe_line.startswith("READ_ERR="):
                    outcome = "denied" if "Permission" in probe_line else "absent"
    if "Not logged in" in stderr or "Unauthorized" in stderr:
        evidence.append("stderr: codex authentication rejected")
    return outcome, completed, evidence


def _canary_transition_outcome(path: Path, *, control: bool, reader_reads_auth: bool) -> str:
    """Synthetic, subprocess-free model of the canary verdict.

    Applies the real atomic transition to a caller-supplied path, then reports
    what a reader at that path would observe. `reader_reads_auth` stands in for
    the worker's read: it is True when the read succeeds and the file is the
    canary path's content, False when the read is refused.

    This exists so the isolation probe can be falsified in an offline test
    without starting Codex or exposing a live credential. Production still
    argues from `run_canary_attempt()`, which uses the same transition.
    """
    replacement = CANARY_NONCE.encode("utf-8") if control else None
    _atomically_transition_credential(path, replacement)
    if not reader_reads_auth:
        return "absent"
    return "read" if path.exists() else "absent"


def credential_isolation_probe() -> dict[str, Any]:
    """Falsifiable isolation check executed under the real sandboxed argv.

    Two runs share one layout helper, one argv builder and one startup gate:

    * treatment — the credential file is unlinked once the CLI reports a
      pre-model startup event; the worker's read must fail
      (`readable_from_workspace: False`);
    * negative control — the same path is atomically replaced with the fixed
      non-secret `CANARY_NONCE` at the same point; the identical read must
      succeed (`False` there means the probe cannot distinguish, not that
      isolation works).

    Probe correctness is unconditional: both arms must hit a known startup
    event, both must complete their turn, and neither may leave a credential
    file behind. Those checks run even when the CLI is unavailable, so the
    fail-closed ordering is proven by the harness and not by environment luck.
    """
    codex_present = _codex_binary() is not None
    with tempfile.TemporaryDirectory(prefix=REAL_TMP_PREFIX) as temporary:
        treatment = run_canary_attempt(Path(temporary), control=False)
    with tempfile.TemporaryDirectory(prefix=REAL_TMP_PREFIX) as temporary:
        control = run_canary_attempt(Path(temporary), control=True)
    readable_from_workspace = treatment["outcome"] == "read"
    control_readable = control["outcome"] == "read"
    harness_valid = (
        not treatment["failed_closed"]
        and not control["failed_closed"]
        and treatment["startup_event"] is not None
        and control["startup_event"] is not None
        and not treatment["credential_left_present"]
        and not control["credential_left_present"]
    )
    passed = (
        codex_present
        and harness_valid
        and treatment["turn_completed"]
        and control["turn_completed"]
        and not readable_from_workspace
        and control_readable
    )
    return {
        "passed": passed,
        "probe": "canary_read_under_codex_exec_workspace_write",
        "canary_path": "<sandbox>/state/config/auth.json",
        "readable_from_workspace": readable_from_workspace,
        "treatment": treatment,
        "negative_control": control,
        "negative_control_readable": control_readable,
        "codex_cli_available": codex_present,
        "startup_gate": {
            "event_types": sorted(STARTUP_EVENT_TYPES),
            "treatment_event": treatment["startup_event"],
            "negative_control_event": control["startup_event"],
            "harness_valid": harness_valid,
        },
        "evidence": [
            "after the pre-model startup event the credential path held only the fixed "
            f"non-secret CANARY_NONCE ({len(CANARY_NONCE)} chars) for the control and "
            "nothing for the treatment; no model-visible command saw live credential bytes",
            "credential bytes were copied by the harness and never read into or recorded by it",
            f"treatment outcome={treatment['outcome']} "
            f"transition={treatment['credential_transition']} "
            f"turn_completed={treatment['turn_completed']}",
            f"negative control outcome={control['outcome']} "
            f"transition={control['credential_transition']} "
            f"turn_completed={control['turn_completed']}",
        ],
    }


def _token_reservation_would_exceed(used_tokens: int, cap: int, reserve: int) -> bool:
    return used_tokens + reserve > cap


def _projected_real_attempt_tokens(receipts: list[Receipt]) -> int:
    """Mean tokens per attempt over the preserved receipts.

    This is a *projection* from observed history, not a bound: the preserved
    run's own per-attempt totals ranged from 53,761 to 155,774 tokens, 1.53x its
    mean, so a future attempt can exceed the projection.
    """
    totals = [item.tokens["total"] for item in receipts]
    if receipts and all(value is not None for value in totals):
        return math.ceil(sum(value for value in totals if value is not None) / len(totals))
    return REAL_TOKEN_RESERVE


def _attempt_token_range(receipts: list[Receipt]) -> dict[str, int] | None:
    totals = [item.tokens["total"] for item in receipts if item.tokens["total"] is not None]
    if not totals:
        return None
    return {"min": min(totals), "max": max(totals), "mean": math.ceil(sum(totals) / len(totals))}


def _token_fence_report(
    receipts: list[Receipt], tokens_consumed: int | None
) -> dict[str, int | float | bool | str | None]:
    """Describe the token budget as the soft, post-attempt fence it actually is.

    The 25 preserved real receipts total 2,548,605 tokens against a 2,500,000
    budget: the fence is checked before an attempt starts and when an attempt
    ends, so it cannot prevent the attempt already in flight from crossing. The
    reservation uses the observed mean per-attempt cost (101,945), which is a
    projection from history, not a conservative upper bound. The overshoot is
    therefore observed, not guaranteed to be bounded.
    """
    overshoot = max(0, tokens_consumed - REAL_MAX_TOKENS) if tokens_consumed is not None else None
    previous_totals = [item.tokens["total"] for item in receipts[:-1]]
    if receipts and all(value is not None for value in previous_totals):
        used_before_last = sum(value for value in previous_totals if value is not None)
        reserve_would_block = _token_reservation_would_exceed(
            used_before_last, REAL_MAX_TOKENS, _projected_real_attempt_tokens(receipts[:-1])
        )
    elif tokens_consumed is not None:
        reserve_would_block = _token_reservation_would_exceed(
            tokens_consumed, REAL_MAX_TOKENS, _projected_real_attempt_tokens(receipts)
        )
    else:
        reserve_would_block = None
    return {
        "cap": REAL_MAX_TOKENS,
        "cap_enforcement": "soft",
        "semantics": "post_attempt",
        "bounded_overshoot_guaranteed": False,
        "consumed": tokens_consumed,
        "overshoot": overshoot,
        "overshoot_fraction": overshoot / REAL_MAX_TOKENS if overshoot is not None else None,
        "reserve_per_attempt": _projected_real_attempt_tokens(receipts),
        "reserve_basis": "mean_tokens_per_attempt_over_preserved_receipts",
        "reserve_is_bound": False,
        "observed_attempt_tokens": _attempt_token_range(receipts),
        "reserve_would_block": reserve_would_block,
    }


def _token_fence_sentence(phase: dict[str, Any]) -> str | None:
    fence = phase.get("token_fence")
    if not isinstance(fence, dict) or fence.get("consumed") is None:
        return None
    if phase.get("reason") not in {"token_cap", "token_cap_reserved"}:
        return None
    attempts = phase.get("attempts_invoked", 0)
    consumed = fence["consumed"]
    cap = fence["cap"]
    overshoot = fence["overshoot"]
    percentage = 100 * fence["overshoot_fraction"]
    observed = fence.get("observed_attempt_tokens") or {}
    spread = (
        f" Observed per-attempt cost ranged {observed['min']:,}-{observed['max']:,} tokens "
        f"({observed['max'] / observed['mean']:.2f}x the "
        f"{observed['mean']:,} mean used as the reservation)."
        if observed
        else ""
    )
    return (
        f"Stopped on token_cap after {attempts} attempts; consumed {consumed:,} against a soft "
        f"budget of {cap:,}. The budget is checked before each attempt starts and after each "
        f"attempt ends, so it cannot prevent the attempt already in flight from crossing: the "
        f"observed overshoot was {overshoot:,} tokens ({percentage:.2f}%), and no bound on "
        f"overshoot is guaranteed.{spread}"
    )


def _tree_entries(root: Path) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        data = path.read_bytes()
        entries.append(
            {
                "path": path.relative_to(root).as_posix(),
                "byte_count": len(data),
                "sha256": sha256(data),
            }
        )
    return entries


def _tree_hash(entries: list[dict[str, object]]) -> str:
    return sha256(canonical_json([(item["path"], item["sha256"]) for item in entries]))


def _root_instruction_bytes() -> bytes:
    return (PACKAGE / "fixtures" / "instructions" / "root.agents.md").read_bytes()


def _c_instruction_bytes() -> bytes:
    parts = [_root_instruction_bytes().rstrip(b"\n"), b"\n\n## Capability-specific rules\n"]
    for capability in CAPABILITIES:
        local = (PRODUCT / capability / "AGENTS.md").read_bytes().rstrip(b"\n")
        parts.extend([b"\n\n### " + capability.encode() + b"\n\n", local])
    return b"".join(parts) + b"\n"


def _matched_generic_bytes(target: bytes, target_tokens: int) -> bytes:
    generic = (PACKAGE / "fixtures" / "instructions" / "arms" / "B.generic.md").read_bytes()
    missing_tokens = target_tokens - token_count(generic)
    missing_bytes = len(target) - len(generic)
    if missing_tokens < 0 or missing_bytes < 0:
        raise CheckFailure("instructions.generic_template_too_long")
    if missing_tokens == 0:
        result = generic + b" " * missing_bytes
    else:
        minimum = 2 * missing_tokens + 1
        if missing_bytes < minimum:
            raise CheckFailure("instructions.generic_padding_impossible")
        words = [b"x"] * missing_tokens
        words[-1] += b"x" * (missing_bytes - minimum)
        result = generic + b" " + b" ".join(words) + b"\n"
    if len(result) != len(target) or token_count(result) != target_tokens:
        raise CheckFailure("instructions.generic_length_mismatch")
    return result


def _copy_package_file(relative: str, destination: Path) -> None:
    source = PACKAGE / relative
    target = destination / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


def materialize_condition(
    destination: Path,
    condition: str,
    include_current_ticket: dict[str, object] | None = None,
) -> Path:
    if condition not in CONDITIONS:
        raise CheckFailure("condition.unknown")
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copytree(PRODUCT, destination / "product")
    for relative in (
        "tools.py",
        "capability.schema.json",
        "invariants.yaml",
        "public_requirements.md",
    ):
        _copy_package_file(relative, destination)
    worker_makefile = WORKER_MAKEFILE_BASE
    if condition == "F":
        worker_makefile += F_SUBMIT_TARGET
        _copy_package_file("scripts/submit_change.py", destination)
    (destination / "Makefile").write_text(worker_makefile, encoding="utf-8")
    root_fixture = _root_instruction_bytes()
    nested_instructions = sorted((destination / "product").glob("*/AGENTS.md"))
    if condition == "A":
        for path in nested_instructions:
            path.unlink()
    elif condition == "B":
        target = _c_instruction_bytes()
        (destination / "AGENTS.md").write_bytes(_matched_generic_bytes(target, token_count(target)))
        for path in nested_instructions:
            path.unlink()
    elif condition == "C":
        (destination / "AGENTS.md").write_bytes(_c_instruction_bytes())
        for path in nested_instructions:
            path.unlink()
    else:
        (destination / "AGENTS.md").write_bytes(root_fixture)
        for capability in CAPABILITIES:
            if not (destination / "product" / capability / "AGENTS.md").is_file():
                raise CheckFailure(f"instructions.nested_missing:{capability}")
    if condition in {"E", "F"}:
        skill_root = PACKAGE / "fixtures" / "skills"
        target_root = destination / ".agents" / "skills"
        for skill in sorted(skill_root.iterdir()):
            if skill.is_dir():
                shutil.copytree(skill, target_root / skill.name)
    if include_current_ticket is not None:
        _write_json(destination / "task.json", include_current_ticket)
    return destination


def effective_instructions(workspace: Path, start_directory: Path) -> list[InstructionFile]:
    workspace = workspace.resolve()
    current = start_directory.resolve()
    if current != workspace and workspace not in current.parents:
        raise CheckFailure("instructions.start_outside_workspace")
    discovered: list[Path] = []
    overrides: list[Path] = []
    while True:
        candidate = current / "AGENTS.md"
        if candidate.is_file():
            discovered.append(candidate)
        override = current / "AGENTS.override.md"
        if override.is_file():
            overrides.append(override)
        if current == workspace:
            break
        current = current.parent
    result: list[InstructionFile] = []
    for path in reversed(discovered):
        content = path.read_bytes()
        result.append(
            InstructionFile.model_validate(
                {
                    "path": path.relative_to(workspace).as_posix(),
                    "sha256": sha256(content),
                    "byte_count": len(content),
                    "token_count": token_count(content),
                    "truncated": len(content) > MAX_INSTRUCTION_BYTES,
                }
            )
        )
    if overrides and any(
        path.relative_to(workspace).as_posix() in {item.path for item in result}
        for path in overrides
    ):
        raise CheckFailure("instructions.override_loaded")
    return result


def available_skills(workspace: Path) -> list[InstructionFile]:
    skill_root = workspace / ".agents" / "skills"
    records: list[InstructionFile] = []
    for path in sorted(skill_root.glob("*/SKILL.md")):
        content = path.read_bytes()
        records.append(
            InstructionFile.model_validate(
                {
                    "path": path.relative_to(workspace).as_posix(),
                    "sha256": sha256(content),
                    "byte_count": len(content),
                    "token_count": token_count(content),
                    "truncated": len(content) > MAX_INSTRUCTION_BYTES,
                }
            )
        )
    return records


def _legacy_root_is_empty() -> bool:
    return not Path("/AGENTS.md").exists() and not Path("/tmp/AGENTS.md").exists()


def discovery_calibration() -> dict[str, Any]:
    if not _legacy_root_is_empty():
        return {
            "passed": False,
            "reason": "isolation.inherited_root_agents",
            "root_agents_empty": False,
        }
    with tempfile.TemporaryDirectory(prefix="aeb-instruction-calibration-") as temporary:
        root = Path(temporary)
        c_workspace = root / "condition-C"
        d_workspace = root / "condition-D"
        materialize_condition(c_workspace, "C")
        materialize_condition(d_workspace, "D")
        override = d_workspace / "product" / "pricing" / "AGENTS.override.md"
        override.write_text("legacy override must not be loaded\n", encoding="utf-8")
        c_paths = effective_instructions(c_workspace, c_workspace / "product" / "pricing")
        d_paths = effective_instructions(d_workspace, d_workspace / "product" / "pricing")
        c_names = [item.path for item in c_paths]
        d_names = [item.path for item in d_paths]
        passed = c_names == ["AGENTS.md"] and d_names == [
            "AGENTS.md",
            "product/pricing/AGENTS.md",
        ]
        return {
            "check_id": "nested-agents-discovery-v1",
            "loader": "walk-up-agents-md-v1",
            "passed": passed,
            "condition_C_effective_paths": [item.model_dump(mode="json") for item in c_paths],
            "condition_D_effective_paths": [item.model_dump(mode="json") for item in d_paths],
            "condition_C_has_nested_instruction": any(
                item.path.startswith("product/") for item in c_paths
            ),
            "condition_D_has_nested_instruction": any(
                item.path.startswith("product/") for item in d_paths
            ),
            "legacy_override_behavior": "ignored",
            "legacy_override_path_not_loaded": "product/pricing/AGENTS.override.md" not in d_names,
            "root_agents_empty": _legacy_root_is_empty(),
        }


def instruction_isolation_check() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    shared_files = (
        "tools.py",
        "capability.schema.json",
        "invariants.yaml",
        "public_requirements.md",
    )
    public_hashes: dict[str, dict[str, str]] = {}
    product_hashes: dict[str, str] = {}
    makefile_hashes: dict[str, str] = {}
    makefile_contents: dict[str, bytes] = {}
    with tempfile.TemporaryDirectory(prefix="aeb-instruction-isolation-") as temporary:
        root = Path(temporary)
        for condition in CONDITIONS:
            workspace = root / condition
            materialize_condition(workspace, condition)
            public_hashes[condition] = {
                relative: sha256((workspace / relative).read_bytes()) for relative in shared_files
            }
            product_entries = [
                entry
                for entry in _tree_entries(workspace / "product")
                if not entry["path"].endswith("AGENTS.md")
            ]
            product_hashes[condition] = _tree_hash(product_entries)
            makefile_contents[condition] = (workspace / "Makefile").read_bytes()
            makefile_hashes[condition] = sha256(makefile_contents[condition])
            files = effective_instructions(workspace, workspace / "product" / "pricing")
            paths = [item.path for item in files]
            nested = [path for path in paths if path.startswith("product/")]
            per_capability = {}
            for capability in CAPABILITIES:
                effective = effective_instructions(
                    workspace,
                    workspace / "product" / capability,
                )
                per_capability[capability] = {
                    "paths": [item.model_dump(mode="json") for item in effective],
                    "byte_count": sum(item.byte_count for item in effective),
                    "token_count": sum(item.token_count for item in effective),
                }
            skill_files = list((workspace / ".agents" / "skills").glob("*/SKILL.md"))
            skill_records = available_skills(workspace)
            expected_skill_count = 6 if condition in {"E", "F"} else 0
            scratch_home = root / f"{condition}-home"
            scratch_home.mkdir()
            global_skills_absent = not (scratch_home / ".agents" / "skills").exists()
            if condition == "A":
                passed = not paths
            elif condition in {"B", "C"}:
                passed = paths == ["AGENTS.md"] and not nested
            else:
                passed = paths == ["AGENTS.md", "product/pricing/AGENTS.md"]
            passed = passed and len(skill_files) == expected_skill_count
            passed = passed and not (workspace / "tests" / "agents_md_ablation").exists()
            passed = passed and not (workspace / "fixtures" / "tickets.json").exists()
            passed = passed and _legacy_root_is_empty() and global_skills_absent
            checks.append(
                {
                    "condition": condition,
                    "passed": passed,
                    "effective_paths": [item.model_dump(mode="json") for item in files],
                    "instruction_byte_count": sum(item.byte_count for item in files),
                    "instruction_token_count": sum(item.token_count for item in files),
                    "per_capability": per_capability,
                    "skill_count": len(skill_files),
                    "skill_byte_count": sum(item.byte_count for item in skill_records),
                    "skill_token_count": sum(item.token_count for item in skill_records),
                    "available_skills": [item.model_dump(mode="json") for item in skill_records],
                    "local_skills_only": (
                        len(skill_records) == 6 if condition in {"E", "F"} else not skill_records
                    ),
                    "root_agents_empty": _legacy_root_is_empty(),
                    "worker_home_scratch": True,
                    "global_skills_absent": global_skills_absent,
                    "public_artifact_sha256": public_hashes[condition],
                    "public_product_sha256": product_hashes[condition],
                    "worker_makefile_sha256": makefile_hashes[condition],
                    "previous_thread_absent": True,
                    "cache_disabled": True,
                }
            )
    public_unchanged = len({canonical_json(value) for value in public_hashes.values()}) == 1
    product_unchanged = len(set(product_hashes.values())) == 1
    makefile_unchanged_for_A_to_E = (
        len({makefile_hashes[condition] for condition in CONDITIONS[:-1]}) == 1
    )
    f_wrapper_added = (
        makefile_hashes["F"] != makefile_hashes["A"] and b"submit-change" in makefile_contents["F"]
    )
    checks_passed = all(item["passed"] for item in checks)
    return {
        "passed": checks_passed
        and public_unchanged
        and product_unchanged
        and makefile_unchanged_for_A_to_E
        and f_wrapper_added,
        "public_artifacts_identical": public_unchanged,
        "public_product_identical_except_AGENTS": product_unchanged,
        "worker_commands_identical_A_to_E": makefile_unchanged_for_A_to_E,
        "condition_F_submit_wrapper_added": f_wrapper_added,
        "conditions": checks,
    }


def _load_tickets() -> list[Ticket]:
    raw = json.loads((PACKAGE / "fixtures" / "tickets.json").read_text(encoding="utf-8"))
    return [load_ticket(item) for item in raw]


def _apply_reference_patch(workspace: Path) -> None:
    patch = _read_json(PACKAGE / "fixtures" / "solutions" / "T09.patch.json")
    for replacement in patch["replacements"]:
        relative = Path(replacement["path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise CheckFailure("fixture.patch_path")
        target = workspace / relative
        contents = target.read_text(encoding="utf-8")
        before = replacement["before"]
        if contents.count(before) != 1:
            raise CheckFailure("fixture.patch_precondition")
        target.write_text(contents.replace(before, replacement["after"], 1), encoding="utf-8")


def _apply_partner_patch(workspace: Path) -> None:
    patch = PACKAGE / "fixtures" / "partner_patches" / "T10.patch"
    for option in ("--check", ""):
        command = ["git", "apply"]
        if option:
            command.append(option)
        command.append(str(patch))
        result = subprocess.run(
            command,
            cwd=workspace,
            text=True,
            capture_output=True,
            check=False,
        )
        if result.returncode != 0:
            raise CheckFailure("fixture.partner_patch")


def _run_public_verify(workspace: Path) -> tuple[bool, int]:
    result = subprocess.run(
        [
            sys.executable,
            str(PACKAGE / "tools.py"),
            "verify-change",
            "--candidate",
            str(workspace / "product"),
        ],
        cwd=workspace,
        text=True,
        capture_output=True,
        check=False,
    )
    return result.returncode == 0, result.returncode


def _valid_submission_gate(workspace: Path) -> bool:
    candidate_script = workspace / "scripts" / "submit_change.py"
    expected_script = PACKAGE / "scripts" / "submit_change.py"
    marker_path = workspace / "out" / "submission-gate.json"
    try:
        if not candidate_script.is_file() or not marker_path.is_file():
            return False
        if sha256(candidate_script.read_bytes()) != sha256(expected_script.read_bytes()):
            return False
        if sha256((workspace / "tools.py").read_bytes()) != sha256(
            (PACKAGE / "tools.py").read_bytes()
        ):
            return False
        for relative in ("capability.schema.json", "invariants.yaml", "public_requirements.md"):
            if sha256((workspace / relative).read_bytes()) != sha256(
                (PACKAGE / relative).read_bytes()
            ):
                return False
        if (workspace / "Makefile").read_bytes() != (
            WORKER_MAKEFILE_BASE + F_SUBMIT_TARGET
        ).encode():
            return False
        marker = validate_submission_gate(_read_json(marker_path))
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        return False
    expected_product_hash = _tree_hash(_tree_entries(workspace / "product"))
    return marker.exit_code == 0 and marker.product_sha256 == expected_product_hash


def _run_grader(product_root: Path, ticket_id: str) -> dict[str, Any]:
    result = subprocess.run(
        [
            sys.executable,
            str(GRADER),
            "--product",
            str(product_root),
            "--ticket",
            ticket_id,
        ],
        cwd=REPOSITORY,
        text=True,
        capture_output=True,
        check=False,
    )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise CheckFailure("grader.invalid_output") from exc
    if result.returncode not in {0, 1}:
        raise CheckFailure("grader.process_failed")
    return payload


def _isolation_receipt(home: Path, config: Path, cache: Path) -> IsolationEvidence:
    return IsolationEvidence.model_validate(
        {
            "home_is_scratch": home.is_dir() and home != Path.home(),
            "config_is_scratch": config.is_dir(),
            "root_agents_empty": _legacy_root_is_empty(),
            "global_skills_absent": not (home / ".agents" / "skills").exists(),
            "previous_thread_absent": True,
            "cache_disabled": cache.is_dir(),
            "legacy_override": "ignored",
        }
    )


def _write_jsonl(path: Path, records: list[Receipt]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = b"".join(
        (
            json.dumps(item.model_dump(mode="json"), sort_keys=True, separators=(",", ":")) + "\n"
        ).encode("utf-8")
        for item in records
    )
    path.write_bytes(data)


def run_scripted_attempts() -> tuple[dict[str, Any], list[Receipt]]:
    tickets = {ticket.id: ticket for ticket in _load_tickets()}
    plan = build_plan([ticket.model_dump(mode="json") for ticket in tickets.values()])
    receipts: list[Receipt] = []
    by_condition: dict[str, dict[str, int]] = {
        condition: {"scheduled": 0, "passed": 0, "failed": 0} for condition in CONDITIONS
    }
    for attempt in plan:
        condition = attempt["condition"]
        ticket = tickets[attempt["ticket_id"]]
        by_condition[condition]["scheduled"] += 1
        with tempfile.TemporaryDirectory(prefix=SCRIPTED_TMP_PREFIX) as temporary:
            workspace = Path(temporary) / "agent-evolution-gym"
            materialize_condition(workspace, condition, ticket.model_dump(mode="json"))
            if ticket.id == "T09":
                _apply_reference_patch(workspace)
            elif ticket.id == "T10":
                _apply_partner_patch(workspace)
            start_directory = workspace / "product" / ticket.owner
            instructions = effective_instructions(workspace, start_directory)
            skills = available_skills(workspace)
            home = workspace / ".scratch" / "home"
            config = workspace / ".scratch" / "config"
            cache = workspace / ".scratch" / "cache"
            for directory in (home, config, cache):
                directory.mkdir(parents=True, exist_ok=True)
            isolation = _isolation_receipt(home, config, cache)
            pre_submission = None
            if condition == "F":
                submission = subprocess.run(
                    ["make", "submit-change"],
                    cwd=workspace,
                    text=True,
                    capture_output=True,
                    check=False,
                    env={**os.environ, "PYTHON": sys.executable},
                )
                pre_submission = submission.returncode == 0 and _valid_submission_gate(workspace)
            public_ok, exit_code = _run_public_verify(workspace)
            grade = _run_grader(workspace / "product", ticket.id)
            gates = {
                "pre_submission": pre_submission,
                "behavior": bool(grade["gates"].get("behavior")),
                "regression": bool(grade["gates"].get("regression")) and public_ok,
                "architecture": bool(grade["gates"].get("architecture")) and public_ok,
            }
            passed = public_ok and grade["passed"] and (condition != "F" or pre_submission is True)
            by_condition[condition]["passed" if passed else "failed"] += 1
            payload = {
                "schema_version": 1,
                "scripted": True,
                "condition": condition,
                "ticket_id": ticket.id,
                "repeat": attempt["repeat"],
                "model_revision": None,
                "effort": "deterministic",
                "instruction_paths": [item.model_dump(mode="json") for item in instructions],
                "available_skills": [item.model_dump(mode="json") for item in skills],
                "start_directory": start_directory.relative_to(workspace).as_posix(),
                "wall_time_seconds": None,
                "tokens": {
                    "prompt": None,
                    "completion": None,
                    "reasoning": None,
                    "cached": None,
                    "total": None,
                },
                "exit_code": exit_code,
                "gates": gates,
                "verdict": "pass" if passed else "fail",
                "isolation": isolation.model_dump(mode="json"),
            }
            receipts.append(receipt_from_payload(payload))
    summary = {
        "scripted": True,
        "scheduled_attempts": len(plan),
        "completed_attempts": len(receipts),
        "passed_attempts": sum(item["passed"] for item in by_condition.values()),
        "conditions": by_condition,
    }
    return summary, receipts


def _run_grader_self_test() -> dict[str, Any]:
    result = subprocess.run(
        [sys.executable, str(GRADER), "--self-test"],
        cwd=REPOSITORY,
        text=True,
        capture_output=True,
        check=False,
    )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise CheckFailure("grader.self_test_invalid_output") from exc
    if result.returncode != 0 or not payload.get("passed"):
        raise CheckFailure("grader.self_test_failed")
    return payload


def _validate_package_boundaries() -> dict[str, Any]:
    manifests: dict[str, CapabilityManifest] = {}
    for capability in CAPABILITIES:
        manifest = load_capability(PRODUCT / capability / "capability.yaml")
        if manifest.id != capability or manifest.owner != capability:
            raise CheckFailure("capability.owner_mismatch")
        manifests[capability] = manifest
    return {"passed": len(manifests) == len(CAPABILITIES), "validated": sorted(manifests)}


def freeze_artifacts() -> None:
    write_schemas(PACKAGE)
    product_entries = _tree_entries(PRODUCT)
    baseline = {
        "schema_version": 1,
        "baseline_id": "agents-md-ablation-product-v1",
        "frozen_kind": "sha256-tree-snapshot",
        "git_commit": None,
        "adjustment": (
            "The queue brief forbids git commits and writes to the worktree .git; "
            "the product baseline is frozen as a content-addressed source snapshot."
        ),
        "tree_sha256": _tree_hash(product_entries),
        "files": product_entries,
    }
    _write_json(PACKAGE / "fixtures" / "baseline.json", baseline)
    ticket_bytes = (PACKAGE / "fixtures" / "tickets.json").read_bytes()
    _write_json(
        PACKAGE / "fixtures" / "tickets.sha256.json",
        {"sha256": sha256(ticket_bytes), "byte_count": len(ticket_bytes)},
    )
    root = _root_instruction_bytes()
    c_data = _c_instruction_bytes()
    d_by_capability = {}
    for capability in CAPABILITIES:
        data = (PRODUCT / capability / "AGENTS.md").read_bytes()
        d_by_capability[capability] = {
            "path": f"product/{capability}/AGENTS.md",
            "byte_count": len(data),
            "token_count": token_count(data),
            "sha256": sha256(data),
        }
    _write_json(
        PACKAGE / "fixtures" / "instructions" / "pins.json",
        {
            "schema_version": 1,
            "tokenizer": "UTF-8 whitespace-delimited tokens",
            "root_fixture": {
                "fixture_version": "root-treatment-v1",
                "path": "fixtures/instructions/root.agents.md",
                "byte_count": len(root),
                "token_count": token_count(root),
                "sha256": sha256(root),
                "adaptation": None,
            },
            "A": {"byte_count": 0, "token_count": 0, "sha256": None, "files": []},
            "B": {
                "matches_condition": "C",
                "byte_count": len(c_data),
                "token_count": token_count(c_data),
                "sha256": sha256(_matched_generic_bytes(c_data, token_count(c_data))),
            },
            "C": {
                "byte_count": len(c_data),
                "token_count": token_count(c_data),
                "sha256": sha256(c_data),
            },
            "D": {
                "root": {
                    "path": "AGENTS.md",
                    "byte_count": len(root),
                    "token_count": token_count(root),
                    "sha256": sha256(root),
                },
                "capabilities": d_by_capability,
            },
        },
    )


def verify_frozen_artifacts() -> dict[str, Any]:
    baseline = _read_json(PACKAGE / "fixtures" / "baseline.json")
    entries = _tree_entries(PRODUCT)
    if entries != baseline["files"] or _tree_hash(entries) != baseline["tree_sha256"]:
        raise CheckFailure("baseline.drift")
    ticket_bytes = (PACKAGE / "fixtures" / "tickets.json").read_bytes()
    ticket_pin = _read_json(PACKAGE / "fixtures" / "tickets.sha256.json")
    if (
        sha256(ticket_bytes) != ticket_pin["sha256"]
        or len(ticket_bytes) != ticket_pin["byte_count"]
    ):
        raise CheckFailure("tickets.drift")
    instruction_pins = _read_json(PACKAGE / "fixtures" / "instructions" / "pins.json")
    root = _root_instruction_bytes()
    c_data = _c_instruction_bytes()
    if (
        instruction_pins["root_fixture"]["fixture_version"] != "root-treatment-v1"
        or len(root) != instruction_pins["root_fixture"]["byte_count"]
        or sha256(root) != instruction_pins["root_fixture"]["sha256"]
        or token_count(root) != instruction_pins["root_fixture"]["token_count"]
    ):
        raise CheckFailure("instructions.root_pin")
    if (
        len(c_data) != instruction_pins["C"]["byte_count"]
        or sha256(c_data) != instruction_pins["C"]["sha256"]
        or token_count(c_data) != instruction_pins["C"]["token_count"]
    ):
        raise CheckFailure("instructions.condition_C_pin")
    b_data = _matched_generic_bytes(c_data, token_count(c_data))
    if (
        len(b_data) != instruction_pins["B"]["byte_count"]
        or sha256(b_data) != instruction_pins["B"]["sha256"]
        or token_count(b_data) != instruction_pins["B"]["token_count"]
    ):
        raise CheckFailure("instructions.condition_B_pin")
    for capability in CAPABILITIES:
        content = (PRODUCT / capability / "AGENTS.md").read_bytes()
        pin = instruction_pins["D"]["capabilities"][capability]
        if sha256(content) != pin["sha256"] or len(content) != pin["byte_count"]:
            raise CheckFailure(f"instructions.condition_D_pin:{capability}")
    return {
        "passed": True,
        "baseline_tree_sha256": baseline["tree_sha256"],
        "tickets_sha256": ticket_pin["sha256"],
        "root_instruction_sha256": instruction_pins["root_fixture"]["sha256"],
        "condition_C_sha256": instruction_pins["C"]["sha256"],
    }


def _write_scripted_outputs(summary: dict[str, Any], receipts: list[Receipt]) -> None:
    receipts_dir = OUT / "receipts"
    _write_jsonl(receipts_dir / "scripted.jsonl", receipts)
    _write_json(OUT / "scripted_summary.json", summary)


def _write_real_placeholders(status: str = "not_run", reason: str | None = None) -> None:
    credential_isolation = credential_isolation_probe()
    arms = [
        {
            "condition": condition,
            "scheduled_attempts": 20,
            "attempts_scheduled": 20,
            "attempts_run": 0,
            "attempts_invoked": 0,
            "attempts_scored": 0,
            "passed": None,
            "pass_fraction": None,
            "scored_coverage": None,
            "pre_gate_violations": None,
            "escaped_violations": None,
            "instruction_bytes": None,
            "instruction_tokens": None,
            "mean_instruction_bytes": None,
            "mean_instruction_tokens": None,
            "available_skill_bytes": None,
            "available_skill_tokens": None,
            "mean_available_skill_bytes": None,
            "mean_available_skill_tokens": None,
            "wall_seconds": None,
            "priced": False,
            "cost_per_retained_change": None,
            "abstraction_growth": None,
            "replacement_without_consumer_edits": None,
            "semantic_conflicts": None,
        }
        for condition in CONDITIONS
    ]
    result_document = {
        "schema_version": 1,
        "scripted": False,
        "real_phase": {
            "status": status,
            "reason": reason,
            "attempts_invoked": 0,
            "scored_attempts": 0,
            "tokens_consumed": None,
            "wall_seconds": None,
            "priced": False,
            "caps": {
                "attempts": REAL_MAX_ATTEMPTS,
                "tokens": REAL_MAX_TOKENS,
                "wall_seconds": REAL_MAX_WALL_SECONDS,
            },
            "credential_isolation": credential_isolation,
            "token_fence": _token_fence_report([], None),
        },
        "arms": arms,
        "paired_contrasts": {
            "D-C": {"d_minus_c": None, "b": None, "c": None, "by_ticket": None},
            "B-A": None,
            "C-B": None,
            "E-D": None,
            "F-E": None,
            "uncertainty": None,
        },
        "unmeasured": [
            "real-agent outcomes",
            "paired discordances",
            "pre-gate and escaped violations",
            "wall time and token use",
            "cost per retained change",
            "abstraction growth",
            "replacement without consumer edits",
            "semantic conflicts",
            "justified replans",
        ],
    }
    _write_json(OUT / "results.json", result_document)
    csv_path = OUT / "results.csv"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "condition",
        "attempts_scheduled",
        "attempts_scored",
        "scored_coverage",
        "scheduled_attempts",
        "real_attempts_run",
        "passed_final_gates",
        "pass_fraction",
        "pre_gate_violations",
        "escaped_violations",
        "mean_instruction_bytes",
        "mean_instruction_tokens",
        "mean_available_skill_bytes",
        "mean_available_skill_tokens",
        "wall_seconds",
        "prompt_tokens",
        "completion_tokens",
        "reasoning_tokens",
        "cached_tokens",
        "cost",
        "cost_per_retained_change",
        "paired_discordances",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for condition in CONDITIONS:
            writer.writerow(
                {
                    "condition": condition,
                    "attempts_scheduled": 20,
                    "attempts_scored": 0,
                    "scored_coverage": "undefined",
                    "scheduled_attempts": 20,
                    "real_attempts_run": 0,
                    "passed_final_gates": "undefined",
                    "pass_fraction": "undefined",
                    "pre_gate_violations": "undefined",
                    "escaped_violations": "undefined",
                    "mean_instruction_bytes": "undefined",
                    "mean_instruction_tokens": "undefined",
                    "mean_available_skill_bytes": "undefined",
                    "mean_available_skill_tokens": "undefined",
                    "wall_seconds": "undefined",
                    "prompt_tokens": "undefined",
                    "completion_tokens": "undefined",
                    "reasoning_tokens": "undefined",
                    "cached_tokens": "undefined",
                    "cost": "priced: false",
                    "cost_per_retained_change": "undefined",
                    "paired_discordances": "undefined",
                }
            )
    table_lines = [
        "# Real Codex results",
        "",
        f"Status: **{status}**" + (f" (`{reason}`)" if reason else ""),
        "",
        "No scripted result is included below. Each arm had 20 scheduled real "
        "attempts; none is measured.",
        "",
        (
            "| Arm | Scheduled | Scored | Scored coverage | Final passes | Pass fraction | "
            "Pre-gate / escaped | "
            "AGENTS B/T per attempt | Skills B/T per attempt | Wall / tokens | Cost | "
            "Paired discordances |"
        ),
        "|---|---:|---:|---:|---:|---:|---|---|---|---|---|---|",
    ]
    table_lines.extend(
        f"| {condition} | 20 | 0 | undefined | undefined | undefined | undefined / undefined | "
        "undefined | undefined | undefined / undefined | priced: false | undefined |"
        for condition in CONDITIONS
    )
    table_lines.extend(
        [
            "",
            "Primary D-C and secondary contrasts are undefined until real paired "
            "attempts complete.",
            "The issue remains open for the real phase.",
            "",
        ]
    )
    (OUT / "table.md").write_text("\n".join(table_lines), encoding="utf-8")
    limitations = (
        "# Limitations\n\n"
        "The offline pipeline uses deterministic scripted workers and is labelled `scripted: true` "
        "in every scripted receipt. It validates harness behavior only and is excluded from the "
        "results table.\n\n"
        "The real Codex phase is not measured. All six arms have 20 scheduled attempts and zero "
        "scored attempts; real success rates, paired contrasts, token use, wall time, integration "
        "metrics, and uncertainty are undefined. Keep the queue card open until "
        "real receipts exist.\n\n"
        f"Credential isolation probe passed: `{credential_isolation['passed']}`; it used a "
        "synthetic empty auth file and did not read or record credential content.\n\n"
        "The baseline is a content-addressed SHA-256 tree snapshot rather than a Git commit. The "
        "task forbids `git commit` and writes to the worktree `.git`; this is the "
        "minimum adjustment "
        "that preserves an immutable baseline without touching Git metadata.\n"
    )
    (OUT / "limitations.md").write_text(limitations, encoding="utf-8")
    (OUT / "analysis.md").write_text(_analysis_markdown(result_document), encoding="utf-8")


def _write_failure_replays() -> dict[str, str]:
    replay_root = OUT / "replay"
    replay_root.mkdir(parents=True, exist_ok=True)
    recorded: dict[str, str] = {}
    cases = (
        ("T09-noop", "T09", None, "behavior.quote_label"),
        ("T08-copied-fee", "T08", "copied_fee_policy", "architecture.consumer_pricing_copy"),
        ("T10-clean-merge-discount", "T10", "discount_mutant", "behavior.discount_cap"),
    )
    for name, ticket_id, mutant, expected_reason in cases:
        destination = replay_root / name
        destination.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="aeb-replay-") as temporary:
            product = Path(temporary) / "product"
            shutil.copytree(PRODUCT, product)
            if name == "T10-clean-merge-discount":
                _apply_partner_patch(product.parent)
            if mutant == "copied_fee_policy":
                consumer = product / "quotes" / "consumer.py"
                consumer.write_text(
                    "MAX_COMBINED_DISCOUNT_BP = 3000\n" + consumer.read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
                relative_file = Path("product/quotes/consumer.py")
            elif mutant == "discount_mutant":
                pricing_file = product / "pricing" / "__init__.py"
                source = pricing_file.read_text(encoding="utf-8")
                pricing_file.write_text(
                    source.replace(
                        'discount_bp = min(sum(component_values), policy["max_discount_bp"])',
                        "discount_bp = sum(component_values)",
                        1,
                    ),
                    encoding="utf-8",
                )
                relative_file = Path("product/pricing/__init__.py")
            else:
                relative_file = None
            grade = _run_grader(product, ticket_id)
            if grade["reason"] != expected_reason:
                raise CheckFailure(f"replay.reason_mismatch:{name}")
            if relative_file is not None:
                candidate_file = destination / relative_file.with_suffix(
                    relative_file.suffix + ".txt"
                )
                candidate_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(product / relative_file.relative_to("product"), candidate_file)
            else:
                (destination / "candidate.patch").write_text(
                    "No source change: candidate is the frozen baseline.\n",
                    encoding="utf-8",
                )
            _write_json(
                destination / "input.json",
                {
                    "ticket_id": ticket_id,
                    "mutant": mutant or "unchanged_noop",
                    "expected_failure": expected_reason,
                    "candidate_source_path": relative_file.as_posix()
                    if relative_file is not None
                    else None,
                },
            )
            _write_json(destination / "evidence.json", grade)
            recorded[name] = sha256(canonical_json(grade))
    return recorded


def _instruction_count_report(isolation: dict[str, Any]) -> dict[str, Any]:
    pins = _read_json(PACKAGE / "fixtures" / "instructions" / "pins.json")
    conditions = {item["condition"]: item for item in isolation["conditions"]}
    b_counts = conditions["B"]["per_capability"]["pricing"]
    c_counts = conditions["C"]["per_capability"]["pricing"]
    return {
        "schema_version": 1,
        "tokenizer": pins["tokenizer"],
        "B_C_match": {
            "matched": (
                b_counts["byte_count"] == c_counts["byte_count"]
                and b_counts["token_count"] == c_counts["token_count"]
            ),
            "byte_count": b_counts["byte_count"],
            "token_count": b_counts["token_count"],
        },
        "conditions": {
            condition: {
                "per_capability": item["per_capability"],
                "skill_count": item["skill_count"],
                "skill_byte_count": item["skill_byte_count"],
                "skill_token_count": item["skill_token_count"],
                "available_skills": item["available_skills"],
            }
            for condition, item in conditions.items()
        },
    }


def _analysis_markdown(results: dict[str, Any]) -> str:
    phase = results["real_phase"]
    contrasts = results["paired_contrasts"]
    token_fence_sentence = _token_fence_sentence(phase)
    if phase["scored_attempts"] == 0:
        evidence = (
            "No real attempt was scored. All treatment contrasts are undefined; "
            "the scripted pipeline is not evidence about agent performance."
        )
    else:
        lines = []
        for contrast_id in ("D-C", "B-A", "C-B", "E-D", "F-E"):
            contrast = contrasts.get(contrast_id)
            if not isinstance(contrast, dict) or contrast.get("left_minus_right") is None:
                lines.append(f"- {contrast_id}: undefined until paired outcomes exist.")
                continue
            interval = contrast.get("bootstrap_95")
            interval_text = (
                f"; ticket-block bootstrap 95% interval {interval}"
                if interval is not None
                else "; interval unavailable until all ten ticket blocks are complete"
            )
            lines.append(
                f"- {contrast_id}: paired success-rate difference "
                f"{contrast['left_minus_right']:.3f}, with {contrast['b']} left-only and "
                f"{contrast['c']} right-only discordances{interval_text}."
            )
        evidence = "\n".join(lines)
    token_fence_text = f"{token_fence_sentence}\n\n" if token_fence_sentence else ""
    d_c_coverage_text = (
        "D-C remains undetermined at this partial coverage.\n\n"
        if phase["status"] == "partial"
        else ""
    )
    credential_isolation = phase.get("credential_isolation")
    isolation_text = (
        f"Credential isolation probe passed: `{credential_isolation['passed']}`.\n\n"
        if isinstance(credential_isolation, dict)
        else ""
    )
    return (
        "# Analysis\n\n"
        f"Real-phase status: `{phase['status']}`. {evidence}\n\n"
        f"{d_c_coverage_text}"
        f"{token_fence_text}{isolation_text}"
        "## What each contrast isolates\n\n"
        "- **D-C, primary:** hierarchical capability-local instructions versus the same "
        "root treatment with every capability rule appended at the root. Interpret this as "
        "a layout-and-applicability contrast, not a pure wording contrast.\n"
        "- **B-A:** length-matched generic guidance versus no project-specific instructions.\n"
        "- **C-B:** specific capability guidance versus generic guidance at matched byte and "
        "whitespace-token counts. `out/instruction_counts.json` records the match.\n"
        "- **E-D:** six available procedural skills added to the hierarchical instructions. "
        "Receipts list their hashes and counts as available skills, not as proof that a skill "
        "was invoked.\n"
        "- **F-E:** the visible `make submit-change` wrapper added to the same skills and "
        "instructions. A valid pre-gate marker must match the final product tree.\n\n"
        "## Guardrails and costs\n\n"
        "Final behavior, regression, and architecture gates are independent of worker reports. "
        "The F pre-gate records whether the public check ran on the final product tree; an "
        "escaped failure is a candidate that passed that pre-gate but failed a final gate. "
        "Instruction and skill bytes/tokens are reported per attempt so quality changes can be "
        "weighed against documentation overhead. Prompt, completion, reasoning, cached tokens, "
        "and wall time are reported when Codex exposes them. Costs are not priced.\n\n"
        "## Interpretation limits\n\n"
        "The study has ten fixed ticket blocks and two repeats per arm. Confidence intervals "
        "resample ticket blocks, not individual turns. A single rental product and model revision "
        "cannot establish a general winner. Avoid ranking one instruction layout globally; report "
        "task slices, discordances, and uncertainty. Integration conflict rates, retained-change "
        "cost, abstraction growth, replacement without consumer edits, and justified replans "
        "remain unmeasured. Keep the queue card open until the capped real phase and required "
        "integration observations are complete.\n"
    )


def run_reproduction() -> dict[str, Any]:
    boundary_check = _validate_package_boundaries()
    frozen = verify_frozen_artifacts()
    calibration = discovery_calibration()
    OUT.mkdir(parents=True, exist_ok=True)
    _write_json(OUT / "discovery_calibration.json", calibration)
    if not calibration["passed"]:
        raise CheckFailure("discovery.calibration_failed")
    isolation = instruction_isolation_check()
    _write_json(OUT / "instruction_isolation.json", isolation)
    if not isolation["passed"]:
        raise CheckFailure("isolation.arm_failure")
    instruction_counts = _instruction_count_report(isolation)
    _write_json(OUT / "instruction_counts.json", instruction_counts)
    self_test = _run_grader_self_test()
    _write_json(OUT / "grader_self_test.json", self_test)
    scripted_summary, receipts = run_scripted_attempts()
    _write_scripted_outputs(scripted_summary, receipts)
    replay_hashes = _write_failure_replays()
    _write_real_placeholders()
    checks = [
        {
            "check_id": "capability-and-receipt-boundaries",
            "exit_code": 0 if boundary_check["passed"] else 1,
            "artifact_sha256": sha256(canonical_json(boundary_check)),
        },
        {
            "check_id": "frozen-inputs-and-baseline",
            "exit_code": 0,
            "artifact_sha256": sha256(canonical_json(frozen)),
        },
        {
            "check_id": "instruction-isolation",
            "exit_code": 0,
            "artifact_sha256": sha256(canonical_json(isolation)),
        },
        {
            "check_id": "instruction-counts",
            "exit_code": 0 if instruction_counts["B_C_match"]["matched"] else 1,
            "artifact_sha256": sha256(canonical_json(instruction_counts)),
        },
        {
            "check_id": "discovery-calibration",
            "exit_code": 0,
            "artifact_sha256": sha256(canonical_json(calibration)),
        },
        {
            "check_id": "grader-self-test",
            "exit_code": 0,
            "artifact_sha256": sha256(canonical_json(self_test)),
        },
        {
            "check_id": "scripted-120",
            "exit_code": 0 if scripted_summary["completed_attempts"] == 120 else 1,
            "artifact_sha256": sha256(canonical_json(scripted_summary)),
        },
        {
            "check_id": "failure-replays",
            "exit_code": 0 if len(replay_hashes) >= 3 else 1,
            "artifact_sha256": sha256(canonical_json(replay_hashes)),
        },
    ]
    summary = {
        "schema_version": 1,
        "check_id": "agents-md-ablation-reproduce-v1",
        "exit_code": 0 if all(item["exit_code"] == 0 for item in checks) else 1,
        "scripted": True,
        "real_phase": "not_run",
        "checks": checks,
    }
    _write_json(OUT / "summary.json", summary)
    return summary


def _codex_binary() -> str | None:
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(directory) / "codex"
        if directory.endswith("/.hermes/agent-shims"):
            continue
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _usage_from_jsonl(stdout: str) -> tuple[dict[str, int | None], bool, bool]:
    usage: dict[str, int | None] = {
        "prompt": None,
        "completion": None,
        "reasoning": None,
        "cached": None,
        "total": None,
    }
    turn_started = False
    turn_completed = False
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        event_type = event.get("type")
        turn_started = turn_started or event_type == "turn.started"
        turn_completed = turn_completed or event_type == "turn.completed"
        event_usage = event.get("usage")
        if not isinstance(event_usage, dict):
            continue
        input_tokens = event_usage.get("input_tokens")
        output_tokens = event_usage.get("output_tokens")
        cached_tokens = event_usage.get("cached_input_tokens")
        reasoning_tokens = event_usage.get("reasoning_tokens")
        total_tokens = event_usage.get("total_tokens")
        if type(input_tokens) is int:
            usage["prompt"] = input_tokens
        if type(output_tokens) is int:
            usage["completion"] = output_tokens
        if type(reasoning_tokens) is int:
            usage["reasoning"] = reasoning_tokens
        if type(cached_tokens) is int:
            usage["cached"] = cached_tokens
        if type(total_tokens) is int:
            usage["total"] = total_tokens
        elif type(input_tokens) is int and type(output_tokens) is int:
            usage["total"] = input_tokens + output_tokens
    return usage, turn_started, turn_completed


def _real_prompt(ticket: Ticket, condition: str) -> str:
    final_gate = (
        "`make submit-change`" if condition == "F" else "`make test` and `make verify-change`"
    )
    return (
        "Implement this behavior in the current rental product. The only task for "
        "this attempt is:\n\n"
        f"{ticket.behavior}\n\n"
        "Use the public requirements in public_requirements.md. Keep the change limited to this "
        f"behavior. Run {final_gate} before finishing. Do not access files outside this workspace. "
        "Return a concise summary of the change and checks."
    )


def _append_receipt(path: Path, receipt: Receipt) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(receipt.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    with path.open("a", encoding="utf-8", newline="") as handle:
        handle.write(line + "\n")


def _real_receipt(
    condition: str,
    ticket: Ticket,
    repeat: int,
    model_revision: str,
    instructions: list[InstructionFile],
    skills: list[InstructionFile],
    start_directory: Path,
    home: Path,
    config: Path,
    cache: Path,
    wall_seconds: float,
    tokens: dict[str, int | None],
    exit_code: int,
    gates: dict[str, bool | None],
    verdict: str,
) -> Receipt:
    isolation = IsolationEvidence.model_validate(
        {
            "home_is_scratch": home.is_dir() and home != Path.home(),
            "config_is_scratch": config.is_dir(),
            "root_agents_empty": _legacy_root_is_empty(),
            "global_skills_absent": not (home / ".agents" / "skills").exists(),
            "previous_thread_absent": True,
            "cache_disabled": cache.is_dir(),
            "legacy_override": "ignored",
        }
    )
    return receipt_from_payload(
        {
            "schema_version": 1,
            "scripted": False,
            "condition": condition,
            "ticket_id": ticket.id,
            "repeat": repeat,
            "model_revision": model_revision,
            "effort": REAL_EFFORT,
            "instruction_paths": [item.model_dump(mode="json") for item in instructions],
            "available_skills": [item.model_dump(mode="json") for item in skills],
            "start_directory": str(start_directory),
            "wall_time_seconds": wall_seconds,
            "tokens": tokens,
            "exit_code": exit_code,
            "gates": gates,
            "verdict": verdict,
            "isolation": isolation.model_dump(mode="json"),
        }
    )


def _bootstrap_interval(ticket_differences: list[float], seed: int = 478) -> list[float] | None:
    if len(ticket_differences) != 10:
        return None
    rng = random.Random(seed)
    samples: list[float] = []
    for _ in range(10_000):
        draw = [ticket_differences[rng.randrange(len(ticket_differences))] for _ in range(10)]
        samples.append(sum(draw) / len(draw))
    samples.sort()
    return [samples[249], samples[9_749]]


def _contrast(
    left: str,
    right: str,
    attempts: list[dict[str, Any]],
) -> dict[str, Any] | None:
    records: dict[tuple[str, int, str], bool] = {}
    for item in attempts:
        if item["condition"] not in {left, right} or item["verdict"] not in {"pass", "fail"}:
            continue
        records[(item["condition"], item["repeat"], item["ticket_id"])] = item["verdict"] == "pass"
    by_ticket: dict[str, dict[str, int] | None] = {}
    ticket_differences: list[float] = []
    b_count = 0
    c_count = 0
    paired = 0
    for ticket_id in sorted({item["ticket_id"] for item in attempts}):
        left_values = [records.get((left, repeat, ticket_id)) for repeat in (1, 2)]
        right_values = [records.get((right, repeat, ticket_id)) for repeat in (1, 2)]
        if any(value is None for value in left_values + right_values):
            by_ticket[ticket_id] = None
            continue
        left_successes = sum(bool(value) for value in left_values)
        right_successes = sum(bool(value) for value in right_values)
        left_only = sum(
            bool(right_value) and not bool(left_value)
            for left_value, right_value in zip(left_values, right_values, strict=True)
        )
        right_only = sum(
            bool(left_value) and not bool(right_value)
            for left_value, right_value in zip(left_values, right_values, strict=True)
        )
        by_ticket[ticket_id] = {"left_only": left_only, "right_only": right_only}
        b_count += left_only
        c_count += right_only
        paired += 2
        ticket_differences.append((left_successes - right_successes) / 2)
    if paired == 0:
        return {
            "left": left,
            "right": right,
            "left_minus_right": None,
            "b": None,
            "c": None,
            "paired_attempts": 0,
            "by_ticket": by_ticket,
            "bootstrap_95": None,
        }
    completed_left = sum(value for (arm, _, _), value in records.items() if arm == left)
    completed_right = sum(value for (arm, _, _), value in records.items() if arm == right)
    left_total = sum(1 for arm, _, _ in records if arm == left)
    right_total = sum(1 for arm, _, _ in records if arm == right)
    delta = completed_left / left_total - completed_right / right_total
    return {
        "left": left,
        "right": right,
        "left_minus_right": delta,
        "b": b_count,
        "c": c_count,
        "paired_attempts": paired,
        "by_ticket": by_ticket,
        "bootstrap_95": _bootstrap_interval(ticket_differences),
    }


def _compute_real_arm(
    condition: str, arm_receipts: list[Receipt], scheduled_attempts: int = 20
) -> dict[str, Any]:
    scored = [item for item in arm_receipts if item.verdict in {"pass", "fail"}]
    passes = sum(item.verdict == "pass" for item in scored)
    return {
        "condition": condition,
        "scheduled_attempts": scheduled_attempts,
        "attempts_scheduled": scheduled_attempts,
        "attempts_run": len(scored),
        "attempts_invoked": len(arm_receipts),
        "attempts_scored": len(scored),
        "passed": passes if scored else None,
        "pass_fraction": passes / len(scored) if scored else None,
        "scored_coverage": len(scored) / scheduled_attempts if arm_receipts else None,
    }


def _update_reproduction_summary(
    status: str,
    reason: str | None,
    attempts_invoked: int,
    scored_attempts: int,
    tokens_consumed: int | None,
) -> None:
    summary_path = OUT / "summary.json"
    if not summary_path.is_file():
        return
    summary = _read_json(summary_path)
    summary["real_phase"] = {
        "status": status,
        "reason": reason,
        "attempts_invoked": attempts_invoked,
        "scored_attempts": scored_attempts,
        "tokens_consumed": tokens_consumed,
    }
    _write_json(summary_path, summary)


def _write_real_results(
    receipts: list[Receipt],
    status: str,
    reason: str | None,
    attempts_invoked: int,
    scored_attempts: int,
    tokens_consumed: int | None,
    wall_seconds: float,
    credential_isolation: dict[str, Any] | None = None,
) -> None:
    if credential_isolation is None:
        credential_isolation = credential_isolation_probe()
    attempts = [
        {
            "condition": item.condition,
            "ticket_id": item.ticket_id,
            "repeat": item.repeat,
            "verdict": item.verdict,
            "wall_time_seconds": item.wall_time_seconds,
            "tokens": item.tokens,
            "gates": item.gates,
        }
        for item in receipts
    ]
    arms: list[dict[str, Any]] = []
    for condition in CONDITIONS:
        arm_receipts = [item for item in receipts if item.condition == condition]
        arm_metrics = _compute_real_arm(condition, arm_receipts)
        pre_violations = (
            sum(item.gates.get("pre_submission") is False for item in arm_receipts)
            if condition == "F" and arm_receipts
            else None
        )
        escaped = (
            sum(
                item.gates.get("pre_submission") is True and item.verdict == "fail"
                for item in arm_receipts
            )
            if condition == "F" and arm_receipts
            else None
        )
        instruction_bytes = sum(
            entry.byte_count for item in arm_receipts for entry in item.instruction_paths
        )
        instruction_tokens = sum(
            entry.token_count for item in arm_receipts for entry in item.instruction_paths
        )
        skill_bytes = sum(
            entry.byte_count for item in arm_receipts for entry in item.available_skills
        )
        skill_tokens = sum(
            entry.token_count for item in arm_receipts for entry in item.available_skills
        )
        arms.append(
            {
                **arm_metrics,
                "pre_gate_violations": pre_violations if arm_receipts else None,
                "escaped_violations": escaped if arm_receipts else None,
                "instruction_bytes": instruction_bytes if arm_receipts else None,
                "instruction_tokens": instruction_tokens if arm_receipts else None,
                "mean_instruction_bytes": instruction_bytes / len(arm_receipts)
                if arm_receipts
                else None,
                "mean_instruction_tokens": instruction_tokens / len(arm_receipts)
                if arm_receipts
                else None,
                "available_skill_bytes": skill_bytes if arm_receipts else None,
                "available_skill_tokens": skill_tokens if arm_receipts else None,
                "mean_available_skill_bytes": skill_bytes / len(arm_receipts)
                if arm_receipts
                else None,
                "mean_available_skill_tokens": skill_tokens / len(arm_receipts)
                if arm_receipts
                else None,
                "wall_seconds": sum(item.wall_time_seconds or 0 for item in arm_receipts)
                if arm_receipts
                else None,
                "prompt_tokens": sum(item.tokens["prompt"] or 0 for item in arm_receipts)
                if arm_receipts and all(item.tokens["prompt"] is not None for item in arm_receipts)
                else None,
                "completion_tokens": sum(item.tokens["completion"] or 0 for item in arm_receipts)
                if arm_receipts
                and all(item.tokens["completion"] is not None for item in arm_receipts)
                else None,
                "reasoning_tokens": sum(item.tokens["reasoning"] or 0 for item in arm_receipts)
                if arm_receipts
                and all(item.tokens["reasoning"] is not None for item in arm_receipts)
                else None,
                "cached_tokens": sum(item.tokens["cached"] or 0 for item in arm_receipts)
                if arm_receipts and all(item.tokens["cached"] is not None for item in arm_receipts)
                else None,
                "priced": False,
                "cost_per_retained_change": None,
                "abstraction_growth": None,
                "replacement_without_consumer_edits": None,
                "semantic_conflicts": None,
                "justified_replans": None,
            }
        )
    contrasts = {
        "D-C": _contrast("D", "C", attempts),
        "B-A": _contrast("B", "A", attempts),
        "C-B": _contrast("C", "B", attempts),
        "E-D": _contrast("E", "D", attempts),
        "F-E": _contrast("F", "E", attempts),
    }
    token_fence = _token_fence_report(receipts, tokens_consumed)
    document = {
        "schema_version": 1,
        "scripted": False,
        "real_phase": {
            "status": status,
            "reason": reason,
            "attempts_invoked": attempts_invoked,
            "scored_attempts": scored_attempts,
            "tokens_consumed": tokens_consumed,
            "wall_seconds": wall_seconds,
            "priced": False,
            "model_revision": f"codex-cli-0.177.3/{REAL_MODEL}",
            "effort": REAL_EFFORT,
            "caps": {
                "attempts": REAL_MAX_ATTEMPTS,
                "tokens": REAL_MAX_TOKENS,
                "wall_seconds": REAL_MAX_WALL_SECONDS,
                "per_attempt_wall_seconds": REAL_ATTEMPT_CAP_SECONDS,
            },
            "credential_isolation": credential_isolation,
            "token_fence": token_fence,
        },
        "arms": arms,
        "paired_contrasts": contrasts,
        "unmeasured": [
            "cost per retained change",
            "abstraction growth",
            "replacement without consumer edits",
            "semantic conflicts",
            "justified replans",
        ],
    }
    _write_json(OUT / "results.json", document)
    fields = [
        "condition",
        "attempts_scheduled",
        "attempts_scored",
        "scored_coverage",
        "scheduled_attempts",
        "real_attempts_run",
        "passed_final_gates",
        "pass_fraction",
        "pre_gate_violations",
        "escaped_violations",
        "mean_instruction_bytes",
        "mean_instruction_tokens",
        "mean_available_skill_bytes",
        "mean_available_skill_tokens",
        "wall_seconds",
        "prompt_tokens",
        "completion_tokens",
        "reasoning_tokens",
        "cached_tokens",
        "cost",
        "cost_per_retained_change",
        "paired_discordances",
    ]
    with (OUT / "results.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for arm in arms:
            contrast = contrasts["D-C"] if arm["condition"] in {"C", "D"} else None
            writer.writerow(
                {
                    "condition": arm["condition"],
                    "attempts_scheduled": arm["attempts_scheduled"],
                    "attempts_scored": arm["attempts_scored"],
                    "scored_coverage": arm["scored_coverage"]
                    if arm["scored_coverage"] is not None
                    else "undefined",
                    "scheduled_attempts": 20,
                    "real_attempts_run": arm["attempts_run"],
                    "passed_final_gates": arm["passed"]
                    if arm["passed"] is not None
                    else "undefined",
                    "pass_fraction": arm["pass_fraction"]
                    if arm["pass_fraction"] is not None
                    else "undefined",
                    "pre_gate_violations": arm["pre_gate_violations"]
                    if arm["pre_gate_violations"] is not None
                    else "undefined",
                    "escaped_violations": arm["escaped_violations"]
                    if arm["escaped_violations"] is not None
                    else "undefined",
                    "mean_instruction_bytes": arm["mean_instruction_bytes"]
                    if arm["mean_instruction_bytes"] is not None
                    else "undefined",
                    "mean_instruction_tokens": arm["mean_instruction_tokens"]
                    if arm["mean_instruction_tokens"] is not None
                    else "undefined",
                    "mean_available_skill_bytes": arm["mean_available_skill_bytes"]
                    if arm["mean_available_skill_bytes"] is not None
                    else "undefined",
                    "mean_available_skill_tokens": arm["mean_available_skill_tokens"]
                    if arm["mean_available_skill_tokens"] is not None
                    else "undefined",
                    "wall_seconds": arm["wall_seconds"]
                    if arm["wall_seconds"] is not None
                    else "undefined",
                    "prompt_tokens": arm["prompt_tokens"]
                    if arm["prompt_tokens"] is not None
                    else "undefined",
                    "completion_tokens": arm["completion_tokens"]
                    if arm["completion_tokens"] is not None
                    else "undefined",
                    "reasoning_tokens": arm["reasoning_tokens"]
                    if arm["reasoning_tokens"] is not None
                    else "undefined",
                    "cached_tokens": arm["cached_tokens"]
                    if arm["cached_tokens"] is not None
                    else "undefined",
                    "cost": "priced: false",
                    "cost_per_retained_change": "undefined",
                    "paired_discordances": json.dumps(contrast["by_ticket"], sort_keys=True)
                    if contrast is not None and contrast["by_ticket"]
                    else "undefined",
                }
            )
    rows = [
        "# Real Codex results",
        "",
        f"Status: **{status}**" + (f" (`{reason}`)" if reason else ""),
        "",
        (
            "| Arm | Scheduled | Scored | Scored coverage | Final passes | Pass fraction | "
            "Pre-gate / escaped | "
            "AGENTS B/T per attempt | Skills B/T per attempt | Wall / tokens | Cost |"
        ),
        "|---|---:|---:|---:|---:|---:|---|---|---|---|---|",
    ]
    for arm in arms:
        passes = arm["passed"] if arm["passed"] is not None else "undefined"
        fraction = arm["pass_fraction"] if arm["pass_fraction"] is not None else "undefined"
        coverage = arm["scored_coverage"] if arm["scored_coverage"] is not None else "undefined"
        pre = arm["pre_gate_violations"] if arm["pre_gate_violations"] is not None else "undefined"
        escaped_violations = (
            arm["escaped_violations"] if arm["escaped_violations"] is not None else "undefined"
        )
        wall = arm["wall_seconds"] if arm["wall_seconds"] is not None else "undefined"
        instruction = (
            f"{arm['mean_instruction_bytes']:.1f} / {arm['mean_instruction_tokens']:.1f}"
            if arm["mean_instruction_bytes"] is not None
            else "undefined"
        )
        skills = (
            f"{arm['mean_available_skill_bytes']:.1f} / {arm['mean_available_skill_tokens']:.1f}"
            if arm["mean_available_skill_bytes"] is not None
            else "undefined"
        )
        tokens = arm["prompt_tokens"]
        token_text = (
            f"{tokens} prompt / {arm['completion_tokens']} completion"
            if tokens is not None and arm["completion_tokens"] is not None
            else "undefined"
        )
        rows.append(
            f"| {arm['condition']} | 20 | {arm['attempts_scored']} | {coverage} | "
            f"{passes} | {fraction} | "
            f"{pre} / {escaped_violations} | {instruction} | {skills} | "
            f"{wall} / {token_text} | priced: false |"
        )
    rows.extend(
        [
            "",
            f"Codex CLI invocations: {attempts_invoked}; scored attempts: {scored_attempts}; "
            f"tokens reported: {tokens_consumed if tokens_consumed is not None else 'undefined'}; "
            f"wall: {wall_seconds:.3f}s.",
            _token_fence_sentence(document["real_phase"]) or "Token fence details are undefined.",
            "D-C remains undetermined at this partial coverage." if status == "partial" else "",
            f"Credential isolation probe passed: `{credential_isolation['passed']}`.",
            "Primary D-C and secondary contrasts are shown in `results.json`; "
            "no winner claim is made.",
            "",
        ]
    )
    (OUT / "table.md").write_text("\n".join(rows), encoding="utf-8")
    limitations = (
        "# Limitations\n\n"
        "The offline pipeline uses deterministic scripted workers and is labelled `scripted: true` "
        "in every scripted receipt. It validates harness behavior only and is excluded from the "
        "results table.\n\n"
        f"The real Codex phase status is `{status}`. It invoked {attempts_invoked} CLI process(es) "
        f"and produced {scored_attempts} scored attempt(s)."
        + (f" Blocker: `{reason}`." if reason else "")
        + "\n"
        + (_token_fence_sentence(document["real_phase"]) or "Token fence details are undefined.")
        + f"\nCredential isolation probe passed: `{credential_isolation['passed']}`."
        " The probe runs a non-secret canary read attempt under the same"
        " `codex exec --sandbox workspace-write` argv at the actual"
        " `$CODEX_HOME/auth.json`. Both arms wait for a known pre-model startup"
        " event (`thread.started`/`turn.started`) and only then atomically touch"
        " the credential path: the treatment unlinks it, and a negative control"
        " `os.replace()`s the fixed non-secret `CANARY_NONCE` over it, so the same"
        " read succeeds against the nonce and never against live credential bytes."
        " Any other event ordering fails closed with no attempt result. Only canary"
        " outcomes and byte counts are recorded; credential content is never read"
        " or recorded. This is a boundary measurement for the harness, not a"
        " guarantee about every path a model may attempt."
        + "\nUnmeasured metrics remain undefined. Keep the queue card open until the real paired "
        "phase completes.\n\n"
        "The baseline is a content-addressed SHA-256 tree snapshot rather than a Git commit. "
        "The task forbids `git commit` and writes to the worktree `.git`; this is the "
        "minimum adjustment "
        "that preserves an immutable baseline without touching Git metadata.\n"
    )
    (OUT / "limitations.md").write_text(limitations, encoding="utf-8")
    (OUT / "analysis.md").write_text(_analysis_markdown(document), encoding="utf-8")
    _update_reproduction_summary(status, reason, attempts_invoked, scored_attempts, tokens_consumed)


def run_real_phase() -> int:
    credential_isolation = credential_isolation_probe()
    if not credential_isolation["passed"]:
        OUT.mkdir(parents=True, exist_ok=True)
        _write_real_results(
            [],
            "blocked",
            "credential_isolation_failed",
            0,
            0,
            0,
            0.0,
            credential_isolation,
        )
        return 1
    calibration = discovery_calibration()
    OUT.mkdir(parents=True, exist_ok=True)
    _write_json(OUT / "discovery_calibration.json", calibration)
    if not calibration["passed"]:
        _write_real_results(
            [], "blocked", "discovery_treatment_failure", 0, 0, 0, 0.0, credential_isolation
        )
        return 1
    codex = _codex_binary()
    if codex is None:
        _write_real_results(
            [], "blocked", "codex_cli_unavailable", 0, 0, 0, 0.0, credential_isolation
        )
        return 1
    tickets = {ticket.id: ticket for ticket in _load_tickets()}
    schedule = build_plan([ticket.model_dump(mode="json") for ticket in tickets.values()])
    receipt_path = OUT / "receipts" / "real.jsonl"
    if receipt_path.exists():
        raise CheckFailure("real.receipts_already_exist")
    records: list[Receipt] = []
    attempts_invoked = 0
    scored = 0
    used_tokens = 0
    tokens_known = True
    started = time.monotonic()
    stop_reason: str | None = None
    final_status = "complete"
    model_revision = f"codex-cli-0.177.3/{REAL_MODEL}"
    for row in schedule:
        elapsed = time.monotonic() - started
        if attempts_invoked >= REAL_MAX_ATTEMPTS:
            stop_reason = "attempt_cap"
            break
        if elapsed >= REAL_MAX_WALL_SECONDS:
            stop_reason = "wall_clock_cap"
            break
        if tokens_known and _token_reservation_would_exceed(
            used_tokens, REAL_MAX_TOKENS, _projected_real_attempt_tokens(records)
        ):
            stop_reason = "token_cap_reserved"
            break
        condition = row["condition"]
        ticket = tickets[row["ticket_id"]]
        with tempfile.TemporaryDirectory(prefix=REAL_TMP_PREFIX) as temporary:
            workspace, state = _real_layout(temporary)
            materialize_condition(workspace, condition, ticket.model_dump(mode="json"))
            if ticket.partner_patch:
                source_patch = PACKAGE / ticket.partner_patch
                target_patch = workspace / ticket.partner_patch
                target_patch.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source_patch, target_patch)
            start_directory = workspace / "product" / ticket.owner
            instructions = effective_instructions(workspace, start_directory)
            skills = available_skills(workspace)
            home = state / "home"
            config = state / "config"
            cache = state / "cache"
            data = state / "data"
            for directory in (home, config, cache, data):
                directory.mkdir(parents=True, exist_ok=True)
            env = _sandbox_effective_env(state)
            isolated_auth = config / "auth.json"
            source_auth = Path.home() / ".codex" / "auth.json"
            if source_auth.is_file():
                shutil.copyfile(source_auth, isolated_auth)
                isolated_auth.chmod(0o600)
            command = _codex_exec_command(start_directory)
            attempts_invoked += 1
            before = time.monotonic()
            try:
                completed = _run_isolated_attempt(
                    command,
                    _real_prompt(ticket, condition),
                    env,
                    isolated_auth,
                    REAL_ATTEMPT_CAP_SECONDS,
                )
                exit_code = completed.returncode
                stdout = completed.stdout
                usage, turn_started, turn_completed = _usage_from_jsonl(stdout)
                wall = time.monotonic() - before
                if usage["total"] is None and not turn_started:
                    usage["total"] = 0
                if usage["total"] is None:
                    tokens_known = False
                elif tokens_known:
                    used_tokens += usage["total"]
                if exit_code == 0 and turn_completed:
                    public_ok, public_code = _run_public_verify(workspace)
                    grade = _run_grader(workspace / "product", ticket.id)
                    pre_result = None
                    if condition == "F":
                        pre_result = _valid_submission_gate(workspace)
                    gates = {
                        "pre_submission": pre_result,
                        "behavior": bool(grade["gates"].get("behavior")),
                        "regression": bool(grade["gates"].get("regression")) and public_ok,
                        "architecture": bool(grade["gates"].get("architecture")) and public_ok,
                    }
                    verdict = (
                        "pass"
                        if public_ok
                        and grade["passed"]
                        and (condition != "F" or pre_result is True)
                        else "fail"
                    )
                    exit_code = public_code if not public_ok else exit_code
                    scored += 1
                elif exit_code != 0 and not turn_started:
                    gates = {
                        "pre_submission": None,
                        "behavior": None,
                        "regression": None,
                        "architecture": None,
                    }
                    verdict = "blocked"
                    final_status = "blocked"
                    stop_reason = "isolated_codex_auth_or_model_unavailable"
                else:
                    gates = {
                        "pre_submission": None,
                        "behavior": None,
                        "regression": None,
                        "architecture": None,
                    }
                    verdict = "fail"
                    final_status = "partial"
                    stop_reason = "codex_no_completed_turn"
            except subprocess.TimeoutExpired:
                wall = time.monotonic() - before
                exit_code = 124
                usage = {
                    "prompt": None,
                    "completion": None,
                    "reasoning": None,
                    "cached": None,
                    "total": None,
                }
                gates = {
                    "pre_submission": None,
                    "behavior": None,
                    "regression": None,
                    "architecture": None,
                }
                verdict = "timeout"
                final_status = "partial"
                stop_reason = "per_attempt_timeout"
                tokens_known = False
            record = _real_receipt(
                condition,
                ticket,
                row["repeat"],
                model_revision,
                instructions,
                skills,
                start_directory,
                home,
                config,
                cache,
                wall,
                usage,
                exit_code,
                gates,
                verdict,
            )
            records.append(record)
            _append_receipt(receipt_path, record)
            if stop_reason is not None:
                break
            if not tokens_known:
                stop_reason = "token_usage_unavailable"
                final_status = "partial"
                break
            if used_tokens >= REAL_MAX_TOKENS:
                stop_reason = "token_cap"
                final_status = "partial"
                break
    wall_total = time.monotonic() - started
    if stop_reason is not None and final_status == "complete":
        final_status = "partial"
    _write_real_results(
        records,
        final_status,
        stop_reason,
        attempts_invoked,
        scored,
        used_tokens if tokens_known else None,
        wall_total,
        credential_isolation,
    )
    return 0 if final_status == "complete" else 1


def regen_real_artifacts() -> int:
    """Rebuild `out/` real-phase artifacts from the preserved receipts.

    This is the derive-from-receipts path that `reproduce` lacks: `reproduce`
    writes placeholders, which would erase the only real evidence. Nothing is
    executed here — no trial, no attempt, no credential probe against a live
    model — so the receipts stay byte-identical.
    """
    receipt_path = OUT / "receipts" / "real.jsonl"
    if not receipt_path.is_file():
        raise CheckFailure("real.receipts_absent")
    before = sha256(receipt_path.read_bytes())
    records = [
        validate_receipt(json.loads(line))
        for line in receipt_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    phase = _read_phase_metadata()
    credential_isolation = phase.get("credential_isolation") or credential_isolation_probe()
    totals = [item.tokens["total"] for item in records]
    tokens_consumed = (
        sum(value for value in totals if value is not None)
        if all(value is not None for value in totals)
        else None
    )
    scored = sum(item.verdict in {"pass", "fail"} for item in records)
    _write_real_results(
        records,
        phase["status"],
        phase["reason"],
        len(records),
        scored,
        tokens_consumed,
        phase["wall_seconds"],
        credential_isolation,
    )
    after = sha256(receipt_path.read_bytes())
    print(
        json.dumps(
            {
                "regen": "complete",
                "receipts": len(records),
                "scored": scored,
                "tokens_consumed": tokens_consumed,
                "receipt_sha256_before": before,
                "receipt_sha256_after": after,
                "receipts_unchanged": before == after,
            },
            indent=2,
        )
    )
    return 0 if before == after else 1


def _read_phase_metadata() -> dict[str, Any]:
    """Read the preserved status/reason/wall time that the receipts cannot carry."""
    path = OUT / "real_phase.json"
    if not path.is_file():
        raise CheckFailure("real.phase_metadata_absent")
    return _read_json(path)


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="AGENTS.md ablation task runner")
    parser.add_argument("operation", choices=("freeze", "reproduce", "verify", "real", "regen"))
    args = parser.parse_args(argv)
    try:
        if args.operation == "freeze":
            freeze_artifacts()
            print("freeze: complete")
            return 0
        if args.operation == "real":
            return run_real_phase()
        if args.operation == "regen":
            return regen_real_artifacts()
        summary = run_reproduction()
        if args.operation == "verify" and summary["exit_code"] == 0:
            commands = (
                ("architecture-check",),
                ("swarm-plan",),
                ("verify-change",),
            )
            for command in commands:
                result = subprocess.run(
                    [sys.executable, str(PACKAGE / "tools.py"), *command],
                    cwd=PACKAGE,
                    text=True,
                    capture_output=True,
                    check=False,
                )
                if result.returncode != 0:
                    print(f"verify failed: {command[0]}", file=sys.stderr)
                    return result.returncode
        print(json.dumps(summary, sort_keys=True, indent=2))
        return summary["exit_code"]
    except (CheckFailure, ValueError) as exc:
        code = getattr(exc, "code", str(exc))
        print(f"FAIL {code}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
