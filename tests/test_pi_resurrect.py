#!/usr/bin/env python3
"""Exercise Pi recovery against a local tmux-resurrect checkout on private sockets."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
RESURRECT = Path(os.environ.get('TMUX_RESURRECT_DIR', Path.home() / '.tmux/plugins/tmux-resurrect'))

# Emulate Pi's foreground process name and session_start event without a model.
FAKE_PI = '''#!/bin/bash
exec -a pi /usr/bin/python3 - "$@" <<'PY'
import json, os, subprocess, sys, time
from pathlib import Path
print('Pi fixture ready', flush=True)
assert len(sys.argv) == 3 and sys.argv[1] == '--session'
file = Path(sys.argv[2])
sid = json.loads(file.read_text().splitlines()[0])['id']
pane = os.environ['TMUX_PANE']
subprocess.run(['agentdock', 'pi-start', pane, str(file), sid, 'fixture', str(os.getpid())], check=True)
with (Path.home() / 'starts').open('a') as log:
    print(sid, file.name, file=log)
time.sleep(90)
PY
'''


def main():
    assert (RESURRECT / 'scripts/save.sh').is_file(), 'Set TMUX_RESURRECT_DIR to a tmux-resurrect checkout'
    with tempfile.TemporaryDirectory(prefix='agentdock-pi-') as tmp:
        home = Path(tmp)
        work = home / 'shared project'
        work.mkdir()
        bin_dir = home / 'bin'
        bin_dir.mkdir()
        (bin_dir / 'agentdock').symlink_to(ROOT / 'bin/agentdock')
        (bin_dir / 'pi').write_text(FAKE_PI)
        (bin_dir / 'pi').chmod(0o700)
        layouts = home / 'layouts'
        layouts.mkdir()
        last = layouts / 'last'
        log = home / 'starts'
        env = dict(HOME=tmp, PATH=f'{bin_dir}:/usr/bin:/bin', SHELL='/bin/bash', LANG='C.UTF-8', TERM='xterm-256color')
        socket = home / 'server'
        env['TMUX'] = f'{socket},0,0'

        def run(*args, check=True):
            return subprocess.run(args, env=env, cwd=work, check=check, text=True,
                                  stdout=subprocess.PIPE, timeout=20).stdout.strip()

        def tm(*args, check=True):
            return run('tmux', '-S', str(socket), *args, check=check)

        def start(session):
            tm('-f', '/dev/null', 'new-session', '-d', '-s', session, '-x', '160', '-y', '48', 'sleep', '90')
            tm('set', '-g', 'default-command', '/bin/bash --noprofile --norc -i')
            tm('set', '-g', '@resurrect-dir', str(layouts))
            tm('set', '-g', '@resurrect-processes', '"~codex" "agentdock-pi->agentdock pi-resume"')
            tm('set', '-g', '@resurrect-hook-post-save-layout', 'agentdock pi-save')
            tm('set', '-g', '@resurrect-capture-pane-contents', 'on')

        def sessions():
            rows = tm('list-panes', '-a', '-F', '#{session_name}:#{window_index}.#{pane_index}\t#{@agentdock_state}')
            return {slot: json.loads(state)['session_id'] for slot, _, state in
                    (line.partition('\t') for line in rows.splitlines()) if state}

        def wait_for(expected):
            for _ in range(100):
                if sessions() == expected and log.exists() and len(log.read_text().splitlines()) >= len(expected):
                    return
                time.sleep(0.05)
            for pane in tm('list-panes', '-a', '-F', '#{pane_id}').splitlines():
                print(pane, tm('capture-pane', '-p', '-t', pane))
            raise AssertionError((expected, sessions()))

        def stop():
            tm('kill-server', check=False)

        try:
            start('probe')
            ordinary = home / 'ordinary.txt'
            ordinary.write_text('keep this file intact\n')
            baseline = ordinary.stat()
            result = subprocess.run(['agentdock', 'pi-save', str(ordinary)], env=env, cwd=work,
                                    text=True, capture_output=True, timeout=10)
            assert result.returncode != 0 and 'expected a tmux-resurrect layout' in result.stderr
            assert ordinary.stat().st_ino == baseline.st_ino and ordinary.read_text() == 'keep this file intact\n'
            expected = {}
            refs = []
            for index in range(3):
                sid = f'test-{index}'
                file = home / f"file '{index} $(touch injected).jsonl"
                file.write_text(json.dumps({'type': 'session', 'cwd': str(work), 'id': sid}) + '\n')
                refs.append(file)
                tm('split-window', '-t', 'probe:0', '-c', str(work), 'pi', '--session', str(file))
                expected[f'probe:0.{index + 1}'] = sid
            wait_for(expected)
            run(str(RESURRECT / 'scripts/save.sh'), 'quiet')
            layout = last.read_text()
            assert last.stat().st_mode & 0o777 == 0o600
            assert layout.count('\t:agentdock-pi\n') == 3 and layout.count('\nagentdock-pi\t') == 3, layout
            assert all('jsonl' not in line for line in layout.splitlines() if line.startswith('pane\t'))
            stop()
            log.unlink()
            # A replaced session file must never open the replacement conversation.
            refs[2].write_text(json.dumps({'type': 'session', 'cwd': str(work), 'id': 'changed'}) + '\n')
            del expected['probe:0.3']
            socket = home / 'restored'
            env['TMUX'] = f'{socket},0,0'
            start('seed')
            run(str(RESURRECT / 'scripts/restore.sh'))
            wait_for(expected)
            assert len(log.read_text().splitlines()) == 2
            assert 'unavailable or has changed' in tm('capture-pane', '-p', '-t', 'probe:0.3')
            assert not (work / 'injected').exists()
            run(str(RESURRECT / 'scripts/restore.sh'))
            assert sessions() == expected and len(log.read_text().splitlines()) == 2
            print('Pi resurrect: same-directory sessions, stale ID and repeated restore OK')
        finally:
            stop()


if __name__ == '__main__':
    main()
