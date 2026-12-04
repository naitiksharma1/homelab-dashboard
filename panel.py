#!/usr/bin/env python3
# panel.py - draws the board on this computer's own screen and listens to its keys.
# Screens: main board (b), night view (n), apps on and off (s), network (w), home devices (h),
# speed test (t), updates (u), power (p), shortcuts (a).
# Python standard library only. Started by ~/board/board. See ~/board/README.md.

import calendar
import http.client
import json
import math
import os
import re
import select
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

try:
    import fcntl
    import termios
except ImportError:
    fcntl = termios = None

# ---------------------------------------------------------------- settings
SHOW_SECONDS = True                          # False: hours and minutes only
HOURS_24 = True                              # False: 12-hour clock with AM/PM
NIGHT_SCALE = 3                              # night view (key n): how many times larger the clock is
NIGHT_SECONDS = False                        # night view: True shows the seconds too (smaller clock)
DISKS = [("SSD", "/"), ("HDD", "/data")]     # name on the board, a folder on that disk
WARN_AT, BAD_AT = 75, 90                     # a bar turns amber, then red, at these percentages
TEMP_WARN, TEMP_BAD = 70, 85                 # same for the CPU temperature, in degrees C
PING_HOST = "1.1.1.1"                        # the internet ping goes to this public address
PING_WARN, PING_BAD = 100, 250               # that ping turns amber, then red, above these (ms)
ROUTER_WARN, ROUTER_BAD = 30, 100            # same for the ping to the router
NET_CARDS = ("wl", "en", "eth")              # network cards counted for the speed, by name prefix
STATS_EVERY, DISKS_EVERY, PING_EVERY, APPS_EVERY = 2, 30, 5, 10    # seconds between readings
DOCKER_SOCKET = "/var/run/docker.sock"
PLACE = ""                                   # your town, for example "Berlin"; "" switches the weather line off
PLACE_AT = (0.0, 0.0)                        # its latitude and longitude, for the air quality (set both with PLACE)
OUTSIDE_EVERY = 1800                         # seconds between looks at the weather and the air
DEVICES = [("Router", "192.168.1.1"),        # home devices screen (key h): a name, and its address at home.
           ("My PC", "192.168.1.50"),        # placeholder addresses: replace them with your own, or use []
           ("Server", "192.168.1.10")]
TAILSCALE = True                             # that screen also lists the devices in the Tailscale network
DEVICES_EVERY, TAILSCALE_EVERY = 30, 120     # seconds between looks at them
UPDATES_EVERY = 1800                         # seconds between looks at the waiting updates (key u)
SPEED_HOST = "speed.cloudflare.com"          # the speed test (key t) uses Cloudflare's free test servers
SPEED_SECONDS = 8                            # how long it measures the download, and then the upload
SPEED_LINES = 4                              # connections it uses at the same time
SPEED_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "speedtests.txt")    # its past results
CONFIRM_SECONDS = 15                         # power screen (key p): how long it waits for Y
POWER_TEST = os.environ.get("BOARD_POWER_TEST", "")    # tests only: pretend, so that nothing really restarts

# Marks. Each has to exist in the console font named in "board".
DOT = "\u25cf"                               # in front of each app
BOX = "\u256d\u256e\u2570\u256f\u2500\u2502"    # box corners (top left, top right, bottom left, bottom right) and lines
DEG = "\u00b0"                               # degree sign
SEP = "\u00b7"                               # between the name and the uptime
LINE = "\u2500"                              # rules and the empty part of a bar
DOWN, UP = "\u2193", "\u2191"                # download and upload, and the arrow keys
DOTS = "\u2026"                              # after "starting" and "stopping"
SHADES = "\u2591\u2592"                      # the top of a graph column: a little, or more than half

# Colours: 1 red, 2 green, 3 amber, 4 blue, 5 purple, 6 the night clock, 7 white.
# The exact shades are set in "board" (COLOURS).
CLOCK = 2                                    # clock digits
NIGHT_CLOCK = 6                              # clock digits in the night view (shade 6 in "board")
OK, WARN, BAD = 2, 3, 1                      # bars, marks and numbers
PICK = 4                                     # the stripe under the chosen app
TEXT, BRIGHT, DIM, HEAD = 37, 97, 90, 94     # text: normal, strong, faint, headings

KEYS = (("B", "main board"),
        ("N", "night view: only the clock, the date and the weather"),
        ("S", "apps: switch them on and off"),
        ("W", "network: Wi-Fi, ping and speed, with the last hour"),
        ("H", "home devices: which ones are online"),
        ("T", "speed test of the internet line"),
        ("U", "updates that are waiting, and whether a restart is due"),
        ("P", "power: restart or shut down"),
        ("A", "this list"),
        ("Q", "close the board"))

GB = 1024.0 ** 3
DIGITS = {
    "0": ("#####", "#   #", "#   #", "#   #", "#####"),
    "1": ("    #", "    #", "    #", "    #", "    #"),
    "2": ("#####", "    #", "#####", "#    ", "#####"),
    "3": ("#####", "    #", "#####", "    #", "#####"),
    "4": ("#   #", "#   #", "#####", "    #", "    #"),
    "5": ("#####", "#    ", "#####", "    #", "#####"),
    "6": ("#####", "#    ", "#####", "#   #", "#####"),
    "7": ("#####", "    #", "    #", "    #", "    #"),
    "8": ("#####", "#   #", "#####", "#   #", "#####"),
    "9": ("#####", "#   #", "#####", "    #", "#####"),
    ":": ("     ", "  #  ", "     ", "  #  ", "     "),
    " ": ("     ", "     ", "     ", "     ", "     "),
}


class Canvas:
    """A grid of characters with colours, turned into terminal text row by row."""

    def __init__(self, w, h):
        self.w, self.h = w, h
        self.ch = [[" "] * w for _ in range(h)]
        self.at = [[(None, None)] * w for _ in range(h)]

    def put(self, x, y, text, fg=None, bg=None):
        if 0 <= y < self.h:
            for i, c in enumerate(text):
                if 0 <= x + i < self.w:
                    self.ch[y][x + i] = c
                    self.at[y][x + i] = (fg, bg)

    def row(self, y):
        ch, at = self.ch[y], self.at[y]
        end = self.w
        while end and ch[end - 1] == " " and at[end - 1][1] is None:
            end -= 1
        out, cur = [], (None, None)
        for x in range(end):
            if at[x] != cur:
                cur = at[x]
                out.append("\x1b[0" + "".join(";%d" % c for c in cur if c is not None) + "m")
            out.append(ch[x])
        return "".join(out)


class Every(threading.Thread):
    """Runs fn every few seconds in the background and keeps its latest answer."""

    def __init__(self, seconds, fn):
        super().__init__(daemon=True)
        self.seconds, self.fn = seconds, fn
        self.value, self.error, self.done, self.at = None, None, False, None
        self.wake = threading.Event()

    def poll(self):
        try:
            self.value, self.error, self.at = self.fn(), None, time.time()
        except Exception as e:
            self.error = str(e) or e.__class__.__name__
        self.done = True

    def run(self):
        while True:
            self.poll()
            self.wake.wait(self.seconds if self.error is None else min(self.seconds, 300))
            self.wake.clear()

    def soon(self):
        """Ask again now, not at the next turn."""
        self.wake.set()


