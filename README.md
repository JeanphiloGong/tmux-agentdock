# tmux-agentdock

A small tmux plugin for keeping Codex and Pi conversations attached to the pane where they run.

It provides:

- `prefix + f`: fork the current Codex or Pi session to the right.
- `prefix + F`: fork the current Codex or Pi session below.
- `prefix + J`: jump to the most recent live completion.
- `prefix + M` by default: browse recent Codex and Pi completions.
- Codex `notify` integration and Pi `session_start` / `agent_settled` integration.

The plugin does not provide task orchestration, CPU/RAM/Git status workers, Language Coach, or a dashboard.

## Requirements

- tmux 3.2 or newer; tmux 3.5a is the reference target.
- Python 3.10+ with SQLite support.
- Codex CLI for Codex panes.
- Pi 1.10.0 or newer for Pi panes.
- Linux or WSL for process and terminal ownership checks.

The plugin stores only local metadata. Conversation text and API credentials are not written to AgentDock history.

## TPM installation

Add the plugin before TPM's loader:

```tmux
set -g @plugin 'JeanphiloGong/tmux-agentdock'
set -g @agentdock_menu_key 'M'
run '~/.tmux/plugins/tpm/tpm'
```

For the WSL profile, use `C` as the menu key:

```tmux
set -g @agentdock_menu_key 'C'
```

Press `prefix + I` once in a running tmux client, then reload the configuration. The menu key is configurable because `M` and `C` may already be used by a user's profile.

For local development, replace the TPM declaration with:

```tmux
run-shell '/absolute/path/to/tmux-agentdock/agentdock.tmux'
```

## Codex setup

Configure the Codex notify hook with an absolute path to the installed plugin:

```toml
notify = ["/home/you/.tmux/plugins/tmux-agentdock/bin/agentdock-codex-notify"]
```

If you already have a `notify` configuration, preserve the other hooks and add this command according to Codex's current configuration format. The hook validates `thread-id`, `state_5.sqlite`, the rollout file, and internal-agent metadata before it updates a pane.

## Pi setup

Make the `agentdock` command available on the Pi process PATH. The easiest local setup is a symlink:

```sh
mkdir -p ~/.local/bin ~/.pi/agent/extensions
ln -sf ~/.tmux/plugins/tmux-agentdock/bin/agentdock ~/.local/bin/agentdock
ln -sf ~/.tmux/plugins/tmux-agentdock/pi/agentdock.ts ~/.pi/agent/extensions/agentdock.ts
chmod +x ~/.tmux/plugins/tmux-agentdock/bin/agentdock
```

Restart Pi or run `/reload`. The extension records the current session file and generation. It ignores aborted runs and refuses to clear a replacement session when a late shutdown arrives.

## State and configuration

| Option | Default | Purpose |
| --- | --- | --- |
| `@agentdock_menu_key` | `M` | Prefix key for the recent-agent menu. |
| `@agentdock_notify_mode` | `message` | `status` updates `@shared_status_msg` silently, `message` also shows a temporary notification, and `off` leaves the status line unchanged. |
| `@agentdock_history_file` | `~/.tmux-agentdock-history.json` | Private JSON metadata history, capped at 12 entries. |
| `@agentdock_last_pane` | unset | Most recent live completion pane. |
| `@agentdock_state` | pane-local | Current provider, reference, process stamp, and Pi generation. |

History is written atomically with mode `0600` and a lock file. Delete the history file only while no AgentDock hook is running. The pane option is a routing cache, not a security boundary.

In `status` mode, include `#{@shared_status_msg}` in your tmux status line.
Each message starts with the local completion time (`[HH:MM:SS]`) from the
history entry. All clients on the server can see the agent, session, window,
pane, working directory name and up to 80 characters from the first line of the reply.
The message stays until replaced. Reply text stays out of AgentDock history.

## Development

```sh
python3 -m py_compile bin/agentdock
bash -n agentdock.tmux bin/agentdock-codex-notify
python3 tests/test_agentdock.py
```

The test uses a private tmux socket, temporary `HOME`, a temporary Codex database, and fake `codex` / `pi` executables. It does not make model requests or touch real agent state.

## Optional Pi recovery with tmux-resurrect

Install tmux-resurrect and put `agentdock` and `pi` on the PATH of restored
shells. Add the following before the TPM loader if you have no other restore
rules. When combining integrations, append the quoted rule to your existing
process list and run `agentdock pi-save "$layout"` last in your existing
post-save-layout hook. The hook receives the pending layout as its argument.

```tmux
set -g @resurrect-processes '"agentdock-pi->agentdock pi-resume"'
set -g @resurrect-hook-post-save-layout 'agentdock pi-save'
```

Reload tmux, run `/reload` in older Pi panes, and save with `prefix + Ctrl-s`.
Automatic saves through tmux-continuum use the same hook. Only new saves can
carry Pi identities. For an older snapshot, use `pi --resume` to select the
conversation manually.

The hook checks the foreground process, session header and working directory.
It replaces raw Pi commands with a fixed marker and appends one `agentdock-pi`
metadata row per eligible session to the same layout, written with mode `0600`.
Keep the layout directory private and use separate directories for unrelated
servers. The layout includes local paths and IDs. AgentDock adds no message
text. tmux-resurrect can separately archive pane contents.

On restore, tmux-resurrect runs the fixed strategy for new panes. `pi-resume`
checks the session name, window and pane indices, working directory and file
ID against `last` before running `pi --session FILE`. It skips missing files,
unregistered or in-memory sessions, and already running registered IDs on the
same server. User-owned session files must not be group- or world-writable.
Pi re-registers through the extension. Recovery opens the saved conversation
and does not restart interrupted jobs. The latest 12 completions used by the
menu do not limit recovery.

Test with `python3 tests/test_pi_resurrect.py`. It uses private servers and
synthetic sessions. Set `TMUX_RESURRECT_DIR` if the plugin is outside
`~/.tmux/plugins/tmux-resurrect`.
