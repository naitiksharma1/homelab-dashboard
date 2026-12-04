# 🏠 homelab-dashboard

**A quiet, text-only dashboard for a headless home server, shown on the server's own screen.**

![The main board](docs/screenshots/main-board.png)

## 💡 Why I made this

My old laptop runs as a home server with no desktop. It runs headless AI tools: **Hermes agent** and **Ollama**. Its screen was just a blank terminal, so I could never see what was happening without SSH.

I wanted something that:

- 🖥️ shows useful information on that screen, at a glance;
- 🪶 uses very little memory and CPU, so it never gets in the way of the models;
- ⌨️ is controlled from the keyboard, with no mouse and no browser;
- 🐳 shows my Docker apps and lets me switch them on or off;
- 🧩 can be taken, changed, and reused by anyone, or handed to an AI agent.

This is that tool. Use it as it is, change it, or give the repo to an AI agent to adapt it to your setup. [See the agent notes](AGENTS.md).

## ✨ What it shows

- 🕒 **Clock, date and uptime**, in your time zone, in large digits
- 🌤️ **Weather and air quality** for your town (optional)
- 📊 **Bars** for CPU (with temperature 🌡️), RAM, and as many disks as you list 💾
- 🌐 **Network**: live download and upload, and the ping to the internet and your router
- 🐳 **Docker apps**: every container up or down, grouped by Compose project
- 🏘️ **Home devices**: which of your devices answer a ping (and your Tailscale devices, if installed)
- 🚀 **Speed test** (Cloudflare, about 20 seconds)
- 🔄 **Updates**: how many Ubuntu updates wait, and whether a restart is due
- ⏻ **Restart or shut down**, after a 15-second "Sure?" confirmation

| Key | Screen | Key | Screen |
|---|---|---|---|
| (start) | 🏠 Main board | `n` | 🌙 Night view (only the clock) |
| `s` | 🐳 Apps on and off | `w` | 📡 Network with one hour of graphs |
| `h` | 🏘️ Home devices | `t` | 🚀 Speed test |
| `u` | 🔄 Updates | `p` | ⏻ Power |
| `a` | ⌨️ Shortcuts | `b` / Esc | Back to the main board |
| `q` | Close | | |

![Apps on and off](docs/screenshots/apps-screen.png)

## 🪶 How light it is

Measured on the old laptop while the dashboard ran for about nine minutes on 2026-11-27:

| | Memory (RSS) | CPU |
|---|---|---|
| Dashboard program (`panel.py`) | about 35 MB | about 0.5 % of one core |
| Whole board (with tmux and its shell loop) | about 51 MB | about the same |

The program only uses Python's standard library, and the screen only redraws what changed. Your AI models keep the memory.

## 📋 Requirements

- 🐧 Linux with a text console (or any real terminal)
- 🧰 `tmux`
- 🐍 `python3` (3.8 or newer; tested with 3.14)
- 🔤 Optional: `setfont` (from `kbd`) for larger text
- 🐳 Optional: Docker, for the apps screens
- 🔗 Optional: Tailscale, for its device list
- 🔐 Optional: systemd and logind, for the power screen

Nothing else is installed. Missing optional parts switch their own feature off.

## 🚀 Install

```bash
git clone https://github.com/<your-user>/homelab-dashboard.git ~/homelab-dashboard
chmod +x ~/homelab-dashboard/board
mkdir -p ~/.local/bin && ln -sf ~/homelab-dashboard/board ~/.local/bin/board
```

Then:

1. ✏️ Edit the settings at the top of `panel.py`: your **disks**, **devices**, and optional **weather town**.
2. 🕐 Set `BOARD_TZ` in `board` to your time zone, for example `Europe/Berlin`. Leave it empty to use the computer's own zone.
3. 🧪 Check a screen without a display:
   ```bash
   python3 ~/homelab-dashboard/panel.py --once 120x33 help
   ```
4. ▶️ Start it on the machine's own keyboard (the text console, not SSH):
   ```bash
   board
   ```

## 🎛️ Everyday use

- ▶️ **Start:** `board` (on the console keyboard). It does not start by itself after a reboot.
- ⏹️ **Close:** press `q`.
- 🔁 **Reload** after you edit a file (works over SSH too): `board reload`
- 🗑️ **Remove:** `rm -r ~/homelab-dashboard ~/.local/bin/board`

## ⚙️ Settings

**In `board`:**

| Setting | Default | What it does |
|---|---|---|
| `FONT` | `Uni2-TerminusBold32x16` | Larger console text (needs `setfont`). `""` keeps the normal size |
| `BOARD_TZ` | empty | Your time zone. Empty means the computer's zone |
| `COLOURS` | Tokyo Night shades | Console colours. `""` keeps the normal ones |

**In `panel.py`** (all at the top of the file):