class History:
    """A reading summed up minute by minute, kept for the last hour."""

    def __init__(self, minutes=60):
        self.minutes, self.slots, self.lock = minutes, {}, threading.Lock()

    def add(self, value):
        minute = int(time.time() // 60)
        with self.lock:
            slot = self.slots.setdefault(minute, [0.0, 0, 0.0, 0])      # sum, readings, highest, lost
            if value is None:
                slot[3] += 1
            else:
                slot[0] += value
                slot[1] += 1
                slot[2] = max(slot[2], value)
            for old in [m for m in self.slots if m <= minute - self.minutes]:
                del self.slots[old]

    def columns(self, width):
        """For each of the last `width` minutes: None, or (average, highest, lost, all)."""
        minute = int(time.time() // 60)
        with self.lock:
            out = []
            for m in range(minute - width + 1, minute + 1):
                s = self.slots.get(m)
                out.append(None if s is None else (s[0] / s[1] if s[1] else None, s[2], s[3], s[1] + s[3]))
            return out

    def summary(self):
        """(average, highest, percent lost) over everything kept, or None when empty."""
        with self.lock:
            slots = list(self.slots.values())
        good, lost = sum(s[1] for s in slots), sum(s[3] for s in slots)
        if good + lost == 0:
            return None
        return (sum(s[0] for s in slots) / good if good else None,
                max(s[2] for s in slots), 100.0 * lost / (good + lost))


def noted(value, history):
    history.add(value)
    return value


# ---------------------------------------------------------------- readings
def ping_command(host, timeout):
    try:
        out = subprocess.run(["ping", "-n", "-c", "1", "-W", str(int(timeout)), host],
                             capture_output=True, text=True, timeout=timeout + 2).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"time[=<]([0-9.]+) ?ms", out)
    return float(m.group(1)) if m else None


def ping_once(host=PING_HOST, timeout=2.0):
    """Delay to host and back in milliseconds, or None when no answer comes."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP)
    except OSError:
        return ping_command(host, timeout)
    try:
        s.settimeout(timeout)
        packet = struct.pack("!BBHHH", 8, 0, 0, 0, int(time.time() * 1000) & 0xFFFF) + b"board"
        t0 = time.monotonic()
        s.sendto(packet, (host, 0))
        while True:
            data = s.recv(256)
            if len(data) >= 8 and data[0] == 0 and data[6:8] == packet[6:8]:
                return (time.monotonic() - t0) * 1000.0
            if time.monotonic() - t0 > timeout:
                return None
    except OSError:
        return None
    finally:
        s.close()


def default_route():
    """(network card, router address) of the way out to the internet, or (None, None)."""
    best = None
    try:
        with open("/proc/net/route") as f:
            for line in f.readlines()[1:]:
                p = line.split()
                if len(p) > 6 and p[1] == "00000000" and int(p[3], 16) & 2:
                    if best is None or int(p[6]) < best[0]:
                        best = (int(p[6]), p[0], socket.inet_ntoa(struct.pack("<L", int(p[2], 16))))
    except (OSError, ValueError):
        pass
    return (best[1], best[2]) if best else (None, None)


def ping_router(history):
    router = default_route()[1]
    if not router:
        history.add(None)
        raise OSError("no router")
    return noted(ping_once(router), history)


def card_ioctl(request, packed):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        return fcntl.ioctl(s.fileno(), request, packed)
    finally:
        s.close()


def card_address(name):
    """The IPv4 address of a network card, or None."""
    try:
        return socket.inet_ntoa(card_ioctl(0x8915, struct.pack("256s", name.encode()[:15]))[20:24])
    except (OSError, AttributeError):
        return None


def wifi_rate(name):
    """The link speed of a Wi-Fi card in Mbit/s, or None."""
    try:
        bits = struct.unpack("i", card_ioctl(0x8B21, struct.pack("16s16x", name.encode()[:15]))[16:20])[0]
        return bits / 1e6 if bits > 0 else None
    except (OSError, AttributeError):
        return None


def wifi_cards():
    """(card, quality 0 to 100, signal in dBm) for every connected Wi-Fi card."""
    out = []
    with open("/proc/net/wireless") as f:
        for line in f.readlines()[2:]:
            name, _, rest = line.partition(":")
            p = rest.split()
            if len(p) >= 3:
                out.append((name.strip(), min(100.0, float(p[1].rstrip(".")) * 100 / 70), float(p[2].rstrip("."))))
    return out


class DockerSocket(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(self.timeout)
        s.connect(self.path)
        self.sock = s


def docker(method, path, timeout=4):
    """One request to Docker. Gives back its answer; raises OSError with Docker's own words."""
    conn = DockerSocket(DOCKER_SOCKET, timeout)
    try:
        conn.request(method, path)
        answer = conn.getresponse()
        body = answer.read().decode("utf-8", "replace")
    finally:
        conn.close()
    if answer.status >= 400:
        try:
            message = json.loads(body).get("message", "")
        except ValueError:
            message = ""
        raise OSError(message or "Docker answered %d" % answer.status)
    return body


class App:
    """One app: its name, state (up, part or down), a few words, and its containers."""

    def __init__(self, name, state, words, parts):
        self.name, self.state, self.words, self.parts = name, state, words, parts


def read_apps():
    """Every app, running ones first."""
    groups = {}
    for c in json.loads(docker("GET", "/containers/json?all=1")):
        labels = c.get("Labels") or {}
        name = ((c.get("Names") or ["?"])[0]).lstrip("/")
        needs = [n.split(":")[0] for n in labels.get("com.docker.compose.depends_on", "").split(",") if n.strip()]
        groups.setdefault(labels.get("com.docker.compose.project") or name, []).append({
            "id": c.get("Id", ""), "service": labels.get("com.docker.compose.service") or name,
            "needs": needs, "state": c.get("State", ""), "status": c.get("Status", "")})
    apps = []
    for name, parts in groups.items():
        running = [p for p in parts if p["state"] == "running"]
        odd = [p for p in parts if p["state"] in ("restarting", "paused")]
        if odd:
            state, words = "part", odd[0]["state"]
        elif running and len(running) == len(parts):
            if any("unhealthy" in p["status"] for p in running):
                state, words = "part", "unhealthy"
            else:
                state, words = "up", re.sub(r"\s*\(.*\)$", "", running[0]["status"]).lower()
        elif running:
            state, words = "part", "%d of %d up" % (len(running), len(parts))
        else:
            state, words = "down", "down"
        apps.append(App(name, state, words, parts))
    order = {"up": 0, "part": 1, "down": 2}
    apps.sort(key=lambda a: (order[a.state], a.name.lower()))
    return apps


def start_order(parts):
    """The containers of an app in the order to start them: what others need comes first."""
    names = {p["service"] for p in parts}
    done, order, left = set(), [], list(parts)
    while left:
        ready = [p for p in left if all(n in done or n not in names for n in p["needs"])] or left[:1]
        for p in ready:
            order.append(p)
            done.add(p["service"])
            left.remove(p)
    return order


def switch_app(app, on):
    """Starts every container of an app, or stops them (30 seconds each to finish cleanly)."""
    parts = start_order(app.parts)
    if on:
        for p in parts:
            if p["state"] != "running":
                docker("POST", "/containers/%s/start" % p["id"], 60)
    else:
        for p in reversed(parts):
            if p["state"] in ("running", "restarting", "paused"):
                docker("POST", "/containers/%s/stop?t=30" % p["id"], 90)


# Weather codes used by Open-Meteo, in words.
WMO = {0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Fog",
       51: "Drizzle", 53: "Drizzle", 55: "Drizzle", 56: "Freezing drizzle", 57: "Freezing drizzle",
       61: "Rain", 63: "Rain", 65: "Heavy rain", 66: "Freezing rain", 67: "Freezing rain",
       71: "Snow", 73: "Snow", 75: "Heavy snow", 77: "Snow", 80: "Showers", 81: "Showers",
       82: "Heavy showers", 85: "Snow showers", 86: "Snow showers",
       95: "Thunderstorm", 96: "Thunderstorm", 99: "Thunderstorm"}

# India's air quality index (CPCB): dust level in micrograms per cubic metre, then the index.
PM25_STEPS = ((0, 30, 0, 50), (30, 60, 50, 100), (60, 90, 100, 200),
              (90, 120, 200, 300), (120, 250, 300, 400), (250, 380, 400, 500))
PM10_STEPS = ((0, 50, 0, 50), (50, 100, 50, 100), (100, 250, 100, 200),
              (250, 350, 200, 300), (350, 430, 300, 400), (430, 510, 400, 500))
AIR_WORDS = ((50, "Good", OK), (100, "Satisfactory", OK), (200, "Moderate", WARN),
             (300, "Poor", WARN), (400, "Very poor", BAD), (10 ** 6, "Severe", BAD))


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "curl/8.5 ai-lab-board"})
    with urllib.request.urlopen(request, timeout=12) as answer:
        return answer.read(200000).decode("utf-8", "replace")


def read_weather():
    """(degrees C, a few words). wttr.in first; Open-Meteo when that gives nothing usable."""
    try:
        text = fetch("https://wttr.in/%s?m&format=%s" % (urllib.parse.quote(PLACE), urllib.parse.quote("%C|%t", safe="")))
        words, temp = text.strip().split("|")
        return int(re.search(r"-?\d+", temp).group()), words.strip()[:28]
    except Exception:
        pass
    now = json.loads(fetch("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s"
                           "&current=temperature_2m,weather_code" % PLACE_AT))["current"]
    return int(round(now["temperature_2m"])), WMO.get(now["weather_code"], "")


def india_index(value, steps):
    for low, high, index_low, index_high in steps:
        if value <= high:
            return index_low + (value - low) * (index_high - index_low) / (high - low)
    return 500.0


def read_air():
    """India-scale air quality index, estimated from Open-Meteo's modelled dust levels:
    the average of the last 24 hours, as the official index uses."""
    hourly = json.loads(fetch("https://air-quality-api.open-meteo.com/v1/air-quality?latitude=%s&longitude=%s"
                              "&hourly=pm2_5,pm10&past_hours=24&forecast_hours=1" % PLACE_AT))["hourly"]
    parts = []
    for key, steps in (("pm2_5", PM25_STEPS), ("pm10", PM10_STEPS)):
        values = [v for v in hourly.get(key) or [] if v is not None][-24:]
        if values:
            parts.append(india_index(sum(values) / len(values), steps))
    if not parts:
        raise ValueError("no air quality numbers")
    return int(round(max(parts)))


class Device:
    """One device at home (key h): its name and address, whether it answers, and when it last did."""

    def __init__(self, name, address):
        self.name, self.address = name, address
        self.state, self.ms, self.seen, self.reply = None, None, None, None


def answering(card):
    """Addresses on the home network that the kernel reached a moment ago (its neighbour table).
    A device that ignores ping still shows up here."""
    found = set()
    try:
        with open("/proc/net/arp") as f:
            for line in f.readlines()[1:]:
                p = line.split()
                if len(p) >= 6 and int(p[2], 16) & 2 and p[3] != "00:00:00:00:00:00" and card in (None, p[5]):
                    found.add(p[0])
    except (OSError, ValueError):
        pass
    return found


def read_devices(devices):
    """Pings every home device at the same moment. Online means: it answered the ping, or it
    ignores ping but the network card just heard from it."""
    def ask(d):
        d.reply = ping_once(d.address, 1.0)

    threads = [threading.Thread(target=ask, args=(d,), daemon=True) for d in devices]
    for t in threads:
        t.start()
    for t in threads:
        t.join(4)
    found, now = answering(default_route()[0]), time.time()
    for d in devices:
        d.ms = d.reply
        if d.ms is not None or d.address in found:
            d.state, d.seen = "on", now
        else:
            d.state = "off"
    return devices


def stamp(text):
    """Seconds since 1970 for a time written like 2026-11-16T02:59:53.1Z, or None."""
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)", text or "")
    if not m or int(m.group(1)) < 1971:
        return None
    return calendar.timegm(tuple(int(x) for x in m.groups()))


def read_tailscale():
    """Every device in the Tailscale network, this computer first, each as
    (name, system, address, online, last seen, this computer). None: Tailscale is switched off here."""
    out = subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=10)
    try:
        data = json.loads(out.stdout)
    except ValueError:
        raise OSError((out.stderr.strip().splitlines() or ["tailscale gave no answer"])[-1])
    if data.get("BackendState") != "Running":
        return None
    rows = []
    for p, me in [(data.get("Self") or {}, True)] + [(p, False) for p in (data.get("Peer") or {}).values()]:
        name = (p.get("DNSName") or "").split(".")[0] or p.get("HostName") or "?"
        address = next((a for a in p.get("TailscaleIPs") or [] if "." in a), "")
        online = bool(p.get("Online"))
        rows.append((name, p.get("OS") or "", address, online, None if online else stamp(p.get("LastSeen")), me))
    rows.sort(key=lambda x: (not x[5], not x[3], -(x[4] or 0), x[0]))
    return rows


