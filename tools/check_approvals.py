"""Self-check for the approval server, Claude hook and hook installer.

Uses port 0, a temporary data dir and a temporary CLAUDE_CONFIG_DIR: no real
127.0.0.1:8766 and no real ~/.claude are touched. No network beyond loopback.
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from dynamic_island import config  # noqa: E402
from dynamic_island.providers.approvals import ApprovalProvider  # noqa: E402
import claude_approval_hook as hook  # noqa: E402
import install_claude_hook as installer  # noqa: E402

TIMEOUT_S = 1.5
FAST = 3.0


def _read(response) -> dict:
    try:
        data = json.loads(response.read().decode("utf-8") or "{}")
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def _request(url: str, token: str | None = None, payload: dict | None = None,
             raw: bytes | None = None, headers: dict | None = None,
             timeout: float = 5.0) -> tuple[int, dict]:
    sent = {"Content-Type": "application/json"}
    if token is not None:
        sent[hook.TOKEN_HEADER] = token
    if headers:
        sent.update(headers)
    body = raw if raw is not None else (
        json.dumps(payload).encode("utf-8") if payload is not None else None)
    request = urllib.request.Request(
        url, data=body, headers=sent, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, _read(response)
    except urllib.error.HTTPError as exc:
        return exc.code, _read(exc)


class _Call:
    """One blocking /request in a background thread."""

    def __init__(self, url: str, token: str, payload: dict):
        self.status: int | None = None
        self.body: dict = {}
        self.error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, args=(url, token, payload),
                                       daemon=True)
        self.thread.start()

    def _run(self, url, token, payload):
        try:
            self.status, self.body = _request(url, token, payload, timeout=10)
        except BaseException as exc:  # keep the failure for the assert
            self.error = exc

    def join(self, timeout: float = FAST) -> None:
        self.thread.join(timeout)
        assert not self.thread.is_alive(), "approval request did not unblock"


def _wait_pending(provider: ApprovalProvider, count: int, limit: float = 2.0) -> list[dict]:
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        items = provider.pending_list()
        if len(items) == count:
            return items
        time.sleep(0.01)
    raise AssertionError(f"pending {len(provider.pending_list())} != {count}")


def _check_server(provider: ApprovalProvider) -> None:
    base = f"http://127.0.0.1:{provider.port}"
    assert provider.token and len(provider.token) >= 20
    assert provider.token_path.read_text(encoding="utf-8").strip() == provider.token

    assert _request(f"{base}/health")[0] == 403
    assert _request(f"{base}/health", "wrong-token")[0] == 403
    status, body = _request(f"{base}/health", provider.token)
    assert status == 200 and body.get("ok") is True
    assert _request(f"{base}/pending", provider.token)[0] == 200

    assert _request(f"{base}/request", provider.token, raw=b"{")[0] == 400
    assert _request(f"{base}/request", provider.token,
                    raw=b"x" * (64 * 1024 + 1))[0] == 413
    assert _request(f"{base}/request", provider.token, {})[0] == 400
    assert _request(f"{base}/request", provider.token,
                    {"tool": "Bash"}, headers={"Origin": "https://evil.example"})[0] == 403
    assert _request(f"{base}/health", provider.token,
                    headers={"Host": "evil.example"})[0] == 403

    call = _Call(f"{base}/request", provider.token,
                 {"source": "claude", "tool": "Bash", "summary": "echo hi"})
    items = _wait_pending(provider, 1)
    assert items[0]["tool"] == "Bash" and items[0]["summary"] == "echo hi"
    assert provider.resolve(items[0]["id"], True) is True
    call.join()
    assert call.status == 200 and call.body["decision"] == "allow", call.body
    assert provider.pending_list() == []

    call = _Call(f"{base}/request", provider.token,
                 {"source": "claude", "tool": "Write", "summary": "a.py"})
    items = _wait_pending(provider, 1)
    assert provider.resolve(items[0]["id"], "deny", "not this file") is True
    call.join()
    assert call.status == 200 and call.body["decision"] == "deny"
    assert call.body["reason"] == "not this file"

    started = time.monotonic()
    call = _Call(f"{base}/request", provider.token,
                 {"source": "claude", "tool": "Bash", "summary": "sleep"})
    _wait_pending(provider, 1)
    call.join(TIMEOUT_S + 2.0)
    elapsed = time.monotonic() - started
    assert call.status == 200 and call.body["decision"] == "timeout", call.body
    assert elapsed < TIMEOUT_S + 1.5, elapsed
    assert provider.pending_list() == []

    calls = [_Call(f"{base}/request", provider.token,
                   {"source": "claude", "tool": "Read", "summary": f"f{i}"})
             for i in range(5)]
    _wait_pending(provider, 5)
    status, _ = _request(f"{base}/request", provider.token,
                         {"source": "claude", "tool": "Read", "summary": "overflow"})
    assert status == 429
    assert provider.deny_all() == 5
    for call in calls:
        call.join()
        assert call.status == 200 and call.body["decision"] == "deny", call.body
    assert provider.pending_list() == []

    calls = [_Call(f"{base}/request", provider.token,
                   {"source": "claude", "tool": "Bash", "summary": f"s{i}"})
             for i in range(2)]
    _wait_pending(provider, 2)
    stopped = time.monotonic()
    provider.stop()
    for call in calls:
        call.join()
        assert call.status == 200 and call.body["decision"] == "timeout", call.body
    assert time.monotonic() - stopped < 2.0
    assert provider.running is False


def _check_hook(tmp: Path) -> None:
    data = tmp / "hook-data"
    data.mkdir()
    (data / "approvals.token").write_text("file-token", encoding="utf-8")
    os.environ[hook.DATA_DIR_ENV] = str(data)
    try:
        assert hook.token_path() == data / "approvals.token"
        assert hook.read_token() == "file-token"
        os.environ[hook.TOKEN_ENV] = "env-token"
        assert hook.read_token() == "env-token"
        del os.environ[hook.TOKEN_ENV]
    finally:
        os.environ.pop(hook.DATA_DIR_ENV, None)

    empty_data = tmp / "empty-data"
    empty_data.mkdir(exist_ok=True)
    os.environ[hook.DATA_DIR_ENV] = str(empty_data)
    try:
        assert hook.endpoint_url() == "http://127.0.0.1:8766"
    finally:
        os.environ.pop(hook.DATA_DIR_ENV, None)
    (data / "approvals.url").write_text("http://127.0.0.1:9998", encoding="utf-8")
    os.environ[hook.DATA_DIR_ENV] = str(data)
    assert hook.endpoint_url() == "http://127.0.0.1:9998"
    os.environ[hook.ENDPOINT_ENV] = "127.0.0.1:9999"
    try:
        assert hook.endpoint_url() == "http://127.0.0.1:9999"
    finally:
        os.environ.pop(hook.ENDPOINT_ENV, None)
        os.environ.pop(hook.DATA_DIR_ENV, None)

    assert hook.summarize("Bash", {"command": "git status\n--short"}) == "git status --short"
    assert hook.summarize("Write", {"file_path": "C:/tmp/a.py"}) == "C:/tmp/a.py"
    assert hook.summarize("WebFetch", {"url": "https://example.com/x?q=1"}) == "example.com"
    assert hook.summarize("Task", {"description": "fix tests"}) == "fix tests"
    assert hook.details_of("Bash", {"command": "git status\nrm -rf ~"}) == "git status\nrm -rf ~"
    long = hook.summarize("Bash", {"command": "x" * 500})
    assert len(long) <= 200 and long.endswith("\u2026")

    seen: dict = {}

    def fake(endpoint, token, payload, timeout):
        seen.update(endpoint=endpoint, token=token, payload=payload, timeout=timeout)
        return {"decision": "allow", "reason": "ok"}

    out = hook.decide({"tool": "Bash", "summary": "echo"}, post=fake,
                      endpoint="http://127.0.0.1:9", token="tok", timeout=1)
    assert out["hookSpecificOutput"]["permissionDecision"] == "allow"
    assert out["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
    assert seen["token"] == "tok" and seen["payload"]["tool"] == "Bash"

    out = hook.decide({"tool": "Bash"}, post=lambda *a: {"decision": "deny", "reason": "no"},
                      endpoint="http://127.0.0.1:9", token="tok", timeout=1)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert out["hookSpecificOutput"]["permissionDecisionReason"] == "no"

    for fake_post in (
        lambda *a: {"decision": "timeout"},
        lambda *a: [],
        lambda *a: (_ for _ in ()).throw(OSError("down")),
    ):
        out = hook.decide({"tool": "Bash"}, post=fake_post,
                          endpoint="http://127.0.0.1:9", token="tok", timeout=1)
        assert out["hookSpecificOutput"]["permissionDecision"] == "ask"

    def should_not_call(*args):
        raise AssertionError("hook must not POST without a token")

    out = hook.decide({"tool": "Bash"}, post=should_not_call, token="", timeout=1)
    assert out["hookSpecificOutput"]["permissionDecision"] == "ask"

    old_stdin, old_stdout = sys.stdin, sys.stdout
    old_decide = hook.decide
    try:
        sys.stdin = io.StringIO(json.dumps({
            "hook_event_name": "PreToolUse", "tool_name": "Bash",
            "tool_input": {"command": "echo hi"}, "cwd": "C:/tmp",
        }))
        sys.stdout = io.StringIO()
        hook.decide = lambda payload, **kw: hook.build_output("allow", "mocked")
        assert hook.main() == 0
        result = json.loads(sys.stdout.getvalue())
        assert result["hookSpecificOutput"]["permissionDecision"] == "allow"

        sys.stdin = io.StringIO("not json")
        sys.stdout = io.StringIO()
        assert hook.main() == 0
        result = json.loads(sys.stdout.getvalue())
        assert result["hookSpecificOutput"]["permissionDecision"] == "ask"
    finally:
        hook.decide = old_decide
        sys.stdin, sys.stdout = old_stdin, old_stdout


def _our_hooks(data: dict) -> list[dict]:
    found = []
    for group in data.get("hooks", {}).get("PreToolUse", []):
        for entry in group.get("hooks", []):
            args = " ".join(str(arg) for arg in entry.get("args") or [])
            if installer.HOOK_NAME in str(entry.get("command") or "") or \
                    installer.HOOK_NAME in args:
                found.append(entry)
    return found


def _check_installer(tmp: Path) -> None:
    claude = tmp / "claude"
    claude.mkdir()
    settings = claude / "settings.json"
    keep_stop = [{"hooks": [{"type": "command", "command": "echo stop"}]}]
    keep_pre = [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo keep"}]}]
    initial = {
        "theme": "dark",
        "permissions": {"allow": ["Bash(git status)"]},
        "hooks": {"Stop": keep_stop, "PreToolUse": keep_pre},
    }
    settings.write_text(json.dumps(initial, indent=2), encoding="utf-8")
    previous = os.environ.get("CLAUDE_CONFIG_DIR")
    os.environ["CLAUDE_CONFIG_DIR"] = str(claude)
    try:
        assert installer.hook_script().is_file()
        entry = installer.hook_entry()
        assert entry["command"] == str(installer.python_executable())
        assert installer.HOOK_NAME not in entry["command"]
        assert entry["args"] == [str(installer.hook_script())]
        assert entry["onFailure"] == "continue"

        assert installer.install() == 0
        data = json.loads(settings.read_text(encoding="utf-8"))
        assert data["theme"] == "dark"
        assert data["permissions"] == initial["permissions"]
        assert data["hooks"]["Stop"] == keep_stop
        assert data["hooks"]["PreToolUse"][0] == keep_pre[0]
        ours = _our_hooks(data)
        assert len(ours) == 1 and ours[0]["timeout"] >= 50
        assert ours[0].get("onFailure") == "continue"
        assert ours[0].get("args") == [str(installer.hook_script())]
        blockers = {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{
            "type": "command", "command": installer.hook_script().as_posix(),
            "timeout": 60, "onFailure": "block",
        }]}]}}
        assert installer._install_into(blockers) is True
        blocked = blockers["hooks"]["PreToolUse"][0]["hooks"][0]
        assert blocked.get("onFailure") == "continue"
        assert blocked.get("args") == [str(installer.hook_script())]

        duplicate = {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [
            {"type": "command", "command": "python",
             "args": [str(installer.hook_script())]},
            {"type": "command", "command": "python",
             "args": [str(installer.hook_script())]},
        ]}]}}
        assert installer._install_into(duplicate) is True
        assert len(_our_hooks(duplicate)) == 1, duplicate

        folder = tmp / "pythonw"
        folder.mkdir()
        pythonw = folder / "pythonw.exe"
        python = folder / "python.exe"
        pythonw.write_text("", encoding="utf-8")
        python.write_text("", encoding="utf-8")
        assert installer._console_python(pythonw) == python
        assert installer._console_python(python) == python
        backups = list(claude.glob("settings.json.bak-*"))
        assert len(backups) == 1

        assert installer.install() == 0
        assert len(_our_hooks(json.loads(settings.read_text(encoding="utf-8")))) == 1
        assert len(list(claude.glob("settings.json.bak-*"))) == 1

        assert installer.uninstall() == 0
        data = json.loads(settings.read_text(encoding="utf-8"))
        assert data["theme"] == "dark"
        assert data["hooks"]["Stop"] == keep_stop
        assert data["hooks"]["PreToolUse"] == keep_pre
        assert _our_hooks(data) == []
        assert len(list(claude.glob("settings.json.bak-*"))) == 2

        assert installer.uninstall() == 0
        assert len(list(claude.glob("settings.json.bak-*"))) == 2

        bad = claude / "bad.json"
        bad.write_text("{", encoding="utf-8")
        try:
            installer.install(bad)
        except installer.SettingsError:
            pass
        else:
            raise AssertionError("installer must refuse invalid settings")
        assert bad.read_text(encoding="utf-8") == "{"
    finally:
        if previous is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = previous


def main() -> int:
    saved_env = {key: os.environ.get(key) for key in (
        hook.DATA_DIR_ENV, hook.TOKEN_ENV, hook.TOKEN_FILE_ENV,
        hook.ENDPOINT_ENV, hook.BUDGET_ENV, "CLAUDE_CONFIG_DIR")}
    for key in saved_env:
        os.environ.pop(key, None)
    old_data_dir = config.DATA_DIR
    try:
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            config.DATA_DIR = tmp / "data"
            provider = ApprovalProvider({
                "approvals_port": 0,
                "approvals_timeout_s": TIMEOUT_S,
            })
            if provider.start():
                try:
                    _check_server(provider)
                finally:
                    provider.stop()
            else:
                print("approvals server skipped: loopback bind failed")
            _check_hook(tmp)
            _check_installer(tmp)
        print("approvals check ok")
        return 0
    finally:
        config.DATA_DIR = old_data_dir
        for key, value in saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


if __name__ == "__main__":
    raise SystemExit(main())
