#!/usr/bin/env python3
"""Exercise AgentDock's native tree and previews using two private tmux servers."""
from pathlib import Path
import runpy
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory() as home:
        socket = home + "/inside"
        outer = home + "/screen"
        env = dict(HOME=home, PATH=f"{home}:/usr/bin:/bin", SHELL="/bin/bash",
                   LANG="C.UTF-8", TERM="xterm-256color", TMUX=socket + ",0,0")

        def tm(*args, server=socket):
            return subprocess.check_output(["tmux", "-S", server, *args], text=True, env=env, timeout=5).strip()

        def view(*args):
            return tm(*args, server=outer)

        def wait_for(read, expected):
            for _ in range(100):
                value = read()
                if expected in value:
                    return value
                time.sleep(0.05)
            raise AssertionError((expected, value))

        def screen():
            return view("capture-pane", "-p")

        def where():
            return tm("list-clients", "-F", "#{session_name} #{pane_id} #{pane_mode} END")

        for agent in ("codex", "pi"):
            (Path(home) / agent).symlink_to("/usr/bin/sleep")
        tm("-f", "/dev/null", "new-session", "-d", "-s", "alpha", "-x", "130", "-y", "34", "sleep 90")
        try:
            tm("set", "-g", "prefix", "C-a")
            tm("set", "-g", "@agentdock_menu_key", "C")
            original = [tm("list-keys", "-T", "prefix", key) for key in ("s", "w")]
            subprocess.run([ROOT / "agentdock.tmux"], env=env, check=True)
            assert original == [tm("list-keys", "-T", "prefix", key) for key in ("s", "w")]
            tm("set", "-p", "-t", "%0", "@agentdock_provider", "codex")
            view("-f", "/dev/null", "new-session", "-d", "-x", "130", "-y", "35",
                 "env", "-u", "TMUX", "tmux", "-S", socket, "attach", "-t", "alpha")
            wait_for(where, "alpha %0  END")
            view("send-keys", "C-a", "S")
            wait_for(screen, "No running Codex or Pi panes")
            assert "tree-mode" not in where()
            tm("new-session", "-d", "-s", "beta/dev", "-x", "130", "-y", "34", "-n", "editor",
               f"echo 'CODEX_TASK'; echo 'Working (2s • esc to interrupt)'; exec {home}/codex 90")
            tm("split-window", "-d", "-t", "beta/dev:0", f"echo 'PI_TASK'; echo 'Allow command?'; exec {home}/pi 90")
            tm("new-window", "-d", "-t", "beta/dev", "-n", "other", "echo OTHER_SHELL; exec sleep 80")
            tm("split-window", "-d", "-t", "%2", "echo SHELL_TASK; exec sleep 90")
            view("send-keys", "C-a", "S")
            wait_for(where, "alpha %0 tree-mode END")
            session = wait_for(screen, "Agents 2  Waiting 1  Working 1")
            tree = session.split("┌")[0]
            assert "+ beta/dev:" in tree and "alpha:" not in tree and "editor" not in tree
            assert "CODEX_TASK" in session and "OTHER_SHELL" in session
            view("send-keys", "Right", "j")
            window = wait_for(screen, "PI_TASK")
            tree = window.split("┌")[0]
            assert "editor" in tree and "other" not in tree and "--:--:--" not in tree
            assert "Codex WORKING" in tree and "Pi WAITING" in tree
            assert "CODEX_TASK" in window and "OTHER_SHELL" not in window
            view("send-keys", "l", "j", "j")
            pane = wait_for(screen, "1 (sort:")
            assert "PI_TASK" in pane and "CODEX_TASK" not in pane
            assert "sleep" not in pane.split("┌")[0]
            view("send-keys", "v")
            time.sleep(0.15)
            assert "PI_TASK" not in screen()
            view("send-keys", "v")
            wait_for(screen, "PI_TASK")
            tm("select-pane", "-t", "%1", "-T", "Action Required")
            updated = wait_for(screen, "Waiting 2")
            assert "PI_TASK" in updated and "Working 0" not in updated
            view("send-keys", "Enter")
            wait_for(where, "beta/dev %2  END")
            view("send-keys", "C-a", "S")
            wait_for(where, "beta/dev %2 tree-mode END")
            wait_for(screen, "Waiting 2")
            view("send-keys", "q")
            wait_for(where, "beta/dev %2  END")
            assert len(tm("list-panes", "-a").splitlines()) == 5
            # The native session/window targets both have a non-agent in focus.
            tm("switch-client", "-t", "alpha")
            tm("select-pane", "-t", "%4")
            tm("select-window", "-t", "beta/dev:1")
            view("send-keys", "C-a", "S")
            wait_for(screen, "Waiting 2")
            view("send-keys", "Enter")
            wait_for(where, "beta/dev %1  END")
            tm("switch-client", "-t", "alpha")
            tm("select-pane", "-t", "%4")
            view("send-keys", "C-a", "S")
            wait_for(screen, "Waiting 2")
            view("send-keys", "Right", "Down", "Enter")
            wait_for(where, "beta/dev %1  END")
            tm("switch-client", "-t", "alpha")
            view("send-keys", "C-a", "S")
            wait_for(screen, "Waiting 2")
            tm("respawn-pane", "-k", "-t", "%1", "sleep 80")
            wait_for(screen, "Agents 1")
            tm("respawn-pane", "-k", "-t", "%2", "sleep 80")
            wait_for(screen, "No running Codex or Pi panes")
            wait_for(where, "alpha %0  END")
            for _ in range(80):
                if "@agentdock_tree_" not in tm("show-options", "-p", "-t", "%1"):
                    break
                time.sleep(0.05)
            assert "@agentdock_tree_" not in tm("show-options", "-p", "-t", "%1")
        finally:
            tm("kill-server")

    status = runpy.run_path(str(ROOT / "bin/agentdock"))["agent_status"]
    assert status("codex", "⠸ Codex", "Allow command?") == "WAITING"
    assert status("codex", "Codex", "Working (14s • esc to interrupt)\n› Ask") == "WORKING"
    assert status("codex", "Codex", "› Ask\n? for shortcuts") == "IDLE"
    assert status("pi", "π - project", "⠋ Working") == "WORKING"
    assert status("pi", "π - project", "──────────") == "IDLE"
    assert status("codex", "Action Required", "") == "WAITING"
    assert status("codex", "Codex", "") == "UNKNOWN"
    print("AgentDock status: native previews, refresh, unchanged s/w, cancel and jump OK")


if __name__ == "__main__":
    main()
