# AGENTS.md: notes for AI agents

This file is for AI coding agents (and people) who change this repository. It is short on purpose.

## What this project is

`homelab-dashboard` is a text dashboard for a headless Linux home server, shown on its own text console. It is two files of real code:

- `board`: a Bash launcher. It sets the console font and colours, starts a tmux session named `board` on its own socket, runs `panel.py` in a loop, and restores the console on exit. `board reload` re-reads `tmux.conf`, restarts `panel.py`, and re-applies the colours.
- `panel.py`: the whole program (about 1,875 lines, Python standard library only). Settings are at the top. Screens are drawn into a small canvas and sent to the terminal. Readings run in background threads on their own timers.

`tmux.conf` only turns the status bar off, sets black borders, and binds `q` to close.

## Hard rules

1. **Standard library only** in `panel.py`. No pip dependencies.
2. **Low memory and CPU.** The main cost is the Python process, which measured about 35 MB RSS and about 0.5 % of one core. Don't add threads or caches without a reason. Keep redraws minimal.
3. **No sudo.** Every feature must work as an ordinary user. The power screen asks logind; it never runs `sudo`.
4. **No secrets or personal data** in code, comments, settings defaults, or screenshots. Device addresses and locations must stay as placeholders.
5. **Keys:** `a` shortcuts, `b` main board, `n` night, `s` apps on and off, `w` network, `h` home devices, `t` speed test, `u` updates, `p` power, `q` close. Keep the shortcuts screen in sync with any change.
6. **Ctrl-C and Ctrl-Z are ignored** on purpose. Don't re-enable them.

## Layout

| Part | Where | Notes |
|---|---|---|
| Settings | top of `panel.py`, `board` header | Document any new setting in the README tables |
| Readings | `panel.py` functions such as `read_devices`, `read_tailscale`, `read_updates`, `read_weather` | Each reading has its own interval constant |
| Screens | `compose_*` functions in `panel.py` | The main board is `compose`; `draw` puts a frame on the screen |
| Keys | `read_keys` and the key handling in `main` | Keep the key list and `compose_help` in step |
| Tests | none automated | Use `--once` and the test modes below |

## How to check a change

```bash
bash -n board
python3 -m py_compile panel.py
python3 panel.py --once 120x33 help     # and each screen: night apps net home speed updates power
```

Run `--once` with `TZ=Europe/Berlin` to check the clock. Then test a real start in a separate tmux socket:

```bash
BOARD_SOCKET=test ./board
```

Use `tmux -L test capture-pane -p` to read what the screen shows.

## Testing rules (learned the hard way)

- **Apps screen:** a test that presses Enter must first create throwaway containers with the label `com.docker.compose.project=homelab-test`. Before each Enter, check that the highlighted line says `homelab-test`. Otherwise stop. A failed test once started a real application for ten seconds because this check was missing.
- **Power screen:** only test with `BOARD_POWER_TEST=1` (or `=fail`). It shows a "TEST" banner and replaces the real command. Before any Enter or `y`, check that the banner is on screen. Never send Enter or `y` on a live board.
- **Screen-only keys** (`a b n s w h t u p`) are safe to send during tests.

## Style

- Comments only where the code needs explaining. Keep them short.
- Follow the existing naming and layout in `panel.py`.
- Keep the README in step with the behaviour. It is written for people, so avoid internal notes.

## Before you finish a change

- Update `README.md` (settings, keys, or screens that changed).
- Update the screenshots in `docs/screenshots/` only if the look changed, and check them for personal details first.
- Don't commit `speedtests.txt` or `__pycache__/` (both are in `.gitignore`).
