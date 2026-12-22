#!/usr/bin/env python3
import json
import os
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT = ROOT / "bin" / "agentdock"


def run(*args, env=None, check=True):
    return subprocess.run(args, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env=env, check=check, timeout=10)


def check_fork_keys(tm, pane, log, expected, env):
    for key, direction in (("f", "right"), ("F", "down")):
        binding = tm.run("list-keys", "-T", "prefix", key)
        command = shlex.split(binding)[-1]
        command = command.replace("#{pane_id}", pane).replace("#{client_pid}", "1234")
        assert shlex.split(command)[2:4] == ["fork", direction]
        log.unlink(missing_ok=True)
        result = run("/bin/sh", "-c", command, env=env)
        assert result.stdout == "", f"{key} produced run-shell output: {result.stdout!r}"
        child = tm.option("g", "", "@agentdock_last_fork_pane")
        assert child.startswith("%") and child != pane
        for _ in range(100):
            if log.exists() and log.read_text(encoding="utf-8").strip() == expected:
                break
            time.sleep(0.03)
        else:
            raise AssertionError(f"{key} did not launch {expected}")
        tm.run("kill-pane", "-t", child)


def main():
    with tempfile.TemporaryDirectory(prefix="tmux-agentdock-test-") as temp:
        root = Path(temp)
        home = root / "home"
        codex_home = root / "codex"
        fake_bin = root / "bin"
        log = root / "agent-args"
        socket = root / "tmux.sock"
        home.mkdir()
        codex_home.mkdir()
        fake_bin.mkdir()
        session_file = root / "pi-session.jsonl"
        session_file.write_text(json.dumps({"type": "session", "id": "pi-test"}) + "\n", encoding="utf-8")
        for name in ("pi", "codex"):
            fake = fake_bin / name
            fake.write_text(
                "#!/bin/sh\n"
                "printf '%s\\n' \"$0|$*\" >>\"$AGENTDOCK_TEST_LOG\"\n"
                "exec sleep 300\n",
                encoding="utf-8",
            )
            fake.chmod(0o700)
        env = os.environ.copy()
        env.update({
            "HOME": str(home),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
            "TMUX": f"{socket},0,0",
            "CODEX_HOME": str(codex_home),
            "AGENTDOCK_TEST_LOG": str(log),
            "TERM": "xterm-256color",
        })
        run("tmux", "-S", str(socket), "-f", "/dev/null", "new-session", "-d", "-s", "test", "-x", "140", "-y", "40", "sleep", "300", env=env)
        try:
            pane = run("tmux", "-S", str(socket), "display-message", "-p", "-t", "test:0.0", "#{pane_id}", env=env).stdout.strip()
            state = json.loads(run("tmux", "-S", str(socket), "display-message", "-p", "-t", pane, "#{pane_pid}", env=env).stdout)
            module_env = env.copy()
            module_env["PYTHONPATH"] = str(ROOT / "bin")
            os.environ.update(env)
            import importlib.machinery
            import importlib.util
            loader = importlib.machinery.SourceFileLoader("agentdock", str(AGENT))
            spec = importlib.util.spec_from_loader("agentdock", loader)
            module = importlib.util.module_from_spec(spec)
            loader.exec_module(module)
            process = int(state)
            job = module.proc_start(process)
            row = {"agent": "pi", "ref": str(session_file), "session_id": "pi-test", "generation": "gen-1", "job": job, "pid": process}
            module.set_row(pane, row)
            module.TM.set_option("g", "", "@agentdock_history_file", str(root / "history.json"))
            module.TM.set_option("g", "", "@agentdock_notify_mode", "off")

            module.TM.set_option("g", "", "@agentdock_menu_key", "M")
            run(str(ROOT / "agentdock.tmux"), env=env)
            keys = module.TM.run("list-keys", "-T", "prefix")
            assert keys.count("agentdock") >= 4
            check_fork_keys(module.TM, pane, log, f"{fake_bin}/pi|--fork {session_file}", env)

            assert module.notify_pi(pane, str(session_file), "pi-test", "gen-1", str(process), "")
            assert not module.TM.option("g", "", "@shared_status_msg")
            entries = module.live_entries()
            assert len(entries) == 1 and entries[0]["agent"] == "pi"
            module.clear_row(pane)
            assert module.live_entries() == []
            module.set_row(pane, row)

            thread = "11111111-1111-1111-1111-111111111111"
            rollout = codex_home / "rollout.jsonl"
            rollout.write_text(json.dumps({"payload": {}}) + "\n", encoding="utf-8")
            with sqlite3.connect(codex_home / "state_5.sqlite") as db:
                db.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, source TEXT, rollout_path TEXT, cwd TEXT)")
                db.execute("INSERT INTO threads VALUES (?, ?, ?, ?)", (thread, "cli", str(rollout), str(root)))
                db.commit()
            codex_pane = run("tmux", "-S", str(socket), "split-window", "-P", "-F", "#{pane_id}", "-t", pane, "sleep 300", env=env).stdout.strip()
            notify_env = env.copy()
            notify_env["TMUX_PANE"] = codex_pane
            module.TM.set_option("g", "", "@agentdock_notify_mode", "status")
            module.TM.set_option("g", "", "@shared_status_msg", "Language: previous")

            def check_status(expected):
                latest = json.loads((root / "history.json").read_text())[0]
                stamp = time.strftime("%H:%M:%S", time.localtime(latest["timestamp"]))
                assert module.TM.option("g", "", "@shared_status_msg") == f"[{stamp}] {expected}"

            payload = json.dumps({"type": "agent-turn-complete", "thread-id": thread,
                                  "last-assistant-message": "  Fixed\t#42\nPrivate details"})
            run("python3", str(AGENT), "notify-codex", payload, env=notify_env)
            assert module.TM.option("p", codex_pane, "@agentdock_ref") == thread
            project = module.pane_field(codex_pane, "b:pane_current_path")
            check_status(f"Codex: test:0.1 [{project}] | Fixed ##42")
            event = json.loads(payload)
            event["last-assistant-message"] = {"content": "A\x00B\rPrivate details"}
            run("python3", str(AGENT), "notify-codex", json.dumps(event), env=notify_env)
            check_status(f"Codex: test:0.1 [{project}] | A B")
            event["last-assistant-message"] = "x" * 90
            run("python3", str(AGENT), "notify-codex", json.dumps(event), env=notify_env)
            check_status(f"Codex: test:0.1 [{project}] | " + "x" * 80)
            del event["last-assistant-message"]
            run("python3", str(AGENT), "notify-codex", json.dumps(event), env=notify_env)
            check_status(f"Codex: test:0.1 [{project}]")
            run(str(AGENT), "pi-settled", pane, str(session_file), "pi-test", "gen-1", str(process),
                "Pi finished", env=env)
            project = module.pane_field(pane, "b:pane_current_path")
            check_status(f"Pi: test:0.0 [{project}] | Pi finished")
            assert "Pi finished" not in (root / "history.json").read_text()
            assert "Fixed" not in (root / "history.json").read_text()
            check_fork_keys(module.TM, codex_pane, log, f"{fake_bin}/codex|fork {thread}", env)
            run("tmux", "-S", str(socket), "kill-pane", "-t", codex_pane, env=env)
            print("tmux-agentdock smoke: OK")
        finally:
            run("tmux", "-S", str(socket), "kill-server", env=env, check=False)


if __name__ == "__main__":
    main()