class Updates:
    """What the look at the updates found (key u)."""

    def __init__(self):
        self.packages = []                   # each: (name, installed version, new version, security update)
        self.checked = self.restart = None   # when the list was last fetched; since when a restart is due
        self.why, self.auto = [], None       # what the restart is for; do security updates install by themselves


def changed_at(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


def short_kernel(name):
    """7.0.0-44-generic becomes 7.0.0-44."""
    return re.sub(r"-[a-z].*$", "", name)


def read_updates():
    """The Ubuntu updates that are waiting, and whether a restart is due. It only looks: installing needs sudo."""
    out = subprocess.run(["apt", "list", "--upgradable"], capture_output=True, text=True, timeout=120,
                         env=dict(os.environ, LC_ALL="C"))
    if out.returncode != 0:
        raise OSError((out.stderr.strip().splitlines() or ["apt gave no list"])[-1])
    u = Updates()
    for line in out.stdout.splitlines():
        m = re.match(r"^(\S+?)/(\S+) (\S+) \S+ \[upgradable from: (\S+)\]", line)
        if m:
            u.packages.append((m.group(1), m.group(4), m.group(3), "-security" in m.group(2)))
    u.packages.sort(key=lambda p: (not p[3], p[0]))
    u.checked = changed_at("/var/lib/apt/periodic/update-success-stamp") or changed_at("/var/cache/apt/pkgcache.bin")
    u.restart = changed_at("/var/run/reboot-required")
    if u.restart:
        try:
            with open("/var/run/reboot-required.pkgs") as f:
                names = list(dict.fromkeys(line.strip() for line in f if line.strip()))
        except OSError:
            names = []
        kernels = [n[len("linux-image-"):] for n in names if n.startswith("linux-image-")]
        if kernels:
            newest = max(kernels, key=lambda k: [int(x) for x in re.findall(r"\d+", k)])
            u.why.append("new kernel %s (running: %s)" % (short_kernel(newest), short_kernel(os.uname().release)))
        u.why += [n for n in names if not n.startswith("linux-")]
    try:
        with open("/etc/apt/apt.conf.d/20auto-upgrades") as f:
            u.auto = bool(re.search(r'Unattended-Upgrade\s+"1"', f.read()))
    except OSError:
        pass
    return u


# Power screen (key p): what, its name on the screen, logind's question, systemctl's word.
POWER = (("restart", "Restart", "CanReboot", "reboot"),
         ("off", "Shut down", "CanPowerOff", "poweroff"))


def read_rights():
    """May this login restart and shut down the computer without a password?
    logind's answer for each: yes, challenge (a password would be asked) or no."""
    if POWER_TEST:
        return {what: "yes" for what, _, _, _ in POWER}
    rights = {}
    for what, _, question, _ in POWER:
        out = subprocess.run(["busctl", "call", "org.freedesktop.login1", "/org/freedesktop/login1",
                              "org.freedesktop.login1.Manager", question], capture_output=True, text=True, timeout=8)
        m = re.search(r'"(\w+)"', out.stdout)
        rights[what] = m.group(1) if m else None
    return rights


def do_power(what):
    """Restarts or shuts down the computer. Raises OSError with the system's own words when it refuses."""
    verb = {name: v for name, _, _, v in POWER}[what]
    command = ["systemctl", "--no-ask-password", verb]
    if POWER_TEST:
        command = ["sh", "-c", "sleep 2; echo 'test: would run systemctl %s' >&2; exit %d"
                   % (verb, 1 if POWER_TEST == "fail" else 0)]
    out = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    words = (out.stderr.strip().splitlines() or [""])[-1]
    if out.returncode != 0:
        raise OSError(words or "the system refused")
    return words


def waiting(sock):
    """Bytes handed to a connection that have not arrived at the other end yet."""
    try:
        return struct.unpack("i", fcntl.ioctl(sock.fileno(), termios.TIOCOUTQ, b"\0\0\0\0"))[0]
    except (AttributeError, OSError, ValueError):
        return 0


class SpeedTest:
    """The speed test (key t): the delay to the test server, then the download, then the upload.
    Like the well-known test pages it uses a few connections at once. One test at a time."""

    AGENT = "ai-lab-board/1 (speed test)"                     # the server refuses Python's own name
    WARM = 1.5                                               # seconds left out while the connections get going
    PULL = PUSH = 25 * 1000 * 1000                           # bytes asked for, and sent, in one request (it refuses 100 MB)

    def __init__(self, path):
        self.path = path
        self.running, self.phase, self.live, self.began = False, "", None, 0.0
        self.part, self.error = {}, ""
        self.results = []        # each: (when, delay in ms, download and upload in bits a second, bytes used, place)
        try:
            with open(path) as f:
                for line in f:
                    p = line.split()
                    try:
                        self.results.append(tuple(float(v) for v in p[:5]) + (p[5] if len(p) > 5 else "",))
                    except ValueError:
                        pass
        except OSError:
            pass
        self.results = [x for x in self.results if len(x) == 6][-30:]

    def length(self):
        """About how many seconds a whole test takes."""
        return 2 * (self.WARM + SPEED_SECONDS) + 2.0

    def start(self):
        if not self.running:
            self.running, self.phase, self.live, self.began = True, "ping", None, time.monotonic()
            self.part, self.error = {}, ""
            threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        try:
            place, delay = self.look()
            self.part["delay"] = delay
            self.phase = "download"
            down, used = self.measure(self.pull)
            self.part["down"] = down
            self.phase, self.live = "upload", None
            up, more = self.measure(self.push)
            result = (time.time(), delay, down, up, float(used + more), place)
            self.results = (self.results + [result])[-30:]
            try:
                with open(self.path, "a") as f:
                    f.write("%d %.1f %.0f %.0f %.0f %s\n" % result)
            except OSError:
                pass
        except Exception as e:
            if isinstance(e, socket.gaierror):
                self.error = "the test server was not found. Is the internet down?"
            elif isinstance(e, TimeoutError):
                self.error = "the test server did not answer in time"
            else:
                self.error = str(e) or e.__class__.__name__
        self.running, self.phase, self.live = False, "", None

    def look(self):
        """(which Cloudflare site answers, the delay to it in ms: the quickest of five tries)."""
        conn = http.client.HTTPSConnection(SPEED_HOST, timeout=8)
        try:
            conn.request("GET", "/cdn-cgi/trace", headers={"User-Agent": self.AGENT})
            address = conn.sock.getpeername()[0]
            answer = conn.getresponse()
            text = answer.read(4000).decode("utf-8", "replace")
            if answer.status != 200:
                raise OSError("the test server answered %d" % answer.status)
        finally:
            conn.close()
        place = re.search(r"^colo=(\w+)", text, re.M)
        times = []
        for _ in range(5):
            t0 = time.monotonic()
            s = socket.create_connection((address, 443), timeout=4)
            times.append((time.monotonic() - t0) * 1000.0)
            s.close()
        return (place.group(1) if place else ""), min(times)

    def measure(self, work):
        """Runs `work` on a few connections at once. Gives back (bits a second, bytes used)."""
        moved, socks, errors, stop = [0] * SPEED_LINES, [None] * SPEED_LINES, [], threading.Event()
        threads = [threading.Thread(target=work, args=(i, moved, socks, errors, stop), daemon=True)
                   for i in range(SPEED_LINES)]
        for t in threads:
            t.start()
        t0 = time.monotonic()
        marks, warm = [(t0, 0)], None
        while True:
            time.sleep(0.25)
            now = time.monotonic()
            total = sum(moved) - sum(waiting(s) for s in socks)
            marks.append((now, total))
            back = next((m for m in reversed(marks) if now - m[0] >= 1.0), marks[0])
            self.live = max(0.0, (total - back[1]) * 8 / (now - back[0]))
            if warm is None and now - t0 >= self.WARM:
                warm = (now, total)
            if now - t0 >= self.WARM + SPEED_SECONDS or len(errors) >= SPEED_LINES:
                break
        stop.set()
        used = sum(moved)
        for t in threads:
            t.join(3)
        if warm is None or total <= warm[1]:
            raise OSError(errors[0] if errors else "nothing came through")
        return (total - warm[1]) * 8 / (now - warm[0]), used

    def pull(self, i, moved, socks, errors, stop):
        try:
            conn = http.client.HTTPSConnection(SPEED_HOST, timeout=8)
            try:
                while not stop.is_set():                 # one request after another on the same connection
                    conn.request("GET", "/__down?bytes=%d" % self.PULL, headers={"User-Agent": self.AGENT})
                    answer = conn.getresponse()
                    if answer.status != 200:
                        raise OSError("the test server answered %d" % answer.status)
                    while not stop.is_set():
                        data = answer.read1(65536)
                        if not data:
                            break
                        moved[i] += len(data)
            finally:
                conn.close()
        except Exception as e:
            if not stop.is_set():
                errors.append(str(e) or e.__class__.__name__)

    def push(self, i, moved, socks, errors, stop):
        block = os.urandom(65536)
        try:
            conn = http.client.HTTPSConnection(SPEED_HOST, timeout=8)
            try:
                while not stop.is_set():
                    conn.putrequest("POST", "/__up")
                    conn.putheader("User-Agent", self.AGENT)
                    conn.putheader("Content-Type", "application/octet-stream")
                    conn.putheader("Content-Length", str(self.PUSH))
                    conn.endheaders()
                    socks[i] = conn.sock
                    sent = 0
                    while sent < self.PUSH and not stop.is_set():
                        part = block[:min(len(block), self.PUSH - sent)]
                        conn.send(part)
                        sent += len(part)
                        moved[i] += len(part)
                    if sent >= self.PUSH:
                        answer = conn.getresponse()
                        answer.read()
                        if answer.status != 200:
                            raise OSError("the test server answered %d" % answer.status)
            finally:
                socks[i] = None
                conn.close()
        except Exception as e:
            if not stop.is_set():
                errors.append(str(e) or e.__class__.__name__)


class Stats:
    def __init__(self):
        self.cpu = self.temp = self.mem = self.rx = self.tx = None
        self.rx_total = self.tx_total = None
        self.disks = [(name, None, None, None) for name, _ in DISKS]
        self.wifi, self.card, self.router = [], None, None
        self.address = self.tailscale = self.link_rate = None
        self.down, self.up = History(), History()
        self._cpu = self._net = self._zone = None
        self._disks_at = self._link_at = 0.0

    def read(self):
        for fn in (self._read_cpu, self._read_temp, self._read_mem, self._read_net, self._read_disks, self._read_link):
            try:
                fn()
            except (OSError, ValueError, IndexError):
                pass

    def _read_cpu(self):
        with open("/proc/stat") as f:
            v = [int(x) for x in f.readline().split()[1:9]]
        total, idle = sum(v), v[3] + v[4]
        if self._cpu and total > self._cpu[0]:
            busy = (total - self._cpu[0]) - (idle - self._cpu[1])
            self.cpu = max(0.0, min(100.0, 100.0 * busy / (total - self._cpu[0])))
        self._cpu = (total, idle)

    def _read_temp(self):
        if self._zone is None:
            self._zone = ""
            for z in sorted(os.listdir("/sys/class/thermal")):
                try:
                    with open("/sys/class/thermal/%s/type" % z) as f:
                        if f.read().strip() == "x86_pkg_temp":
                            self._zone = "/sys/class/thermal/%s/temp" % z
                            break
                except OSError:
                    pass
        if self._zone:
            with open(self._zone) as f:
                self.temp = int(f.read()) / 1000.0

    def _read_mem(self):
        info = {}
        with open("/proc/meminfo") as f:
            for line in f:
                key, _, rest = line.partition(":")
                info[key] = int(rest.split()[0]) * 1024
        self.mem = (info["MemTotal"] - info["MemAvailable"], info["MemTotal"])

    def _read_net(self):
        rx = tx = 0
        with open("/proc/net/dev") as f:
            for line in f.readlines()[2:]:
                name, _, rest = line.partition(":")
                if name.strip().startswith(NET_CARDS):
                    p = rest.split()
                    rx += int(p[0])
                    tx += int(p[8])
        self.rx_total, self.tx_total = rx, tx
        now = time.monotonic()
        if self._net and now > self._net[0]:
            dt = now - self._net[0]
            self.rx = max(0.0, (rx - self._net[1]) / dt)
            self.tx = max(0.0, (tx - self._net[2]) / dt)
            self.down.add(self.rx)
            self.up.add(self.tx)
        self._net = (now, rx, tx)

    def _read_disks(self):
        if self.disks[0][1] is not None and time.monotonic() - self._disks_at < DISKS_EVERY:
            return
        self._disks_at = time.monotonic()
        out = []
        for name, path in DISKS:
            try:
                if path != "/" and not os.path.ismount(path):
                    raise OSError("not mounted")
                s = os.statvfs(path)
                used = (s.f_blocks - s.f_bfree) * s.f_frsize
                usable = used + s.f_bavail * s.f_frsize
                out.append((name, used, s.f_blocks * s.f_frsize, 100.0 * used / usable if usable else 0.0))
            except OSError:
                out.append((name, None, None, None))
        self.disks = out

    def _read_link(self):
        try:
            self.wifi = wifi_cards()
        except (OSError, ValueError):
            self.wifi = []
        if self.card is None or time.monotonic() - self._link_at >= 30:
            self._link_at = time.monotonic()
            self.card, self.router = default_route()
            self.address = card_address(self.card) if self.card else None
            self.tailscale = card_address("tailscale0")
            self.link_rate = wifi_rate(self.card) if self.card else None


class Readers:
    """Everything that is measured, in one place."""

    def __init__(self):
        self.st = Stats()
        self.ping_history, self.router_history = History(), History()
        self.ping = Every(PING_EVERY, lambda: noted(ping_once(PING_HOST), self.ping_history))
        self.router = Every(PING_EVERY, lambda: ping_router(self.router_history))
        self.apps = Every(APPS_EVERY, read_apps)
        self.weather = Every(OUTSIDE_EVERY, read_weather) if PLACE else None
        self.air = Every(OUTSIDE_EVERY, read_air) if PLACE else None
        self.devices = [Device(name, address) for name, address in DEVICES]
        self.home = Every(DEVICES_EVERY, lambda: read_devices(self.devices)) if self.devices else None
        self.tail = Every(TAILSCALE_EVERY, read_tailscale) if TAILSCALE else None
        self.updates = Every(UPDATES_EVERY, read_updates)
        self.rights = Every(300, read_rights)
        self.speed = SpeedTest(SPEED_FILE)
        self.all = [x for x in (self.ping, self.router, self.apps, self.weather, self.air,
                                self.home, self.tail, self.updates, self.rights) if x is not None]


class Ui:
    """What the keyboard has chosen: the screen, the app picked on the apps screen, the last message."""

    def __init__(self, r):
        self.r, self.apps = r, r.apps
        self.mode = "board"
        self.pick = None                     # name of the app picked on the apps screen
        self.busy = {}                       # app name -> "starting" or "stopping"
        self.note, self.note_bad = "", False
        self.power_pick, self.ask, self.power_busy = 0, None, ""     # power screen: the choice, until when it waits for Y, what is under way
        self.power_note, self.power_bad = "", False

    def listed(self):
        return sorted(self.apps.value or [], key=lambda a: a.name.lower())

    def key(self, key):
        if self.mode == "power" and self.asking():       # the power screen asked "sure?": only Y means yes
            self.ask = None
            if key == "y" and not self.power_busy:
                what = POWER[self.power_pick][0]
                self.power_busy, self.power_note = what, ""
                threading.Thread(target=self.go, args=(what,), daemon=True).start()
            return
        if key in ("b", "esc"):
            self.mode = "board"
        elif key == "n":
            self.mode = "night"
        elif key == "s":
            self.mode, self.note = "apps", ""
        elif key == "w":
            self.mode = "net"
        elif key == "a":
            self.mode = "help"
        elif key == "h":
            self.mode = "home"
            for x in (self.r.home, self.r.tail):
                if x is not None:
                    x.soon()
        elif key == "t":
            self.mode = "speed"
        elif key == "u":
            self.mode = "updates"
            self.r.updates.soon()
        elif key == "p":
            self.mode, self.power_note = "power", ""
            self.r.rights.soon()
        elif self.mode == "apps":
            items = self.listed()
            if not items:
                return
            names = [a.name for a in items]
            at = names.index(self.pick) if self.pick in names else 0
            if key == "up":
                at = max(0, at - 1)
            elif key == "down":
                at = min(len(items) - 1, at + 1)
            self.pick = names[at]
            if key in ("enter", "space") and self.pick not in self.busy:
                on = items[at].state == "down"
                self.busy[self.pick], self.note = "starting" if on else "stopping", ""
                threading.Thread(target=self.switch, args=(items[at], on), daemon=True).start()
        elif self.mode == "speed":
            if key == "enter":
                self.r.speed.start()
        elif self.mode == "power":
            if key in ("up", "down"):
                self.power_pick = max(0, min(len(POWER) - 1, self.power_pick + (1 if key == "down" else -1)))
            elif key == "enter" and not self.power_busy and self.allowed(POWER[self.power_pick][0]):
                self.ask = time.monotonic() + CONFIRM_SECONDS

    def asking(self):
        """True while the power screen waits for Y."""
        if self.ask is not None and time.monotonic() > self.ask:
            self.ask = None
        return self.ask is not None

    def allowed(self, what):
        """False when logind says that restarting or shutting down would need a password here."""
        return ((self.r.rights.value or {}).get(what) or "yes") == "yes"

    def go(self, what):
        try:
            words = do_power(what)
        except Exception as e:
            self.power_note, self.power_bad, self.power_busy = str(e) or e.__class__.__name__, True, ""
            return
        if POWER_TEST:                       # for real, the screen keeps saying "restarting" until it happens
            self.power_note, self.power_bad, self.power_busy = words, False, ""

    def switch(self, app, on):
        try:
            switch_app(app, on)
            self.note, self.note_bad = "%s is %s" % (app.name, "on" if on else "off"), False
        except Exception as e:
            self.note, self.note_bad = "%s: %s" % (app.name, str(e) or e.__class__.__name__), True
        self.apps.poll()
        self.busy.pop(app.name, None)


def read_keys(fd):
    """Keys pressed since the last look: small letters, or up, down, left, right, enter, space, esc."""
    data = os.read(fd, 256)
    if not data:
        raise SystemExit(0)                  # the screen went away
    keys, i = [], 0
    while i < len(data):
        c = data[i]
        if c == 0x1b:
            if data[i + 1:i + 2] in (b"[", b"O"):
                arrow = {b"A": "up", b"B": "down", b"C": "right", b"D": "left"}.get(data[i + 2:i + 3])
                if arrow:
                    keys.append(arrow)
                    i += 3
                    continue
                i += 2                       # some other special key: skip all of it
                while i < len(data) and not 0x40 <= data[i] <= 0x7e:
                    i += 1
            else:
                keys.append("esc")
        elif c in (0x0d, 0x0a):
            keys.append("enter")
        elif c == 0x20:
            keys.append("space")
        elif 0x21 <= c <= 0x7e:
            keys.append(chr(c).lower())
        i += 1
    return keys


# ---------------------------------------------------------------- words
def gb(n):
    v = n / GB
    return "%.1f" % v if v < 10 else "%.0f" % v


def rate(bps):
    if bps < 1000:
        return "%d B/s" % bps
    if bps < 1000 * 1024:
        kb = bps / 1024.0
        return "%.1f KB/s" % kb if kb < 10 else "%.0f KB/s" % kb
    return "%.1f MB/s" % (bps / 1048576.0)


def level(value, warn, bad):
    return BAD if value >= bad else WARN if value >= warn else OK


def nice(value):
    """The next round number at or above value: 1, 2 or 5 times a power of ten."""
    if value <= 0:
        return 1.0
    step = 10.0 ** math.floor(math.log10(value))
    for times in (1, 2, 5, 10):
        if value <= times * step:
            return times * step
    return 10 * step


def clip(text, width):
    """Text cut to fit, with dots where something was cut."""
    return text if len(text) <= width else text[:max(0, width - 1)] + DOTS


def mbit(bits):
    """A speed in Mbit/s as a short number: 120, 84.2, 8.42."""
    v = bits / 1e6
    return "%d" % round(v) if v >= 99.95 else "%.1f" % v if v >= 9.995 else "%.2f" % v


def ago(seconds):
    """How long ago, in a few words."""
    for limit, size, word in ((5400, 60, "minute"), (36 * 3600, 3600, "hour"), (60 * 86400, 86400, "day"),
                              (700 * 86400, 30.44 * 86400, "month")):
        if seconds < limit:
            n = max(1, int(round(seconds / size)))
            return "%d %s%s ago" % (n, word, "" if n == 1 else "s")
    n = int(round(seconds / (365.25 * 86400)))
    return "%d year%s ago" % (n, "" if n == 1 else "s")


def when_text(at, now):
    """A moment in short words: today 10:02, yesterday 21:40, 24 Nov 07:02."""
    t, clock = time.localtime(at), time.strftime("%H:%M", time.localtime(at))
    for back, word in ((0, "today"), (86400, "yesterday")):
        n = time.localtime(now - back)
        if (t.tm_year, t.tm_yday) == (n.tm_year, n.tm_yday):
            return "%s %s" % (word, clock)
    return "%d %s %s" % (t.tm_mday, time.strftime("%b", t), clock)


def clock_text(t, seconds=None):
    if HOURS_24:
        text, ampm = "%02d:%02d" % (t.tm_hour, t.tm_min), ""
    else:
        text, ampm = "%2d:%02d" % (t.tm_hour % 12 or 12, t.tm_min), "AM" if t.tm_hour < 12 else "PM"
    if SHOW_SECONDS if seconds is None else seconds:
        text += ":%02d" % t.tm_sec
    return text, ampm


def uptime_text():
    try:
        with open("/proc/uptime") as f:
            minutes = int(float(f.read().split()[0]) // 60)
    except (OSError, ValueError, IndexError):
        return "uptime unknown"
    days, minutes = divmod(minutes, 1440)
    hours, minutes = divmod(minutes, 60)

    def n(v, word):
        return "%d %s%s" % (v, word, "" if v == 1 else "s")

    if days:
        return "up %s %s" % (n(days, "day"), n(hours, "hour"))
    if hours:
        return "up %s %s" % (n(hours, "hour"), n(minutes, "minute"))
    return "up %s" % n(minutes, "minute")


def date_text(t):
    return "%s %d %s %d" % (time.strftime("%A", t), t.tm_mday, time.strftime("%B", t), t.tm_year)


# ---------------------------------------------------------------- drawing
def box(cv, x, y, w, h, title, note="", note_fg=DIM):
    tl, tr, bl, br, hz, vt = BOX
    cv.put(x, y, tl + hz * (w - 2) + tr, fg=DIM)
    cv.put(x, y + h - 1, bl + hz * (w - 2) + br, fg=DIM)
    for i in range(1, h - 1):
        cv.put(x, y + i, vt, fg=DIM)
        cv.put(x + w - 1, y + i, vt, fg=DIM)
    cv.put(x + 2, y, " %s " % title, fg=HEAD)
    if note:
        cv.put(x + w - 4 - len(note), y, " %s " % note, fg=note_fg)


def hint(cv, cols, rows, words):
    cv.put(cols - len(words) - 2, rows - 1, words, fg=DIM)


def bar(cv, x, y, width, pct, colour):
    fill = max(1 if pct >= 0.5 else 0, min(width, int(round(width * pct / 100.0))))
    cv.put(x, y, " " * fill, bg=40 + colour)
    cv.put(x + fill, y, LINE * (width - fill), fg=DIM)


def ping_words(cv, x, y, reader, warn, bad):
    cv.put(x, y, "ping", fg=DIM)
    if not reader.done:
        cv.put(x + 5, y, "--", fg=DIM)
    elif reader.value is None:
        cv.put(x + 5, y, "no reply", fg=30 + BAD)
    else:
        slow = level(reader.value, warn, bad)
        cv.put(x + 5, y, "%d ms" % round(reader.value), fg=BRIGHT if slow == OK else 30 + slow)


def outside_line(weather, air, now):
    """The weather and air quality line, as (words, colour) pieces."""
    parts = [(PLACE, DIM)]
    if weather is not None and weather.value:
        temp, words = weather.value
        parts.append(("%d%sC" % (temp, DEG), BRIGHT))
        if words:
            parts.append((words, TEXT))
    else:
        parts.append(("weather: no answer" if weather is not None and weather.done else "weather: asking...", DIM))
    if air is not None and air.value is not None:
        for limit, name, colour in AIR_WORDS:
            if air.value <= limit:
                break
        parts += [(SEP, DIM), ("AQI %d" % air.value, BRIGHT), (name, 30 + colour)]
    old = [x.at for x in (weather, air) if x is not None and x.value is not None and x.at and now - x.at > 3 * OUTSIDE_EVERY]
    if old:
        parts.append((time.strftime("(from %H:%M)", time.localtime(min(old))), DIM))
    return parts


def big_text(cv, x, y, text, scale, colour):
    """Clock digits made of blocks. Scale 1 is the size on the main board."""
    for i, c in enumerate(text):
        shape = DIGITS.get(c, DIGITS[" "])
        for r in range(5):
            for k in range(5):
                if shape[r][k] == "#":
                    for line in range(scale):
                        cv.put(x + (i * 6 + k) * scale, y + r * scale + line, " " * scale, bg=40 + colour)


def put_centred(cv, cols, y, parts):
    x = (cols - (sum(len(words) for words, _ in parts) + 2 * (len(parts) - 1))) // 2
    for words, colour in parts:
        cv.put(x, y, words, fg=colour)
        x += len(words) + 2


def graph(cv, x, y, w, h, history, pick, colour_of, least):
    """One column for each of the last w minutes. Gives back the value at full height."""
    columns = history.columns(w)
    values = [pick(c) for c in columns if c is not None and pick(c) is not None]
    top = nice(max(values + [least]))
    for i, c in enumerate(columns):
        if c is None:
            continue
        value = pick(c)
        if value is None:                    # nothing but lost readings in that minute
            cv.put(x + i, y + h - 1, "x", fg=30 + BAD)
            continue
        colour = colour_of(c)
        filled = min(1.0, value / top) * h
        full = int(filled)
        for k in range(full):
            cv.put(x + i, y + h - 1 - k, " ", bg=40 + colour)
        if full < h:
            rest = filled - full
            mark = SHADES[1] if rest >= 0.5 else SHADES[0] if rest > 0.03 or full == 0 else ""
            if mark:
                cv.put(x + i, y + h - 1 - full, mark, fg=30 + colour)
    return top


def compose_help(cols, rows):
    """The list of shortcuts (key a)."""
    cv = Canvas(cols, rows)
    lines = list(KEYS) + [None, ("On the apps screen", None),
                          ("%s %s" % (UP, DOWN), "choose an app"), ("Enter", "switch the chosen app on or off"),
                          None, ("On the speed test screen", None), ("Enter", "start a test"),
                          None, ("On the power screen", None), ("%s %s" % (UP, DOWN), "choose restart or shut down"),
                          ("Enter", "go ahead. It asks once more: only Y means yes")]
    w = min(cols - 4, 76)
    h = len(lines) + 4
    bx, by = (cols - w) // 2, max(0, (rows - h) // 2)
    box(cv, bx, by, w, h, "SHORTCUTS")
    for i, line in enumerate(lines):
        if line is None:
            continue
        key, words = line
        if words is None:
            cv.put(bx + 4, by + 2 + i, key, fg=DIM)
        else:
            cv.put(bx + 4, by + 2 + i, key, fg=HEAD)
            cv.put(bx + 14, by + 2 + i, words, fg=TEXT)
    hint(cv, cols, rows, "b board")
    return cv


def compose_apps(cols, rows, r, ui):
    """The apps screen (key s): arrow keys choose an app, Enter switches it on or off."""
    cv = Canvas(cols, rows)
    items = ui.listed()
    names = [a.name for a in items]
    if names and ui.pick not in names:
        ui.pick = names[0]
    w = max(56, min(cols - 6, 88))
    iw = w - 6
    room = max(1, rows - 10)                 # how many apps fit
    h = min(len(items), room) + 8 if items else 9
    bx, by = (cols - w) // 2, max(0, (rows - h) // 2)
    x = bx + 3
    if r.apps.value is None:
        box(cv, bx, by, w, h, "APPS: ON AND OFF")
        cv.put(x, by + 4, "can't read the apps" if r.apps.done else "reading...", fg=DIM)
        if r.apps.done and r.apps.error:
            cv.put(x, by + 5, r.apps.error[:iw], fg=DIM)
    else:
        box(cv, bx, by, w, h, "APPS: ON AND OFF", "%d of %d on" % (sum(1 for a in items if a.state == "up"), len(items)))
    if r.st.mem:
        pct = 100.0 * r.st.mem[0] / r.st.mem[1]
        cv.put(x, by + 2, "RAM in use", fg=TEXT)
        bar(cv, x + 12, by + 2, 24, pct, level(pct, WARN_AT, BAD_AT))
        cv.put(x + 38, by + 2, "%3d%%" % round(pct), fg=BRIGHT)
        cv.put(x + 44, by + 2, "%s / %s GB" % (gb(r.st.mem[0]), gb(r.st.mem[1])), fg=TEXT)
    first = 0
    if len(items) > room and ui.pick in names:           # keep the chosen app in sight
        first = max(0, min(len(items) - room, names.index(ui.pick) - room // 2))
    for i, a in enumerate(items[first:first + room]):
        y = by + 4 + i
        chosen, busy = a.name == ui.pick, ui.busy.get(a.name)
        stripe = 40 + PICK if chosen else None
        if chosen:
            cv.put(x - 1, y, " " * (iw + 2), bg=stripe)
        if busy:
            state, colour = busy + DOTS, 30 + WARN
        else:
            state, colour = {"up": ("on", 30 + OK), "part": ("partly on", 30 + WARN)}.get(a.state, ("off", DIM))
        cv.put(x + 1, y, DOT, fg=30 if chosen else colour, bg=stripe)
        cv.put(x + 3, y, a.name[:26], fg=30 if chosen else DIM if a.state == "down" and not busy else TEXT, bg=stripe)
        cv.put(x + 31, y, state, fg=30 if chosen else colour, bg=stripe)
        if not busy and a.state != "down":
            cv.put(x + 44, y, a.words[:16], fg=30 if chosen else DIM, bg=stripe)
        if chosen and not busy:
            action = "Enter: switch %s" % ("on" if a.state == "down" else "off")
            cv.put(x + iw - len(action), y, action, fg=30, bg=stripe)
    if ui.note:
        cv.put(x, by + h - 3, ui.note[:iw], fg=30 + (BAD if ui.note_bad else OK))
    hint(cv, cols, rows, "%s %s choose   Enter on or off   b board   a shortcuts" % (UP, DOWN))
    return cv


def compose_net(cols, rows, r):
    """The network screen (key w): how things are now, and the last hour as graphs."""
    cv = Canvas(cols, rows)
    st = r.st
    gw = max(20, min(60, cols - 60))         # minutes shown, one column each
    lbw, rbw, h = 46, gw + 6, 25
    bx, by = max(0, (cols - (lbw + 2 + rbw)) // 2), max(0, (rows - h) // 2)
    box(cv, bx, by, lbw, h, "NETWORK NOW")
    x, v, y = bx + 3, bx + 15, by + 2

    wifi = next((c for c in st.wifi if c[0] == st.card), st.wifi[0] if st.wifi else None)
    cv.put(x, y, "Wi-Fi", fg=TEXT)
    if wifi:
        word, colour = (("good", OK) if wifi[2] >= -60 else ("fair", OK) if wifi[2] >= -70
                        else ("weak", WARN) if wifi[2] >= -80 else ("very weak", BAD))
        bar(cv, v, y, 12, wifi[1], colour)
        cv.put(v + 14, y, word, fg=30 + colour)
        cv.put(v, y + 1, "%d dBm" % round(wifi[2]) + ("   %d Mbit/s" % round(st.link_rate) if st.link_rate else ""), fg=DIM)
    else:
        cv.put(v, y, "not connected", fg=DIM)
    y += 3
    cv.put(x, y, "Address", fg=TEXT)
    cv.put(v, y, st.address or "none", fg=BRIGHT if st.address else 30 + BAD)
    if st.tailscale:
        y += 1
        cv.put(x, y, "Tailscale", fg=TEXT)
        cv.put(v, y, st.tailscale, fg=BRIGHT)
    y += 2
    cv.put(x, y, "Router", fg=TEXT)
    cv.put(v, y, st.router or "not found", fg=BRIGHT if st.router else 30 + BAD)
    ping_words(cv, v, y + 1, r.router, ROUTER_WARN, ROUTER_BAD)
    y += 3
    cv.put(x, y, "Internet", fg=TEXT)
    cv.put(v, y, PING_HOST, fg=BRIGHT)
    ping_words(cv, v, y + 1, r.ping, PING_WARN, PING_BAD)
    y += 3
    cv.put(x, y, "Download", fg=TEXT)
    cv.put(v, y, DOWN, fg=30 + OK)
    cv.put(v + 2, y, "--" if st.rx is None else rate(st.rx), fg=BRIGHT)
    cv.put(x, y + 1, "Upload", fg=TEXT)
    cv.put(v, y + 1, UP, fg=HEAD)
    cv.put(v + 2, y + 1, "--" if st.tx is None else rate(st.tx), fg=BRIGHT)
    y += 3
    cv.put(x, y, "Since start-up", fg=TEXT)
    if st.rx_total is not None:
        cv.put(v, y + 1, "%s %s GB   %s %s GB" % (DOWN, gb(st.rx_total), UP, gb(st.tx_total)), fg=DIM)

    gx = bx + lbw + 2
    box(cv, gx, by, rbw, h, "LAST HOUR")
    gx, y = gx + 3, by + 2

    def pings(y, title, history, height, warn, bad):
        top = graph(cv, gx, y + 1, gw, height, history,
                    lambda c: c[1] if c[3] > c[2] else None,
                    lambda c: BAD if c[2] else level(c[1], warn, bad), 20.0)
        cv.put(gx, y, title, fg=TEXT)
        cv.put(gx + len(title) + 2, y, "0-%d ms" % top, fg=DIM)
        s = history.summary()
        if s and s[0] is not None:
            lost = "%.1f" % s[2] if 0 < s[2] < 10 else "%d" % round(s[2])
            words = "avg %d   worst %d   lost %s%%" % (round(s[0]), round(s[1]), lost)
            cv.put(gx + gw - len(words), y, words, fg=DIM)
        return y + height + 2

    def speeds(y, title, history, height, colour):
        top = graph(cv, gx, y + 1, gw, height, history, lambda c: c[0], lambda c: colour, 10240.0)
        cv.put(gx, y, title, fg=TEXT)
        cv.put(gx + len(title) + 2, y, "0-%s" % rate(top), fg=DIM)
        s = history.summary()
        if s:
            words = "busiest moment %s" % rate(s[1])
            cv.put(gx + gw - len(words), y, words, fg=DIM)
        return y + height + 2

    y = pings(y, "Internet ping", r.ping_history, 4, PING_WARN, PING_BAD)
    y = pings(y, "Router ping", r.router_history, 3, ROUTER_WARN, ROUTER_BAD)
    y = speeds(y, "Download", st.down, 3, OK)
    y = speeds(y, "Upload", st.up, 3, PICK)
    cv.put(gx, y - 1, "%d minutes ago" % gw, fg=DIM)
    cv.put(gx + gw - 3, y - 1, "now", fg=DIM)
    hint(cv, cols, rows, "b board   a shortcuts")
    return cv


def big_number(cv, x, y, text, colour):
    """A number in the clock's digits, five rows high. The full stop and the digit 1 are narrow."""
    for c in text:
        if c in ".1":
            for row in range(5 if c == "1" else 1):
                cv.put(x, y + 4 - row, " ", bg=40 + colour)
            x += 2
            continue
        shape = DIGITS.get(c, DIGITS[" "])
        for row in range(5):
            for k in range(5):
                if shape[row][k] == "#":
                    cv.put(x + k, y + row, " ", bg=40 + colour)
        x += 6


def compose_home(cols, rows, r):
    """Home devices (key h): which of the named devices answer at home, and the devices in the Tailscale network."""
    cv = Canvas(cols, rows)
    now = time.time()
    w = max(64, min(cols - 6, 88))
    tail = r.tail
    listed = ((tail.value or []) if tail is not None else [])[:max(1, rows - len(r.devices) - 11)]
    h1 = len(r.devices) + 4 if r.devices else 0
    h2 = max(1, len(listed)) + 4 if tail is not None else 0
    bx, by = (cols - w) // 2, max(0, (rows - h1 - h2 - (1 if h1 and h2 else 0)) // 2)
    x = bx + 3
    c_name, c_addr, c_state, c_more, room = x + 3, x + 25, x + 43, x + 54, w - 60
    if r.devices:
        asked = [d for d in r.devices if d.state]
        box(cv, bx, by, w, h1, "AT HOME",
            "%d of %d online" % (sum(1 for d in asked if d.state == "on"), len(r.devices)) if asked else "")
        for i, d in enumerate(r.devices):
            y, on = by + 2 + i, d.state == "on"
            cv.put(x + 1, y, DOT, fg=30 + OK if on else DIM)
            cv.put(c_name, y, d.name[:20], fg=TEXT if on else DIM)
            cv.put(c_addr, y, d.address[:16], fg=DIM)
            if d.state is None:
                cv.put(c_state, y, "asking...", fg=DIM)
            elif on:
                cv.put(c_state, y, "online", fg=30 + OK)
                if d.ms is None:
                    cv.put(c_more, y, "ignores ping", fg=DIM)
                else:
                    cv.put(c_more, y, "ping %d ms" % round(d.ms), fg=TEXT)
            else:
                cv.put(c_state, y, "offline", fg=DIM)
                if d.seen:
                    cv.put(c_more, y, ("seen " + when_text(d.seen, now))[:room], fg=DIM)
        by += h1 + 1
    if tail is not None:
        if tail.value is None:
            box(cv, bx, by, w, h2, "TAILSCALE")
            words = ("can't read Tailscale: %s" % tail.error if tail.error
                     else "Tailscale is switched off on this computer" if tail.done else "asking...")
            cv.put(x + 1, by + 2, clip(words, w - 8), fg=DIM)
        else:
            if tail.error:
                box(cv, bx, by, w, h2, "TAILSCALE", "not updating", 30 + WARN)
            else:
                box(cv, bx, by, w, h2, "TAILSCALE", "%d of %d online" % (sum(1 for t in listed if t[3]), len(listed)))
            for i, (name, system, address, online, seen, me) in enumerate(listed):
                y = by + 2 + i
                cv.put(x + 1, y, DOT, fg=30 + OK if online else DIM)
                cv.put(c_name, y, name[:20], fg=TEXT if online else DIM)
                cv.put(c_addr, y, address[:16], fg=DIM)
                cv.put(c_state, y, "online" if online else "offline", fg=30 + OK if online else DIM)
                more = "this computer" if me else system if online else "seen " + ago(now - seen) if seen else ""
                cv.put(c_more, y, more[:room], fg=DIM)
    hint(cv, cols, rows, "b board   a shortcuts")
    return cv


def compose_speed(cols, rows, r):
    """The speed test (key t). Enter starts one; the last result stays on the screen, earlier ones below it."""
    cv = Canvas(cols, rows)
    sp, now = r.speed, time.time()
    last = sp.results[-1] if sp.results else None
    earlier = list(reversed(sp.results[:-1]))[:max(0, min(6, rows - 24))]
    w = max(64, min(cols - 6, 88))
    h = 15 + (len(earlier) + 2 if earlier else 0)
    bx, by = (cols - w) // 2, max(0, (rows - h) // 2)
    x = bx + 4
    c1, c2, c3 = x, x + 29, x + 58
    if sp.running:
        delay, up = sp.part.get("delay"), sp.live if sp.phase == "upload" else None
        down = sp.part.get("down", sp.live if sp.phase == "download" else None)
    elif last:
        delay, down, up = last[1], last[2], last[3]
    else:
        delay = down = up = None
    box(cv, bx, by, w, h, "SPEED TEST", "server: Cloudflare %s" % last[5] if last and last[5] and not sp.running else "")
    for cx, title, value, colour in ((c1, "DOWNLOAD", down, OK), (c2, "UPLOAD", up, PICK)):
        cv.put(cx, by + 2, title, fg=TEXT)
        if value is None:
            cv.put(cx, by + 6, "--", fg=DIM)
        else:
            big_number(cv, cx, by + 4, mbit(value), colour)
            cv.put(cx, by + 10, "Mbit/s", fg=BRIGHT)
            cv.put(cx + 8, by + 10, "= %s" % rate(value / 8.0), fg=DIM)
    cv.put(c3, by + 2, "PING", fg=TEXT)
    if delay is None:
        cv.put(c3, by + 6, "--", fg=DIM)
    else:
        cv.put(c3, by + 6, "%d ms" % round(delay), fg=BRIGHT)
        cv.put(c3, by + 7, "to the test server", fg=DIM)
    y = by + 12
    if sp.running:
        bar(cv, x, y, 30, min(100.0, 100.0 * (time.monotonic() - sp.began) / sp.length()), OK)
        cv.put(x + 32, y, {"ping": "finding the test server", "download": "measuring the download",
                           "upload": "measuring the upload"}.get(sp.phase, "") + DOTS, fg=TEXT)
    elif sp.error:
        cv.put(x, y, clip("The test did not work: %s" % sp.error, w - 8), fg=30 + BAD)
    elif last:
        words = "Measured %s" % when_text(last[0], now)
        cv.put(x, y, words, fg=TEXT)
        cv.put(x + len(words) + 2, y, "%s  it used %d MB of data" % (SEP, round(last[4] / 1e6)), fg=DIM)
    else:
        cv.put(x, y, "No test yet. Enter starts one: about 20 seconds, and it uses data.", fg=TEXT)
    if earlier:
        cv.put(x, by + 14, "EARLIER", fg=DIM)
        for i, e in enumerate(earlier):
            y = by + 15 + i
            cv.put(x, y, when_text(e[0], now), fg=TEXT)
            cv.put(x + 20, y, DOWN, fg=30 + OK)
            cv.put(x + 22, y, "%s Mbit/s" % mbit(e[2]), fg=TEXT)
            cv.put(x + 40, y, UP, fg=HEAD)
            cv.put(x + 42, y, "%s Mbit/s" % mbit(e[3]), fg=TEXT)
            cv.put(x + 60, y, "ping %d ms" % round(e[1]), fg=DIM)
    hint(cv, cols, rows, "b board   a shortcuts" if sp.running else "Enter start a test   b board   a shortcuts")
    return cv


def compose_updates(cols, rows, r):
    """Updates (key u): what waits to be installed, and whether a restart is due. It only shows them."""
    cv = Canvas(cols, rows)
    up, now = r.updates, time.time()
    u = up.value
    w = max(64, min(cols - 6, 98))
    bx = (cols - w) // 2
    x, iw = bx + 4, w - 8
    if u is None:
        by = max(0, (rows - 5) // 2)
        box(cv, bx, by, w, 5, "UPDATES")
        cv.put(x, by + 2, clip("can't read the updates: %s" % up.error, iw) if up.error else "looking...", fg=DIM)
        hint(cv, cols, rows, "b board   a shortcuts")
        return cv
    room = max(1, rows - 13)
    shown = u.packages if len(u.packages) <= room else u.packages[:room - 1]
    more = len(u.packages) - len(shown)
    h = 7 + (len(shown) + 4 + (1 if more else 0) if u.packages else 0)
    by = max(0, (rows - h) // 2)
    box(cv, bx, by, w, h, "UPDATES", "list fetched %s" % when_text(u.checked, now) if u.checked else "")
    safety = sum(1 for p in u.packages if p[3])
    y = by + 2
    if not u.packages:
        cv.put(x, y, "Everything is up to date.", fg=30 + OK)
    else:
        words = "%d update%s waiting" % (len(u.packages), " is" if len(u.packages) == 1 else "s are")
        cv.put(x, y, words, fg=BRIGHT)
        cv.put(x + len(words), y, ", %d of them for security" % safety if safety else ", none of them for security",
               fg=30 + WARN if safety else DIM)
    if u.restart:
        cv.put(x, y + 1, clip("A restart is due since %s: %s" % (when_text(u.restart, now),
                                                                ", ".join(u.why) or "an update asked for it"), iw),
               fg=30 + WARN)
    else:
        cv.put(x, y + 1, "No restart is due.", fg=DIM)
    if u.auto is not None:
        cv.put(x, y + 2, "Security updates install by themselves." if u.auto
               else "Security updates do not install by themselves.", fg=DIM)
    if u.packages:
        c2, c3, c4 = x + 32, x + 56, x + iw - 8
        cv.put(x + 2, by + 6, "PACKAGE", fg=DIM)
        cv.put(c2, by + 6, "INSTALLED", fg=DIM)
        cv.put(c3, by + 6, "NEW", fg=DIM)
        for i, (name, old, new, security) in enumerate(shown):
            y = by + 7 + i
            cv.put(x, y, DOT, fg=30 + WARN if security else DIM)
            cv.put(x + 2, y, clip(name, 28), fg=TEXT)
            cv.put(c2, y, clip(old, 22), fg=DIM)
            cv.put(c3, y, clip(new, c4 - c3 - 2), fg=TEXT)
            if security:
                cv.put(c4, y, "security", fg=30 + WARN)
        y = by + 7 + len(shown)
        if more:
            cv.put(x + 2, y, "and %d more" % more, fg=DIM)
            y += 1
        cv.put(x, y + 1, "To install them: close the board with q, then type  sudo apt upgrade", fg=DIM)
    hint(cv, cols, rows, "p power   b board   a shortcuts")
    return cv


def compose_power(cols, rows, r, ui):
    """Power (key p): restart or shut down this computer. Enter asks once more, and only Y goes ahead."""
    cv = Canvas(cols, rows)
    asking, host = ui.asking(), socket.gethostname()
    w = max(64, min(cols - 6, 84))
    h = 15 + (2 if POWER_TEST else 0)
    bx, by = (cols - w) // 2, max(0, (rows - h) // 2)
    x, iw = bx + 3, w - 6
    box(cv, bx, by, w, h, "POWER", host)
    y = by + 2
    if POWER_TEST:
        cv.put(x, y, "TEST: nothing will really restart or shut down", fg=30 + WARN)
        y += 2
    cv.put(x, y, uptime_text().capitalize(), fg=TEXT)
    u = r.updates.value
    if u is not None and u.restart:
        cv.put(x, y + 1, clip("A restart is due: %s" % (", ".join(u.why) or "an update asked for it"), iw), fg=30 + WARN)
    elif u is not None:
        cv.put(x, y + 1, "No restart is due.", fg=DIM)
    if r.apps.value is not None:
        cv.put(x, y + 2, "%d of %d apps are on" % (sum(1 for a in r.apps.value if a.state != "down"), len(r.apps.value)),
               fg=DIM)
    y += 4
    for i, (what, title, _, _) in enumerate(POWER):
        chosen, allowed = i == ui.power_pick, ui.allowed(what)
        stripe = None
        if chosen:
            stripe = 40 + (BAD if asking else PICK)
            cv.put(x - 1, y + i, " " * (iw + 2), bg=stripe)
        cv.put(x + 1, y + i, "%s %s" % (title, host), fg=30 if chosen else TEXT if allowed else DIM, bg=stripe)
        if not chosen:
            continue
        if ui.power_busy == what:
            words = {"restart": "restarting", "off": "shutting down"}[what] + DOTS
        elif asking:
            words = "Sure?   Y: yes   any other key: no   %2d" % max(0, int(ui.ask - time.monotonic()) + 1)
        elif not allowed:
            words = "needs a password here, so not from this screen"
        else:
            words = "Enter: %s" % title.lower()
        cv.put(x + iw - len(words), y + i, words, fg=30, bg=stripe)
    y += len(POWER) + 1
    if ui.power_note:
        cv.put(x, y, clip(ui.power_note, iw), fg=30 + (BAD if ui.power_bad else OK))
    cv.put(x, y + 2, "After a restart: log in on this computer and type ~/board/board", fg=DIM)
    cv.put(x, y + 3, "After a shut down: its power button starts it again", fg=DIM)
    hint(cv, cols, rows, "%s %s choose   Enter go ahead   b board   a shortcuts" % (UP, DOWN))
    return cv


def compose_night(cols, rows, now, weather=None, air=None):
    """The night view (key n): only a large clock, the date and the weather, in fainter colours."""
    cv = Canvas(cols, rows)
    t = time.localtime(now)
    text, ampm = clock_text(t, NIGHT_SECONDS)
    cells = len(text) * 6 - 1
    scale = max(1, min(NIGHT_SCALE, (cols - 4) // cells, (rows - 6) // 5))
    top = max(0, (rows - (5 * scale + (4 if PLACE else 3)) + 1) // 2)
    x0 = (cols - cells * scale) // 2
    big_text(cv, x0, top, text, scale, NIGHT_CLOCK)
    if ampm:
        cv.put(x0 + cells * scale + 2, top + 5 * scale - 1, ampm, fg=DIM)
    date = date_text(t)
    cv.put((cols - len(date)) // 2, top + 5 * scale + 2, date, fg=DIM)
    if PLACE:
        calm = {BRIGHT: TEXT, TEXT: DIM}
        put_centred(cv, cols, top + 5 * scale + 3,
                    [(words, calm.get(colour, colour)) for words, colour in outside_line(weather, air, now)])
    hint(cv, cols, rows, "b board   a shortcuts")
    return cv


def compose(cols, rows, now, st, ping, apps, weather=None, air=None):
    """The main board (key b)."""
    cv = Canvas(cols, rows)
    items = apps.value or []
    cw = max(60, min(cols - 4, 110))                 # both boxes together
    rbw = min(44, max(34, (cw - 2) * 2 // 5))        # the apps box
    lbw = cw - 2 - rbw                               # the system box
    bx = (cols - cw) // 2
    lx, lw = bx + 3, lbw - 6                         # the words inside each box
    rx, rw = bx + lbw + 5, rbw - 6
    least = 2 * (len(DISKS) + 3) - 1
    list_h = max(least, min(len(items), rows - 13))
    extra = 1 if PLACE else 0                        # the weather line
    top = max(0, (rows - (13 + extra + list_h) + 1) // 2)
    t = time.localtime(now)

    text, ampm = clock_text(t)
    width = len(text) * 6 - 1
    x0 = (cols - width) // 2
    big_text(cv, x0, top, text, 1, CLOCK)
    if ampm:
        cv.put(x0 + width + 2, top + 4, ampm, fg=TEXT)

    date = date_text(t)
    cv.put((cols - len(date)) // 2, top + 6, date, fg=BRIGHT)
    if PLACE:
        put_centred(cv, cols, top + 7, outside_line(weather, air, now))
    host, up = socket.gethostname(), uptime_text()
    x = (cols - (len(host) + 5 + len(up))) // 2
    cv.put(x, top + 7 + extra, host, fg=DIM)
    cv.put(x + len(host) + 2, top + 7 + extra, SEP, fg=DIM)
    cv.put(x + len(host) + 5, top + 7 + extra, up, fg=TEXT)

    by = top + 9 + extra
    ly = by + 2
    bw = lw - 28
    box(cv, bx, by, lbw, list_h + 4, "SYSTEM")

    def bar_row(i, label, pct, detail, detail_fg=TEXT):
        y = ly + 2 * i
        cv.put(lx, y, label, fg=TEXT)
        if pct is None:
            cv.put(lx + 6, y, LINE * bw, fg=DIM)
        else:
            bar(cv, lx + 6, y, bw, pct, level(pct, WARN_AT, BAD_AT))
            cv.put(lx + 6 + bw + 2, y, "%3d%%" % round(pct), fg=BRIGHT)
        cv.put(lx + 6 + bw + 8, y, detail, fg=detail_fg)

    if st.temp is None:
        bar_row(0, "CPU", st.cpu, "")
    else:
        heat = level(st.temp, TEMP_WARN, TEMP_BAD)
        bar_row(0, "CPU", st.cpu, "%d%sC" % (round(st.temp), DEG), TEXT if heat == OK else 30 + heat)
    if st.mem:
        bar_row(1, "RAM", 100.0 * st.mem[0] / st.mem[1], "%s / %s GB" % (gb(st.mem[0]), gb(st.mem[1])))
    else:
        bar_row(1, "RAM", None, "")
    for i, (name, used, total, pct) in enumerate(st.disks):
        if used is None:
            bar_row(2 + i, name, None, "not mounted", 30 + BAD)
        else:
            bar_row(2 + i, name, pct, "%s / %s GB" % (gb(used), gb(total)))

    y = ly + 2 * (2 + len(st.disks))
    c1 = lx + 6
    c2 = c1 + (bw + 8) // 2
    c3 = c1 + bw + 8
    cv.put(lx, y, "NET", fg=TEXT)
    cv.put(c1, y, DOWN, fg=30 + OK)
    cv.put(c1 + len(DOWN) + 1, y, "--" if st.rx is None else rate(st.rx), fg=BRIGHT)
    cv.put(c2, y, UP, fg=HEAD)
    cv.put(c2 + len(UP) + 1, y, "--" if st.tx is None else rate(st.tx), fg=BRIGHT)
    ping_words(cv, c3, y, ping, PING_WARN, PING_BAD)

    ax = bx + lbw + 2
    if apps.value is None:
        box(cv, ax, by, rbw, list_h + 4, "APPS")
        cv.put(rx, ly, "can't read the apps" if apps.done else "reading...", fg=DIM)
        if apps.done and apps.error:
            cv.put(rx, ly + 1, apps.error[:rw], fg=DIM)
    else:
        if apps.error:
            box(cv, ax, by, rbw, list_h + 4, "APPS", "not updating", 30 + WARN)
        else:
            note = "%d of %d up" % (sum(1 for a in items if a.state == "up"), len(items))
            box(cv, ax, by, rbw, list_h + 4, "APPS", note)
        shown = items if len(items) <= list_h else items[:list_h - 1]
        for i, a in enumerate(shown):
            mark = {"up": 30 + OK, "part": 30 + WARN}.get(a.state, DIM)
            cv.put(rx, ly + i, DOT, fg=mark)
            cv.put(rx + 2, ly + i, a.name[:max(0, rw - 4 - len(a.words))], fg=DIM if a.state == "down" else TEXT)
            cv.put(rx + rw - len(a.words), ly + i, a.words, fg=30 + WARN if a.state == "part" else DIM)
        if len(shown) < len(items):
            cv.put(rx + 2, ly + len(shown), "and %d more" % (len(items) - len(shown)), fg=DIM)

    if rows - 1 > by + list_h + 3:
        hint(cv, cols, rows, "a shortcuts")
    return cv


def draw(ui, cols, rows, r):
    now = time.time()
    if ui.mode == "night":
        return compose_night(cols, rows, now, r.weather, r.air)
    if ui.mode == "apps":
        return compose_apps(cols, rows, r, ui)
    if ui.mode == "net":
        return compose_net(cols, rows, r)
    if ui.mode == "home":
        return compose_home(cols, rows, r)
    if ui.mode == "speed":
        return compose_speed(cols, rows, r)
    if ui.mode == "updates":
        return compose_updates(cols, rows, r)
    if ui.mode == "power":
        return compose_power(cols, rows, r, ui)
    if ui.mode == "help":
        return compose_help(cols, rows)
    return compose(cols, rows, now, r.st, r.ping, r.apps, r.weather, r.air)


def borrow_docker_group():
    """Reading the apps needs the docker group. A login that is older than the account's
    membership of that group does not have it. Then start again through sg, which asks
    a member for no password."""
    if os.environ.get("BOARD_SG") or os.access(DOCKER_SOCKET, os.R_OK | os.W_OK):
        return
    try:
        import grp
        import pwd
        group = grp.getgrgid(os.stat(DOCKER_SOCKET).st_gid)
        if pwd.getpwuid(os.getuid()).pw_name not in group.gr_mem or not shutil.which("sg"):
            return
        os.environ["BOARD_SG"] = "1"
        again = [sys.executable, os.path.abspath(__file__)] + sys.argv[1:]
        os.execvp("sg", ["sg", group.gr_name, "-c", "exec " + " ".join(shlex.quote(a) for a in again)])
    except (OSError, KeyError):
        pass


def main():
    borrow_docker_group()
    r = Readers()
    r.st.read()
    ui = Ui(r)
    out = sys.stdout.buffer

    if "--once" in sys.argv:            # one picture as plain output: --once 120x33 [night|apps|net|home|speed|updates|power|help]
        size = shutil.get_terminal_size((120, 33))
        cols, rows = size.columns, size.lines
        for a in sys.argv[1:]:
            m = re.match(r"^(\d+)x(\d+)$", a)
            if m:
                cols, rows = int(m.group(1)), int(m.group(2))
            elif a in ("night", "apps", "net", "help", "home", "speed", "updates", "power"):
                ui.mode = a
        time.sleep(0.5)
        r.st.read()
        for x in r.all:
            x.poll()
        cv = draw(ui, cols, rows, r)
        out.write(("\n".join(cv.row(y) + "\x1b[0m" for y in range(rows)) + "\n").encode("utf-8"))
        return

    fd = sys.stdin.fileno() if termios and sys.stdin.isatty() else None
    saved = None
    if fd is not None:                  # keys are read here: no echo, no waiting for Enter, no Ctrl-C or Ctrl-Z
        saved = termios.tcgetattr(fd)
        quiet = termios.tcgetattr(fd)
        quiet[3] &= ~(termios.ECHO | termios.ICANON | termios.ISIG)
        termios.tcsetattr(fd, termios.TCSANOW, quiet)

    def stop(signum, frame):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    for x in r.all:
        x.start()
    size = previous = None
    stats_at = time.monotonic()
    try:
        out.write(b"\x1b[?25l\x1b[2J")
        while True:
            if time.monotonic() - stats_at >= STATS_EVERY - 0.2:
                r.st.read()
                stats_at = time.monotonic()
            now = shutil.get_terminal_size((120, 33))
            if (now.columns, now.lines) != size:
                size, previous = (now.columns, now.lines), None
                out.write(b"\x1b[0m\x1b[2J")
            try:
                cv = draw(ui, size[0], size[1], r)
                frame = [cv.row(y) for y in range(size[1])]
            except Exception as e:
                frame = [""] * size[1]
                frame[-1] = "\x1b[0;%dm board error: %s" % (30 + BAD, (str(e) or e.__class__.__name__)[:size[0] - 16])
            parts = []
            for y, line in enumerate(frame):
                if previous is None or previous[y] != line:
                    parts.append("\x1b[%d;1H%s\x1b[0m\x1b[K" % (y + 1, line))
            if parts:
                out.write("".join(parts).encode("utf-8"))
                out.flush()
            previous = frame
            wait = 1.0 - (time.time() % 1.0) + 0.01
            if fd is None:
                time.sleep(wait)
            elif select.select([fd], [], [], wait)[0]:      # a key was pressed
                for key in read_keys(fd):
                    ui.key(key)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            out.write(b"\x1b[0m\x1b[?25h\x1b[2J\x1b[H")
            out.flush()
            if saved is not None:
                termios.tcsetattr(fd, termios.TCSANOW, saved)
        except (OSError, ValueError):
            pass


if __name__ == "__main__":
    main()