| Setting | Default | What it does |
|---|---|---|
| `DISKS` | SSD `/`, HDD `/data` | Each disk's name and the folder it is mounted at |
| `DEVICES` | three placeholder addresses | Home devices for `h`: a name and an address. Use `[]` for none |
| `PLACE`, `PLACE_AT` | `""`, `(0.0, 0.0)` | Your town and its latitude and longitude. Empty switches weather and air quality off |
| `NET_CARDS` | `wl`, `en`, `eth` | Network card name prefixes to count |
| `WARN_AT`, `BAD_AT` | 75, 90 | Bar colours (%) |
| `TEMP_WARN`, `TEMP_BAD` | 70, 85 | CPU temperature colours (°C) |
| `TAILSCALE` | `True` | Show the Tailscale device list |
| `SPEED_HOST`, `SPEED_SECONDS`, `SPEED_LINES` | Cloudflare, 8, 4 | Speed test settings |
| `SHOW_SECONDS`, `HOURS_24`, `NIGHT_SCALE` | `True`, `True`, 3 | Clock style and night-clock size |

Full details are in the [README settings tables](#-settings). After any change, run `board reload`.

## 🧪 Testing without a screen

Print any screen as text (`night`, `apps`, `net`, `home`, `speed`, `updates`, `power`, `help`):

```bash
python3 ~/homelab-dashboard/panel.py --once 120x33 apps
```

Add `TZ=Europe/Berlin` in front to see your local time.

**Power screen:** set `BOARD_POWER_TEST=1` before the start command. It only pretends and shows a "TEST" banner. `BOARD_POWER_TEST=fail` tests the refusal path.

**Test copy:** `BOARD_SOCKET=test board` runs a second copy on its own tmux socket, so it does not disturb the live board.

**Apps screen:** never press Enter with real containers running in a test. Use throwaway containers with a Compose label such as `homelab-test`, and remove them afterwards.

## 🔍 How it works

- 🧱 **`board`** is a Bash launcher. It sets the font and colours, then starts a `tmux` session named `board`. Inside it, `panel.py` runs in a loop, so a crash restarts it after two seconds.
- 🐍 **`panel.py`** is one Python program. It draws a small text canvas, reads keys without echo, and refreshes each reading (stats, pings, Docker, weather, updates, speed test) on its own timer in a background thread. The screen never waits for the network.
- 📖 **Where the data comes from:** `/proc` and `statvfs` for stats, kernel thermal sensors for temperatures, `/proc/net` for traffic and Wi-Fi, unprivileged ICMP for pings, the Docker Unix socket for apps, `tailscale status --json`, `apt list --upgradable` (no sudo), and `wttr.in` / Open-Meteo / `speed.cloudflare.com` for outside data.
- 🔐 **Power** asks logind first. If restart needs a password, the screen says so and does nothing.

## 🛡️ Safety notes

- 🐳 **Docker group = root.** Membership of the `docker` group lets the apps screen start and stop any container. Run this only on a machine you administer.
- ⏻ **The power screen can restart the machine.** Keep the console locked to people you trust.
- 🔑 **No secrets in the code.** Don't put passwords or tokens in the settings.
- 🌍 **Outside requests:** weather, air quality, and the speed test contact third-party services. Leave `PLACE` empty and skip the speed test to avoid them.

## 🩺 Troubleshooting

| Problem | Try this |
|---|---|
| `board needs a screen` | Start it on the console or a real terminal, not from a script |
| Text is tiny | Install `kbd` for `setfont`, or set `FONT=""` |
| Apps screen can't read apps | Add your user to the `docker` group and log in again: `sudo usermod -aG docker $USER` |
| Wrong time | Set `BOARD_TZ` in `board` |
| No weather line | Set `PLACE` and `PLACE_AT`, then `board reload` |
| Changes don't show | Run `board reload` |
| A device shows online with no ping | Some Windows firewalls drop ping. The dashboard also checks the ARP table |

## ⚠️ Limits

- 🐧 Linux only, with a text console or a terminal
- 🔄 Doesn't start itself after a reboot
- 📉 Network graphs live in memory and restart after a reload
- 🌫️ The air-quality figure is an estimate, not a sensor reading
- 🚀 The speed test measures what *this* computer gets, not the full line

## 🗂️ Project layout

```
homelab-dashboard/
├── board          Bash launcher: font, colours, tmux session, reload
├── panel.py       The dashboard: screens, keys, readings, settings
├── tmux.conf      tmux settings: no status bar, q closes
├── AGENTS.md      Notes for AI agents working on this repo
├── docs/
│   └── screenshots/   Images used in this README
├── LICENSE        MIT
└── .gitignore
```

## 🤝 Contributing

Pull requests are welcome. Please:

1. 🧱 Keep to the Python standard library and `tmux`, unless there's a strong reason.
2. 🧪 Check the syntax:
   ```bash
   bash -n board
   python3 -m py_compile panel.py
   python3 panel.py --once 120x33 help
   ```
3. 🧯 Test any change to the apps or power screens in test mode first.
4. 📝 Say what you changed and how you tested it.

## 👤 Author and licence

Made by **Naitik Sharma**. Released under the **MIT License**. See [LICENSE](LICENSE).

If this helps your homelab, a ⭐ on the repo is a nice thank-you.
