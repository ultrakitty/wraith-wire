#!/usr/bin/env python3
"""
  ██╗    ██╗██████╗  ██████╗ █████╗ ███╗   ██╗██╗    ██╗    ██╗██████╗
  ██║    ██║██╔══██╗██╔════╝██╔══██╗████╗  ██║██║    ██║ █╗ ██║██████╔╝
  ██║ █╗ ██║██████╔╝██║     ███████║██╔██╗ ██║██║    ██║███╗██║██╔═══╝
  ██║███╗██║██╔══██╗██║     ██╔══██║██║╚██╗██║██║    ╚███╔███╔╝██║
  ╚███╔███╔╝██║  ██║╚██████╗██║  ██║██║ ╚████║██║     ╚══╝╚══╝ ╚═╝
  WRAITH WIRE 2.0 // PHANTOM GRID — tripwire console
  Fox detects. Wolf triages. Owl judges. Council rules. Operator decides.
============================================================================
SENSORS (8): DECOY / WATCHDOG / NEIGHBOR / SESSION / USB / PERSIST / ROUTE / EGRESS

IP INTELLIGENCE (new):
  * Right-click ANY IP in the live feed for the ops menu:
      WHITELIST  — mark friendly (future contacts = INFO, never trips)
      BLACKLIST  — mark hostile (future contacts = instant TRIP + siren)
      BOUNCE     — drops firewall rich-rule on the IP via pkexec (GUI prompt)
      FOCUS      — filters the live feed to that IP's entire history
      COPY       — copies to clipboard
  * Manual add from the IP REGISTRY tab (Entry + buttons)
  * Registry persists in ~/.config/wraith_wire/registry.json
  * Sensors consult the registry BEFORE alerting: friendlies stay quiet,
    blacklisted hosts escalate instantly, bounced hosts that return get a
    "evaded firewall" TRIP.

ESCALATION: ARMED -> ALERT -> ALARM (>=3 trips/60s) with pulsing + siren.
POWER: AUTO/ECO/FULL cadence scaling, battery-aware.
"""

import os
import glob
import json
import math
import queue
import random
import re
import shutil
import socket
import struct
import subprocess
import secrets
import tempfile
import threading
import time
import urllib.request
import fcntl
import wave
import datetime
import collections

import tkinter as tk
from tkinter import ttk, scrolledtext

# ------------------------------ CONFIG --------------------------------------

HOST = "0.0.0.0"
DECOY_PORTS = [1337, 4444, 8080, 31337]
FORGE_PORT = 2222              # Eboshi's Forge — the tatara honeypot (log-only)

# ── HOWL'S MOVING CASTLE (3.5.36): the Castle Doctrine — anti-  ──
# ── fingerprint rotation. The den changes its silhouette every   ──
# ── hour so a hunter correlating banners across visits never    ──
# ── sees the same castle twice. Plausible versions only — a     ──
# ── castle that looks like nothing is as loud as a banner that  ──
# ── never changes.                                              ──
CASTLE_SSH_FORMS = [
    "SSH-2.0-OpenSSH_9.6",
    "SSH-2.0-OpenSSH_9.9",
    "SSH-2.0-OpenSSH_8.9p1 Ubuntu-3ubuntu0.10",
    "SSH-2.0-OpenSSH_9.2p1 Debian-2+deb12u3",
    "SSH-2.0-OpenSSH_10.0",
]
CASTLE_WEB_FORMS = [
    "nginx/1.24.0",
    "nginx/1.26.2",
    "Apache/2.4.62 (Debian)",
    "Apache/2.4.58 (Unix)",
    "lighttpd/1.4.76",
]

def castle_form(forms, salt=""):
    """Pick today's silhouette: deterministic per hour so the whole
    den presents ONE consistent castle at a time, but the castle
    itself moves on the hour. The witch's henchmen can't follow
    what won't hold still."""
    slot = int(time.time() // 3600)
    pick = (slot + len(forms) + sum(ord(c) for c in salt)) % len(forms)
    return forms[pick]
MIRROR_PORT = 5555             # The Mirror — echoes the intruder's own payload back
LOG_FILE = os.path.expanduser("~/wraith_wire_log.txt")
CONFIG_DIR = os.path.expanduser("~/.config/wraith_wire")


# 3.6.0 GEO FRESHNESS: databases are month-stamped on disk; the resolver
# picks the NEWEST matching file, so a monthly refresh is a drop-in —
# download, decompress, done. No code ever points at a stale month again.
def _geo_newest(prefix):
    import glob as _glb
    cands = sorted(_glb.glob(os.path.join(CONFIG_DIR, "geo", prefix + "-*.mmdb")))
    return cands[-1] if cands else os.path.join(CONFIG_DIR, "geo",
                                                prefix + "-2026-12.mmdb")
REGISTRY_FILE = os.path.expanduser("~/.config/wraith_wire/registry.json")
UDP_NOISE_CEILING = 20000
EGRESS_URL = "https://ipinfo.io/json"
TRIP_WINDOW = 60
TRIP_THRESHOLD = 3
FEED_LIMIT = 4000
IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")

# ---- brand palette (FOXCRAFT 2.0 — fox-in-the-night-city) -----------------------
# The fox left the forest for a neon skyline; her fire stayed amber.
BG     = "#0a0b10"    # night asphalt — blue-black city void
PANEL  = "#121522"    # smoked glass — rain-slick windows (frost-nudged 3.7.3)
CARD   = "#141828"    # downtown card — streetlight-lit brick (3.7.3)
EDGE   = "#3d4a78"    # rooftop rim — lit signage edge (brightened 3.7.3)
FG     = "#e8ecf4"    # moonlit sign-white text
GRAY   = "#8b93b0"    # fog-gray dim — distant traffic
ACCENT = "#e8842a"    # fox-fire orange (brand core — kept, the fox stays)
ACCENT2= "#aef7c8"    # kodama neon-mint (brightened 3.7.3)
GREEN  = "#2bf59b"    # pine-mint — grid-green life
YELLOW = "#ffc94d"
RED    = "#ff3d6e"    # cursed-wound red (alarm stays alarming)
CYAN   = "#27e0ff"    # (retired — superseded by the amber city glow of FOXCRAFT 2.0)
NEONG  = "#27e0ff"    # neon-cyan — feed tab glow / title flicker
AMBER  = "#ffb340"    # sodium-amber — signage halos
PLASMA = "#7a5cff"    # plasma-violet — council-ripple rings
HEXBG  = "#0c1420"    # hex rain backdrop

LEVEL_COLORS = {"INFO": GREEN, "WARN": YELLOW, "TRIP": RED}
MONO = "DejaVu Sans Mono"

PERSIST_FILES = [
    os.path.expanduser("~/.ssh/authorized_keys"),
    os.path.expanduser("~/.bashrc"),
    os.path.expanduser("~/.profile"),
    "/etc/passwd",
    "/etc/crontab",
    # 3.5.38.12 WIDENED WATCH: shells, shells, everywhere — every rc an
    # implant could source at next login, plus the classic sudoers arena.
    os.path.expanduser("~/.bash_profile"),
    os.path.expanduser("~/.bash_login"),
    os.path.expanduser("~/.zshrc"),
    os.path.expanduser("~/.bash_logout"),
    "/etc/sudoers",
]
PERSIST_DIRS = [
    "/etc/cron.d",
    os.path.expanduser("~/.config/systemd/user"),
    os.path.expanduser("~/.ssh"),
    # 3.5.38.12 WIDENED WATCH: the camo-storage corners — tonight's red
    # team proved implants hide in places with innocent names.
    "/etc/profile.d",
    "/etc/cron.daily",
    os.path.expanduser("~/.cache/unit-files"),
    os.path.expanduser("~/.config/autostart"),
]

# CANARY: honeyfiles for insider/read-threat detection (inotify-watched)
# NOTE: directory name is deliberately mundane — a trap labeled "trap" is not a trap.
CANARY_DIR = os.path.expanduser("~/Documents/personal")
EVIDENCE_DIR = os.path.expanduser("~/pentools/evidence")   # Giving Grove forensic vault
AUDIO_LOCK = "/tmp/wraith_audio_stage.lock"                # one-voice stage: all emitters serialize here
CANARY_FILES = {
    "passwords.txt": "NOTE TO SELF: rotate these quarterly!\n"
                     "ghost@mailbox.org : Hunter2!Fall2026\n"
                     "vpn-admin : Recon-Fox-2026!\n"
                     "backup-server : sp3ctr4l-w1re!\n",
    "banking_info.txt": "FIRST NATIONAL CHECKING\nacct: 0043917255\nrouting: 011400071\n"
                        "LAST PASSWARD: foxden2026\n",
    "tax_return_2026.txt": "FORM 1040 SUMMARY (DRAFT)\nAGI: 41,207 USD\n"
                           "SSN on file with accountant: xxx-xx-1984\n",
    "wifi_router_admin.txt": "Router admin: admin / ChangeMe-2026!\n"
                             "WPA passphrase on file in basement safe.\n",
    "private_keys.txt": "-----BEGIN FAKE PRIVATE KEY-----\n"
                       "AAAB3Th1c0lzVmFrZQ==\n"
                       "-----END FAKE PRIVATE KEY-----\n",
}

# ------------------------------ IP INTELLIGENCE ------------------------------

class IpIntel:
    """Persistent whitelist / blacklist / bounced registry."""

    def __init__(self, path=REGISTRY_FILE):
        self.path = path
        self.data = {"whitelist": [], "blacklist": [], "bounced": [],
                     # 3.5.25 GRAYLIST: watched with prejudice — louder logs,
                     # visit counting, but no instant-alarm, no bounce.
                     # The middle tier between friend and exile.
                     "graylist": [], "visits": {},
                     "pairs": {}, "sessions": {}, "last_contact": {}, "ports_seen": {}}
        self.lock = threading.Lock()   # 4 decoy workers + UI thread share this
        self.load()

    def load(self):
        try:
            if os.path.exists(self.path):
                with open(self.path) as f:
                    loaded = json.load(f)
                for k in self.data:
                    if isinstance(self.data[k], list) and k in loaded:
                        self.data[k] = loaded.get(k, [])
                    elif isinstance(self.data[k], dict) and k in loaded and isinstance(loaded[k], dict):
                        self.data[k] = loaded[k]
        except Exception:
            pass

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path + ".tmp", "w") as f:
                json.dump(self.data, f, indent=2)
            os.replace(self.path + ".tmp", self.path)   # atomic — no torn registry
        except Exception:
            pass

    def add(self, bucket, ip):
        ip = ip.strip()
        if not ip or ip in self.data[bucket]:
            return False
        # an IP lives in exactly one bucket — remove from others
        for b in self.data:
            if ip in self.data[b]:
                self.data[b].remove(ip)
        self.data[bucket].append(ip)
        self.save()
        return True

    def remove(self, bucket, ip):
        if ip in self.data[bucket]:
            self.data[bucket].remove(ip)
            self.save()
            return True
        return False

    def count_visit(self, ip):
        """Increment and return the visit count for an IP (repeat-offender memory)."""
        v = self.data.setdefault("visits", {})
        n = v.get(ip, 0) + 1
        v[ip] = n
        self.data.setdefault("last_contact", {})[ip] = int(time.time())
        self.save()
        return n

    def touch_pair(self, ip_a, ip_b):
        """Shared-fate counter for two probe sources behaving as one campaign."""
        key = "{}+{}".format(*sorted((ip_a, ip_b)))
        p = self.data.setdefault("pairs", {})
        p[key] = p.get(key, 0) + 1
        self.save()
        return p[key]

    def touch_session(self, ip):
        """Per-IP live-session token: rotates every fresh contact.
        secrets, not random — these tokens claim to identify contacts."""
        import secrets as _secrets
        s = self.data.setdefault("sessions", {})
        token = "WW-" + "".join(_secrets.choice("ABCDEF0123456789") for _ in range(12))
        s[ip] = token
        self.save()
        return token

    def forced_entry(self, ip):
        """Escalation ladder keyed to total visit count (cold-reading the tapper)."""
        v = self.data.get("visits", {}).get(ip, 0)
        gap = ""
        lc = self.data.get("last_contact", {}).get(ip)
        if lc:
            hrs = (time.time() - lc) / 3600.0
            gap = " (last seen {}h ago)".format(round(hrs, 1)) if hrs > 1 else ""
        if v <= 1:
            return "First Contact"
        elif v == 2:
            return "Repeat Caller"
        elif v <= 5:
            return "Regular Visitor"
        elif v <= 12:
            return "Persistent Presence"
        return "Priority Target"

    def classify(self, ip):
        if ip in self.data["whitelist"]:
            return "friendly"
        if ip in self.data["blacklist"]:
            return "hostile"
        if ip in self.data["graylist"]:
            return "gray"
        if ip in self.data["bounced"]:
            return "bounced"
        # 3.6.4 PAIRS MAP: classify_mac is the real door — an IPv6
        # link-local never contains a MAC string, so substring matching
        # can never correlate them. Sensors that HOLD the MAC call
        # classify_mac directly.
        return "unknown"

    def classify_mac(self, mac):
        """3.6.4: household hardware graylisted by MAC (the printer
        doctrine) classifies by hardware identity, not by whichever
        address it wears today. Returns the pairs-map tier, or None
        when the MAC is unlisted."""
        try:
            pairs = self.data.get("pairs", {})
            tier = pairs.get(mac)
            if tier == "gray":
                return "gray"
            if tier == "white":
                return "friendly"
            if tier == "black":
                return "hostile"
        except Exception:
            pass
        return None

# ------------------------------ SOUND ENGINE ---------------------------------

class WraithAudio:
    """Synthesizes alarm tones to temp WAVs at startup; plays via system player.
    Voice-over mode: soft female espeak-ng announcements layered under alarms."""

    VOICE_ARGS = ["-v", "en-gb+f4", "-s", "135", "-p", "75", "-a", "170", "-k", "15"]

    def __init__(self):
        self.enabled = bool(shutil.which("pw-play") or shutil.which("paplay")
                            or shutil.which("aplay"))
        self.voice_enabled = (bool(shutil.which("espeak-ng")) or
                              os.path.exists(os.path.expanduser("~/piper/piper/piper"))) \
                             and self.enabled
        self.piper_bin = os.path.expanduser("~/piper/piper/piper")
        # 3.9.1 THE COMMANDRESS: the fox takes Alba — en_GB-alba-medium,
        # posh British female at command pace (0.95, crisp). She chairs
        # the council, so her voice wears the crown. siwis and Amy both
        # retired with honors; their configs preserved in the voices dir.
        self.piper_model = os.path.expanduser(
            "~/piper/voices/en_GB-alba-medium.onnx")
        self.use_piper = os.path.exists(self.piper_bin) and os.path.exists(self.piper_model)
        self._voice_lock = threading.Lock()
        # 2.4 PROGRESS HUD + TONES-OFF defaults (operator directive)
        self.tones_on = False        # all event tones muted; speech stays
        self._prog_last = 0.0
        self._prog_events = 0        # events seen since last status tick
        self._prog_done = 0          # lifetime processed events
        # live HUD state
        self._hud_n = 0
        self._hud_last_cpu = (0.0, 0.0)
        self._hud_cpu_pct = 0.0
        self._hud_rss = 0
        self._last_voice = 0.0
        self.tmpdir = None
        if self.enabled:
            try:
                self.tmpdir = tempfile.mkdtemp(prefix="wraithwire_")
                # --- v1.64 RADAR FAMILY — operator's chosen identity ---
                # One _ping() voice, four registers, graded per v1.60 ruling.
                # chirp (INFO): GEIGER SCAN — soft ticking beam
                self.chirp = self._wav("chirp", self._geiger_scan(vol=0.24))
                # kodama (armed INFO): CLASSIC SONAR — the Hollywood ping + echo
                self.kodama = self._wav("kodama", self._sonar_classic(vol=0.36))
                # warn: DOUBLE CONFIRM — two crisp pings, 'verify'
                self.warn = self._wav("warn", self._double_confirm(vol=0.36))
                # trip: SUBMARINE DEEP — low slow ping, long tail
                self.trip = self._wav("trip", self._submarine_deep(vol=0.44))
                # siren: the Shishigami drone, scaled to a presence swell —
                # reserved for sustained alarm state, quieter than v1.58
                self.siren = self._wav("siren", self._shishigami(vol=0.45))
            except Exception:
                self.enabled = False

    @staticmethod
    def speakable(raw):
        """Strip markup/brackets/ISO stamps from event text so speech is clear."""
        t = re.sub(r"\[[0-9:]+\]", "", raw)            # [17:55:01] stamps
        t = re.sub(r"\[[A-Za-z0-9\-/]+\]", " ", t)     # [DECOY] etc.
        t = t.replace("—", " ").replace("->", "to")
        # ports and long numbers spoken as digit pairs
        def digits(m):
            d = m.group(0)
            return " ".join(d[i:i+2] for i in range(0, len(d), 2)) if len(d) > 3 else d
        t = re.sub(r"\bport (\d+)\b", r"port \1", t)
        t = re.sub(r"(?<![A-Za-z])(\d{4,5})(?![A-Za-z])", digits, t)
        # 3.5.21: pack voice convention — IPs spoken digit by digit
        # (was "an address"; the operator wants to HEAR who it is)
        t = re.sub(r"(\d{1,3}\.){3}\d{1,3}",
                   lambda m: " dot ".join(
                       " ".join(c for c in o) for o in m.group(0).split(".")),
                   t)
        t = re.sub(r"/home/[a-z]+/[^\s]+", "a protected file", t)
        t = re.sub(r"/etc/[^\s]+", "a system file", t)
        t = re.sub(r"\s+", " ", t).strip(" .-")
        if len(t) > 110:
            t = t[:110].rsplit(" ", 1)[0]
        return t if t else "Attention."

    def say(self, text, min_gap=6.0):
        """Soft female voice-over via espeak-ng, throttled to avoid chatter."""
        if not self.voice_enabled:
            return
        now = time.time()
        if now - self._last_voice < min_gap:
            return
        with self._voice_lock:
            self._last_voice = now
            def _dbg(msg):
                try:
                    with open(LOG_FILE, "a") as f:
                        f.write("{} [VDBG] {}\n".format(
                            datetime.datetime.now().isoformat(), msg))
                except OSError:
                    pass
            _dbg("SAY ENTER ve={} piper={} en={}".format(
                self.voice_enabled, self.use_piper, self.enabled))
            try:
                text = self.speakable(text)
                if self.use_piper:
                    wav = os.path.join(self.tmpdir, "voice_{}.wav".format(int(now * 1000)))
                    with open(wav, "wb") as f:
                        subprocess.run(
                            [self.piper_bin, "-m", self.piper_model, "-f", wav],
                            input=text.encode(), stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, timeout=15)
                    sz = os.path.getsize(wav)
                    _dbg("PIPER DONE size={}".format(sz))
                    if sz > 44:
                        self.play(wav)
                        _dbg("PLAY SPAWNED")
                        threading.Timer(12, lambda p=wav: (
                            __import__("os").unlink(p)
                            if __import__("os").path.exists(p) else None)).start()
                        return
                    _dbg("WAV TOO SMALL — falling back to espeak")
                subprocess.Popen(
                    ["espeak-ng"] + self.VOICE_ARGS + [text],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception as e:
                try:
                    with open(LOG_FILE, "a") as f:
                        f.write("{} [VOICE-ERR] {} | use_piper={} enabled={} voice_enabled={}\n".format(
                            datetime.datetime.now().isoformat(), repr(e),
                            self.use_piper, self.enabled, self.voice_enabled))
                except OSError:
                    pass

    @staticmethod
    def _samples(pairs, vol=1.0, rate=44100):
        data = []
        for freq, dur in pairs:
            n = int(rate * dur)
            for i in range(n):
                if freq <= 0:
                    data.append(0)
                    continue
                env = min(1.0, (n - i) / (rate * 0.01), i / (rate * 0.005))
                data.append(int(vol * env * 0.6 * 32767 * math.sin(2 * math.pi * freq * i / rate)))
        return data

    def _tone(self, pairs, vol=1.0):
        return self._samples(pairs, vol)

    def _sweep(self, f0, f1, dur, vol=1.0):
        rate = 44100
        n = int(rate * dur)
        return [int(vol * 0.6 * 32767 * math.sin(2 * math.pi * (f0 + (f1 - f0) * (i / n)) * i / rate))
                for i in range(n)]

    def _woodblock(self, freq, dur, vol=1.0):
        """A hollow wooden tok — percussion physics per the alarm saga:
        pitch drop + fast decay + attack click. A block of the forest,
        not a sine in disguise. Symmetric clamp (v1.58's lesson)."""
        import random as _rnd
        rate = 44100
        rng = _rnd.Random(hash(freq) & 0xffff)      # deterministic per pitch
        out = []
        n = int(rate * dur)
        phase = 0.0
        for i in range(n):
            t = i / rate
            f = freq * (1.0 + 0.35 * math.exp(-t * 40))   # sharp pitch drop
            phase += 2 * math.pi * f / rate
            env = math.exp(-t * 28)                         # wood decays fast
            click = (rng.random() * 2 - 1) * math.exp(-t * 300) * 0.5
            s = math.sin(phase) + 0.4 * math.sin(2 * phase) + click
            out.append(int(max(-32768, min(32767, vol * 32767 * 0.9 * env * s))))
        return out

    # ---- v1.61 CYBER CAST — the operator's audition picks (7, 1, 8, 5) ----

    def _scanline(self, vol=0.3):
        """CRT sweep (audition #7): soft high sweep, quiet and clinical.
        JOB: INFO chirp — the system noticing something, politely."""
        rate = 44100
        dur = 0.35
        n = int(rate * dur)
        out = []
        for i in range(n):
            t = i / rate
            f = 600 + 2200 * (i / n)
            out.append(int(max(-32768, min(32767,
                vol * 32767 * math.sin(2 * math.pi * f * t) * math.sin(math.pi * i / n)))))
        return out

    def _radar_ping(self, vol=0.42):
        """Sonar sweep with echo (audition #1): 'target acquired.'
        JOB: TRIP — the tripwire's own voice. On-brand to the bone."""
        rate = 44100
        n = int(rate * 0.28)
        seg = []
        for i in range(n):
            t = i / rate
            f = 420 + 900 * (i / n)
            env = math.exp(-t * 14)
            seg.append(int(max(-32768, min(32767, vol * 32767 * env *
                                             math.sin(2 * math.pi * f * t)))))
        echo = [int(x * 0.35) for x in seg]
        return seg + [0] * int(rate * 0.15) + echo

    def _decrypt(self, vol=0.32):
        """Crystalline ascending blips (audition #8): 'access granted.'
        JOB: WARN — new intel confirmed, worth a glance, never a shock."""
        rate = 44100
        out = []
        for f, d in ((1046, 0.09), (1568, 0.14)):
            n = int(rate * d)
            for i in range(n):
                t = i / rate
                s = (math.sin(2 * math.pi * f * t) + 0.3 * math.sin(4 * math.pi * f * t))
                out.append(int(max(-32768, min(32767,
                    vol * 32767 * s * math.exp(-t * 10)))))
            out += [0] * int(rate * 0.04)
        return out

    def _uplink(self, vol=0.26):
        """Modem-descendant warble (audition #5): connection texture.
        JOB: armed INFO (kodama) — the grid humming its readiness."""
        rate = 44100
        dur = 0.55
        n = int(rate * dur)
        out = []
        for i in range(n):
            t = i / rate
            f = 950 + 450 * math.sin(2 * math.pi * 18 * t)
            out.append(int(max(-32768, min(32767,
                vol * 32767 * math.sin(2 * math.pi * f * t) *
                (0.3 + 0.7 * math.exp(-t * 3))))))
        return out

    # ---- v1.64 RADAR FAMILY — the operator's chosen identity ----

    def _ping(self, f, dur, vol, decay=8):
        """Warm radar ping: soft-attacked sine (no click), exponential
        tail, gentle octave warmth. Every radar sound shares this one
        voice — a family by construction."""
        n = int(44100 * dur)
        out = []
        a = max(int(44100 * 0.015), 1)
        for i in range(n):
            t = i / 44100
            env = min(i / a, 1.0) * math.exp(-t * decay)
            out.append(int(max(-32768, min(32767, vol * 32767 * env *
                       (math.sin(2 * math.pi * f * t)
                        + 0.2 * math.sin(4 * math.pi * f * t))))))
        return out

    def _geiger_scan(self, vol=0.24):
        """INFO: eight soft rapid ticks — the idle beam sweeping."""
        out = []
        for _ in range(8):
            out += self._ping(1560, 0.05, vol, decay=40) + [0] * int(44100 * 0.045)
        return out

    def _sonar_classic(self, vol=0.36):
        """Armed INFO: the Hollywood ping + echo — radar's iconic voice."""
        p = self._ping(660, 0.55, vol, decay=6)
        return p + [0] * int(44100 * 0.18) + [int(x * 0.35) for x in p]

    def _double_confirm(self, vol=0.36):
        """WARN: two crisp quick pings — 'contact confirmed, verify.'"""
        p = self._ping(880, 0.22, vol, decay=12)
        return p + [0] * int(44100 * 0.10) + p

    def _submarine_deep(self, vol=0.44):
        """TRIP: the low slow ping, long mysterious tail — deep water
        closes over the event. Weight without menace."""
        return self._ping(220, 0.9, vol, decay=3.5)

    def _wind_whisper(self, vol=0.15, dur=0.9):
        """Wind through leaves: filtered noise with a slow breathing
        envelope — no pitch, no melody, nothing to startle. The sound
        of the forest simply being there. Barely-there by design."""
        import random as _rnd
        rate = 44100
        rng = _rnd.Random(1937)
        n = int(rate * dur)
        out = []
        prev = 0.0
        for i in range(n):
            t = i / rate
            raw = rng.random() * 2 - 1
            prev = prev * 0.93 + raw * 0.07      # low-pass: leaves, not static
            breath = 0.5 + 0.5 * math.sin(math.pi * i / n)   # soft in and out
            out.append(int(max(-32768, min(32767, vol * 32767 * prev * breath))))
        return out

    def _bronze_bell(self, freq, dur, vol=1.0):
        """A temple bell: fundamental + octave + fifth partials, struck-attack
        with exponential decay. Deep, resonant, patient — the forest's
        'attention' rather than an electronic nag."""
        rate = 44100
        n = int(rate * dur)
        out = []
        for i in range(n):
            t = i / rate
            env = math.exp(-t * 3.5) * min(1.0, t * 80)     # fast attack, long tail
            strike = math.exp(-t * 22)                      # initial metallic clank
            s = (math.sin(2 * math.pi * freq * t)
                 + 0.55 * math.sin(2 * math.pi * freq * 2.0 * t)   # octave
                 + 0.30 * math.sin(2 * math.pi * freq * 2.99 * t)  # ~fifth
                 + 0.18 * math.sin(2 * math.pi * freq * 4.2 * t))  # upper shimmer
            out.append(int(min(32767, vol * 0.62 * 32767 * (s * env + 0.35 * strike))))
        return out

    def _nightwalker(self, pulses=2, vol=0.98):
        """The Nightwalker's footsteps — v1.58 MIDRANGE HOOF.
        v1.57's kick swept 230->60Hz: real drum physics, wrong speaker —
        the operator heard NOTHING because the energy sat below the
        ThinkPad's reproduction floor. The 440Hz datum said it plainly:
        this hardware speaks midrange. Hoof now = hollow midrange knock:
        pitch sweep 380->150Hz (the DROP still reads as impact), strong
        2nd/3rd harmonics carrying most energy in the 400-900Hz band,
        sharp noise attack, fast decay. Heavy footsteps, not deep ones."""
        import random as _rnd
        rate = 44100
        rng = _rnd.Random(1937)
        out = []
        pulse_dur = 0.22
        gap = 0.30
        for p in range(pulses):
            phase = 0.0
            n = int(rate * pulse_dur)
            for i in range(n):
                t = i / rate
                f = 150 + 230 * math.exp(-t * 22)            # 380 -> 150, fast drop
                phase += 2 * math.pi * f / rate
                env = math.exp(-t * 13)                      # percussive decay
                body = math.sin(phase)
                harm = 0.8 * math.sin(2 * phase) + 0.5 * math.sin(3 * phase)
                click = (rng.random() * 2 - 1) * math.exp(-t * 220) * 0.7
                s = (0.9 * body + harm * math.exp(-t * 18) + click)
                out.append(int(max(-32768, min(32767, vol * 32767 * 0.92 * env * s))))
            out.extend([0] * int(rate * gap))
        return out

    def _shishigami(self, vol=0.85):
        """The deer god's swell: a rising drone that GROWS, with breathing
        warble. v1.56: harmonic stack (220Hz body + 440/660 partials),
        normalized to ~75% peak — audible on laptop speakers per the
        operator's measured acceptance test."""
        rate = 44100
        dur = 4.5
        n = int(rate * dur)
        out = []
        norm = 1.0 / (1.0 + 0.6 + 0.35)
        for i in range(n):
            t = i / rate
            prog = i / n
            swell = min(1.0, (t / 2.5) * (0.45 + 0.55 * prog))   # starts ~half, grows
            fade = math.exp(-max(0.0, t - 3.2) * 4.0)            # tail decay
            warble = 1.0 + 0.12 * math.sin(2 * math.pi * 0.9 * t)
            s = (math.sin(2 * math.pi * 220 * t)                  # deep body
                 + 0.6 * math.sin(2 * math.pi * 440 * t)          # octave
                 + 0.35 * math.sin(2 * math.pi * 660 * t))        # shimmer
            out.append(int(max(-32768, min(32767, vol * 32767 * 0.85 *
                               (swell * fade * warble * norm * s)))))
        return out

    def _wav(self, name, samples):
        path = os.path.join(self.tmpdir, name + ".wav")
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(44100)
            w.writeframes(struct.pack("<%dh" % len(samples), *samples))
        return path

    def play(self, path):
        """Play through the ONE-STAGE audio lock: flock on a shared lockfile
        serializes all emitters — fox speech, chirps, warn tones, siren, AND
        the owl's briefings (he obeys the same lock). No more overlapping
        voices; the forest speaks one at a time, however urgent."""
        if not self.enabled:
            return
        for exe in ("pw-play", "paplay", "aplay"):
            player = shutil.which(exe)
            if player:
                def _locked_play(player=player, path=path):
                    try:
                        fd = os.open(AUDIO_LOCK, os.O_CREAT | os.O_RDWR)
                        try:
                            fcntl.flock(fd, fcntl.LOCK_EX)
                            subprocess.run(
                                [player, path],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=300)
                        finally:
                            fcntl.flock(fd, fcntl.LOCK_UN)
                            os.close(fd)
                    except Exception:
                        pass
                # dedicated audio thread per call so waiting on the lock
                # never blocks a sensor loop
                threading.Thread(target=_locked_play, daemon=True).start()
                return

# ------------------------------ SENSOR CORE ---------------------------------

# ------------------------------ REMOTE ALERTING ------------------------------

class RemoteAlert:
    """Pushes TRIP events to the operator's phone via ntfy over HTTPS.
    Privacy model: the topic name IS the secret (secrets-generated, stored
    locally). No account, no third-party identity, works through VPN exit.
    Failed pushes spool to disk; a daemon flusher retries with backoff."""

    def __init__(self, config_dir):
        self.cfg_path = os.path.join(config_dir, "remote_alert.json")
        self.spool_dir = os.path.join(config_dir, "spool")
        self.lock = threading.Lock()
        self._last_push = 0.0
        cfg = self._load()
        self.topic = cfg.get("topic")
        self.server = cfg.get("server", "https://ntfy.sh")
        self.enabled = bool(cfg.get("enabled", False))  # OPT-IN: a fresh install
        # never phones home until the operator turns remote alerts on
        # and reads the topic secret aloud to their phone.
        if not self.topic:
            self.topic = "wraith-" + secrets.token_hex(8)
            self._save({"topic": self.topic, "server": self.server,
                       "enabled": self.enabled})
        threading.Thread(target=self._flusher, daemon=True,
                         name="alert-flusher").start()

    def _load(self):
        try:
            with open(self.cfg_path) as f:
                return json.load(f)
        except Exception:
            return {}

    def _save(self, cfg):
        try:
            os.makedirs(os.path.dirname(self.cfg_path), exist_ok=True)
            with open(self.cfg_path + ".tmp", "w") as f:
                json.dump(cfg, f, indent=2)
            os.replace(self.cfg_path + ".tmp", self.cfg_path)
            os.chmod(self.cfg_path, 0o600)   # topic = secret: keep it private
        except Exception:
            pass

    def notify(self, level, tag, text):
        """Rate-limited fire-and-forget: spool on any failure, never raise."""
        if not self.enabled or not self.topic:
            return
        now = time.time()
        if now - self._last_push < 20:      # max ~3 pushes/min — storm shield
            return
        self._last_push = now
        body = "[{}] {} {}".format(level, tag, text)
        threading.Thread(target=self._push, args=(body,), daemon=True).start()

    def _send(self, body):
        """Raw HTTPS attempt. NEVER spools — callers decide what failure means.
        (2.7.1: the old _push spooled on failure, and the flusher re-called it,
        so every retry doubled the queue — the self-replicating spool storm.)"""
        req = urllib.request.Request(
            "{}/{}".format(self.server, self.topic),
            data=body.encode(),
            headers={"Title": "WRAITH WIRE — TRIPWIRE",
                     "Priority": "high", "Tags": "rotating_light"})
        urllib.request.urlopen(req, timeout=8)
        return True

    def _spool_write(self, body):
        try:
            os.makedirs(self.spool_dir, exist_ok=True)
            # 2.7.1: epoch-ms alone collided (two pushes in one ms overwrite);
            # random suffix guarantees uniqueness — no pigeon ever lost
            name = "{}-{}.msg".format(int(time.time() * 1000),
                                       secrets.token_hex(4))
            with open(os.path.join(self.spool_dir, name), "w") as f:
                f.write(body)
        except Exception:
            pass

    def _push(self, body):
        """Notify path: send once; spool ONLY on first failure, never on retry."""
        try:
            return self._send(body)
        except Exception:
            self._spool_write(body)
            return False

    SPOOL_CAP = 500       # 2.7.1: storms get pruned, not archived

    def _flusher(self):
        """Retry spooled pushes with patient backoff — nothing vanishes,
        but nothing multiplies either (2.7.1: the self-replicating-spool
        bug born when the flusher's failed retries re-spooled)."""
        backoff = 60
        while True:
            time.sleep(backoff)
            try:
                if not os.path.isdir(self.spool_dir):
                    continue
                names = [n for n in os.listdir(self.spool_dir)
                         if n.endswith(".msg")]
                if len(names) > self.SPOOL_CAP:
                    # prune oldest overflow: dead pigeons don't breed
                    for name in sorted(names)[:-self.SPOOL_CAP]:
                        try:
                            os.unlink(os.path.join(self.spool_dir, name))
                        except Exception:
                            pass
                    names = names[-self.SPOOL_CAP:]
                sent_any = False
                for name in names:
                    path = os.path.join(self.spool_dir, name)
                    with open(path) as f:
                        body = f.read().strip()
                    if body:
                        try:
                            self._send(body)      # raw send — NEVER re-spools
                            sent_any = True
                        except Exception:
                            break                  # server still down — back off
                    try:
                        os.unlink(path)           # delivered — release the pigeon
                    except Exception:
                        pass
                backoff = 60 if sent_any else min(backoff * 2, 1800)
            except Exception:
                pass


# ============ 2.9.5 FLOOD GUARD (red-team trilogy patch) ====================
# A botnet storming the armed ports could spawn one thread per connection,
# unbounded. Admission control: each listener gets a generous budget of
# concurrent sessions; excess connections are logged-and-closed instantly
# (attackers lose the surface before they gain a foothold).
import threading as _tg
_SESSION_BUDGET = 12
_FLOOD_GUARDS = {}

def _flood_guard(key):
    """Per-listener admission semaphore, created lazily, thread-safe."""
    lock = _tg.Lock()
    with lock:
        sem = _FLOOD_GUARDS.setdefault(key, _tg.Semaphore(_SESSION_BUDGET))
    return sem


# ---- 3.5.2 HOME RING (module-level): the touch happened HERE ----
# SensorHub workers and the UI live in different classes; the v2.5
# class-bound _geo_pin_home raised AttributeError inside SensorHub,
# silently swallowed -> home_hits stayed 0 since the MAP tab shipped.
GEO_HOME_LEDGER = os.path.expanduser("~/.config/wraith_wire/geopins.json")
_GEO_HOME_LOCK = threading.Lock()


def _geo_pin_home(tag):
    """Ring the den's fox-fire circle: counted, timestamped, never foreign."""
    with _GEO_HOME_LOCK:
        try:
            d = {}
            try:
                with open(GEO_HOME_LEDGER) as f:
                    d = json.load(f)
            except Exception:
                d = {}
            d["home_hits"] = d.get("home_hits", 0) + 1
            d["home_last"] = "{} {}".format(
                datetime.datetime.now().strftime("%m-%d %H:%M"), tag)
            tmp = GEO_HOME_LEDGER + ".tmp"
            with open(tmp, "w") as f:
                json.dump(d, f, indent=1)
            os.replace(tmp, GEO_HOME_LEDGER)
        except Exception:
            pass


class SensorHub:
    """Eight threaded sensors. Publishes (level, tag, text) to the UI queue."""

    def __init__(self, out_q: queue.Queue, ipm: IpIntel = None):
        self.q = out_q
        self.ipm = ipm
        self.stop = threading.Event()
        self.scale = 1.0
        self.enabled = {k: True for k in
                        ("decoy", "watchdog", "neighbor", "session",
                         "usb", "persist", "route", "egress", "canary", "forge")}
        self.stats = {k: {"count": 0, "note": "standby", "alive": False}
                      for k in self.enabled}
        self._decoy_socks = []
        self._last_sessions = set()
        self._known_macs = {}
        self._usb_known = set()
        self._persist_state = {}
        self._prev_route = None
        self._prev_egress = None
        self._arm_ready_lock = threading.Lock()
        self._arm_ready_count = 0
        self._arm_say = None
        self.geo_queue = queue.Queue()
        self.ui_geo_callback = None  # UI sets this: callable(ip, port)
        self.alert = RemoteAlert(CONFIG_DIR)   # push TRIPs to the operator's Pixel

    # -- the claw: decide, record, never strike unbidden -------------------
    def claw_consider(self, ip, origin):
        """3.6.0 DETECT->RESPOND. Every hostile contact earns a verdict,
        but doctrine is sovereign: the claw NEVER auto-arms. Default is
        SHADOW — verdicts are spoken to the feed and spooled to
        claw_spool.json, where the operator applies them (wraith_claw_exec).
        Touch ~/.config/wraith_wire/claw.live to arm enforcement; the
        operator is always the final authority on who gets dropped.
        House rules: private/loopback/link-local are exempt (the claw
        does not strike inside the house); family (friendly/gray/bounced)
        are exempt; one verdict per source per ten minutes."""
        try:
            import ipaddress as _ia
            addr = _ia.ip_address(ip)
            # 3.6.0 GATE FIX (caught live by the break battery): the first
            # draft used bare is_private, which ALSO swallows TEST-NET
            # (203.0.113/24) and CGNAT (100.64/10) — spaces where real
            # hostiles can live (the blacklisted 203.0.113.66 is itself
            # TEST-NET). The claw exempts only what genuinely cannot
            # route to the den: loopback, link-local, true RFC1918,
            # and IPv6 unique-local. Everything else gets a verdict.
            _exempt = (addr.is_loopback or addr.is_link_local
                       or addr in _ia.ip_network("10.0.0.0/8")
                       or addr in _ia.ip_network("172.16.0.0/12")
                       or addr in _ia.ip_network("192.168.0.0/16")
                       or addr in _ia.ip_network("fc00::/7"))
            if _exempt:
                return
        except ValueError:
            return
        try:
            cls = self.classify_ip(ip)
        except Exception:
            return
        if cls in ("friendly", "gray", "bounced"):
            return
        now = time.time()
        la = getattr(self, "_claw_last", {})
        if now - la.get(ip, 0.0) < 600:
            return
        la[ip] = now
        self._claw_last = la
        verdict = {"ip": ip, "origin": origin,
                   "action": "drop 30m" if cls == "hostile" else "watch",
                   "at": now, "tier": cls}
        spool_p = os.path.join(CONFIG_DIR, "claw_spool.json")
        try:
            import json as _cj
            import fcntl as _cf
            lf = open(spool_p + ".lock", "w")
            try:
                _cf.flock(lf, _cf.LOCK_EX)
                try:
                    spool = _cj.load(open(spool_p))
                    if not isinstance(spool, list):
                        spool = []
                except Exception:
                    spool = []
                spool.append(verdict)
                spool = spool[-200:]
                tmp = spool_p + ".tmp"
                _cj.dump(spool, open(tmp, "w"), indent=1)
                os.replace(tmp, spool_p)
            finally:
                _cf.flock(lf, _cf.LOCK_UN)
                lf.close()
        except Exception:
            pass
        if os.path.exists(os.path.join(CONFIG_DIR, "claw.live")) and \
                verdict["action"] == "drop":
            # enforcement executes in wraith_claw_exec under the operator's
            # sudoers choice — never autonomously from this process.
            self.emit("WARN", "CLAW",
                      "CLAW ARMED — verdict on {} (tier: {}): DROP 30m — "
                      "spooled for the exec runner. Origin: {}.".format(
                          ip, cls, origin))
        else:
            self.emit("INFO", "CLAW",
                      "CLAW SHADOW — {} (tier: {}) would be DROPPED 30m if "
                      "armed. Verdict spooled for review. Origin: {}.".format(
                          ip, cls, origin))
            # 3.6.1: the shadow claw speaks Ged's law — naming without
            # striking. Voice is the UI's, not the hub's — guarded so the
            # sensor thread (headless or desktop) can never crash on speech.
            try:
                _say = getattr(self, "say_cb", None) or getattr(self, "audio", None)
                if _say is not None:
                    _say("The claw has weighed {} and spoken its name. The verdict "
                         "sleeps in the spool until the operator wakes it. The wise "
                         "do not strike in the dark; they remember in it.".format(ip))
            except Exception:
                pass

    # -- plumbing ---------------------------------------------------------
    def emit(self, level, tag, text):
        # 3.5.38.9 EMIT DEDUP: last-resort temporal guard. The 01:48 assault
        # logged an identical CANARY read twice, 728 microseconds apart —
        # double inotify delivery, zero consequences but ugly forensics.
        # Within 2.5s, an identical (level, tag, text) is a suppressed dupe:
        # counts as nothing, logs nowhere, never alerts twice. Root cause
        # was patched at the sensor (10s heal window); this is the seatbelt.
        try:
            sig = (level, tag, text)
            now = time.time()
            if sig == getattr(self, "_last_emit_sig", None) and \
               now - getattr(self, "_last_emit_ts", 0.0) < 2.5:
                return
            self._last_emit_sig = sig
            self._last_emit_ts = now
        except Exception:
            pass
        stat = self.stats.get(tag) or self.stats.get(tag.lower())
        if stat:
            stat["count"] += 1
            stat["note"] = text[:60]
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        self.q.put((level, tag, "[{}] {}".format(stamp, text)))
        # remote alerting: every TRIP goes to the operator's pocket, rate-limited
        if level == "TRIP":
            try:
                self.alert.notify(level, tag, text)
            except Exception:
                pass
        try:
            with open(LOG_FILE, "a") as f:
                f.write("{} [{}] [{}] {}\n".format(
                    datetime.datetime.now().isoformat(), level, tag, text))
        except OSError:
            pass
        # 3.7.1 F2B MIRROR: every TRIP duplicates to the fail2ban spool.
        # SELinux confined fail2ban cannot read under /home, so the
        # court record streams to /var/log/wraith where the wraith-
        # hammer jail drinks it. Graceful decline if unwritable - the
        # wire never breaks over its own evidence plumbing.
        if level == "TRIP":
            try:
                with open("/var/log/wraith/wraith_trips.log", "a") as f:
                    f.write("{} [{}] [{}] {}\n".format(
                        datetime.datetime.now().isoformat(), level, tag, text))
            except OSError:
                pass

    def classify_ip(self, ip):
        return self.ipm.classify(ip) if self.ipm else "unknown"

    def wait(self, base):
        end = time.monotonic() + base * self.scale
        while not self.stop.is_set() and time.monotonic() < end:
            time.sleep(0.2)

    @staticmethod
    def run(cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
        except Exception:
            return ""

    # -- sensor: decoy ------------------------------------------------------
    def hold_tarpit(self, conn, seconds=15):
        """Tarpit: park the tapper's connection, wasting their timeout budget."""
        def _hold():
            try:
                conn.settimeout(seconds)
                deadline = time.time() + seconds
                while time.time() < deadline:
                    try:
                        if not conn.recv(4096):   # they gave up and closed
                            break
                    except Exception:
                        pass                       # timeout tick — keep holding
                    time.sleep(0.5)
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
        threading.Thread(target=_hold, daemon=True).start()

    def _trace_banner(self, ip):
        """Deterrence notice sent back down the wire to whoever tapped us.
        Quick local lookup only — we never stall the accept loop."""
        # geo drama: repeat visitors earn the slow, deliberate trace theater
        traced, city, region, country = False, "?", "?", "?"
        v = self.ipm.data.get("visits", {}).get(ip, 0)
        gap = ""
        lc = self.ipm.data.get("last_contact", {}).get(ip)
        if lc:
            hrs = (time.time() - lc) / 3600.0
            gap = " (last seen {}h ago)".format(round(hrs, 1)) if hrs > 1 else ""
        if v >= 13:
            # LOCKDOWN MODE: Priority Target earned the full-deny banner.
            # Fresh every contact — profiles evolve, paperwork doesn't rest.
            tok = self.ipm.touch_session(ip)
            time.sleep(random.uniform(3.0, 5.0))   # dead-air verdict delay
            return ("\n*** ACCESS DENIED — SECURITY LOCKDOWN ***\n"
                    "source: {ip} (origin: traced, on file)\n"
                    "profile: PRIORITY TARGET — visitor #{n}, escalation ceiling reached\n"
                    "disposition: future contact from this source is refused pending "
                    "operator review.\n"
                    "reference token: {tok}\n"
                    "notice: attempts to re-establish contact are logged, traced, "
                    "and reported to the relevant network operator.\n\n").format(ip=ip, n=v, tok=tok)
        # single ladder truth: forced_entry owns the wording
        read = self.ipm.forced_entry(ip)
        # ---- facts computed once; banner renders them directly (no replace-chains)
        visit_line = "" if v < 2 else (
            "visit: this is contact number {}. you keep coming back. so do we.\n".format(v))
        sweep = len(self.ipm.data.get("ports_seen", {}).get(ip, [])) >= 3
        notice = ("notice: your access pattern indicates a port sweep. "
                  "a full sweep profile has been opened."
                  if sweep else
                  "notice: this host is monitored. further probes will be "
                  "recorded and reported.")
        corr = any(n >= 2 for k, n in self.ipm.data.get("pairs", {}).items()
                   if ip in k.split("+"))
        corr_line = ("\ncorrelation: coordinated-source correlation active — "
                     "linked probe sources are being tracked as one campaign."
                     if corr else "")
        sess_line = ""
        if v >= 2:
            # drama: deliberate dead-air "processing" before the banner lands —
            # the tapper stares at a silent socket while we "chew"
            time.sleep(random.uniform(2.5, 4.0))   # "resolving origin"
            # 2.0 — no wasted drama: skip geo lookups for private-range
            # sources (RFC1918/loopback/link-local). ip-api cannot trace
            # a house; the lookup was 3s of dead-air for LAN tappers.
            import ipaddress as _ipa
            try:
                priv = _ipa.ip_address(ip).is_private or _ipa.ip_address(ip).is_loopback
            except ValueError:
                priv = False
            if not priv:
                try:
                    import urllib.request as _ur
                    import json as _json
                    url = "http://ip-api.com/json/{}?fields=status,country,regionName,city".format(ip)
                    with _ur.urlopen(url, timeout=3) as resp:
                        data = _json.loads(resp.read().decode())
                    if data.get("status") == "success" and not data.get("city") is None:
                        traced, city, region, country = True, (
                            data.get("city", "?"), data.get("regionName", "?"),
                            data.get("country", "?"))
                except Exception:
                    pass
            time.sleep(random.uniform(1.5, 2.5))   # "queueing report"
            tok = self.ipm.touch_session(ip)
            sess_line = ("\nsession token: {tok}\n"
                         "(retain this token — it identifies this "
                         "contact in our records.)").format(tok=tok)
        reg_line = ("\nstatus: classification pending review by operator"
                    if v >= 3 else "")
        return ("\n{header}\n"
                "{source}"
                "profile: {read}{gap}\n"
                "{visit_line}"
                "{notice}{corr_line}\n"
                "{sess_line}"
                "{reg_line}\n\n").format(
            header="*** CONNECTION LOGGED — VISITOR PROFILE ON FILE ***"
                   if v >= 2 else "*** CONNECTION LOGGED ***",
            source="source: {ip} -> {city}, {region}, {country}\n".format(
                ip=ip, city=city, region=region, country=country)
                   if traced else "source: {} (approx. origin traced)\n".format(ip),
            read=read, gap=gap, visit_line=visit_line,
            notice=notice, corr_line=corr_line, sess_line=sess_line,
            reg_line=reg_line)

    # -- FORGE: Eboshi's tatara honeypot (LOG-ONLY — nothing ever executes) --
    def _forge_worker(self):
        """Fake SSH-flavored shell on port 2222. Doctrine: record everything,
        execute nothing. Attacker keystrokes go to the evidence vault."""
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((HOST, FORGE_PORT))
            s.listen(4)
            s.settimeout(1.0)
            self.emit("INFO", "FORGE",
                      "Tatara fire lit on port {} — log-only honeypot. "
                      "Calcifer tends the hearth; the castle wears "
                      "'{}' this hour.".format(
                          FORGE_PORT, castle_form(CASTLE_SSH_FORMS, "forge")))
        except OSError as e:
            self.emit("WARN", "FORGE", "Forge not lit ({}).".format(e))
            return
        while not self.stop.is_set():
            try:
                conn, addr = s.accept()
                who = addr[0]
                # 3.5.35 MKULTRA-BLUEBIRD sentinel (Kodama patience
                # ledger): paced knocks evade the 60s escalation window
                # but not cumulative memory. Visit #PATIENCE_LIMIT from
                # one source promotes it to graylist attention — the
                # quiet chronic visitor becomes a watched one.
                if not (who.startswith("127.") or who == "::1"):
                    try:
                        _vis = self.ipm.count_visit(who) + 1
                        _PATIENCE_LIMIT = 12
                        # 3.5.35.1 fix: '>=' not '==' — a one-shot equality
                        # gate misses visitors whose count already ran
                        # past the limit (like tonight's 58-visit LAN face).
                        # Promote ONCE at >= limit; the membership check
                        # prevents repeats.
                        if _vis >= _PATIENCE_LIMIT and who not in self.ipm.data["graylist"]:
                            self.ipm.data["graylist"].append(who)
                            self.ipm.save()
                            self.emit("WARN", "FORGE",
                                      "BLUEBIRD watch: {} has knocked {} times "
                                      "at patient tempo — promoted to graylist. "
                                      "The forest remembers the patient ones.".format(
                                          who, _vis))
                    except Exception:
                        pass
                cls = self.classify_ip(who)
                if cls == "friendly":
                    conn.close()
                    continue
                self.emit("TRIP", "FORGE",
                          "Someone stoked the forge: {} connected to the honeypot.".format(who))
                self.claw_consider(who, "forge")

                # 3.5.2: ring the home circle — the knock happened HERE
                try:
                    _geo_pin_home("forge knock: " + who)
                except Exception:
                    pass
                self.geo_queue.put((who, FORGE_PORT))
                # FLOOD GUARD (2.9.5): budget exhausted -> log, photograph,
                # slam the door. No thread is ever spawned unbounded.
                if not _flood_guard("forge").acquire(blocking=False):
                    self.emit("WARN", "FORGE",
                              "FLOOD: {} turned away at the forge door — "
                              "session budget full ({}). No thread spawned.""".format(
                                  who, _SESSION_BUDGET))
                    self._pin_storm(who)  # 3.2: pin the storm for Omen
                    try:
                        conn.close()
                    except OSError:
                        pass
                    continue
                def _gated(self=self, conn=conn, who=who):
                    try:
                        self._forge_session(conn, who)
                    finally:
                        _flood_guard("forge").release()
                threading.Thread(target=_gated, daemon=True,
                                 name="forge-{}".format(who)).start()
            except socket.timeout:
                continue
            except OSError:
                break
        try:
            s.close()
        except OSError:
            pass

    def _forge_session(self, conn, who):
        """One honeypot session: banner, prompt, record every line. LOG-ONLY."""
        # 3.5.35 MKULTRA-MIDNIGHT CLIMAX (Lake of the Tarpit): count
        # concurrent sessions; a herd of half-open connections is the
        # sleep-deprivation vector — noted out loud, because the lake
        # holds whatever sinks into it. Depth rises on entry, falls on
        # exit — try/finally across the whole session guarantees it.
        self._lake_depth = getattr(self, "_lake_depth", 0) + 1
        try:
            self._forge_session_body(conn, who)
        finally:
            self._lake_depth -= 1
            if self._lake_depth == 9:
                self.emit("INFO", "FORGE",
                          "The Lake recedes — {} sessions remain held.".format(
                              self._lake_depth))

    def _forge_session_body(self, conn, who):
        """Session body, factored out beneath the Lake-depth counter."""
        sess_log = []
        def _rec(kind, text):
            sess_log.append("{} [{}] {}".format(
                datetime.datetime.now().strftime("%H:%M:%S"), kind, text))
        _rec("OPEN", "session from {}".format(who))
        self._snap_capture(who, 2222)   # 3.7.1: pcap on the forge contact
        # 3.1 FIX: count the visit at the door — _loom_salt mints the salt,
        # stamps first/last, and increments visits. It had zero callers
        # since 2.8 (orphan), starving Curtain Fall's gate and Omen's
        # cadence math. One call per session = one visit counted.
        try:
            self._loom_salt(who)
        except Exception:
            pass
        try:
            conn.settimeout(30)
            # 3.5.33 FORGE FULL-HANDSHAKE (ssh_sim.py): real RFC 4253/5656
            # key exchange — curve25519 KEX, ed25519-signed KEXDH_REPLY,
            # NEWKEYS, AES-128-CTR encrypted channel, MAC-sealed
            # USERAUTH_FAILURE theater. Real SSH clients complete a
            # genuine handshake with the forge and get protocol-perfect
            # denials; hammers see a true sshd, not a costume.
            try:
                import ssh_sim as _ssim
                _rec("KEX", "full-handshake lane engaged")
                # 3.5.36 HOWL: the forge wears the castle's silhouette
                # for this hour — the moving castle is the anti-
                # fingerprint doctrine; the witch's henchmen can't
                # follow what won't hold still.
                _hh_banner = castle_form(CASTLE_SSH_FORMS, "forge")
                # 3.5.35: curse-check the notes too — ssh_sim's harvest
                # notes carry the raw credential; every line entering the
                # sealed transcript passes the same Night Walker seal.
                _nwsan = lambda v: v.replace("\r", "\\r").replace("\n", "\\n")
                result = _ssim.full_handshake(
                    conn, note=lambda m: _rec("KEX", _nwsan(m)), deadline_s=25.0,
                    banner=_hh_banner)
                if result.get("ok"):
                    if result.get("user") or result.get("password"):
                        # 3.5.35 MKULTRA-ARTICHOKE armor (Night Walker seal):
                        # harvested credentials pass the curse-check — CR/LF
                        # rendered inert — so a forged "journal line" can
                        # never stand alone as its own line in journal or
                        # sealed evidence. The curse is visible, not spoken.
                        _san = lambda v: (v or "").replace("\r", "\\r").replace("\n", "\\n")
                        _rec("INPUT", "ssh-auth user={!r} pass={!r}".format(
                            _san(result.get("user")), _san(result.get("password"))))
                        self.emit("INFO", "FORGE",
                                  "Full-handshake SSH contact: user={!r} "
                                  "attempted auth (denied in protocol).".format(
                                      _san(result.get("user")) if result.get("user") else result.get("user")))
                    else:
                        _rec("CLOSE", "handshake only, no auth attempted")
                else:
                    _rec("KEX", "handshake fell through: {}".format(
                        result.get("reason")))
                self._forge_save(who, sess_log)
                try:
                    conn.close()
                except OSError:
                    pass
                return
            except ImportError:
                # ssh_sim.py missing (partial deploy) — fall back to the
                # 3.5.32 costume so the forge never goes dark.
                conn.sendall((castle_form(CASTLE_SSH_FORMS, "forge") + "\r\n").encode())
                import struct as _st
                payload = bytes([20]) + os.urandom(16) + b"\x00" * 34
                frame = _st.pack(">I", len(payload) + 1) + payload + b"\x00"
                conn.sendall(frame)
                conn.sendall(b"*** AUTHENTICATION REQUIRED ***\r\n"
                             b"login: ")
            except Exception as _kex_err:
                _rec("KEX", "handshake lane error: {}".format(_kex_err))
                self._forge_save(who, sess_log)
                try:
                    conn.close()
                except OSError:
                    pass
                return
            buf = b""
            def _read_line(max_line=8192):
                """Read one newline-terminated line. None on EOF/timeout.
                Overflow-guarded: lines longer than max_line are truncated
                and flagged — a flood can't balloon the heap. LOG-ONLY."""
                nonlocal buf
                overflowed = False
                while b"\n" not in buf:
                    if len(buf) > max_line and b"\n" not in buf:
                        # keep the first max_line bytes, bin the rest
                        extra = len(buf) - max_line
                        try:
                            conn.recv(65536)         # drain what's in flight
                        except Exception:
                            pass
                        buf = buf[:max_line]
                        overflowed = True
                        _rec("NOTE", "line overflow: {} bytes discarded "
                             "(flood or oversize input)".format(extra))
                        # fall through: treat max_line cut as the line
                    if overflowed:
                        break
                    try:
                        chunk = conn.recv(4096)
                    except Exception:
                        return None
                    if not chunk:
                        return None
                    buf += chunk
                line, buf = buf.split(b"\n", 1)
                out = line.decode(errors="replace").rstrip("\r")
                return (out[:max_line] + " [+truncated]") if overflowed else out
            # STAGE 1 — auth theater: harvest login + password attempts
            # CADENCE: inter-line timing marks — the intruder's hands
            # 3.3 KEXINIT REALISM: real clients speak binary after the version
            # string. A lone "SSH-2.0..." line ending with \r\n and silence is
            # a scanner probing; an immediate binary frame IS the SSH client.
            # Cheap probe: peek the first bytes; if they contain no \n and
            # arrive in one burst, answer with a synthetic-but-plausible
            # KEXINIT and close — the costume talks SSH to SSH talkers.
            marks = []           # wall-clock at each completed line
            def _mark():
                marks.append(time.time())
            # ---- 3.3 KEXINIT REALISM (armed): a peer that sends an SSH
            # version line followed by a BINARY frame is a protocol speaker
            # (scanner or real client), not a human. Answer with a synthetic
            # KEXINIT and hang up — the costume talks SSH to SSH talkers and
            # keeps its telnet theater for the humans.
            try:
                conn.settimeout(0.4)
                kex_deadline = time.time() + 1.2
                while b"\n" not in buf and time.time() < kex_deadline:
                    try:
                        chunk = conn.recv(4096)
                    except Exception:
                        chunk = b""
                    if not chunk:
                        break
                    buf += chunk
                conn.settimeout(30)
                if b"\n" in buf:
                    first_ln, rest = buf.split(b"\n", 1)
                    if (first_ln.strip().startswith(b"SSH-") and
                            rest[:1] not in (b"", b"\r", b"\n")):
                        # 3.5.34 THE REAL HANDSHAKE: binary SSH speakers
                        # now get genuine RFC 4253/5656 key exchange —
                        # curve25519 KEX, ed25519-signed exchange hash,
                        # AES-128-CTR encrypted channel, credentials
                        # harvested INSIDE the encrypted lane, then a
                        # protocol-correct USERAUTH_FAILURE. To any real
                        # client the forge IS a paranoid sshd. The old
                        # costume (synthetic KEXINIT + hang up) retired
                        # with honors after 3.5.32 service.
                        _rec("KEX", "binary SSH speaker — engaging FULL "
                                   "handshake simulation (3.5.34)")
                        try:
                            import ssh_sim
                            r = ssh_sim.resume_handshake(
                                conn, initial_buf=rest,
                                peer_banner=first_ln.decode(
                                    errors="replace").strip(),
                                note=lambda m: _rec("KEX", m))
                            _rec("KEX", "simulation complete: ok={} "
                                       "user={!r} methods={} reason={}".format(
                                           r.get("ok"), r.get("user"),
                                           ",".join(r.get("methods") or []),
                                           r.get("reason")))
                            if r.get("password"):
                                _rec("INPUT", "passwd (ENCRYPTED LANE): "
                                             "{!r}".format(r["password"][:64]))
                                self.emit("INFO", "FORGE",
                                          "Credentials harvested through a "
                                          "REAL encrypted SSH channel: "
                                          "{} / {!r}".format(
                                              r.get("user", "?"),
                                              r["password"][:24]))
                                # creds live in the sealed transcript +
                                # INFO feed, same doctrine as the classic
                                # theater (the pairs ledger builds itself)
                        except ImportError:
                            _rec("KEX", "ssh_sim missing — falling back to "
                                       "synthetic KEXINIT hang-up")
                        except Exception as e:
                            _rec("KEX", "simulation error: {}".format(e))
                        try:
                            conn.close()
                        except OSError:
                            pass
                        self._forge_save(who, sess_log)
                        return
            except Exception:
                pass
            user = _read_line()
            if user is None:
                _rec("CLOSE", "disconnect at login (knock-and-bounce)")
                self._forge_save(who, sess_log)   # scanner vanished — seal anyway
                return
            _mark()
            _rec("INPUT", "login: {!r}".format(user[:64]))
            # 3.3 PASSWORD THEATER: real sshd denies garbage credentials with
            # a believable failure + re-prompt. The old costume granted the
            # shell to ANY password — a behavioral fingerprint any scanner
            # can see. Now: known-probe/weak passwords earn a theatrical
            # denial and one more chance; harvest doubles (creds logged at
            # BOTH prompts). Extremely long passwords (>64) also bounced.
            def _pw_plausible(pw, login):
                if not pw or len(pw) < 3 or len(pw) > 64:
                    return False
                ban = {"password", "passwd", "123456", "12345", "1234", "qwerty",
                       "letmein", "admin", "root", "toor", "guest", "test",
                       "hunter2", "iloveyou", "monkey", "dragon", "welcome",
                       "abc123", "trustno1", "sunshine", "football"}
                low = pw.lower()
                if low in ban or low == login.lower() or low[::-1] == login.lower():
                    return False
                return True
            tries_pw = 0
            while True:
                tries_pw += 1
                conn.sendall(b"password: ")
                pw = _read_line()
                _mark()
                if pw is None:
                    _rec("CLOSE", "disconnect at password")
                    self._forge_save(who, sess_log)
                    return
                _rec("INPUT", "passwd: {!r}".format(pw[:64]))
                if _pw_plausible(pw, user):
                    break
                # theatrical denial: real sshd says permission denied, re-prompts
                _rec("NOTE", "password rejected (theater): {!r}".format(pw[:48]))
                if tries_pw >= 3:
                    _rec("CLOSE", "three theatrical denials — hung up")
                    self.emit("INFO", "FORGE",
                              "Credentials theater: {} exhausted 3 attempts "
                              "at the forge door.".format(who))
                    conn.sendall(b"Permission denied (publickey,password).\r\n")
                    try:
                        conn.close()
                    except OSError:
                        pass
                    return
                conn.sendall(b"Permission denied (publickey,password).\r\nlogin: ")
                # deny-and-relogin: harvest their SECOND username too
                user = _read_line()
                _mark()
                if user is None:
                    _rec("CLOSE", "disconnect at relogin")
                    self._forge_save(who, sess_log)
                    return
                _rec("INPUT", "login: {!r}".format(user[:64]))
            # (password harvested above inside the 3.3 theater loop)
            self.emit("INFO", "FORGE",
                      "Credentials offered at the forge: {} / {!r}.".format(
                          who, user[:32]))
            # STAGE 2 — the tatara grants shell: waste their time, log all
            conn.sendall(b"\r\nWelcome to Iron Town.\r\n$ ")
            n_cmds = 0
            whispered = False
            # 2.9.6: fresh session -> fresh talk/sold ledgers and sniffer flag
            # 3.5: normalize with the full seed — bare {} records (this block's
            # old creation) starved every later priced learn on KeyError.
            try:
                with self.LOOM_LOCK:
                    dv = self._loom_store()
                    FULL_SEED = {
                        "salt": None, "appetite": {}, "visits": 0,
                        "first": None, "last": None,
                        "hist": [], "trans": {}, "pending_pred": None,
                        "pred_hits": 0, "pred_misses": 0}
                    vv = dv["visitors"].setdefault(who, dict(FULL_SEED))
                    for k_ in FULL_SEED:
                        if k_ not in vv:
                            vv[k_] = FULL_SEED[k_]
                    vv.pop("_talk", None)
                    vv.pop("_flagged", None)
                    vv["_sess_sold"] = 0
                    # 3.5 CURE: _loom_store re-reads disk on every call —
                    # this reset mutated a copy it discarded. _talk/_flagged
                    # survived sessions on disk (T3 priced 1.5 not 2.0:
                    # the smoking fingerprint). The reset must persist.
                    self._loom_save(dv)
            except Exception:
                pass
            while n_cmds < 60:
                line = _read_line()
                _mark()
                if line is None:
                    _rec("CLOSE", "attacker disconnected")
                    break
                _rec("CMD", line[:200])
                n_cmds += 1
                low = line.strip().lower()
                # ---- 3.0 CURTAIN FALL: after 25 commands of harvest, the
                # system politely dies. The snoop leaves believing the box
                # crashed — no suspicion, no revenge motive, and the fox
                # got everything first. Theater, never truth.
                if n_cmds == 25 and self._sessions_of(who) >= 1:
                    _rec("CURTAIN", "harvest threshold reached — curtain falls")
                    for drama, delay in (("X", 2.5),
                                         ("systemd: starting maintenance.target", 2.0),
                                         ("[  OK  ] Stopped Wraith target.", 2.0),
                                         ("I/O error, dev fd0, sector 0", 3.0),
                                         ("login:", 1.5)):
                        conn.sendall((drama + "\r\n").encode())
                        time.sleep(delay)
                    _rec("CURTAIN", "the stage went dark; the snoop left with a corpse story")
                    try:
                        conn.close()
                    except OSError:
                        pass
                    self.emit("INFO", "FORGE",
                              "CURTAIN FALL: {} dismissed after a full harvest — "
                              "they left believing the system died.".format(who))
                    break
                # 2.8 THE LOOM: every keystroke teaches the garden.
                # 2.9.6 APPETITE PRICING: keywords alone are not cravings.
                # The loom defers desire-counting until it knows whether
                # the forge actually SOLD gold for this command.
                try:
                    self._loom_learn(who, low, price_appetite=False)
                except Exception:
                    pass
                # RETURNING-HANDS WHISPER: once enough rhythm is on file,
                # greet a recognized intruder to their face
                if not whispered and len(marks) >= 4:
                    try:
                        cad_e = self._cadence_profile(marks)
                        if cad_e:
                            cid_e, sim_e = self._cadence_match(cad_e)
                            if cid_e and sim_e >= 0.70:
                                whispered = True
                                conn.sendall(("\r\n# note: your hands are "
                                              "familiar, {} — new coat, "
                                              "same rhythm.\r\n$ "
                                              .format(cid_e)).encode())
                                _rec("CADENCE-WHISPER",
                                     "greeted returning hands {} at {:.0%}"
                                     .format(cid_e, sim_e))
                    except Exception:
                        pass
                # THE BEGUILED PATH: recon walks a garden of salted gold
                # 2.8: 'ls' family consults the Loom first (bespoke garden);
                # everything else falls through to the static beguiled path
                loom_hit = None
                if low == "ls" or low.startswith("ls ") or low == "dir":
                    try:
                        with self.LOOM_LOCK:
                            d = self._loom_store()
                            visits = d["visitors"].get(who, {}).get("visits", 1)
                        loom_hit = self._loom_garden(who, visits)
                    except Exception:
                        pass
                if loom_hit is not None:
                    _rec("INTENT", "the Loom answered {!r} — bespoke gold woven".format(low[:48]))
                    # 2.9.6 APPETITE PRICING: gold woven for a desire-keyed
                    # ls is a real sale — this is where talk becomes craving
                    try:
                        self._loom_learn(who, low, price_appetite=True)
                    except Exception:
                        pass
                    conn.sendall((loom_hit + "$ ").encode())
                    continue
                # 2.8: cat-family consults the salted weaver — every file we
                # "sell" carries a per-visitor salt; quoting another visitor's
                # salt is mathematical proof of collusion
                if low.startswith("cat ") or low.startswith("more ") or \
                   low.startswith("less ") or low.startswith("head ") or \
                   low.startswith("tail "):
                    try:
                        with self.LOOM_LOCK:
                            d = self._loom_store()
                            visits = d["visitors"].get(who, {}).get("visits", 1)
                        loom_cat = self._loom_answer(who, low, visits)
                        _rec("INTENT", "asked for {!r} — the loom sold salted gold".format(low[:48]))
                        # 2.9.6 APPETITE PRICING: real gold sold — count the
                        # desire, and credit the session's sales ledger
                        try:
                            with self.LOOM_LOCK:
                                dv = self._loom_store()
                                vv = dv["visitors"].setdefault(who, {})
                                vv["_sess_sold"] = vv.get("_sess_sold", 0) + 1
                            self._loom_learn(who, low, price_appetite=True)
                        except Exception:
                            pass
                        conn.sendall((loom_cat + "$ ").encode())
                        continue
                    except Exception:
                        pass
                fake = self._beguile(low)
                if fake is not None:
                    _rec("INTENT",
                         "asked for {!r} — the garden answered".format(low[:48]))
                    conn.sendall((fake + "\r\n$ ").encode())
                    continue
                if low in ("exit", "quit", "logout"):
                    _rec("CLOSE", "attacker exited politely ({} commands)".format(n_cmds))
                    conn.sendall(b"logout\r\n")
                    break
                if line.strip():
                    conn.sendall("bash: {}: command not found\r\n$ ".format(
                        line.strip()[:48]).encode())
                else:
                    conn.sendall(b"$ ")
            else:
                _rec("CLOSE", "command cap reached (60)")
            # CADENCE: fingerprint the hands, match across IP changes
            try:
                cad = self._cadence_profile(marks)
                if cad:
                    cid, sim = self._cadence_match(cad)
                    _rec("CADENCE", "rhythm {}mu/jit{:.2f}/cv{:.2f} -> {}".format(
                        int(cad[0]), cad[1], cad[2],
                        ("NEW HANDS ({:.0%} closest)".format(sim)
                         if cid is None else
                         "MATCH {} 'as before' ({:.0%})".format(cid, sim))))
                    self._cadence_remember(cid, cad, who, user, sim=sim)
            except Exception:
                pass
            self._forge_save(who, sess_log)
        except Exception:
            try:
                _rec("CLOSE", "session error")
                self._forge_save(who, sess_log)
            except Exception:
                pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    # ---- CADENCE 2.2: the intruder's hands, remembered across coats -----

    CADENCE_FILE = os.path.expanduser("~/.config/wraith_wire/cadence.json")
    CADENCE_LOCK = threading.Lock()

    # ---- THE BEGUILED PATH 2.3: recon answers that reward curiosity ----

    _BEGUILED_FS = {
        "ls": ("auth_keys.db  backup_2024.tar.gz  cadence.log  deploy.sh  "
               "id_rsa_backup  merchant_ledger.xlsx  payroll_nov.csv"),
        "ls -la": ("-rw------- 1 root root  431 Nov 12 09:14 auth_keys.db\n"
                   "-rw-r----- 1 root root  1.2M Dec 04 23:58 backup_2024.tar.gz\n"
                   "-rw------- 1 deploy deploy  512 Dec 05 10:02 deploy.sh\n"
                   "-rw------- 1 deploy deploy 2589 Dec 05 02:41 id_rsa_backup\n"
                   "-rw-r--r-- 1 deploy deploy 88KB Dec 05 11:11 merchant_ledger.xlsx\n"
                   "-rw------- 1 deploy deploy  2.4K Dec 05 09:30 payroll_nov.csv"),
        "cat id_rsa_backup": "-----BEGIN OPENSSH PRIVATE KEY-----\n"
                             "b3BlbnNzaC1rZXktdjEAAAAA... [TRUST-ME-ITS-HERE]\n"
                             "-----END OPENSSH PRIVATE KEY-----\n"
                             "(fingerprint: SHA256:+aJ0X/bkR4inW9G+lQcm54f0G7o)",
        "cat payroll_nov.csv": "emp_id,name,net_pay\n"
                               "1042,R. Ashcroft,2,310.00\n"
                               "1043,M. Bellweather,4,118.50\n"
                               "(full 31-row ledger follows...)",
        "whoami": "deploy",
        "id": "uid=1001(deploy) gid=1001(deploy) groups=1001(deploy),27(sudo)",
        "uname -a": "Linux irontown 6.1.0-18-amd64 #1 SMP PREEMPT_DYNAMIC "
                    "x86_64 GNU/Linux",
        "pwd": "/home/deploy",
        "cat cadence.log": "[ Hands logged at the door: yours were noticed. ]",
    }
    _BEGUILED_KEYS = sorted(_BEGUILED_FS.keys(), key=len, reverse=True)


    # ================= 2.8 THE LOOM: desire-keyed gold, thread-listening ====
    # Static bait is every honeypot's ceiling: the same payroll.csv for
    # everyone, forever. The Loom reads INTENT (logged by the forge), builds
    # a per-visitor appetite profile, and weaves richer gold each visit —
    # the garden grows toward whatever they ache for. Every weave is salted
    # with a per-visitor token; if one visitor's salt ever surfaces in
    # another's hands, two attackers are provably sharing loot.
    LOOM_STATE = os.path.expanduser("~/.config/wraith_wire/loom.json")
    LOOM_LOCK = threading.Lock()

    _DESIRE_MAP = {
        # keywords they touch -> appetite vector seeds
        "payroll": "financial", "salary": "financial", "bank": "financial",
        "invoice": "financial", "tax": "financial", "crypto": "financial",
        "wallet": "financial", "payment": "financial",
        "password": "credentials", "passwd": "credentials",
        "shadow": "credentials", "id_rsa": "credentials",
        "keys": "credentials", "auth": "credentials", "token": "credentials",
        "secret": "credentials", ".env": "credentials", "ssh": "credentials",
        "customer": "pii", "client": "pii", "users": "pii", "email": "pii",
        "database": "pii", "dump": "pii", "sql": "pii", "backup": "pii",
        "plan": "strategy", "roadmap": "strategy", "merger": "strategy",
        "contract": "strategy", "legal": "strategy", "blueprint": "strategy",
        "source": "code", "git": "code", "deploy": "code", "config": "code",
        "server": "infra", "nginx": "infra", "apache": "infra",
        "docker": "infra", "system": "infra", "network": "infra",
        "admin": "credentials", "root": "credentials",
    }

    _APPETITE_DIRS = {
        "financial": ("~/payroll/", "~/accounts/", "~/billing/"),
        "credentials": ("~/auth/", "~/secrets/", "~/keys/"),
        "pii": ("~/crm/", "~/customers/", "~/exports/"),
        "strategy": ("~/docs/", "~/plans/", "~/legal/"),
        "code": ("~/repo/", "~/builds/", "~/ci/"),
        "infra": ("~/etc_mirror/", "~/configs/", "~/deploy/"),
    }

    def _loom_store(self):
        try:
            with open(self.LOOM_STATE) as f:
                return json.load(f)
        except Exception:
            return {"visitors": {}, "weaves": {}}

    def _loom_save(self, d):
        tmp = self.LOOM_STATE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(d, f, indent=2)
        os.replace(tmp, self.LOOM_STATE)

    def _loom_salt(self, who):
        """Per-visitor salt, stable across visits (keyed by IP + hands)."""
        with self.LOOM_LOCK:
            d = self._loom_store()
            v = d["visitors"].get(who)
            if not v:
                import hashlib as _hl
                stable = _hl.sha256(("loom-salt:" + who).encode()).hexdigest()[:16]
                d["visitors"][who] = {"salt": stable, "appetite": {},
                                      "visits": 0, "first": None, "last": None}
                v = d["visitors"][who]
            v["visits"] = v.get("visits", 0) + 1
            v["last"] = datetime.datetime.now().strftime("%m-%d %H:%M")
            if not v.get("first"):
                v["first"] = v["last"]
            self._loom_save(d)
            return v

    def _loom_stem(self, line):
        """CHRONO: normalize a command to a 2-word stem for sequence
        modeling: 'cat payroll_nov.csv -a' -> 'cat payroll'."""
        cleaned = (line.lower().replace("/", " ").replace(".", " ")
                   .replace("-", " ").replace("_", " "))
        words = [w for w in cleaned.split() if w][:2]
        return " ".join(words)

    def _loom_chrono_predict(self, v, cur_stem):
        """CHRONO: best next-stem from this visitor's transition table;
        falls back to their top appetite ('cat <favorite craving>')."""
        trans = (v.get("trans") or {}).get(cur_stem)
        if trans:
            return max(trans.items(), key=lambda kv: kv[1])[0]
        app = v.get("appetite") or {}
        if app:
            top = sorted(app.items(), key=lambda kv: -kv[1])[0][0]
            files = {"financial": "payroll", "credentials": "shadow",
                     "pii": "customers", "strategy": "roadmap",
                     "code": "source", "infra": "config"}
            return "cat " + files.get(top, "secrets")
        return None

    # ---- 3.0 OMEN: the den stops reacting and starts forecasting ----------
    # Pure local math over ledgers it already owns. No new data collection.
    def _omen_forecast(self):
        """Revisit-interval prediction per visitor + storm-cadence read.
        Honest: with sparse history it says so plainly."""
        out = []
        try:
            with self.LOOM_LOCK:
                d = self._loom_store()
            for ip, v in d["visitors"].items():
                visits = v.get("visits", 0)
                first, last = v.get("first"), v.get("last")
                h, m = v.get("pred_hits", 0), v.get("pred_misses", 0)
                if visits < 2 or not first or not last:
                    continue   # honest: not enough history to forecast
                f = datetime.datetime.strptime(first, "%m-%d %H:%M")
                l = datetime.datetime.strptime(last, "%m-%d %H:%M")
                span_hours = max((l - f).total_seconds() / 3600.0, 0.1)
                cadence = span_hours / (visits - 1)     # hours between visits
                eta = cadence
                readable = v.get("appetite") or {}
                crave = max(readable, key=readable.get) if readable else "unknown"
                readable_txt = "{:.0f}h".format(cadence) if cadence >= 1 else "{:.0f}m".format(cadence * 60)
                out.append({"ip": ip, "visits": visits, "eta_hours": eta,
                            "cadence_txt": readable_txt, "craves": crave,
                            "foresight": (h, m)})
        except Exception:
            pass
        return out

    def _pin_storm(self, who):
        """3.2: FLOOD receipts get pinned with true epoch stamps — the wire
        log only carries HH:MM:SS (no dates), so any window over its prose
        is guesswork. Pins are truth. Best-effort, never fatal."""
        try:
            import json as _js
            path = os.path.expanduser("~/pentools/reports/storm_pins.jsonl")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "a") as f:
                f.write(_js.dumps({"t": time.time(), "ip": who}) + "\n")
        except Exception:
            pass

    def _omen_storm_read(self, window_hours=24):
        """Count FLOOD receipts pinned in the last window_hours (default 24h).
        3.2 FIX: was all-time counting. First attempt parsed HH:MM:SS prose
        from the wire log — dry-fire caught it: no dates in the stamps, so
        yesterday's storm can never age out. Pins are the honest ledger.
        Prunes aged pins in passing so the file stays small forever."""
        try:
            import json as _js
            path = os.path.expanduser("~/pentools/reports/storm_pins.jsonl")
            if not os.path.exists(path):
                return 0
            cutoff = time.time() - window_hours * 3600
            kept, fresh = [], 0
            with open(path) as f:
                for ln in f:
                    ln = ln.strip()
                    if not ln:
                        continue
                    try:
                        pin = _js.loads(ln)
                    except ValueError:
                        continue
                    kept.append(pin)
                    if pin.get("t", 0) >= cutoff:
                        fresh += 1
            try:
                with open(path, "w") as f:
                    for pin in kept:
                        if pin.get("t", 0) >= cutoff:
                            f.write(_js.dumps(pin) + "\n")
            except Exception:
                pass
            return fresh
        except Exception:
            return 0

    def _loom_weave_note(self, who, note):
        """3.5: persist every woven gold — the den remembers what it sold.
        'weaves' sat empty since 2.8 (gold was spoken, never stored).
        Each pin: ip, goods, time. Capped at 50 — the 35 freshest sales
        stay, the stalest evaporate (sales records age like bread)."""
        try:
            with self.LOOM_LOCK:
                d = self._loom_store()
                w = d.setdefault("weaves", [])
                w.append({"ip": who, "goods": note[:64],
                          "at": datetime.datetime.now().strftime("%m-%d %H:%M")})
                if len(w) > 50:
                    doomed = w[:len(w) - 35]
                    del w[:len(w) - 35]
                    self.emit("INFO", "LOOM",
                              "Weave ledger pruned: {} stale sales evaporated, "
                              "35 retained.".format(len(doomed)))
                self._loom_save(d)
        except Exception:
            pass

    def _sessions_of(self, who):
        """3.0 Curtain Fall: has this visitor been here before?"""
        try:
            with self.LOOM_LOCK:
                d = self._loom_store()
                return d["visitors"].get(who, {}).get("visits", 0)
        except Exception:
            return 0

    def _loom_learn(self, who, line, price_appetite=True):
        """Feed one attacker command into the appetite learner AND the
        CHRONO sequence model (2.8: the loom learns to foresee).
        2.9.6 APPETITE PRICING: 'price_appetite=False' means the forge
        did NOT sell gold for this command — keywords seen are deferred
        as talk-only suspects, not counted as cravings. Only the gold
        sale path (or true command success) prices desire. Includes a
        session-level inflation sniffer: heavy talk, zero sales -> the
        owl is warned in his event window."""
        low = line.lower()
        hits = [cat for kw, cat in self._DESIRE_MAP.items() if kw in low]
        stem = self._loom_stem(line)
        with self.LOOM_LOCK:
            d = self._loom_store()
            # 3.5 CURE: visitor records are born bare from more than one
            # parent — the session-reset block seeds {}, and any priced
            # learn against such a record died on KeyError: 'salt',
            # silently swallowed by the forge's except: pass. Now every
            # record is normalized to the full seed before it is read.
            FULL_SEED = {
                "salt": None, "appetite": {}, "visits": 0,
                "first": None, "last": None,
                "hist": [], "trans": {}, "pending_pred": None,
                "pred_hits": 0, "pred_misses": 0}
            v = d["visitors"].setdefault(who, dict(FULL_SEED))
            for k_, dv_ in FULL_SEED.items():
                if k_ not in v:
                    v[k_] = dv_
            if v["salt"] is None:   # learned before first salt mint — mint now
                import hashlib as _hl
                v["salt"] = _hl.sha256(("loom-salt:" + who).encode()).hexdigest()[:16]
            # ---- 2.9.6 APPETITE PRICING -------------------------------------
            # Cravings are priced by sold gold, not spoken keywords.
            if price_appetite and hits:
                talk = v.setdefault("_talk", {})
                sold = 0
                for cat in hits:
                    # session-diminishing: first hit +1, then +1/2, +1/4...
                    talk[cat] = talk.get(cat, 0) + 1
                    gain = 1.0 / (2 ** (talk[cat] - 1))
                    if gain < 0.05:
                        continue          # chatter saturation: no more credit
                    v["appetite"][cat] = v["appetite"].get(cat, 0) + gain
                    sold += 1
                # 3.5: suspects ride along with priced sessions too —
                # one ledger of desire, priced or merely spoken
                susp = v.setdefault("_suspect", {})
                for cat in hits:
                    susp[cat] = susp.get(cat, 0) + 1
            elif hits:
                # talk-only: remember suspected categories but do not price
                susp = v.setdefault("_suspect", {})
                for cat in hits:
                    susp[cat] = susp.get(cat, 0) + 1
                # 3.5 SNIFFER RELOCATED (2.9.6 loose end cured): the sniffer
                # lived in the priced branch since 2.9.6 — but chatter
                # arrives unpriced, so it was dead code for its exact
                # purpose. Heavy unpriced talk + zero session sales IS the
                # inflation signature. Once per session, WARN the owl.
                n_talk = sum(1 for kw, cat in self._DESIRE_MAP.items()
                             if kw in low)
                if n_talk >= 3 and v.get("_sess_sold", 0) == 0 \
                        and not v.get("_flagged", 0):
                    v["_flagged"] = 1
                    self.emit("WARN", "LOOM",
                              "Appetite inflation suspected at {} — talked of "
                              "{} cravings, sold nothing.".format(who, n_talk))
            v["last"] = datetime.datetime.now().strftime("%m-%d %H:%M")
            if not v.get("first"):
                v["first"] = v["last"]
            # SECURITY PATCH (2.9.5 red-team II): mass scanners spray from
            # thousands of IPs; an uncapped visitor table lets them bloat
            # loom.json on every save. Cap at 200: the 150 most recently
            # active keep residence; the idlest 50 are evicted, ancestral
            # salts included — a salt only matters while its owner returns.
            if len(d["visitors"]) > 200:
                def _last_key(item):
                    return (item[1].get("last") or "", item[1].get("visits", 0))
                doomed = sorted(d["visitors"].items(),
                                key=_last_key)[:len(d["visitors"]) - 150]
                for k in doomed:
                    d["visitors"].pop(k[0], None)
                self.emit("INFO", "LOOM",
                          "Visitor registry pruned: {} idlest evicted, "
                          "150 residents retained.".format(len(doomed)))
            # ---- CHRONO: score the pending forecast, learn the transition,
            # stage the next forecast
            prev_stem = v["hist"][-1] if v.get("hist") else None
            if v.get("pending_pred") is not None:
                if stem == v["pending_pred"]:
                    v["pred_hits"] = v.get("pred_hits", 0) + 1
                    h = v["pred_hits"]
                    m = v.get("pred_misses", 0)
                    acc = h / max(1, h + m)
                    self.emit("INFO", "CHRONO",
                              "foreseen: {} typed '{}' exactly as predicted "
                              "— {}/{} foresight ({:.0%} accuracy)".format(
                                  who, stem[:32], h, h + m, acc))
                else:
                    v["pred_misses"] = v.get("pred_misses", 0) + 1
            if prev_stem:
                t = v["trans"].setdefault(prev_stem, {})
                t[stem] = t.get(stem, 0) + 1
            v["hist"] = (v.get("hist") or []) + [stem]
            if len(v["hist"]) > 40:
                v["hist"] = v["hist"][-40:]
            v["pending_pred"] = self._loom_chrono_predict(v, stem)
            self._loom_save(d)

    def _loom_garden(self, who, visits):
        """Weave a bespoke directory listing keyed to the visitor's top
        appetites and visit count. Richer with every return."""
        with self.LOOM_LOCK:
            d = self._loom_store()
            appetite = (d["visitors"].get(who, {}).get("appetite") or {})
        top = [c for c, _ in sorted(appetite.items(),
                                    key=lambda kv: -kv[1])[:2]] or ["financial"]
        lines = ["total 8", "drwx------  6 nobody nogroup  4096 oct 12 home"]
        for cat in top:
            dirs = self._APPETITE_DIRS.get(cat, ())
            for i, dirname in enumerate(dirs[:1 + min(visits, 2)]):
                # trailing-slash guard: "~/payroll/" -> "payroll" (2.8 dry-fire
                # catch: the naive split yielded "" — nameless dirs break cover)
                home_dir = dirname.rstrip("/").split("/")[-1]
                lines.append("drwx------  2 nobody nogroup  4096 oct 12 {}"
                             .format(home_dir))
        # always keep one breadcrumb teasing the next layer
        lines.append("-rw-------  1 nobody nogroup   307 jun 04 README_dont_delete.txt")
        # CHRONO whisper: a thoroughly foreseen visitor gets told, to their face
        try:
            with self.LOOM_LOCK:
                d2 = self._loom_store()
                vv = d2["visitors"].get(who, {})
            h, m = vv.get("pred_hits", 0), vv.get("pred_misses", 0)
            if h >= 3 and h >= 3 * m:
                lines.append("# note: your next step was foreseen. "
                             "{}/{} so far.".format(h, h + m))
        except Exception:
            pass
        lines.append("")
        return "\r\n".join(lines) + "\r\n"

    def _loom_answer(self, who, low, visits):
        """Serve Loom-crafted gold. Salt watermark + intent note in every
        weave; the collusion detector listens for salt in later requests."""
        # 1) cross-visitor salt sniff: is this visitor quoting ANOTHER's gold?
        with self.LOOM_LOCK:
            d = self._loom_store()
            my_salt = d["visitors"].get(who, {}).get("salt") or ""
            foreign_salts = {ip: v["salt"] for ip, v in d["visitors"].items()
                             if ip != who and v.get("salt")}
        for other_ip, salt in foreign_salts.items():
            if salt and salt in low:
                self.emit("TRIP", "LOOM",
                          "COLLUSION SIGNAL: {} quoted gold salted for {} — "
                          "attackers are sharing loot.".format(who, other_ip))
                # 2.8 CONSPIRACY WEB: persist the alliance edge — the map
                # draws colluders threaded together, pulses when they act
                try:
                    edge_path = os.path.expanduser(
                        "~/.config/wraith_wire/conspiracy.json")
                    try:
                        with open(edge_path) as f:
                            edges = json.load(f)
                    except Exception:
                        edges = []
                    edge = [other_ip, who]           # salt-owner first
                    if edge not in edges and list(reversed(edge)) not in edges:
                        edges.append(edge)
                    tmp = edge_path + ".tmp"
                    with open(tmp, "w") as f:
                        json.dump(edges, f, indent=2)
                    os.replace(tmp, edge_path)
                except Exception:
                    pass
                return ("cat: permission denied\r\n"
                        "# note: that file carries another's mark. "
                        "sharing is noticed.")
        # 2) weave fresh gold keyed to this visitor's appetite
        cat_note = ""
        if "payroll" in low or "salary" in low:
            cat_note = "payroll_Nov.csv (salted for you)"
        elif "password" in low or "shadow" in low:
            cat_note = "id_rsa_backup (salted for you)"
        elif "customer" in low or "client" in low:
            cat_note = "customers_export.csv (salted for you)"
        elif "config" in low or "server" in low:
            cat_note = "prod_etc_shadow (salted for you)"
        weave = ("\r\n--- {} ---\r\n# loom weave {} for {}\r\n"
                 "# salt-marker: {}\r\n"
                 "# (internal use only — do not distribute)\r\n{}\r\n")
        # 3.5: the sale is pin'd before serving — the ledger remembers
        try:
            self._loom_weave_note(who, cat_note or "selected_interest.bin")
        except Exception:
            pass
        return weave.format(cat_note or "selected_interest.bin",
                            visits, who, my_salt,
                            "# " + "=" * 30 + "\r\n#" +
                            "\r\n# contents redacted pending audit\r\n")

    def _beguile(self, low):
        """Answer a recon command with salted 'gold' — every nibble reveals
        intent in the transcript. None = command left unanswered."""
        for k in self._BEGUILED_KEYS:
            if low == k or low.startswith(k + " "):
                return self._BEGUILED_FS[k]
        return None

    def _cadence_profile(self, marks):
        """Turn wall-clock line timestamps into a rhythm vector:
        (mean inter-line seconds, jitter fraction, coefficient of
        variation). Script-kids are bursty, bots metronomic, humans
        irregular-but-slow — hands differ by habit."""
        if len(marks) < 3:
            return None
        gaps = [b - a for a, b in zip(marks, marks[1:]) if 0 <= (b - a) <= 30]
        if len(gaps) < 2:
            return None
        mean = sum(gaps) / len(gaps)
        var = sum((g - mean) ** 2 for g in gaps) / len(gaps)
        sd = var ** 0.5
        cv = sd / mean if mean > 0 else 0.0
        return (mean, sd / (mean + 0.001), cv)   # jitter-normalized, cv

    def _cadence_store(self):
        try:
            with open(self.CADENCE_FILE) as f:
                return json.load(f)
        except Exception:
            return {"next_id": 1, "hands": {}}

    def _cadence_save(self, d):
        tmp = self.CADENCE_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(d, f, indent=2)
        os.replace(tmp, self.CADENCE_FILE)

    def _cadence_match(self, cad):
        """Nearest-hands similarity on the rhythm vector. > 78% = same
        hands, new coat."""
        best, bid = 0.0, None
        with self.CADENCE_LOCK:
            d = self._cadence_store()
            for hid, h in d["hands"].items():
                v = h["vec"]
                # log-distance on mean gap + absolute on shape stats
                dm = abs(math.log(max(cad[0], 0.01) / max(v[0], 0.01)))
                dj = abs(cad[1] - v[1]) + abs(cad[2] - v[2])
                sim = max(0.0, 1.0 - dm * 0.4 - dj * 2.0)
                if sim > best:
                    best, bid = sim, hid
        return bid, best

    def _cadence_remember(self, cid, cad, who, user, sim=None):
        """File the hands: new entry, or update sighting of known ones.
        3.3 CADENCE DRIFT ANCHOR: was a wholesale vec overwrite — three
        cheap drip sessions converged HANDS-003 to 84->99->100% and handed
        the identity to a forger. Now the stored rhythm only LEANS toward
        new sightings (EMA; weight tapers as history deepens). Takeover
        alarm: a first/second-seen session matching at >=0.97 files
        CADENCE-SUSPECT without adopting the forger's rhythm."""
        with self.CADENCE_LOCK:
            d = self._cadence_store()
            if cid is None:
                cid = "HANDS-{:03d}".format(d["next_id"])
                d["next_id"] += 1
                d["hands"][cid] = {"vec": list(cad), "sightings": []}
            h = d["hands"][cid]
            n_prior = len(h.get("sightings") or [])
            if n_prior > 0:
                if sim is not None and sim >= 0.97 and n_prior <= 1:
                    self.emit("WARN", "CADENCE",
                              "CADENCE-SUSPECT: first-seen session matched {} "
                              "at {:.0%} — impossible familiarity, filed without "
                              "adopting.".format(cid, sim))
                    h["sightings"] = (h.get("sightings") or [])[-9:] + [{
                        "ip": who, "login": (user or "?")[:32],
                        "at": datetime.datetime.now().strftime("%m-%d %H:%M"),
                        "suspect": True}]
                    self._cadence_save(d)
                    return
                # 3.3b SIMILARITY-GATED DRIFT: the EMA taper alone still
                # let 10 mid-match drips drag HANDS-001 from 0.5mu to 0.125
                # (dry-fire T2 caught it). Drift authority now scales with
                # MATCH CONFIDENCE: a 50%-match forger earns almost no pull,
                # an 85%+ family member drifts normally. Guards the identity
                # without freezing the profile when the owner returns changed.
                conf = sim if sim is not None else 0.70
                gate = max(0.0, (conf - 0.50) / 0.50)    # 0 at .50, 1 at 1.0
                if gate <= 0.0:
                    # under 50%: not family — file the sighting, keep the vec
                    h["sightings"] = (h.get("sightings") or [])[-9:] + [{
                        "ip": who, "login": (user or "?")[:32],
                        "at": datetime.datetime.now().strftime("%m-%d %H:%M"),
                        "outsider": True}]
                    self._cadence_save(d)
                    return
                w = max(0.08, 1.0 / (2.0 + n_prior)) * gate
                h["vec"] = [round((1 - w) * v + w * x, 4)
                            for v, x in zip(h["vec"], cad)]
            else:
                h["vec"] = [round(x, 4) for x in cad]
            h["sightings"] = (h.get("sightings") or [])[-9:] + [{
                "ip": who, "login": (user or "?")[:32],
                "at": datetime.datetime.now().strftime("%m-%d %H:%M")}]
            self._cadence_save(d)

    # ---- THE MIRROR 2.2: the port that shows intruders themselves ----

    def _mirror_worker(self):
        """A silent port that returns the intruder's own payload to them,
        byte-for-byte, after a deliberate uncanny pause. Nothing is served;
        their fingerprint arrives at their own doorstep. LOG-ONLY."""
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((HOST, MIRROR_PORT))
            s.listen(4)
            s.settimeout(1.0)
            self.emit("INFO", "MIRROR",
                      "The mirror is hung on port {} — it shows every "
                      "visitor their own reflection.".format(MIRROR_PORT))
        except OSError as e:
            self.emit("WARN", "MIRROR", "Mirror not hung ({}).".format(e))
            return
        while not self.stop.is_set():
            try:
                conn, addr = s.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            # FLOOD GUARD (2.9.5): mirror sessions share the budget doctrine
            if not _flood_guard("mirror").acquire(blocking=False):
                self.emit("WARN", "MIRROR",
                          "FLOOD: {} turned away at the mirror — session "
                          "budget full ({}). No thread spawned.""".format(
                              addr[0], _SESSION_BUDGET))
                self._pin_storm(addr[0])  # 3.2: pin the storm for Omen
                try:
                    conn.close()
                except OSError:
                    pass
                continue
            def _mgated(self=self, conn=conn, who=addr[0]):
                try:
                    self._mirror_session(conn, who)
                finally:
                    _flood_guard("mirror").release()
            threading.Thread(target=_mgated, daemon=True).start()
        try:
            s.close()
        except Exception:
            pass

    def _snap_capture(self, who, port):
        """3.7.1 PACKET SNAPPER: on trap contact, spawn a 25s dumpcap
        scoped to that host+port; the pcap lands in the evidence vault
        beside the transcript. Group-gated: until the operator's login
        picks up the wireshark group, dumpcap declines and the vault
        keeps its classic evidence flow - the snapper never breaks a
        session either way."""
        try:
            import subprocess as _sp
            import re as _re
            ip = who.split(":")[0] if ":" in str(who) else str(who)
            if not _re.match(r"^[0-9a-fA-F.:]+$", ip):
                return
            ts = time.strftime("%Y%m%d_%H%M%S")
            out = os.path.join(EVIDENCE_DIR,
                               "snap_{}_{}_p{}.pcap".format(ts, ip, port))
            _sp.Popen(
                ["dumpcap", "-i", "any", "-f",
                 "host {} and port {}".format(ip, port),
                 "-a", "duration:25", "-w", out],
                stdout=_sp.DEVNULL, stderr=_sp.DEVNULL)
        except Exception:
            pass

    def _mirror_session(self, conn, who):
        """Reflect one visitor: capture their payload, return it, record
        the face they showed. Doctrine: log-only, execute nothing, but
        let them stare at what they sent."""
        held = bytearray()
        try:
            self._snap_capture(who, 5555)   # 3.7.1: pcap on the contact
            conn.settimeout(30)
            # the uncanny pause — silent, deliberate, wrong-feeling
            time.sleep(random.uniform(1.5, 3.0))
            deadline = time.time() + 20
            while time.time() < deadline and len(held) < 8192:
                try:
                    chunk = conn.recv(4096)
                except socket.timeout:
                    break
                if not chunk:
                    break
                held += chunk
                # reflect immediately after first payload — the mirror
                # must answer what they sent, not what they will send
                break
            if held:
                conn.sendall(bytes(held))       # their own reflection
                self.emit("WARN", "MIRROR",
                          "{} looked into the mirror — {} bytes reflected "
                          "back to sender.".format(who, len(held)))
                self._mirror_save(who, held)
            else:
                self.emit("INFO", "MIRROR",
                          "{} tapped the mirror but showed no face.".format(who))
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _mirror_save(self, who, held):
        """Preserve the face they showed — evidence, as ever."""
        try:
            os.makedirs(EVIDENCE_DIR, exist_ok=True)
            fname = os.path.join(EVIDENCE_DIR, "mirror_{}_{}.txt".format(
                who.replace(":", "-").replace("/", "-"),
                datetime.datetime.now().strftime("%H%M%S")))
            with open(fname, "w") as f:
                f.write("MIRROR CAPTURE — {}\n".format(
                    datetime.datetime.now().isoformat()))
                f.write("source: {}\nbytes: {}\n".format(who, len(held)))
                f.write("payload they sent (and received back):\n")
                f.write(repr(bytes(held[:4096])))
            self.emit("INFO", "MIRROR", "Reflection preserved to the vault.")
        except Exception:
            pass

    def _forge_save(self, who, sess_log):
        """Persist the session transcript to the evidence vault."""
        try:
            os.makedirs(EVIDENCE_DIR, exist_ok=True)
            # collision-proof: simultaneous sessions from one IP would share a
            # second-resolution timestamp — a secrets token makes every seal unique
            out = os.path.join(EVIDENCE_DIR, "forge_{}_{}{}.txt".format(
                who.replace(".", "-"), int(time.time()),
                "_" + secrets.token_hex(3)))
            with open(out, "w") as f:
                f.write("EBOSHI'S FORGE — HONEYPOT TRANSCRIPT (log-only)\n")
                f.write("source: {}\n".format(who))
                f.write("captured: {}\n".format(
                    datetime.datetime.now().isoformat()))
                f.write("=" * 48 + "\n")
                f.write("\n".join(sess_log))
                f.write("\n")
            self.emit("INFO", "FORGE", "Transcript sealed: {}".format(out))
        except Exception:
            pass
    # -- CANARY: honeyfile read-detection via native inotify -----------------
    def _seed_canaries(self):
        """Create honeyfiles if missing (idempotent — preserves tampered files)."""
        os.makedirs(CANARY_DIR, exist_ok=True)
        for name, body in CANARY_FILES.items():
            p = os.path.join(CANARY_DIR, name)
            if not os.path.exists(p):
                try:
                    with open(p, "w") as f:
                        f.write(body)
                except Exception:
                    pass

    def _canary_worker(self):
        """Dual-truth canary: inotify for READS, hash-poll for TAMPER.
        Kernel write-events are unreliable here (btrfs/SELinux drops them —
        field-proven live), so the grove fingerprints its own honeyfiles.
        Blooms stay short so inotify events stay live; polls stay long so
        tampering never slips a full bloom cycle."""
        def _fp():
            """Stat snapshot of every honeyfile: {'name': (size, mtime_ns)}.
            STAT ONLY — reading content would fire IN_ACCESS and the grove
            would accuse itself of snooping on every poll cycle."""
            snap = {}
            for name in CANARY_FILES:
                fp = os.path.join(CANARY_DIR, name)
                try:
                    st = os.stat(fp)
                    snap[name] = (st.st_size, st.st_mtime_ns)
                except FileNotFoundError:
                    snap[name] = (-1, -1)
                except Exception:
                    snap[name] = (-2, -2)
            return snap
        import ctypes, ctypes.util, struct
        self._seed_canaries()
        libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        INOTIFY_FD = libc.inotify_init()
        if INOTIFY_FD < 0:
            self.emit("WARN", "CANARY", "inotify unavailable — canary sensor degraded.")
            return
        wd_map = {}
        try:
            # watch mask: 0x1 IN_ACCESS (reads) + 0x100 IN_CLOSE_WRITE (completed writes).
            # IN_MODIFY deliberately EXCLUDED — it fires mid-write (evidence capture
            # would race the attacker's buffer flush) and the grove's own healing
            # write would trigger itself into an infinite heal cascade.
            wd = libc.inotify_add_watch(INOTIFY_FD, CANARY_DIR.encode(), 0x1 | 0x100)
            wd_map[wd] = CANARY_DIR
        except Exception:
            pass
        self._grove_heal = {}   # last self-heal timestamp per file (echo suppression)
        # pristine baseline derives from CANARY_FILES itself (the known-good
        # content) — NOT from disk, so a file tampered BEFORE arming is caught
        # by size mismatch on the very first poll. mtime is learned on first
        # clean sighting and rebased after every heal.
        self._grove_fp = {n: (len(b), None) for n, b in CANARY_FILES.items()}
        self.emit("INFO", "CANARY",
                  "Canary files seeded ({} honeyfiles). Watching.".format(len(CANARY_FILES)))
        import select
        _poll_n = 0
        while not self.stop.is_set():
            # -- TAMPER POLL: hash every honeyfile every 5 loops (~5s) --
            _poll_n += 1
            if _poll_n % 5 == 0:
                try:
                    cur = _fp()
                    for name, (sz, mt) in cur.items():
                        bsz, bmt = self._grove_fp.get(name, (None, None))
                        if bmt is None and sz == bsz:
                            self._grove_fp[name] = (sz, mt)   # learn pristine mtime
                            continue
                        tampered = (sz != bsz) or (mt != bmt)
                        if tampered and time.time() - self._grove_heal.get(name, 0) > 2:
                            # TAMPER DETECTED by fingerprint — capture + heal + rebase
                            try:
                                os.makedirs(EVIDENCE_DIR, exist_ok=True)
                                ev = os.path.join(EVIDENCE_DIR,
                                                  "tampered_{}_{}.txt".format(
                                                      name.replace(".", "_"), int(time.time())))
                                # 3.5.38.10 RACE FIX: stamp the suppression
                                # clock BEFORE the evidence read — the old order
                                # let the den's own evidence-capture surface as
                                # an IN_ACCESS "insider read" of the tampered
                                # file (caught live in the 01:53 replay).
                                self._grove_heal[name] = time.time()
                                with open(os.path.join(CANARY_DIR, name)) as rf:
                                    tampered = rf.read()
                                with open(ev, "w") as f:
                                    f.write("EVIDENCE — tampered canary '{}'\n".format(name))
                                    f.write("captured: {}\n".format(
                                        datetime.datetime.now().isoformat()))
                                    f.write("content follows (tampered):\n")
                                    f.write(tampered)
                                self.emit("TRIP", "CANARY",
                                          "HONEYPOT MODIFIED: '{}' no longer matches its "
                                          "pristine fingerprint — insider tampering!".format(name))
                                self.emit("INFO", "CANARY",
                                          "Giving Grove: tampered copy preserved as evidence; "
                                          "regrowing pristine honeyfile.")
                                pp = os.path.join(CANARY_DIR, name)
                                with open(pp, "w") as f:
                                    f.write(CANARY_FILES[name])
                                try:
                                    st = os.stat(pp)
                                    self._grove_fp[name] = (st.st_size, st.st_mtime_ns)
                                except Exception:
                                    self._grove_fp[name] = (len(CANARY_FILES[name]), None)
                            except Exception:
                                pass
                except Exception:
                    pass
            try:
                r, _, _ = select.select([INOTIFY_FD], [], [], 1.0)
                if not r:
                    continue
                buf = os.read(INOTIFY_FD, 4096)
                if not buf:
                    continue
                # parse inotify events: [wd(int) mask(int) cookie(int) len(int) name]
                i = 0
                while i + 16 <= len(buf):
                    wd, mask, cookie, ln = struct.unpack_from("iIII", buf, i)
                    nm = buf[i+16:i+16+ln].split(b"\x00")[0].decode(errors="replace")
                    i += 16 + ln
                    if not self.enabled.get("canary", True):
                        continue
                    if mask & 0x1:  # IN_ACCESS — a read. inotify's one reliable truth here.
                        if nm in CANARY_FILES:
                            # suppression: the grove's own evidence-capture read
                            # (moments after a heal) is the forest breathing
                            if time.time() - self._grove_heal.get(nm, 0) < 10:  # 3.5.38.9: 2s->10s — heal+verify cycle lands ~6s later, old window blamed the heal's own re-verify read as an insider read (caught live in the 01:48 red-team assault)
                                continue
                            try:
                                _geo_pin_home("canary read: " + nm)
                            except Exception:
                                pass
                            self.emit("TRIP", "CANARY",
                                      "HONEYPOT READ: someone read '{}' — insider snooping!".format(nm))
                        else:
                            self.emit("WARN", "CANARY",
                                      "Canary dir activity: {} ({})".format(nm or "dir", what))
            except Exception:
                time.sleep(1.0)

    def _decoy_worker(self, port):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((HOST, port))
            s.listen(8)
            s.settimeout(1.0)
            self._decoy_socks.append(s)
            self.emit("INFO", "DECOY", "Decoy port {} armed.".format(port))
            self._report_arm_ready()
        except OSError as e:
            self.emit("WARN", "DECOY", "Decoy {} not armed ({}).".format(port, e))
            self._report_arm_ready()
            return
        while not self.stop.is_set():
            try:
                conn, addr = s.accept()
                who = addr[0]
                cls = self.classify_ip(who)
                if cls == "friendly":
                    conn.close()
                    self.emit("INFO", "DECOY",
                              "Whitelisted {} checked bait port {} (ignored).".format(who, port))
                elif who.startswith("127.") or who == "::1":
                    # 3.5.34: local probes get the same theater the
                    # remotes get — a reset is the honeypot tell that
                    # starves nikto/gobuster into smelling fake. Serve
                    # the web 404 on 8080/1337, banner on the rest,
                    # THEN log and let the tarpit hold the line.
                    try:
                        if port in (8080, 1337):
                            html = ("<html><head><title>Iron Town portal</title></head>"
                                    "<body><h1>Iron Town jobs portal</h1>"
                                    "<p>Login page is under maintenance.</p>"
                                    "<hr><i>nginx</i></body></html>")
                            resp = ("HTTP/1.1 404 Not Found\r\n"
                                    "Server: " + castle_form(CASTLE_WEB_FORMS, "remote" if port == 8080 else "elite") + "\r\n"
                                    "Content-Type: text/html\r\n"
                                    "Content-Length: {}\r\n"
                                    "Connection: close\r\n\r\n{}").format(
                                        len(html), html).encode()
                            conn.sendall(resp)
                            self.emit("INFO", "DECOY",
                                      "Web theater: plausible 404 served to local {}.".format(port))
                    except Exception:
                        pass
                    self.emit("WARN", "DECOY",
                              "LOCAL process probed bait port {}.".format(port))
                else:
                    # deterrence: facts first, alarm first, banner after — never delay a TRIP behind theater
                    try:
                        visit_n = self.ipm.count_visit(who)
                        # ports_seen: remember every bait port this host touched —
                        # a scanner sweeping many ports is louder than one knocking
                        ps = self.ipm.data.setdefault("ports_seen", {})
                        plist = ps.setdefault(who, [])
                        if port not in plist:
                            plist.append(port)
                            self.ipm.save()
                        pairs = self.ipm.data.get("pairs", {})
                        if len(plist) >= 3:
                            # multi-port sweep detected: shared-fate pairing kicks in.
                            # consecutive sweepers get bound as one campaign.
                            last = self.ipm.data.get("last_sweeper")
                            if last and last != who:
                                self.ipm.touch_pair(last, who)
                            self.ipm.data["last_sweeper"] = who
                            self.ipm.save()
                    except Exception:
                        pass
                    # TRIP FIRST: facts are on file, sound the alarm immediately
                    if cls == "hostile":
                        self.emit("TRIP", "DECOY",
                                  "[BLACKLISTED] {} hit bait port {}!".format(who, port))
                        self.geo_queue.put((who, port))
                    elif cls == "gray":
                        # 3.5.25: watched with prejudice — the graylist
                        # contacts are announced and traced, visit-counted,
                        # but they don't scream TRIP on a single knock.
                        self.emit("WARN", "DECOY",
                                  "[GRAYLIST] watched host {} checked bait port {} (visit {}).".format(
                                      who, port, self.ipm.count_visit(who)))
                        self.geo_queue.put((who, port))
                    elif cls == "bounced":
                        self.emit("TRIP", "DECOY",
                                  "[BOUNCED] {} RETURNED and hit bait port {} — evaded firewall!".format(who, port))
                        self.geo_queue.put((who, port))
                    else:
                        self.emit("TRIP", "DECOY",
                                  "HOSTILE CONTACT: {} hit bait port {}.".format(who, port))
                        self.geo_queue.put((who, port))
                    # THEN theater: banner drama (drip-feed geo trace, tokens) after the alert
                    try:
                        if port in (8080, 1337):
                            # 3.5.32 ARMOR 2: web decoys speak plausible
                            # HTTP — a real server answers 404s; a reset
                            # with no reply is the honeypot tell that
                            # starves nikto/gobuster into smelling fake.
                            try:
                                peek = conn.getsockopt(socket.SOL_SOCKET,
                                                       socket.SO_RCVBUF)
                            except Exception:
                                peek = 0
                            html = ("<html><head><title>Iron Town portal</title></head>"
                                    "<body><h1>Iron Town jobs portal</h1>"
                                    "<p>Login page is under maintenance.</p>"
                                    "<hr><i>nginx</i></body></html>")
                            resp = ("HTTP/1.1 404 Not Found\r\n"
                                    "Server: " + castle_form(CASTLE_WEB_FORMS, "remote" if port == 8080 else "elite") + "\r\n"
                                    "Content-Type: text/html\r\n"
                                    "Content-Length: {}\r\n"
                                    "Connection: close\r\n\r\n{}").format(
                                        len(html), html).encode()
                            conn.sendall(resp)
                            self.emit("INFO", "DECOY",
                                      "Web theater: plausible 404 served to {}.".format(who))
                        else:
                            banner_txt = self._trace_banner(who)
                            conn.sendall(banner_txt.encode())
                        self.emit("INFO", "DECOY",
                                  "Eye contact made. Trace notice dispatched to the tapper"
                                  + (" (visit #{})".format(visit_n) if visit_n >= 2 else "") + ".")
                    except Exception:
                        pass
                    finally:
                        # TARPIT: hold the connection open to waste scanner time
                        try:
                            self.hold_tarpit(conn)
                        except Exception:
                            conn.close()
            except socket.timeout:
                continue
            except OSError:
                break
        try:
            s.close()
        except OSError:
            pass

    # -- sensor: watchdog ---------------------------------------------------
    def _watchdog_worker(self):
        first = True
        baseline = set()
        while not self.stop.is_set():
            if self.enabled["watchdog"]:
                self.stats["watchdog"]["alive"] = True
                found = set()
                for line in self.run(["ss", "-tulnpH"]).splitlines():
                    parts = line.split()
                    if len(parts) < 5 or parts[0] not in ("tcp", "udp"):
                        continue
                    laddr = parts[4]
                    try:
                        lport = int(laddr.rsplit(":", 1)[1])
                    except (ValueError, IndexError):
                        continue
                    if parts[0] == "udp" and "*" in laddr and lport > UDP_NOISE_CEILING:
                        continue
                    proc = line.split("users:")[-1].strip() if "users:" in line else "?"
                    found.add((parts[0], laddr, proc))
                if first:
                    baseline = found
                    self.emit("INFO", "WATCHDOG",
                              "Baseline: {} listeners locked.".format(len(found)))
                    first = False
                else:
                    # 3.5.29 QUIET FAMILY: friendly binaries count and pin
                    # silently; strangers still get the loud TRIP.
                    QUIET_FAMILY = ("firefox", "plasma", "kdeconnect", "ollama", "llama-server",
                                    "plasmashell", "kwin_wayland")
                    for proto, addr, proc in found - baseline:
                        friendly = any(nm in proc for nm in QUIET_FAMILY)
                        if not friendly:
                            self.emit("TRIP", "WATCHDOG",
                                      "NEW LISTENER: {} on {} -> {}".format(proto, addr, proc))
                        # 3.5.2: a new ear opened on this machine —
                        # friendly or not, the home ring counts it.
                        try:
                            _geo_pin_home("listener: " + addr)
                        except Exception:
                            pass
                    baseline |= found
                self.stats["watchdog"]["note"] = "{} sockets".format(len(found))
            self.wait(5)

    # -- sensor: neighbor ---------------------------------------------------
    def _sentinel_worker(self):
        """3.0 SENTINEL: passive whole-LAN tripwire mesh node. Reads
        /proc/net/arp once per sweep, diffs against known neighbors, and
        WARNS on strangers. Sends NOTHING — ears only, always."""
        known = set()
        primed = False
        while not self.stop.is_set():
            try:
                with open("/proc/net/arp") as f:
                    rows = f.readlines()[1:]
                seen = set()
                for row in rows:
                    parts = row.split()
                    if len(parts) < 4:
                        continue
                    ip, hw = parts[0], parts[3]
                    if hw in ("00:00:00:00:00:00", ""):
                        continue
                    seen.add((ip, hw))
                if not primed:
                    known = seen
                    primed = True
                    self.emit("INFO", "SENTINEL",
                              "Lan mesh primed: {} known neighbors under quiet "
                              "watch.".format(len(known)))
                else:
                    strangers = seen - known
                    for ip, hw in strangers:
                        # 3.6.4: consult the registry BEFORE barking —
                        # the router (graylisted) was announced as
                        # "Unknown neighbor" twice overnight because the
                        # sentinel never read the memo.
                        _cls = "unknown"
                        try:
                            _cls = self.classify_ip(ip)
                        except Exception:
                            pass
                        if _cls == "friendly":
                            self.emit("INFO", "SENTINEL",
                                      "Friendly {} ({}) joined the lan.".format(ip, hw))
                        elif _cls in ("gray", "bounced"):
                            self.emit("INFO", "SENTINEL",
                                      "[GRAYLIST] watched device {} ({}) on the "
                                      "lan. Quiet eyes, no siren.".format(ip, hw))
                        elif _cls == "hostile":
                            self.emit("TRIP", "SENTINEL",
                                      "[BLACKLISTED] {} ({}) appeared on the lan!".format(ip, hw))
                        else:
                            self.emit("WARN", "SENTINEL",
                                      "Unknown neighbor appeared on the lan: {} "
                                      "({}). Watching.".format(ip, hw))
                        known.add((ip, hw))
                    vanished = known - seen
                    for ip, hw in vanished:
                        self.emit("INFO", "SENTINEL",
                                  "{} ({}) left the lan.".format(ip, hw))
                        known.discard((ip, hw))
            except FileNotFoundError:
                self.emit("WARN", "SENTINEL",
                          "/proc/net/arp unreadable — sentinel grounded.")
                return
            except Exception:
                pass
            for _ in range(20):          # 20 x 1.5s = 30s sweep
                if self.stop.is_set():
                    return
                time.sleep(1.5)

    def _neighbor_worker(self):
        first = True
        while not self.stop.is_set():
            if self.enabled["neighbor"]:
                cur = {}
                for line in self.run(["ip", "neigh"]).splitlines():
                    parts = line.split()
                    if "lladdr" in parts and "FAILED" not in line \
                            and "INCOMPLETE" not in line:
                        mac = parts[parts.index("lladdr") + 1]
                        cur[mac] = parts[0]
                if first:
                    self._known_macs = dict(cur)
                    self.emit("INFO", "NEIGHBOR",
                              "Baseline: {} LAN neighbors locked.".format(len(cur)))
                    first = False
                else:
                    for mac, ip in cur.items():
                        if mac not in self._known_macs:
                            cls = self.classify_ip(ip)
                            # 3.6.4: MAC-first consultation — an unlisted
                            # IP wearing a known household MAC (the printer
                            # and its shifting IPv6 coats) is a gray device,
                            # not an UNKNOWN. Hardware is the identity.
                            if cls == "unknown":
                                _mcls = None
                                try:
                                    _mcls = self.ipm.classify_mac(mac)
                                except Exception:
                                    pass
                                if _mcls:
                                    cls = _mcls
                            if cls == "friendly":
                                self.emit("INFO", "NEIGHBOR",
                                          "Known friendly {} rejoined (MAC {}).".format(ip, mac))
                            elif cls == "hostile":
                                self.emit("TRIP", "NEIGHBOR",
                                          "[BLACKLISTED] {} appeared on LAN (MAC {})!".format(ip, mac))
                            elif cls == "gray":
                                # 3.5.25: gray device seen — logged loud, counted, no siren
                                self.emit("WARN", "NEIGHBOR",
                                          "[GRAYLIST] watched device {} on LAN (MAC {}).".format(ip, mac))
                            elif cls == "bounced":
                                self.emit("TRIP", "NEIGHBOR",
                                          "[BOUNCED] {} back on LAN despite firewall drop (MAC {})!".format(ip, mac))
                            else:
                                self.emit("TRIP", "NEIGHBOR",
                                          "UNKNOWN DEVICE on LAN: {} (MAC {})".format(ip, mac))
                                # 3.5.38.2: autosweep answers the knock itself
                                try:
                                    self._nmap_stranger_auto_sweep(ip)
                                except Exception:
                                    pass
                        # ---- COATCHECK: piggyback / MAC-spoof tripwire -------------
                        # a known MAC presenting from a DIFFERENT IP than before:
                        # either a cloner wearing its coat, or a re-DHCP. Compare
                        # against the coats handed out at baseline.
                        elif self._known_macs.get(mac) not in (None, ip):
                            self.emit("TRIP", "COATCHECK",
                                      "MAC IDENTITY SHIFT: {} (MAC {}) moved {} -> {} — "
                                      "cloned device or address theft?".format(
                                          ip, mac, self._known_macs[mac], ip))
                    # duplicate coat: same MAC wearing two IPs at once in this sweep
                    # (ip neigh rarely shows it, but a spoofer mid-transition can)
                    seen_ips = {}
                    for mac, ip in cur.items():
                        seen_ips.setdefault(mac, []).append(ip)
                    for mac, ips in seen_ips.items():
                        if len(ips) > 1:
                            self.emit("TRIP", "COATCHECK",
                                      "DUPLICATE COAT: MAC {} answering for multiple IPs "
                                      "({}) — a piggybacker is wearing this device's "
                                      "identity.".format(mac, ", ".join(ips)))
                    self._known_macs.update(cur)
                self.stats["neighbor"]["note"] = "{} seen".format(len(cur))
            self.wait(10)

    # -- sensor: session ------------------------------------------------------
    def _session_worker(self):
        first = True
        while not self.stop.is_set():
            if self.enabled["session"]:
                now = set()
                for line in self.run(["who"]).splitlines():
                    if line.strip():
                        now.add(line.split()[0])
                if first:
                    self._last_sessions = now
                    self.emit("INFO", "SESSION",
                              "Baseline sessions: {}".format(sorted(now) or "none"))
                    first = False
                else:
                    for user in now - self._last_sessions:
                        self.emit("TRIP", "SESSION",
                                  "NEW LOGIN SESSION: user '{}'".format(user))
                    for user in self._last_sessions - now:
                        self.emit("INFO", "SESSION",
                                  "Session for '{}' ended.".format(user))
                    self._last_sessions = now
                self.stats["session"]["note"] = "{} active".format(len(now))
            self.wait(15)

    # -- sensor: usb ----------------------------------------------------------
    def _usb_devices(self):
        devs = {}
        listing = os.listdir("/sys/bus/usb/devices") if os.path.isdir("/sys/bus/usb/devices") else []
        for p in listing:
            if ":" in p:
                continue
            try:
                with open("/sys/bus/usb/devices/{}/idVendor".format(p)) as f:
                    vid = f.read().strip()
                with open("/sys/bus/usb/devices/{}/idProduct".format(p)) as f:
                    pid = f.read().strip()
                prod = ""
                pprod = "/sys/bus/usb/devices/{}/product".format(p)
                if os.path.exists(pprod):
                    with open(pprod) as f:
                        prod = f.read().strip()
                devs[p] = "{}/{} {}".format(vid, pid, prod).strip()
            except OSError:
                continue
        return devs

    def _usb_worker(self):
        first = True
        while not self.stop.is_set():
            if self.enabled["usb"]:
                cur = self._usb_devices()
                if first:
                    self._usb_known = set(cur)
                    self.emit("INFO", "USB",
                              "Baseline: {} USB devices known.".format(len(cur)))
                    first = False
                else:
                    for path, desc in cur.items():
                        if path not in self._usb_known:
                            self.emit("TRIP", "USB",
                                      "PERIPHERAL ATTACHED: {} [{}]".format(desc, path))

                            # 3.5.2: hardware walked in the door
                            try:
                                _geo_pin_home("usb attach: " + desc)
                            except Exception:
                                pass
                    for path in list(self._usb_known - set(cur)):
                        self._usb_known.discard(path)
                        self.emit("WARN", "USB", "Peripheral removed: {}.".format(path))
                    self._usb_known |= set(cur)
                self.stats["usb"]["note"] = "{} attached".format(len(cur))
            self.wait(20)

    # -- sensor: persist --------------------------------------------------------
    def _persist_fingerprint(self):
        """3.5.38.11: CONTENT fingerprints, not stat ghosts. (mtime, size)
        could never recognize a restoration — cp changes mtime, so a
        recovered .bashrc still screamed 'possible backdoor'. Files hash
        by content (stat fallback if unreadable); dirs hash recursively so
        a rename-dodging implant inside .ssh cannot masquerade as
        innocuous listing churn."""
        import hashlib
        fp = {}
        for path in PERSIST_FILES:
            try:
                h = hashlib.sha256()
                with open(path, "rb") as f:
                    while True:
                        chunk = f.read(8192)
                        if not chunk:
                            break
                        h.update(chunk)
                fp[path] = h.hexdigest()
            except OSError:
                try:
                    st = os.stat(path)
                    fp[path] = ("stat", st.st_size)
                except OSError:
                    fp[path] = None
        for d in PERSIST_DIRS:
            fp["DIR:" + d] = self._dir_hash(d)
        return fp

    def _dir_hash(self, path, cap=256):
        """3.5.38.11: recursive salted content hash for watched dirs.
        Path+name+content all feed the digest — renames inside the dir
        change it, content edits change it, deletions change it. Capped so
        a pathological dir cannot stall the 30s poll loop."""
        import hashlib
        h = hashlib.sha256()
        n = 0
        try:
            for root, dirs, files in os.walk(path):
                dirs.sort()
                files.sort()
                for fn in files:
                    n += 1
                    if n > cap:
                        h.update(b"<truncated-at-cap>")
                        break
                    fp = os.path.join(root, fn)
                    h.update(fp.encode(errors="replace"))
                    try:
                        with open(fp, "rb") as f:
                            while True:
                                chunk = f.read(8192)
                                if not chunk:
                                    break
                                h.update(chunk)
                    except OSError:
                        h.update(b"<unreadable>")
        except OSError:
            return None
        return h.hexdigest()

    def _persist_classify(self, key, cur_v, state_v, pristine_v):
        """3.5.38.11: one classifier, one story. A fingerprint that returns
        to the boot-time pristine baseline is REMEDIATION (INFO 'RESTORED'),
        not intrusion — the old code vilified the operator's own cleanup.
        Honest caveat, recorded: the baseline is boot-time state, so an
        implant that predates boot is indistinguishable from furniture."""
        if cur_v == pristine_v:
            return ("INFO", "RESTORED: {} returned to pristine baseline — "
                    "remediation observed, not intrusion.".format(key))
        if cur_v is None:
            return ("WARN", "Path vanished: {}".format(key))
        if state_v is None:
            return ("WARN", "NEW persistence path: {}".format(key))
        return ("TRIP", "MODIFIED: {} (possible backdoor)".format(key))

    def _persist_worker(self):
        first = True
        while not self.stop.is_set():
            if self.enabled["persist"]:
                cur = self._persist_fingerprint()
                if first:
                    self._persist_state = cur
                    self._persist_pristine = dict(cur)
                    # 3.5.38.12 GOLDEN FINGERPRINT: seal the pristine baseline
                    # to disk. Every boot compares live fingerprints to the
                    # seal BEFORE arming — an implant that predates the
                    # current boot can no longer launder itself in via
                    # restart (the boot-time-baseline caveat from 3.5.38.11,
                    # now closed). First seal is loud so the operator can
                    # vouch for it; drift is a WARN, never silent.
                    try:
                        import json as _pbj
                        _bp = os.path.expanduser(
                            "~/.config/wraith_wire/persist_baseline.json")
                        _norm = {k: (list(v) if isinstance(v, tuple) else v)
                                 for k, v in cur.items()}
                        _sealed = {}
                        if os.path.exists(_bp):
                            try:
                                _sealed = _pbj.load(open(_bp)).get("baseline") or {}
                            except Exception:
                                _sealed = {}
                        if _sealed:
                            _drift = [k for k, v in _norm.items()
                                      if k in _sealed and _sealed[k] != v]
                            if _drift:
                                self.emit("WARN", "PERSIST",
                                          "GOLDEN SEAL DRIFT: {} differ(s) from the "
                                          "sealed baseline — possible implant "
                                          "predating this boot. Re-sealing NOW; "
                                          "vouch for it or investigate.".format(_drift[:3]))
                        else:
                            self.emit("INFO", "PERSIST",
                                      "Golden baseline sealed: {} paths vouched "
                                      "at first arm. The seal persists across "
                                      "boots.".format(len(_norm)))
                        _pbj.dump({"sealed_at": time.time(), "baseline": _norm},
                                  open(_bp, "w"), indent=1)
                    except Exception:
                        pass
                    self.emit("INFO", "PERSIST", "Persistence sentinel armed.")
                    first = False
                else:
                    pristine = getattr(self, "_persist_pristine", {})
                    for key in cur:
                        if cur[key] != self._persist_state.get(key):
                            lvl, msg = self._persist_classify(
                                key, cur[key], self._persist_state.get(key),
                                pristine.get(key))
                            self.emit(lvl, "PERSIST", msg)
                    self._persist_state = cur
                # 3.7.1 KERNEL TATTLE LAYER: auditd watches the same
                # sacred files at kernel speed (wraith_ssh / wraith_rc
                # keys, sudo'd in by the operator). Each poll cycle we
                # drain the kernel's ledger for OUR keys; any hit means
                # a privileged write happened between polls - zero-day
                # notification, not 30-second-average notification.
                try:
                    _r = os.popen(
                        "sudo -n aureport -k -ts recent 2>/dev/null | "
                        "grep -E 'wraith_ssh|wraith_rc' | tail -3").read()
                    if _r.strip() and _r != getattr(self, "_last_audit_drain", ""):
                        self.emit("WARN", "PERSIST",
                                  "KERNEL TATTLE: auditd logged a privileged "
                                  "touch on watched persistence files:\n" +
                                  _r.strip())
                        self._last_audit_drain = _r
                except Exception:
                    pass
                self.stats["persist"]["note"] = (
                    "clean // auditd eyes on" if not first else "arming")
            self.wait(30)

    # -- sensor: route ----------------------------------------------------------
    def _route_worker(self):
        first = True
        vpn_up = True
        ks_up = True
        while not self.stop.is_set():
            if self.enabled["route"]:
                nets = os.listdir("/sys/class/net") if os.path.isdir("/sys/class/net") else []
                vpn_now = "proton0" in nets
                ks_now = "pvpnksintrf0" in nets
                dflt = self.run(["ip", "route", "show", "default"]).strip().splitlines()
                dflt = dflt[0] if dflt else "(none)"
                if first:
                    self._prev_route = dflt
                    self.emit("INFO", "ROUTE",
                              "Route guard set. VPN={} killswitch={}".format(vpn_now, ks_now))
                    first = False
                else:
                    if vpn_up and not vpn_now:
                        self.emit("TRIP", "ROUTE", "VPN TUNNEL DOWN — proton0 vanished!")
                    if ks_up and not ks_now:
                        self.emit("TRIP", "ROUTE", "KILL SWITCH INTERFACE GONE (pvpnksintrf0)!")
                    if vpn_now and not vpn_up:
                        self.emit("INFO", "ROUTE", "VPN tunnel restored.")
                    if dflt != self._prev_route:
                        self.emit("WARN", "ROUTE", "Default route changed: {}".format(dflt))
                        self._prev_route = dflt
                vpn_up, ks_up = vpn_now, ks_now
                self.stats["route"]["note"] = "vpn:{} ks:{}".format(vpn_now, ks_now)
            self.wait(20)

    # -- sensor: egress -----------------------------------------------------------
    def _egress_worker(self):
        first = True
        while not self.stop.is_set():
            if self.enabled["egress"]:
                try:
                    with urllib.request.urlopen(EGRESS_URL, timeout=8) as r:
                        j = json.loads(r.read().decode())
                        ip = j.get("ip", "?")
                        org = j.get("org", "?")
                    if first:
                        self._prev_egress = ip
                        self.emit("INFO", "EGRESS", "Exit IP baseline: {} ({})".format(ip, org))
                        first = False
                    elif ip != self._prev_egress:
                        self.emit("WARN", "EGRESS",
                                  "EXIT CHANGED: {} -> {} ({})".format(self._prev_egress, ip, org))
                        self._prev_egress = ip
                    # vital-strip cache: egress sightings feed the top bar
                    try:
                        ui_cb = getattr(self, "ui_exit_callback", None)
                        if ui_cb:
                            ui_cb(ip)
                    except Exception:
                        pass
                    self.stats["egress"]["note"] = str(ip)
                except Exception:
                    self.stats["egress"]["note"] = "lookup failed"
            self.wait(120)

    # -- lifecycle ------------------------------------------------------------------
    def _report_arm_ready(self):
        """Speak 'grid armed' once all decoy sockets have attempted binding."""
        with self._arm_ready_lock:
            self._arm_ready_count += 1
            if self._arm_ready_count == len(DECOY_PORTS):
                self.q.put(("INFO", "SYSTEM",
                            "[VOICE] All decoys processed — grid ready."))
                try:
                    say = getattr(self, "_arm_say", None)
                    if say:
                        say()
                except Exception:
                    pass

    def start(self):
        self.stop.clear()
        with self._arm_ready_lock:
            self._arm_ready_count = 0
        for port in DECOY_PORTS:
            threading.Thread(target=self._decoy_worker, args=(port,),
                             daemon=True, name="decoy-{}".format(port)).start()
        for name, fn in (("watchdog", self._watchdog_worker),
                         ("neighbor", self._neighbor_worker),
                         ("session", self._session_worker),
                         ("usb", self._usb_worker),
                         ("persist", self._persist_worker),
                         ("route", self._route_worker),
                         ("egress", self._egress_worker),
                         ("canary", self._canary_worker),
                         ("forge", self._forge_worker),
                         ("mirror", self._mirror_worker),
                         ("sentinel", self._sentinel_worker)):
            threading.Thread(target=fn, daemon=True, name=name).start()

    def shutdown(self):
        self.stop.set()
        for s in self._decoy_socks:
            try:
                s.close()
            except OSError:
                pass


# ------------------------------ UI -------------------------------------------

def round_card(parent, radius=18, bg=CARD, edge=EDGE, glow=False, pad=12,
               height=None):
    """Rounded glass card built from a canvas; returns (frame, canvas).
    Use `frame` as the container for widgets; canvas paints the pill shape."""
    canv = tk.Canvas(parent, bg=parent["bg"] if isinstance(parent, (tk.Frame,)) else parent.cget("bg"),
                     highlightthickness=0, bd=0)
    if height is not None:
        canv.config(height=height)
    fram = tk.Frame(canv, bg=bg)
    # delay paint until size known
    def _paint(event):
        w, h = event.width, event.height
        canv.delete("card")
        r = radius
        if glow:
            # 3.7.3 GLASS-CITY GLOW: stacked translucent halo rings -
            # the frosted-neon promise, finally painted. Outer rings
            # are faint edge-tint blurs, inner ones approach the card
            # body, approximating a soft light bleed on smoked glass.
            for rr, col in ((r + 7, "#16223a"), (r + 5, "#1d2f52"),
                            (r + 3, "#25406c")):
                pts = []
                import math as _gm
                for ang in range(0, 360, 8):
                    x = w/2 + (w/2 - 2) * _gm.cos(_gm.radians(ang))
                    y = h/2 + (h/2 - 2) * _gm.sin(_gm.radians(ang))
                    pts.extend((x, y))
                # scale the ring outward by padding the bbox slightly
                canv.create_polygon(pts, fill="", outline=col, width=5,
                                    tags="card", smooth=True)
        # main pill body
        points = []
        step = max(1, r // 6)
        for ang in range(0, 360, 6):
            import math as _m
            cx, cy = w / 2, h / 2
            # rounded rect via arcs approximation (smooth=True)
        # simpler: use create_arc quartets + rects to fake smooth rounding
        canv.create_rectangle(r, 0, w - r, h, fill=bg, outline="", tags="card")
        canv.create_rectangle(0, r, w, h - r, fill=bg, outline="", tags="card")
        for cx, cy in ((r, r), (w - r, r), (r, h - r), (w - r, h - r)):
            x0 = cx - r if cx == r else w - r * 2
            x1 = cx + r if cx == r else w
            x0 = cx - r
            x1 = cx + r
            y0 = cy - r
            y1 = cy + r
            canv.create_oval(x0, y0, x1, y1, fill=bg, outline="", tags="card")
        if edge:
            # rounded outline via arc-chained smooth line
            # (3.8.2: falsy edge = dissolved card — no outline at all,
            # nothing for the line painter to choke on)
            import math as _m
            pts = []
            for ang in range(0, 91, 6):
                pts.append((r + r * _m.cos(_m.radians(ang)), r + r * _m.sin(_m.radians(ang))))
            canv.create_line(pts, smooth=True, fill=edge, width=1, tags="card")
        fram.place(in_=canv, relx=0.5, rely=0.5, anchor="center", relwidth=1.0, relheight=1.0)
    fram.place_config = fram.place
    canv.bind("<Configure>", _paint)
    return fram, canv


class TripwireUI:

    STATE_ARMED, STATE_ALERT, STATE_ALARM = "ARMED", "ALERT", "ALARM"

    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.ipm = IpIntel()
        self.hub = SensorHub(self.q, self.ipm)
        self.audio = WraithAudio()
        self.armed = False
        self.state = self.STATE_ARMED
        self.curse = 0            # Cursed Arm: unacked-TRIP visual debt
        self.trip_times = collections.deque()
        self.mode = "AUTO"
        self.power_ac = True
        self.batt_pct = None
        self.trip_times = collections.deque()
        self.threat_score = 0.0
        self.events = []
        self.feed_lines = []
        self.filter = "ALL"
        self.focus_ip = None
        self.acked_at = 0.0
        self.started = time.time()
        self.sensor_muted = {}      # per-sensor voice mutes
        self._sensor_focus = None   # per-sensor feed focus
        # HUD live-state home (was on WraithAudio since 2.4 — the disk file
        # carried the drift; tick reads these off the UI, so the UI owns them)
        self._prog_last = 0.0
        self._prog_events = 0
        self._prog_done = 0
        self._hud_n = 0
        self._hud_cpu_pct = 0.0
        self._hud_rss = 0.0
        # 2.7.1 tones_on home: same 2.4-era drift as _prog_last — five call
        # sites read it off the UI; the UI now owns it. Audio keeps its own.
        self.tones_on = False

        root.title("WRAITH WIRE — Tripwire Console")
        # 3.7.3 GLASS-CITY DEPTH: root washes toward the hex-rain hue -
        # panels float as frosted glass above a darker city floor.
        root.configure(bg="#080a12")
        root.geometry("1200x740")
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        # 3.7.0 ESC DOCTRINE, GLOBAL: the X button lives at the mercy of
        # the window manager - on glitchy compositors it vanishes. The
        # keyboard is sovereign: Escape closes the den, always, and the
        # Shift-Escape is reserved for when focus is on the feed itself.
        root.bind("<Escape>", lambda e: self.on_close())
        # 3.7.0 CLICK-ANYWHERE DISMISS: any press, anywhere in the den,
        # unposts any open dropdown first. Bound on the toplevel so
        # every child inherits it via bindtags; add='+' protects the
        # Esc doctrine and every existing child binding.
        root.bind("<Button-1>", self._dismiss_menus, add="+")
        root.bind("<Button-3>", self._dismiss_menus, add="+")

        self._build_ui()
        self._tick_battery()
        self.root.after(100, self._drain)
        self.root.after(150, self._tick_progress)
        self.root.after(1000, self._tick_slow)
        # 3.7.0 BUILD STAMP: the running build announces itself in the
        # log so backups and live builds can never be confused again.
        # Every scar tonight has a receipt; this is the signature.
        self.push_local("INFO", "SYSTEM",
                        "WRAITH WIRE v3.7.0 - The Council of Souls, refined. "
                        "Creeds: live. Court: advisory-sealed. Intel: sealed-gate. "
                        "Guillotine: slain. Lightning: parallel. Operator: Ghost.")
        # startup greeting — she introduces herself when the app opens
        self.root.after(2500, lambda: self.audio.say(self._greeting(), min_gap=0))
        self.root.after(31000, lambda: self._night_volume_check())
        self.root.after(30000, lambda: self._night_volume_check_repeat())
        # NIGHTFALL wake-word intro — announced once at launch
        _nf_op = (getattr(self, "soul", None) or {}).get("operator", "Ghost")
        import random as _nf_r
        # 3.6.11 WAKECAST: no self-introduction - the greeting above is
        # the whole speech. She takes the post, states the peace, and
        # holds her tongue until summoned. Operators do not introduce
        # themselves to their own watchtower.

        # 3.6.11 NO COMMAND MENU: the operator knows the five words by
        # heart. She greets, she names herself, and then she holds her
        # tongue until spoken to. The menu is deleted, not silenced.
        # UI ADVANCEMENT: live window-title status (ARMED/threat index)
        self.root.after(100, self._title_status)
        # soul: daily debrief — she remembers and reports at noon
        self.root.after(120000, lambda: self._schedule_debrief())
        # soul: idle chatter — she muses while on watch
        self.root.after(2700000, lambda: self._idle_chatter())

    def _idle_chatter(self):
        """Every ~45 min while armed: a murmured line so she feels alive."""
        try:
            if self.armed and self.audio.enabled:
                import random as _r
                op = self.soul.get("operator", "Ghost")
                hour = datetime.datetime.now().hour
                if 0 <= hour < 6:
                    pool = ["Quiet hours. Even the forest spirits are asleep.",
                            "Still here, {}. Nothing stirs, not even a kodama.".format(op),
                            "The Nightwalker keeps the dark hours. I keep everything else.".format(op),
                            "Three in the dark, {}. Every shadow accounted for.".format(op),
                            "The moon is on watch with me. Neither of us blinks.".format(op),
                            "Sleep well, {}. The wire does not.".format(op),
                            "Deep night. The traplines are silent. That is a good sound.".format(op)]
                elif 6 <= hour < 12:
                    pool = ["Morning watch. The mist lifts, the wire holds.",
                            "Sunrise sector. I see with eyes unclouded.",
                            "Dawn report, {}: nothing crossed the treeline.".format(op),
                            "The forest exhales. Another quiet morning, {}.".format(op),
                            "Coffee hour. I take mine black and hexadecimal, {}.".format(op),
                            "Good morning, {}. The kanji on the wire reads: all clear.".format(op)]
                elif 12 <= hour < 18:
                    pool = ["Afternoon patrol. The wire is quiet.",
                            "Pulse check complete. Even the deer gods sleep lightly.",
                            "Midday watch, {}. The sun is loud; the log is silent.".format(op),
                            "The forge is cold, the grove is green. All is as it should be, {}.".format(op),
                            "Nothing to report, {}. And I have learned to love that sentence.".format(op),
                            "Afternoon light through the canopy, {}. No strangers under it.".format(op)]
                else:
                    pool = ["Evening watch. The dark is ours.",
                            "Night falls. I see everything, {}.".format(op),
                            "You cannot alter your fate, {}. But you can rise to meet it.".format(op),
                            "The lamps are lit, {}. Let them come and be counted.".format(op),
                            "Dusk settles on the forest. My favorite hour to be watchful, {}.".format(op),
                            "The wires hum in the dark, {}. They hum: all clear.".format(op),
                            "Evening, {}. The owl is awake, the fox is listening, the forest holds.".format(op)]
                self.audio.say(_r.choice(pool), min_gap=0)
        except Exception:
            pass
        self.root.after(2700000, self._idle_chatter)
        # soul: operator name + quips + night mode (persisted)
        self.cfg_path = os.path.expanduser("~/.config/wraith_wire/soul.json")
        try:
            os.makedirs(os.path.dirname(self.cfg_path), exist_ok=True)
            if os.path.exists(self.cfg_path):
                with open(self.cfg_path) as f:
                    self.soul = json.load(f)
            else:
                self.soul = {"operator": "Ghost", "quip_mod": 3, "volume": 100}
                with open(self.cfg_path, "w") as f:
                    json.dump(self.soul, f)
        except Exception:
            self.soul = {"operator": "Ghost", "quip_mod": 3, "volume": 100}

    # ---------------- layout ----------------
    # ---------------- VITAL STRIP: the realm surveyed ------------------------
    def _refresh_vitals(self):
        """Top-bar doctrine: DNS / VPN / KS / EXIT / POWER / THREAT / CURSE.
        Real system queries, defensively wrapped; refreshes every 10s."""
        try:
            # DNS: first configured resolver (from resolvectl, systemd-resolved)
            dns = "?"
            try:
                out = subprocess.run(["resolvectl", "status"],
                                     capture_output=True, timeout=4).stdout.decode()
                m = re.search(r"DNS Servers:\s*([^\n]+)", out)
                if m:
                    dns = m.group(1).strip().split()[0]
            except Exception:
                pass
            # VPN + killswitch: interface presence, ground truth
            try:
                nets = os.listdir("/sys/class/net")
                vpn = "proton0" in nets
                ks = "pvpnksintrf0" in nets
            except Exception:
                vpn, ks = None, None
            # EXIT: cached from egress sensor's last sighting
            exit_ip = getattr(self, "_last_exit_ip", "--")
            # POWER: /sys ground truth
            pwr = "?"
            try:
                ac = os.path.exists("/sys/class/power_supply/AC/online") and \
                    open("/sys/class/power_supply/AC/online").read().strip() == "1"
                pct_f = "/sys/class/power_supply/BAT0/capacity"
                pct = open(pct_f).read().strip() if os.path.exists(pct_f) else "?"
                pwr = "{}{}%".format("AC " if ac else "BAT ", pct)
            except Exception:
                pass
            self._set_vital("dns", dns)
            self._set_vital("vpn", "UP" if vpn else "DOWN",
                           GREEN if vpn else RED if vpn is False else GRAY)
            self._set_vital("ks", "UP" if ks else "DOWN",
                           GREEN if ks else RED if ks is False else GRAY)
            self._set_vital("exit", exit_ip)
            self._set_vital("pwr", pwr)
            self._set_vital("threat", "{:.0f}".format(getattr(self, "threat_score", 0.0)),
                           ACCENT if getattr(self, "threat_score", 0.0) > 25 else FG)
            self._set_vital("curse", str(getattr(self, "curse", 0)),
                           GREEN if getattr(self, "curse", 0) == 0 else
                           (YELLOW if getattr(self, "curse", 0) < 5 else RED))
        except Exception:
            pass
        # 3.7.4 LIVE PILLS: the WALL and SUG canvases repaint every beat -
        # a ban rising changes the pill before your eyes. Wall holds
        # someone = red; clean wall = green. Suggestions pending = amber.
        try:
            _wt = self._wall_text()
            _wbans = 0
            if _wt.replace("WALL: ", "").isdigit():
                _wbans = int(_wt.replace("WALL: ", ""))
            self._repill(self.wall_btn,
                         text=_wt,
                         col=GREEN if _wbans == 0 else RED)
        except Exception:
            pass
        try:
            _st = self._sug_text()
            _spend = 0
            if _st.replace("SUG: ", "").isdigit():
                _spend = int(_st.replace("SUG: ", ""))
            self._repill(self.sug_btn,
                         text=_st,
                         col=GRAY if _spend == 0 else AMBER)
        except Exception:
            pass
        self.root.after(10000, self._refresh_vitals)

    def _set_vital(self, key, value, col=None):
        lbl = self.vital_lbls.get(key)
        if lbl is None:
            return
        prefixes = {"dns": "DNS: ", "vpn": "VPN: ", "ks": "KS: ",
                    "exit": "EXIT: ", "pwr": "PWR: ",
                    "threat": "THREAT: ", "curse": "CURSE: "}
        lbl.config(text=prefixes.get(key, "") + str(value))
        if col:
            lbl.config(fg=col)

    def _build_ui(self):
        f_mono = (MONO, 10)
        f_big = (MONO, 17, "bold")

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("WW.TButton", font=f_mono, foreground=FG,
                        background=CARD, borderwidth=0, padding=(16, 7))
        style.map("WW.TButton", background=[("active", EDGE)])
        style.configure("WWRed.TButton", font=f_mono, foreground=RED,
                        background=CARD, borderwidth=0, padding=(16, 7))
        style.map("WWRed.TButton", background=[("active", EDGE)])
        style.configure("WW.TNotebook", background=BG, borderwidth=0)
        style.configure("WW.TNotebook.Tab", background=CARD, foreground=GRAY,
                        font=(MONO, 9, "bold"), padding=(14, 5))
        style.map("WW.TNotebook.Tab",
                  background=[("selected", PANEL)],
                  foreground=[("selected", ACCENT)])

        # ===== VITAL STRIP: operator doctrine — device status at the very top ==
        vit = tk.Frame(self.root, bg=BG, padx=12, pady=4)
        vit.pack(fill=tk.X, side=tk.TOP)
        self.vital_lbls = {}
        vitals = [
            ("dns",  "DNS: ?",     FG),
            ("vpn",  "VPN: ?",     FG),
            ("ks",   "KS: ?",       FG),
            ("exit", "EXIT: ?",    FG),
            ("pwr",  "PWR: ?",     FG),
            ("threat","THREAT: ?", ACCENT),
            ("curse", "CURSE: 0",  GREEN),
        ]
        for key, base, col in vitals:
            l = tk.Label(vit, text=base, font=(MONO, 9, "bold"), fg=col, bg=BG)
            l.pack(side=tk.LEFT, padx=(0, 18))
            self.vital_lbls[key] = l
        self.vitals_row = vit
        # refresh loop: every 10s the strip surveys the realm
        self.root.after(500, self._refresh_vitals)

        # ===== NEON HEADER: hex-rain canvas + glitch title + radar + lamp =====
        self.hex_lines = []          # (canvas_id, x, speed)
        self.glitch_phase = 0
        # 3.8.2 DISSOLVE: the header strip surrenders its panel body —
        # hex rain, glitch title, radar and lamp now float on night air
        head = tk.Frame(self.root, bg=BG, pady=0, padx=0)
        head.pack(fill=tk.X)
        self.hexcanvas = tk.Canvas(head, height=64, bg=BG, highlightthickness=0)
        self.hexcanvas.pack(fill=tk.X)
        # 3.7.4 NEON TITLE HALO: two blurred ghost copies beneath the
        # wordmark — wider, dimmer amber layers that read as bloom when
        # the crisp copy sits on top. Neon signage 101: real lights
        # bleed before they focus.
        self.hexcanvas.create_text(18, 34, anchor="w", text="WRAITH WIRE",
                                   font=("DejaVu Sans Mono", 19, "bold"),
                                   fill="#2a1a08")
        self.hexcanvas.create_text(18, 33, anchor="w", text="WRAITH WIRE",
                                   font=("DejaVu Sans Mono", 19, "bold"),
                                   fill="#5c3410")
        # glitching wordmark
        self.title_ids = [
            self.hexcanvas.create_text(18, 32, anchor="w", text="WRAITH WIRE",
                                       font=("DejaVu Sans Mono", 19, "bold"),
                                       fill=ACCENT),
            self.hexcanvas.create_text(18 + random.uniform(-2.5, 2.5),
                                       32 + random.uniform(-1.5, 1.5), anchor="w",
                                       text="WRAITH WIRE",
                                       font=("DejaVu Sans Mono", 19, "bold"),
                                       fill=CYAN),
        ]
        self.sublbl_id = self.hexcanvas.create_text(
            240, 40, anchor="w", text="// wire integrity — spinning up",
            font=(MONO, 9, "bold"), fill=ACCENT2)
        # 3.8.6 THE FOX IN THE CORNER: gauges and analysers are retired
        # before they ever shipped — the den's guardian sits here herself,
        # drawn fresh each tick by _hex_tick. She bobs softly, blinks,
        # twitches an ear — and her eyes burn red while the wire is hot.
        self._fox_items = []
        self._fox_blinking = False
        self._fox_blink_next = time.time() + 3.0
        # state lamp (right of radar)
        self.lamp = tk.Canvas(head, width=22, height=22, bg=BG, highlightthickness=0)
        self.lamp_id = self.lamp.create_oval(3, 3, 19, 19, fill=GRAY, outline="")
        self.lamp.place(x=1160, y=21)
        self.state_lbl = tk.Label(head, text="DISARMED", font=(MONO, 12, "bold"),
                                  fg=GRAY, bg=BG)
        self.state_lbl.place(x=1010, y=8, anchor="e")
        # prime hex rain columns
        self._spawn_hex(14)
        self.root.after(120, self._hex_tick)

        # body
        body = tk.Frame(self.root, bg=BG, padx=12, pady=10)
        body.pack(fill=tk.BOTH, expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)

        left = tk.Frame(body, bg=BG)
        left.grid(row=0, column=0, sticky="nsew")
        right = tk.Frame(body, bg=BG, width=280)
        right.grid(row=0, column=1, sticky="ns", padx=(12, 0))

        # ---- left: organic pill-tabs (LIVE FEED / IP REGISTRY) ----
        tabbar = tk.Frame(left, bg=BG)
        tabbar.pack(fill=tk.X, pady=(2, 6))
        self.tab_canvas = tk.Canvas(tabbar, height=40, bg=BG, highlightthickness=0)
        self.tab_canvas.pack(fill=tk.X)
        self._tab_regions = {}      # name -> (x0, x1)
        self._tabs = {}
        self.active_tab = "feed"

        # content frames (stacked, toggled by tab clicks)
        holder = tk.Frame(left, bg=BG)
        holder.pack(fill=tk.BOTH, expand=True)
        feed_tab = tk.Frame(holder, bg=BG)
        reg_tab = tk.Frame(holder, bg=BG)
        owl_tab = tk.Frame(holder, bg=BG)
        self._tabs["feed"] = feed_tab
        self._tabs["reg"] = reg_tab
        self._tabs["owl"] = owl_tab
        map_tab = tk.Frame(holder, bg=BG)
        self._tabs["map"] = map_tab
        self._build_map_tab(map_tab)
        nmap_tab = tk.Frame(holder, bg=BG)
        self._tabs["nmap"] = nmap_tab
        self._build_nmap_tab(nmap_tab)
        self._draw_tabs("feed")

        def switch_tab(name):
            self.active_tab = name
            for key, fr in self._tabs.items():
                fr.pack_forget()
            self._tabs[name].pack(fill=tk.BOTH, expand=True)
            self._draw_tabs(name)
            if name == "map":
                self._map_render()
        self._switch_tab = switch_tab
        feed_tab.pack(fill=tk.BOTH, expand=True)

        # -- feed tab --
        ctrl = tk.Frame(feed_tab, bg=BG, pady=6)
        ctrl.pack(fill=tk.X)
        self.arm_btn = tk.Canvas(ctrl, width=170, height=36, bg=BG, highlightthickness=0, cursor="hand2")
        self.arm_btn.pack(side=tk.LEFT)
        self.ack_btn = tk.Canvas(ctrl, width=64, height=36, bg=BG, highlightthickness=0, cursor="hand2")
        self.ack_btn.pack(side=tk.LEFT, padx=8)
        self._draw_pill_button(self.arm_btn, "⚡ ARM THE GRID", ACCENT2, active=True)
        self._draw_pill_button(self.ack_btn, "ACK", RED, enabled=False)
        self.arm_btn.bind("<Button-1>", lambda e: self.toggle_arm())
        self.ack_btn.bind("<Button-1>", lambda e: self.ack())
        self.mode_btn = tk.Canvas(ctrl, width=130, height=32, bg=BG, highlightthickness=0, cursor="hand2")
        self._draw_pill_button(self.mode_btn, "MODE: AUTO", CYAN, ghost=True)
        self.mode_btn.bind("<Button-1>", lambda e: self.cycle_mode())
        self.mode_btn.pack(side=tk.LEFT, padx=8)
        # 3.7.2 WALL PILL: live fail2ban census — the den's wall, on the
        # control strip. Click it for the jail rundown in the feed.
        self.wall_btn = tk.Canvas(ctrl, width=110, height=32, bg=BG, highlightthickness=0, cursor="hand2")
        self._draw_pill_button(self.wall_btn, self._wall_text(), GREEN)
        self.wall_btn.bind("<Button-1>", lambda e: self._wall_report())
        self.wall_btn.pack(side=tk.LEFT, padx=8)
        # 3.7.2 SUG PILL: pending council suggestions, one click away.
        # The pack advises; this is the inbox where Ghost decides.
        self.sug_btn = tk.Canvas(ctrl, width=100, height=32, bg=BG, highlightthickness=0, cursor="hand2")
        self._draw_pill_button(self.sug_btn, self._sug_text(), GRAY)
        self.sug_btn.bind("<Button-1>", lambda e: self._sug_window())
        self.sug_btn.pack(side=tk.LEFT, padx=8)
        self.sound_btn = tk.Canvas(ctrl, width=110, height=32, bg=BG, highlightthickness=0, cursor="hand2")
        self._draw_pill_button(self.sound_btn, "SND: ON" if self.audio.enabled else "SND: NONE",
                               GREEN if self.audio.enabled else GRAY, ghost=True)
        self.sound_btn.bind("<Button-1>", lambda e: self.toggle_sound())
        self.sound_btn.pack(side=tk.LEFT, padx=8)
        self.ears_btn = tk.Canvas(ctrl, width=120, height=32, bg=BG, highlightthickness=0, cursor="hand2")
        self._draw_pill_button(self.ears_btn, "👂 EARS: OPEN", ACCENT, ghost=True)
        self.ears_btn.bind("<Button-1>", lambda e: self.toggle_ears())
        self.ears_btn.pack(side=tk.LEFT, padx=8)
        exp_btn = tk.Canvas(ctrl, width=100, height=32, bg=BG, highlightthickness=0, cursor="hand2")
        self._draw_pill_button(exp_btn, "◈ BRIEF", ACCENT2, ghost=True)
        exp_btn.bind("<Button-1>", lambda e: self.export_brief())
        exp_btn.pack(side=tk.RIGHT)
        copy_btn = tk.Canvas(ctrl, width=110, height=32, bg=BG, highlightthickness=0, cursor="hand2")
        self._draw_pill_button(copy_btn, "⧉ COPY FEED", NEONG, ghost=True)
        copy_btn.bind("<Button-1>", lambda e: self._feed_copy())
        copy_btn.pack(side=tk.RIGHT, padx=(0, 8))

        # ---- owl tab contents (mirrors the owl room, lives in its own tab) ----
        owl_head = tk.Label(owl_tab, text="T H E   O W L", font=(MONO, 13, "bold"),
                            fg="#b58fd8", bg=BG)
        owl_head.pack(pady=(10, 0))
        owl_sub = tk.Label(owl_tab,
                           text="Apertus 8B, offline — reads the wire's case files, "
                                "writes plain-English briefings, speaks them at owl pace.",
                           font=(MONO, 8), fg=GRAY, bg=BG, wraplength=640)
        owl_sub.pack(pady=(0, 6))
        self.owl_text = tk.Text(owl_tab, bg=PANEL, fg=FG, font=(MONO, 9),
                                relief=tk.FLAT, bd=8, wrap=tk.WORD)
        self.owl_text.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        def _owl_latest():
            try:
                import glob
                files = sorted(glob.glob(os.path.join(
                    self.OWL_REPORTS, "owl_brief_*.txt")))
                if not files:
                    return None
                with open(files[-1], errors="replace") as f:
                    return (files[-1], f.read())
            except Exception:
                return None

        def _owl_refresh():
            t = getattr(self, "owl_text", None)
            if t is None:
                return
            t.delete("1.0", tk.END)
            latest = _owl_latest()
            if latest:
                path, content = latest
                t.insert(tk.END, "LATEST SEALED BRIEFING\n")
                t.insert(tk.END, path + "\n")
                t.insert(tk.END, "-" * 60 + "\n\n")
                t.insert(tk.END, content)
            else:
                t.insert(tk.END,
                         "no briefing sealed yet.\n\n"
                         "the owl sleeps until summoned — press CONSULT and "
                         "she will read the log's recent events, consult "
                         "Apertus, seal a briefing to ~/pentools/reports/, "
                         "and speak her summary aloud.\n\n"
                         "expect 60-90 seconds of deliberation; she is "
                         "patient by design.")
        self._owl_refresh = _owl_refresh

        # COLLABORATION: whenever the owl seals new directives, the fox acts.
        # Checked on a light 30s timer — only the tiny json file is touched.
        def _owl_directive_watch():
            try:
                self.ingest_owl_directives()
            except Exception:
                pass
            # COUNCIL WATCH: if a disagreement is flagged in the casebook,
            # the fox convenes the formal council (detached, one-shot)
            try:
                cb = os.path.expanduser("~/.config/wraith_wire/casebook.json")
                if os.path.exists(cb):
                    with open(cb) as f:
                        book = json.load(f)
                    if any(c.get("disposition") == "council"
                           for c in book.get("cases", {}).values()):
                        council = os.path.expanduser("~/.local/bin/council.py")
                        if os.path.exists(council):
                            subprocess.Popen(
                                ["setsid", "python3", council],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                start_new_session=True)
            except Exception:
                pass
            self.root.after(30000, _owl_directive_watch)
        self.root.after(30000, _owl_directive_watch)

        def _owl_consult():
            if not os.path.exists(self.OWL_SCRIPT):
                self.owl_text.delete("1.0", tk.END)
                self.owl_text.insert(tk.END,
                                     "owl_analyst.py not found — the owl has no desk.")
                return
            t = getattr(self, "owl_text", None)
            if t is None:
                return
            t.delete("1.0", tk.END)
            t.insert(tk.END,
                     "the owl is consulting Apertus on the recent events...\n"
                     "(60-90s on this hardware — she is patient. her briefing "
                     "will appear here when she returns.)\n")
            proc = subprocess.Popen(
                ["setsid", "python3", self.OWL_SCRIPT],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)

            # THE WOLF HOLDS THE STAGE WHILE THE OWL THINKS: interim
            # commentary at 15s and 45s into his deliberation — she paces
            # the boards between his opening and his verdict.
            wolf = os.path.expanduser("~/.local/bin/wolf_triage.py")

            def _wolf_asides(n_fired=[0]):
                if proc.poll() is not None:
                    return   # owl done — stage is his, no more asides
                if n_fired[0] < 2:
                    if os.path.exists(wolf):
                        subprocess.Popen(
                            ["setsid", "python3", wolf, "--aside"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            start_new_session=True)
                    n_fired[0] += 1
                    self.root.after(30000, _wolf_asides)

            self.root.after(15000, _wolf_asides)

            def _poll():
                if proc.poll() is not None:
                    _owl_refresh()
                    try:
                        import random as _oar
                        _o_op = (getattr(self, "soul", None) or {}).get("operator", "Ghost")
                        # the fox acknowledges the owl AND the wolf reacts
                        # to his verdict — a three-way courtesy close
                        self.audio.say(_oar.choice([
                            "The owl has sealed his briefing. Good counsel, as always.",
                            "The owl returns, {}. The forest keeps wise company.".format(_o_op),
                            "His briefing is sealed. Well said, old friend. Only slower than I would have.",
                            "The owl and I agree, {}. That should worry whoever is listening.".format(_o_op),
                        ]), min_gap=0)
                        wolf = os.path.expanduser("~/.local/bin/wolf_triage.py")
                        if os.path.exists(wolf):
                            subprocess.Popen(
                                ["setsid", "python3", wolf, "--about-owl-verdict"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
                    except Exception:
                        pass
                    return
                self.root.after(5000, _poll)

            self.root.after(5000, _poll)
        self._owl_consult = _owl_consult

        owl_bar = tk.Frame(owl_tab, bg=BG, pady=6)
        owl_bar.pack(fill=tk.X)
        # 3.8.0 THE LIVING DEN: the owl bar sheds its rectangles — every
        # control here is now an organic pill (hover halo, press squash)
        import wraith_organic as _org
        ocbtn = _org.PillButton(owl_bar, "CONSULT THE OWL",
                                command=self._owl_consult,
                                fg="#0a0b10", body="#b58fd8", accent=ACCENT2,
                                backdrop=BG, font=(MONO, 10, "bold"), pady=7)
        ocbtn.pack(side=tk.LEFT, padx=(4, 8))
        rcbtn = _org.PillButton(owl_bar, "ROLL CALL",
                                command=self._oracle_roll_call,
                                fg=FG, body=CARD, accent=ACCENT2, backdrop=BG,
                                font=(MONO, 9))
        rcbtn.pack(side=tk.LEFT, padx=(0, 8))
        orbtn = _org.PillButton(owl_bar, "REFRESH",
                                command=self._owl_refresh,
                                fg=FG, body=CARD, accent=ACCENT2, backdrop=BG,
                                font=(MONO, 9))
        orbtn.pack(side=tk.LEFT)
        _owl_refresh()

        chips = tk.Frame(feed_tab, bg=BG, pady=4)
        chips.pack(fill=tk.X)
        self.chip_buttons = {}
        import wraith_organic as _org
        for key in ("ALL", "INFO", "WARN", "TRIP"):
            chip_col = FG if key == "ALL" else LEVEL_COLORS[key]
            body_col = CARD if key == "ALL" else PANEL
            b = _org.PillButton(chips, key, command=lambda k=key: self.set_filter(k),
                                fg=chip_col, body=body_col,
                                accent=LEVEL_COLORS.get(key, ACCENT),
                                backdrop=BG, font=(MONO, 9, "bold"), padx=12)
            b._body_base = body_col
            b._chip_state = {"col": chip_col}
            b.pack(side=tk.LEFT, padx=3)
            self.chip_buttons[key] = b
        self.focus_lbl = tk.Label(chips, text="", font=(MONO, 9, "bold"), fg=ACCENT,
                                  bg=BG, cursor="hand2")
        self.focus_lbl.pack(side=tk.LEFT, padx=12)
        self.focus_lbl.bind("<Button-1>", lambda e: self.set_focus(None))
        tk.Label(chips, text="right-click any IP in feed for ops menu", font=(MONO, 8),
                 fg=GRAY, bg=BG).pack(side=tk.RIGHT)

        self.banner = tk.Label(feed_tab, text="", font=(MONO, 11, "bold"),
                               fg=RED, bg=BG, pady=4)
        self.banner.pack(fill=tk.X)

        feed_wrap = tk.Frame(feed_tab, bg=BG, pady=4)
        feed_wrap.pack(fill=tk.BOTH, expand=True)
        # 3.8.1 SEAMLESS FEED: the body's contrast rectangle is gone —
        # background, selection, cursor and scrollbar now match the night
        # backdrop, so the wire flows into the den with no frame. The ink
        # (event lines) is the only passenger.
        self.feed = scrolledtext.ScrolledText(
            feed_wrap, bg=BG, fg=FG, font=(MONO, 10), relief=tk.FLAT,
            insertbackground=FG, state=tk.DISABLED, wrap=tk.WORD, bd=0,
            highlightthickness=0, selectbackground=EDGE)
        # 3.5.10 COPYABLE WIRE (placement fix): helper + key bindings now
        # live AFTER self.feed exists — the old spot in the ctrl bar ran
        # before construction and crashed the den. Select text, Ctrl-C /
        # right-click to copy selection; empty selection copies visible feed.
        def _feed_copy(sel_only=False):
            try:
                sel = self.feed.get(tk.SEL_FIRST, tk.SEL_LAST) if self.feed.tag_ranges("sel") else ""
            except Exception:
                sel = ""
            if not sel:
                vis = [line for lvl, line in self.feed_lines
                       if self._line_visible(lvl, line)]
                sel = "\n".join(vis[-FEED_LIMIT:]) if vis else ""
                if sel_only:
                    sel = ""
            if sel:
                self.root.clipboard_clear()
                self.root.clipboard_append(sel)
                self.push_local("INFO", "SYSTEM",
                                "Feed copied to clipboard ({} chars).".format(len(sel)))
        self._feed_copy = _feed_copy
        self.feed.bind("<Control-c>", lambda e: (_feed_copy(True), "break")[1])
        self.feed.bind("<Control-A>", lambda e: (
            self.feed.tag_add("sel", "1.0", "end"), "break")[1])
        self.feed.bind("<Control-a>", lambda e: (
            self.feed.tag_add("sel", "1.0", "end"), "break")[1])
        # 3.7.0 CLICK COEXISTENCE, MK II: in Tk, WIDGET bindings beat TAG
        # bindings, so the widget-wide Button-3 dispatcher could never
        # see the ip-tag path correctly. The old copy-anywhere binding
        # is retired; ONE widget handler owns Button-3 and routes:
        # on an ip tag -> the dropdown menu; elsewhere -> whole-feed copy.
        # 3.7.0 PHANTOM-FIRE FIX: routing on Button RELEASE, not press.
        # On press-pop menus, the operator's finger-release lands inside
        # the freshly opened menu and FIRES the item under the cursor -
        # instant accidental whitelist/graylist. Release-routing means
        # the menu opens only after the finger is already up.
        self.feed.bind("<ButtonRelease-3>", self._feed_rightclick)

        # the seam's last soldiers: idle space + selection + inlay --
        # painted the backdrop color so the contrast block dissolves
        self.feed.tag_configure("feedflow", foreground=FG)
        # 3.8.3 GHOST SCROLLBAR: inspected ScrolledText source — the vbar
        # is a PLAIN tk.Scrollbar stored at self.vbar (children of the
        # internal frame, not the Text; winfo_children on the Text sees
        # nothing, so the old melt loop was dead code and a default trough
        # survived the dissolve — the last visible rectangle in the den).
        # Direct attribute access: trough + track painted backdrop; the
        # thumb appears only while dragging — at rest the bar is the night.
        try:
            self.feed.vbar.config(bg=BG, troughcolor=BG, bd=0, relief=tk.FLAT,
                                  elementborderwidth=0, width=8,
                                  activebackground=BG, highlightthickness=0,
                                  activerelief=tk.FLAT)
        except Exception:
            pass
        self.feed.pack(fill=tk.BOTH, expand=True)
        for lvl, col in LEVEL_COLORS.items():
            self.feed.tag_configure(lvl, foreground=col)
        self.feed.tag_configure("ip", foreground=ACCENT, underline=True)
        # 3.7.0: Button-3 menu routing now lives SOLELY in the widget
        # dispatcher (_feed_rightclick) - a duplicate tag binding here
        # could double-pop the menu depending on dispatch order.
        self.feed.tag_bind("ip", "<Enter>",
                           lambda e: self.feed.config(cursor="hand2"))
        self.feed.tag_bind("ip", "<Leave>",
                           lambda e: self.feed.config(cursor=""))

        # -- registry tab --
        reg_head = tk.Frame(reg_tab, bg=BG, pady=8)
        reg_head.pack(fill=tk.X)
        tk.Label(reg_head, text="IP REGISTRY // manual ops", font=(MONO, 10, "bold"),
                  fg=ACCENT, bg=BG).pack(side=tk.LEFT)
        tk.Label(reg_head,
                 text="whitelisted = quiet friendly // blacklisted = instant alarm // bounced = firewall-dropped",
                 font=(MONO, 8), fg=GRAY, bg=BG).pack(side=tk.LEFT, padx=10)

        reg_input = tk.Frame(reg_tab, bg=BG, pady=4)
        reg_input.pack(fill=tk.X)
        self.ip_entry_var = tk.StringVar()
        ent = tk.Entry(reg_input, textvariable=self.ip_entry_var, font=f_mono,
                      bg=PANEL, fg=FG, insertbackground=FG, relief=tk.FLAT, width=22)
        ent.pack(side=tk.LEFT, padx=(0, 8))
        import wraith_organic as _org
        for label, cmd, col in (
                ("＋ WHITELIST", lambda: self._reg_add("whitelist"), GREEN),
                ("＋ GRAYLIST",  lambda: self._reg_add("graylist"), PLASMA),
                ("＋ BLACKLIST", lambda: self._reg_add("blacklist"), RED),
                ("⚓ BOUNCE",     lambda: self._reg_bounce_entry(), YELLOW)):
            _org.PillButton(reg_input, label, command=cmd,
                            fg=col, body=CARD, accent=col, backdrop=BG,
                            font=(MONO, 9), pady=3).pack(side=tk.LEFT, padx=3)

        self.reg_lists = {}
        for bucket, desc, col in (("whitelist", "FRIENDLIES", GREEN),
                                  ("graylist", "WATCHED — UNDER SUSPICION", PLASMA),
                                  ("blacklist", "HOSTILES", RED),
                                  ("bounced", "FIREWALL-DROPPED", YELLOW)):
            card = tk.Frame(reg_tab, bg=CARD, padx=10, pady=6)
            card.pack(fill=tk.BOTH, expand=True, pady=4)
            row = tk.Frame(card, bg=CARD)
            row.pack(fill=tk.X)
            tk.Label(row, text="{} — {}".format(bucket.upper(), desc),
                     font=(MONO, 9, "bold"), fg=col, bg=CARD).pack(side=tk.LEFT)
            def rm(b=bucket, lb=None):
                pass  # replaced below after lb exists
            btn_holder = tk.Frame(row, bg=CARD)
            btn_holder.pack(side=tk.RIGHT)
            lb = tk.Listbox(card, bg=BG, fg=FG, font=(MONO, 10), relief=tk.FLAT,
                            height=5, selectbackground=EDGE, activestyle="none")
            lb.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
            def remove_selected(b=bucket, l=lb):
                sel = l.curselection()
                if sel:
                    ip = l.get(sel[0])
                    self.ipm.remove(b, ip)
                    self.push_local("INFO", "SYSTEM",
                                    "{} removed from {}.".format(ip, b))
                    self.refresh_registry()
            def bounce_selected(b=bucket, l=lb):
                sel = l.curselection()
                if sel:
                    self.do_bounce(l.get(sel[0]))
            _org.PillButton(btn_holder, "− remove", command=remove_selected,
                            fg=GRAY, body=CARD, accent=ACCENT, backdrop=BG,
                            font=(MONO, 8), flat=True, pady=2).pack(side=tk.LEFT)
            if bucket in ("blacklist", "whitelist"):
                _org.PillButton(btn_holder, "⚓ bounce", command=bounce_selected,
                                fg=YELLOW, body=CARD, accent=YELLOW, backdrop=BG,
                                font=(MONO, 8), flat=True, pady=2).pack(side=tk.LEFT)
            self.reg_lists[bucket] = lb

        # right: threat meter (rounded glass card)
        tk.Label(right, text="THREAT INDEX", font=(MONO, 9, "bold"),
                 fg=GRAY, bg=BG).pack(anchor="w", pady=(0, 2))
        tmeter, tmeter_canv = round_card(right, radius=16, bg=BG, edge="", glow=True,
                                         pad=10, height=72)
        tmeter.pack(fill=tk.X)
        tmeter_canv.pack(fill=tk.X)
        self.threat_card_canvas = tmeter_canv
        self.threat_canvas = tk.Canvas(tmeter, height=48, bg=tmeter["bg"],
                                       highlightthickness=0)
        self.threat_canvas.pack(fill=tk.X, padx=8, pady=4)
        self.threat_bar = None
        self._gauge_items = []
        self.threat_txt = self.threat_canvas.create_text(
            6, 42, anchor="w", text="0 — dormant", font=(MONO, 9), fill=FG)

        # right: sensor cards
        tk.Label(right, text="SENSOR GRID", font=(MONO, 9, "bold"),
                 fg=GRAY, bg=BG).pack(anchor="w", pady=(14, 2))
        self.sensor_cards = {}
        self.sensor_vars = {}
        SENSOR_GLYPHS = {
            "decoy":   "🕯",   # bait ports — the lantern that begs to be touched
            "watchdog":"👁",   # listener diff — the eye that never blinks
            "neighbor":"🌲",   # LAN ARP watch — the forest treeline
            "session": "🚪",   # interactive logins — the door
            "usb":     "🔌",   # peripheral arrivals — the port
            "persist": "🌱",   # rc/ssh/cron sentinels — seeds that shouldn't sprout
            "route":   "🧭",   # VPN/killswitch guard — the compass
            "egress":  "🌐",   # exit IP — the world-facing mask
            "canary":  "🐦",   # honeyfiles — the canary in the mine
            "forge":   "🔥",   # tatara honeypot — the furnace
        }
        for name in ("decoy", "watchdog", "neighbor", "session",
                     "usb", "persist", "route", "egress", "canary", "forge"):
            glyph = SENSOR_GLYPHS.get(name, "◈")
            wrap = tk.Frame(right, bg=BG)
            wrap.pack(fill=tk.X, pady=3)
            # 3.8.2 DISSOLVE: sensor cards surrender their glass bodies —
            # silhouette painted backdrop, children float on night air
            card, card_canv = round_card(wrap, radius=14, bg=BG, edge="", glow=True,
                                         pad=10, height=62)
            card_canv.pack(fill=tk.X)
            inner = tk.Frame(card, bg=card["bg"])
            inner.pack(fill=tk.X, padx=10, pady=6)
            row = tk.Frame(inner, bg=card["bg"])
            row.pack(fill=tk.X)
            opts_btn = tk.Label(row, text="⚙", font=(MONO, 11), fg=GRAY,
                               bg=card["bg"], cursor="hand2")
            opts_btn.pack(side=tk.RIGHT)
            opts_btn.bind("<Button-1>", lambda e, n=name: self._sensor_menu(e, n))
            row.bind("<Button-3>", lambda e, n=name: self._sensor_menu(e, n))
            cardbg = card["bg"]
            # 3.7.4 LIT GLYPHS: sensor sigils burn in their own hues —
            # the owl amber, the forge red, the fox-fire orange. Each
            # row's sigil is a tiny neon sign for what it watches.
            _glyph_hue = {"decoy": AMBER, "forge": RED, "persist": PLASMA,
                          "neighbor": GREEN, "session": NEONG, "usb": YELLOW,
                          "route": CYAN, "egress": ACCENT2, "watchdog": ACCENT}.get(
                              name.lower(), AMBER)
            gl = tk.Label(row, text=glyph, font=(MONO, 11, "bold"),
                          fg=_glyph_hue, bg=cardbg)
            gl.pack(side=tk.LEFT)
            # 3.7.4 LIVING ORBS: 16px orb + faint halo ring — the status
            # dot becomes a tiny beacon, the pulse painted on refresh
            # (breathing halo ring around the core color).
            dot = tk.Canvas(row, width=16, height=16, bg=cardbg, highlightthickness=0)
            dot_id = dot.create_oval(3, 3, 13, 13, fill=GRAY, outline="")
            dot.create_oval(1, 1, 15, 15, fill="", outline="#3d4a78", width=1)
            dot.pack(side=tk.LEFT)
            var = tk.BooleanVar(value=True)
            self.sensor_vars[name] = var
            # 3.8.4 BARE LABELS: the checkbox rectangles die with the
            # Checkbutton widget itself — the sensor NAME is now the
            # toggle. Indicatorless button, zero border, zero highlight:
            # enabled = bright ink, disabled = faded gray. Minimal ink,
            # full function.
            chk = tk.Checkbutton(row, text=name.upper(), variable=var,
                                 font=(MONO, 9, "bold"),
                                 fg=FG, bg=cardbg, selectcolor=cardbg,
                                 indicatoron=False, bd=0, highlightthickness=0,
                                 activebackground=cardbg, activeforeground=FG,
                                 offvalue=False, onvalue=True,
                                 command=lambda n=name: self.sync_sensor(n))
            chk.pack(side=tk.LEFT, padx=8)
            cnt = tk.Label(row, text="0", font=(MONO, 10, "bold"), fg=AMBER, bg=cardbg)
            cnt.pack(side=tk.RIGHT)
            note = tk.Label(inner, text="standby", font=(MONO, 8), fg=GRAY,
                            bg=cardbg, anchor="w", justify=tk.LEFT)
            note.pack(fill=tk.X, padx=(22, 0))
            self.sensor_cards[name] = {"dot": dot_id, "dot_c": dot,
                                        "cnt": cnt, "note": note, "var": var,
                                        "chk": chk}
            # ─── expandable detail drawer: what the numbers mean ───
            self.sensor_cards[name]["wrap"] = wrap   # 3.7.0: stable anchor, no climbing
            self.sensor_cards[name]["card_canv"] = card_canv
            self.sensor_cards[name]["drawer_open"] = False
            self._build_sensor_drawer(name, card, cardbg)

        # right: system panel (rounded glass card)
        tk.Label(right, text="SYSTEM", font=(MONO, 9, "bold"),
                 fg=GRAY, bg=BG).pack(anchor="w", pady=(14, 2))
        sysp, sysp_canv = round_card(right, radius=16, bg=BG, edge="", glow=True,
                                     pad=10, height=110)
        sysp_canv.pack(fill=tk.X)
        sysp_inner = tk.Frame(sysp, bg=sysp["bg"])
        sysp_inner.pack(fill=tk.X, padx=12, pady=8)
        sysp = sysp_inner
        self.power_lbl = tk.Label(sysp, text="power: ?", font=f_mono, fg=FG, bg=sysp["bg"],
                                   anchor="w")
        self.power_lbl.pack(anchor="w")
        self.uptime_lbl = tk.Label(sysp, text="uptime: --", font=f_mono, fg=FG, bg=sysp["bg"],
                                   anchor="w")
        self.uptime_lbl.pack(anchor="w")
        self.exit_lbl = tk.Label(sysp, text="exit: --", font=f_mono, fg=FG, bg=sysp["bg"],
                                 anchor="w")
        self.exit_lbl.pack(anchor="w")
        tk.Label(sysp, text="log: ~/wraith_wire_log.txt", font=(MONO, 8),
                 fg=GRAY, bg=sysp["bg"], anchor="w").pack(anchor="w", pady=(6, 0))

        # ===== NEON TICKER FOOTER =====
        foot = tk.Frame(self.root, bg=PANEL, pady=0, padx=0)
        foot.pack(fill=tk.X)
        self.ticker_canvas = tk.Canvas(foot, height=22, bg=PANEL, highlightthickness=0)
        self.ticker_canvas.pack(fill=tk.X)
        self.ticker_text = ("posture:S-TIER // grid:phantom // sensors:10 // decoys:{} "
                            "// wraith wire // the guardian // "
                            "see with eyes unclouded // the wire holds // "
                            "(V) lumo was here // ").format(", ".join(map(str, DECOY_PORTS)))
        self.ticker_pos = 0
        self.ticker_item = None
        self.root.after(400, self._ticker_tick)

        self.refresh_registry()

    # ---------------- THE OWL ROOM -----------------------------------------
    OWL_SCRIPT = os.path.expanduser("~/.local/bin/owl_analyst.py")
    OWL_REPORTS = os.path.expanduser("~/pentools/reports")

    def open_owl_room(self):
        """The owl's chamber: status of the analyst, summon and read briefs."""
        win = tk.Toplevel(self.root)
        win.title("The Owl — offline case analyst")
        win.configure(bg=BG)
        win.geometry("720x420")
        # 3.5.6: -topmost made the room float over EVERY app and, on
        # Wayland, resist closing (never transient). Now: behaves like a
        # normal child window — raises once, then obeys stacking + close.
        try:
            win.transient(self.root)
            win.withdraw()
            win.deiconify()
        except Exception:
            pass
        # the X button genuinely closes — and stops the poll loop too
        owl_state = {"alive": True}
        def _owl_close():
            owl_state["alive"] = False
            try:
                win.grab_release()
            except Exception:
                pass
            try:
                win.destroy()
            except tk.TclError:
                pass
        win.protocol("WM_DELETE_WINDOW", _owl_close)
        # 3.5.7: Esc is now the OFFICIAL exit too (the operator found it
        # works on Wayland where the X click can be eaten by the WM);
        # guard against double-destroy
        win.bind("<Escape>", lambda e: _owl_close())
        win.focus_force()          # the room must have keys to hear Esc
        head = tk.Label(win, text="🦉  T H E   O W L", font=(MONO, 16, "bold"),
                        fg=ACCENT, bg=BG)
        head.pack(pady=(12, 2))
        sub = tk.Label(win,
                      text="Apertus 8B, offline — reads the wire's case files, "
                           "writes plain-English briefings, speaks them at owl pace.",
                      font=(MONO, 9), fg=GRAY, bg=BG, wraplength=660)
        sub.pack(pady=(0, 8))

        body = tk.Frame(win, bg=CARD)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=4)

        txt = tk.Text(body, bg=PANEL, fg=FG, font=(MONO, 9),
                      relief=tk.FLAT, bd=8, wrap=tk.WORD)
        txt.pack(fill=tk.BOTH, expand=True)

        def _latest_briefing():
            try:
                import glob
                files = sorted(glob.glob(os.path.join(
                    self.OWL_REPORTS, "owl_brief_*.txt")))
                if not files:
                    return None
                with open(files[-1], errors="replace") as f:
                    return (files[-1], f.read())
            except Exception:
                return None

        def _refresh():
            txt.delete("1.0", tk.END)
            latest = _latest_briefing()
            if latest:
                path, content = latest
                txt.insert(tk.END, "LATEST SEALED BRIEFING\n")
                txt.insert(tk.END, path + "\n")
                txt.insert(tk.END, "-" * 60 + "\n\n")
                txt.insert(tk.END, content)
            else:
                txt.insert(tk.END,
                           "no briefing sealed yet.\n\n"
                           "the owl sleeps until summoned — press CONSULT and "
                           "she will read the log's recent events, consult "
                           "Apertus, seal a briefing to ~/pentools/reports/, "
                           "and speak her summary aloud.\n\n"
                           "expect 60-90 seconds of deliberation; she is "
                           "patient by design.")

        def _consult():
            if not os.path.exists(self.OWL_SCRIPT):
                txt.delete("1.0", tk.END)
                txt.insert(tk.END, "owl_analyst.py not found — the owl has no desk.")
                return
            txt.delete("1.0", tk.END)
            txt.insert(tk.END,
                       "the owl is consulting Apertus on the recent events...\n"
                       "(60-90s on this hardware — she is patient. the window "
                       "will show her briefing when she returns.)\n")
            proc = subprocess.Popen(
                ["setsid", "python3", self.OWL_SCRIPT],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)

            def _poll():
                if not owl_state["alive"]:
                    return          # 3.5.6: the room closed; stop polling
                if proc.poll() is not None:
                    _refresh()
                    try:
                        self.audio.say(
                            "The owl has sealed his briefing. The fox approves.",
                            min_gap=0)
                    except Exception:
                        pass
                    return
                try:
                    self.root.after(5000, _poll)
                except tk.TclError:
                    pass            # root gone; loop dies silently

            self.root.after(5000, _poll)

        bar = tk.Frame(win, bg=BG, pady=6)
        bar.pack(fill=tk.X)
        import wraith_organic as _org
        cbtn = _org.PillButton(bar, "CONSULT THE OWL", command=_consult,
                               fg="#0a0b10", body=ACCENT, accent=ACCENT2,
                               backdrop=BG, font=(MONO, 10, "bold"), pady=7)
        cbtn.pack(side=tk.LEFT, padx=(16, 8))
        rbtn = _org.PillButton(bar, "REFRESH", command=_refresh,
                               fg=FG, body=CARD, accent=ACCENT2, backdrop=BG,
                               font=(MONO, 9))
        rbtn.pack(side=tk.LEFT)
        note = tk.Label(bar, text="--quiet flag lives in the terminal; "
                                  "here she always speaks",
                        font=(MONO, 8), fg=GRAY, bg=BG)
        note.pack(side=tk.RIGHT, padx=12)
        _refresh()


        """Correlated-IP pack briefing: one adversary, not fifteen strangers.
        Groups the queried IP with its pair-bound kin from the registry."""
        try:
            d = self.hub.ipm.data
            packs = d.get("pairs", {})
            members = [ip]
            for key, n in packs.items():
                a, b = key.split("+")
                if ip in (a, b) and n >= 1:
                    other = b if a == ip else a
                    members.append(other)
            visits = d.get("visits", {})
            ports = d.get("ports_seen", {})
            lines = ["MORŌ PACK BRIEFING — {}".format(ip)]
            lines.append("=" * 44)
            lines.append("pack members (correlated sweep sources):")
            for m in sorted(set(members)):
                v = visits.get(m, 0)
                p = ports.get(m, [])
                role = "alpha" if m == ip else "kin"
                lines.append("  [{}] {:<16} visits:{:<4} ports:{}".format(
                    role, m, v, ",".join(map(str, p)) or "none"))
            pair_key_hits = {k: n for k, n in packs.items() if ip in k.split("+")}
            if pair_key_hits:
                lines.append("shared-fate bonds:")
                for k, n in sorted(pair_key_hits.items()):
                    lines.append("  {} × {}".format(k, n))
            lines.append("")
            lines.append("doctrine: wolves hunt as a family. treat the pack, "
                         "not the wolf.")
            self.push_local("INFO", "SYSTEM", " ".join(lines[:3]))
            self.audio.say("Pack briefing rendered. {} sources behave as one.".format(
                len(set(members))), min_gap=0)
            # stash the full dossier as a file the operator can keep
            os.makedirs(EVIDENCE_DIR, exist_ok=True)
            out = os.path.join(EVIDENCE_DIR, "pack_{}_{}.txt".format(
                ip.replace(".", "-"), int(time.time())))
            with open(out, "w") as f:
                f.write("\n".join(lines))
            self.push_local("INFO", "SYSTEM",
                            "Pack dossier saved: {}".format(out))
        except Exception:
            pass

    # ---------------- IRONTOWN LEDGER ----------------
    def _irontown_ledger(self, ip):
        """Smelt noise into iron: auto-dossier on a hostile IP.
        Merges feed history, registry facts, visit ladder, ports swept,
        pair bonds, geo attempts — one evidence file, ready to report."""
        try:
            d = self.hub.ipm.data
            L = []
            L.append("IRONTOWN LEDGER — CASE DOSSIER")
            L.append("subject: {}".format(ip))
            L.append("generated: {}".format(datetime.datetime.now().isoformat()))
            L.append("operator: Ghost // grid: Wraith Wire 2.0 // three oracles in relay")
            L.append("=" * 52)
            # classification
            cls = self.hub.classify_ip(ip)
            L.append("classification: {}".format(cls.upper()))
            # visit ladder + recency
            v = d.get("visits", {}).get(ip, 0)
            L.append("visitor profile: {} (contact #{})".format(
                self.hub.ipm.forced_entry(ip), v))
            lc = d.get("last_contact", {}).get(ip)
            if lc:
                L.append("last contact: {} ({:.1f}h ago)".format(
                    datetime.datetime.fromtimestamp(lc).isoformat(),
                    (time.time() - lc) / 3600.0))
            # ports swept
            p = d.get("ports_seen", {}).get(ip, [])
            if p:
                swept = ", ".join(map(str, p))
                L.append("bait ports touched: {}{}".format(
                    swept, "  (SWEEP DETECTED)" if len(p) >= 3 else ""))
            # pack bonds
            bonds = {k: n for k, n in d.get("pairs", {}).items()
                     if ip in k.split("+")}
            if bonds:
                L.append("pack bonds: " + "; ".join(
                    "{} x{}".format(k, n) for k, n in bonds.items()))
            # session tokens issued (count only — tokens are operational secrets)
            L.append("session tokens issued: {}".format(
                "yes" if ip in d.get("sessions", {}) else "none"))
            # feed history (last 30 events mentioning this IP)
            hist = [(lv, tx) for lv, ts, tx in self.events
                    if ip in tx][-30:]
            L.append("-" * 52)
            L.append("feed history (last {} events):".format(len(hist)))
            for lv, tx in hist:
                L.append("  [{}] {}".format(lv, tx))
            L.append("-" * 52)
            L.append("doctrine: smelted from the tatara fire — every claim "
                     "above is drawn from local sensor records.")
            os.makedirs(EVIDENCE_DIR, exist_ok=True)
            out = os.path.join(EVIDENCE_DIR, "ledger_{}_{}.txt".format(
                ip.replace(".", "-"), int(time.time())))
            with open(out, "w") as f:
                f.write("\n".join(L))
            self.push_local("INFO", "SYSTEM",
                            "Irontown Ledger forged: {}".format(out))
            self.audio.say("Ledger forged. The iron is ready.", min_gap=0)
        except Exception:
            pass

    # ---------------- registry ops ----------------
    def _reg_add(self, bucket):
        ip = self.ip_entry_var.get().strip()
        if not IP_RE.match(ip):
            self.push_local("WARN", "SYSTEM", "'{}' is not a valid IPv4 address.".format(ip))
            return
        self.ipm.add(bucket, ip)
        self.push_local("INFO", "SYSTEM", "{} registered in {}.".format(ip, bucket))
        self.ip_entry_var.set("")
        self.refresh_registry()

    def _reg_bounce_entry(self):
        ip = self.ip_entry_var.get().strip()
        if IP_RE.match(ip):
            self.do_bounce(ip)
            self.ip_entry_var.set("")
        else:
            self.push_local("WARN", "SYSTEM", "Need a valid IPv4 to bounce.")

    def do_bounce(self, ip):
        if ":" in ip:
            self.push_local("WARN", "SYSTEM",
                            "Bounce currently supports IPv4 only (got '{}').".format(ip))
            return
        rule = "rule family=ipv4 source address={} drop".format(ip)
        try:
            subprocess.Popen(["pkexec", "firewall-cmd", "--permanent",
                             "--add-rich-rule", rule],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.Popen(["pkexec", "firewall-cmd", "--reload"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            self.push_local("WARN", "SYSTEM", "Bounce spawn failed: {}".format(e))
            return
        self.ipm.add("bounced", ip)
        self.push_local("WARN", "SYSTEM",
                        "BOUNCE deployed: {} dropped at firewall (confirm pkexec prompt).".format(ip))
        self.refresh_registry()

    def refresh_registry(self):
        for bucket, lb in self.reg_lists.items():
            lb.delete(0, tk.END)
            for ip in sorted(self.ipm.data[bucket]):
                lb.insert(tk.END, ip)

    # ---------------- COLLABORATION: ingest the owl's directives ----------
    def _oracle_roll_call(self):
        """3.6.0 — THE ROLL CALL. All three oracles answer together from
        the LIVE casebook: the fox reports the wire, the wolf the threat
        pulse, the owl the posture. Presence, not dominance — nobody
        deliberates, everybody speaks once, in character, in order.
        The wolf and owl lines run as detached scripts (their own desks);
        the fox's report is spoken right here, her own voice, ms-fast."""
        import random as _rc
        cb_path = os.path.expanduser("~/.config/wraith_wire/casebook.json")
        book = {}
        try:
            with open(cb_path) as f:
                book = json.load(f)
        except Exception:
            pass
        cases = book.get("cases", {})
        n_open = sum(1 for c in cases.values()
                      if c.get("disposition") in ("open", "advised", "council"))
        n_total = len(cases)
        op = (getattr(self, "soul", None) or {}).get("operator", "Ghost")

        # --- the fox takes the wire's temperature, ms-fast ---
        try:
            if n_open == 0:
                fox_line = ("Roll call, {}. The wire holds. {} case{} on the "
                            "book, none open. The den is quiet.".format(
                                op, n_total, "s" if n_total != 1 else ""))
            else:
                sev_high = sum(1 for c in cases.values()
                               if c.get("disposition") in ("open", "advised", "council")
                               and c.get("severity") == "high")
                fox_line = ("Roll call, {}. {} open case{} on the wire — {} graded "
                            "high. My sensors never blinked.".format(
                                op, n_open, "s" if n_open != 1 else "", sev_high))
            # 3.7.0 MOVEMENT C: the accord yield rides in the fox's report —
            # how often wolf and owl have actually agreed on adjudicated cases
            try:
                import oracle_common as _book
                pct, nsample = _book.accord_yield()
                if pct is not None:
                    accord_line = (" The pack's accord stands at {} percent "
                                   "over {} cases.".format(pct, nsample))
                else:
                    accord_line = (" The accord ledger is young — {} cases "
                                   "judged so far.".format(nsample))
                fox_line += accord_line
                self.push_local("INFO", "SYSTEM",
                                "[ROLL CALL] accord ledger:{}".format(
                                    accord_line))
            except Exception:
                pass
            self.audio.say(fox_line, min_gap=0)
            self.push_local("INFO", "SYSTEM",
                            "[ROLL CALL] fox: {}".format(fox_line))
        except Exception:
            pass

        # --- the wolf: her own desk, her own voice, 15s leash ---
        wolf = os.path.expanduser("~/.local/bin/wolf_triage.py")
        if os.path.exists(wolf):
            subprocess.Popen(
                ["setsid", "python3", wolf, "--status"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)

        # --- the owl: the long view, 30s after the wolf starts (she takes
        #     ~2-15s; he would drown her out if they shared the stage) ---
        owl = os.path.expanduser("~/.local/bin/owl_analyst.py")
        if os.path.exists(owl):
            self.root.after(30000, lambda: self._roll_call_owl())

    def _pack_hunt(self, ip):
        """3.7.0 MOVEMENT A — THE PACK HUNT. One command, all three minds
        on one target. Fox reports from the registry (memory, ms-fast),
        wolf runs a focused hunt, owl does the deep forensic dig 30s
        behind her. Owl directives flow home through the standing
        ingest watcher — no new channel invented. RFC1918 is untouched
        by the bounce lattice, always."""
        n_visits = self.ipm.data["visits"].get(ip, 0)
        bounce_state = "bounced" if ip in self.ipm.data["bounced"] else \
                       ("blacklisted" if ip in self.ipm.data["blacklist"] else "unknown")
        self.audio.say("Pack hunt on {}. My memory shows {} visits, standing {}."
                       .format(ip, n_visits, bounce_state), min_gap=0)
        self.push_local("WARN", "SYSTEM",
                        "[PACK HUNT] fox: {} visits, status {} — the pack moves.".format(
                            n_visits, bounce_state))
        try:
            cb = os.path.expanduser("~/.config/wraith_wire/casebook.json")
            if os.path.exists(cb):
                with open(cb) as f:
                    book = json.load(f)
                cases = [c for c in book.get("cases", {}).values()
                         if c.get("source") == ip]
                if cases:
                    highs = sum(1 for c in cases if c.get("severity") == "high")
                    self.push_local("INFO", "SYSTEM",
                                    "[PACK HUNT] casebook: {} case{} on this source, "
                                    "{} graded high".format(
                                        len(cases), "s" if len(cases) != 1 else "", highs))
        except Exception:
            pass
        # the wolf's leg: focused triage on this source's recent trail
        wolf = os.path.expanduser("~/.local/bin/wolf_triage.py")
        if os.path.exists(wolf):
            subprocess.Popen(
                ["setsid", "python3", wolf, "--hunt", ip],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)
        # the owl's leg: the deep forensic dig, 30s behind the wolf
        owl = os.path.expanduser("~/.local/bin/owl_analyst.py")
        if os.path.exists(owl):
            self.root.after(30000, lambda tgt=ip: self._hunt_owl(tgt))

    def _hunt_owl(self, ip):
        """Owl's leg of the pack hunt — focused dig on the target through
        the standing council/consult pipeline (--focus)."""
        owl = os.path.expanduser("~/.local/bin/owl_analyst.py")
        if os.path.exists(owl):
            try:
                subprocess.Popen(
                    ["setsid", "python3", owl, "--focus", ip, "--hours", "24"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True)
                self.push_local("INFO", "SYSTEM",
                                "[PACK HUNT] the owl digs into {} — expect his "
                                "seal within minutes.".format(ip))
            except Exception:
                pass

    def _roll_call_owl(self):
        """The owl's leg of the roll call — 3.6.0 --posture mode: read-only,
        ONE spoken line from the LIVE casebook, no deliberation, no sealed
        directives, no council trigger. A roll call must never bounce
        anyone. The 30s delay keeps him off the wolf's heels (one stage,
        one voice at a time)."""
        owl = os.path.expanduser("~/.local/bin/owl_analyst.py")
        if os.path.exists(owl):
            try:
                subprocess.Popen(
                    ["setsid", "python3", owl, "--posture"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True)
            except Exception:
                pass
            try:
                self.push_local("INFO", "SYSTEM",
                                "[ROLL CALL] the wolf has the pulse, the owl "
                                "takes the posture. All three have answered.")
            except Exception:
                pass

    def ingest_owl_directives(self):
        """The fox reads the owl's sealed directives and acts:
        bounce-list IPs get firewall-dropped (with his note on record);
        watch-list IPs get a visit-count bump so his suspicion follows them."""
        import random as _cr
        dpath = os.path.expanduser("~/pentools/reports/owl_directives.json")
        try:
            with open(dpath) as f:
                d = json.load(f)
        except FileNotFoundError:
            return
        except Exception:
            return
        acted = False
        for ip in d.get("bounce", []):
            if ip not in self.ipm.data["bounced"]:
                self.ipm.data["bounced"].append(ip)
                acted = True
                self.push_local("WARN", "SYSTEM",
                                "[OWL DIRECTIVE] {} bounced on the owl's counsel "
                                "— {}".format(ip, d.get("note", "")))
        for ip in d.get("watch", []):
            self.ipm.data["visits"][ip] = self.ipm.data["visits"].get(ip, 0) + 2
            acted = True
            self.push_local("INFO", "SYSTEM",
                            "[OWL DIRECTIVE] {} placed under close watch — "
                            "visit profile elevated.".format(ip))
        if acted:
            import datetime as _dt
            stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            os.rename(dpath, dpath + ".consumed_" + stamp)
            self.refresh_registry()
            # CASE CLOSE: mark matching open cases resolved in the casebook
            closed_ids = []
            # 3.5.38.13 CASEBOOK RACE FIX (#8): the CASE-048 lineage —
            # next_id 102 with only 97 cases, five ids destroyed — is the
            # scar of two writers racing on one unlocked file. Every write
            # to the book now takes a flock lockfile and saves atomically
            # (tmp+rename), so no writer can crush another's case again.
            import fcntl as _fc
            cb_path = os.path.expanduser("~/.config/wraith_wire/casebook.json")
            _cb_f = open(cb_path + ".lock", "w")
            try:
                _fc.flock(_cb_f, _fc.LOCK_EX)
                if os.path.exists(cb_path):
                    with open(cb_path) as f:
                        book = json.load(f)
                    for cid, c in book.get("cases", {}).items():
                        if (c.get("disposition") in ("open", "advised", "council")
                                and (c.get("source") in d.get("bounce", [])
                                     or c.get("source") in d.get("watch", []))):
                            c["disposition"] = "resolved-executed"
                            closed_ids.append(cid)
                    tmp = cb_path + ".tmp"
                    with open(tmp, "w") as f:
                        json.dump(book, f, indent=2)
                    os.replace(tmp, cb_path)
            except Exception:
                pass
            finally:
                # release the book — locks that outlive their writer are
                # worse than no locks (the stale audio-stage lock taught us)
                try:
                    _fc.flock(_cb_f, _fc.LOCK_UN)
                except Exception:
                    pass
                try:
                    _cb_f.close()
                except Exception:
                    pass
            import random as _cr
            _clo = (getattr(self, "soul", None) or {}).get("operator", "Ghost")
            if closed_ids:
                case_str = ", ".join(sorted(closed_ids))
                self.audio.say(_cr.choice([
                    "Case closed, {}. {}. The wire is clean again.".format(case_str, _clo),
                    "The books close on {}. Fox, wolf, owl — one case, one verdict.".format(case_str),
                    "Filed and finished: {}. That is how a forest settles accounts.".format(case_str),
                    "Marked resolved, {}. The unwelcome are bounced, and the casebook remembers why.".format(_clo) if not case_str else
                    "Resolved: {}. Three minds, one ruling, zero loose ends.".format(case_str),
                ]), min_gap=0)
            else:
                self.audio.say(_cr.choice([
                    "The owl's counsel is implemented. The unwelcome are bounced, {}.".format(_clo),
                    "Directives received and executed. The owl and I close cases together now.",
                    "His verdict, my muscle. The registry obeys the wise.",
                    "Handled, {}. The owl sees far; I strike fast.".format(_clo),
                ]), min_gap=0)
        else:
            # empty directives consumed silently — nothing warranted action
            os.rename(dpath, dpath + ".consumed_empty")

    # ---------------- feed IP ops ----------------
    def _dismiss_menus(self, event=None):
        """3.7.0 CLICK-ANYWHERE DISMISS: one press anywhere tears down
        whichever dropdown holds the stage. Non-blocking by design -
        the click also reaches its normal target afterwards."""
        m = getattr(self, "_active_menu", None)
        if m is not None:
            try:
                m.unpost()
            except Exception:
                pass
            self._active_menu = None
        return None

    def _diag_log(self, text):
        """3.7.0 QUIET DIAG: receipts belong on disk, not in the feed.
        Diagnostic lines rendered INTO the feed shift it under the
        operator's cursor mid-click - the debug was eating the second
        click. File log keeps the receipts; the feed stays still."""
        try:
            with open(LOG_FILE, "a") as f:
                f.write("{} [INFO] [DIAG] {}\n".format(
                    datetime.datetime.now().isoformat(), text))
        except Exception:
            pass

    def _feed_rightclick(self, event):
        """3.7.0 CLICK COEXISTENCE MK II: one right-click, one handler.
        Tk routes WIDGET bindings before TAG bindings, so this handler
        decides by hit-testing the pointer: on an ip tag -> the dropdown
        menu; anywhere else -> whole-feed copy. A debug line records
        every click's routing until the operator confirms it works."""
        try:
            tags = self.feed.tag_names("@{},{}".format(event.x, event.y))
        except Exception:
            tags = ()
        self._diag_log("CLICK ROUTE: tags={} -> {}".format(
            list(tags), "IP MENU" if "ip" in tags else "COPY FEED"))
        if "ip" in tags:
            self._ip_menu(event)
            return "break"
        return self._feed_copy()

    def _ip_menu(self, event):
        # 3.7.0 MK III: the old index gymnastics died silently. New law:
        # every bail-out LEAVES EVIDENCE, and the popup releases its own
        # grab, cleanly.
        try:
            idx = self.feed.index("@{},{}".format(event.x, event.y))
            linestart = self.feed.index(idx + " linestart")
            lineend = self.feed.index(idx + " lineend")
            line = self.feed.get(linestart, lineend)
            offset = int(idx.split(".")[1])
        except Exception as e:
            self._diag_log("IP MENU: index math failed: {}".format(e))
            return
        ip = None
        for m in IP_RE.finditer(line):
            if m.start() <= offset <= m.end():
                ip = m.group(0)
                break
        if not ip:
            self._diag_log("IP MENU: no ip found under cursor: {!r}".format(
                line[:60]))
            return

        menu = tk.Menu(self.root, tearoff=0, bg=PANEL, fg=FG,
                       activebackground=EDGE, activeforeground=FG,
                       font=(MONO, 9), bd=0)
        menu.add_command(label="✚ WHITELIST {}".format(ip),
                          command=lambda: self._ctx_whitelist(ip))
        menu.add_command(label="◐ GRAYLIST {}".format(ip),
                          command=lambda: self._ctx_graylist(ip))
        menu.add_command(label="⛔ BLACKLIST {}".format(ip),
                          command=lambda: self._ctx_blacklist(ip))
        menu.add_command(label="⚓ BOUNCE {} (firewall drop)".format(ip),
                          command=lambda: self.do_bounce(ip))
        menu.add_command(label="🔭 SWEEP WITH NMAP — recon on {}".format(ip),
                          command=lambda: self._nmap_sweep_suspect(ip))
        menu.add_command(label="🗂 DOSSIER — sweep history for {}".format(ip),
                          command=lambda: self._nmap_dossier(ip))
        menu.add_separator()
        menu.add_command(label="◎ FOCUS feed on {}".format(ip),
                          command=lambda: self.set_focus(ip))
        menu.add_command(label="🏹 PACK HUNT — all three oracles on {}".format(ip),
                          command=lambda: self._pack_hunt(ip))
        menu.add_command(label="🐺 MORŌ PACK VIEW — {}".format(ip),
                          command=lambda: self._pack_dossier(ip))
        menu.add_command(label="📜 IRONTOWN LEDGER — dossier {}".format(ip),
                          command=lambda: self._irontown_ledger(ip))
        menu.add_command(label="⧉ COPY {}".format(ip),
                          command=lambda: self.root.clipboard_clear() or
                                         self.root.clipboard_append(ip))
        self._active_menu = menu
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
            self._active_menu = None
        self._diag_log("IP MENU: popped for {} at ({},{})".format(
            ip, event.x_root, event.y_root))

    def _ctx_whitelist(self, ip):
        self.ipm.add("whitelist", ip)
        self.push_local("INFO", "SYSTEM",
                        "{} added to WHITELIST — future contacts stay quiet.".format(ip))
        self.refresh_registry()

    def _ctx_graylist(self, ip):
        # 3.5.25: the middle tier — loud logs, counted visits, no bounce
        self.ipm.add("graylist", ip)
        self.push_local("WARN", "SYSTEM",
                        "{} added to GRAYLIST — every contact will be watched, logged, and counted.".format(ip))
        self.refresh_registry()

    def _ctx_blacklist(self, ip):
        self.ipm.add("blacklist", ip)
        self.push_local("WARN", "SYSTEM",
                        "{} added to BLACKLIST — next contact trips the grid instantly.".format(ip))
        self.refresh_registry()

    def set_focus(self, ip):
        self.focus_ip = ip
        if ip:
            self.focus_lbl.config(text="◎ FOCUS: {}  (click to clear)".format(ip))
        else:
            self.focus_lbl.config(text="")
        self._render_feed()

    # ---------------- actions ----------------
    # ---- 3.5.38 NMAP CONSOLE — the den gets a proper recon wing --------------
    #
    # Manual scans by the operator + one-click "sweep this suspect" from the
    # registry/feed context menus. Runs out-of-process (never blocks the UI,
    # never wakes the wolf); output streams to the tab AND persists to
    # ~/pentools/scans/nmap_wraith/ so every sweep is evidence-grade.
    NMAP_SAVE_DIR = os.path.expanduser("~/pentools/scans/nmap_wraith")
    NMAP_MEMORY = os.path.expanduser("~/.config/wraith_wire/nmap_memory.json")
    # DRIFT WATCH patrol interval: 30 minutes between automatic re-sweeps
    NMAP_DRIFT_MS = 30 * 60 * 1000
    # 3.5.38.4: drift baselines survive respawns — file-backed, not RAM-born
    NMAP_BASELINES = os.path.expanduser("~/.config/wraith_wire/nmap_baselines.json")

    def _build_nmap_tab(self, parent):
        head = tk.Label(parent, text="N M A P   R E C O N",
                        font=(MONO, 13, "bold"), fg=CYAN, bg=BG)
        head.pack(pady=(10, 0))
        sub = tk.Label(parent,
                       text="the den's forward scouts — aim at a suspect or a whole "
                            "street, and the maps come back signed. "
                            "sweeps land in ~/pentools/scans/nmap_wraith/",
                       font=(MONO, 8), fg=GRAY, bg=BG, wraplength=640)
        sub.pack(pady=(0, 6))

        bar = tk.Frame(parent, bg=BG)
        bar.pack(fill=tk.X, padx=8, pady=(0, 4))
        tk.Label(bar, text="TARGET", font=(MONO, 9, "bold"), fg=CYAN,
                 bg=BG).pack(side=tk.LEFT)
        self.nmap_target = tk.Entry(bar, font=(MONO, 10), fg=FG, bg=PANEL,
                                    relief=tk.FLAT, bd=6, width=24,
                                    insertbackground=FG)
        self.nmap_target.pack(side=tk.LEFT, padx=(6, 10))
        self.nmap_target.insert(0, "")  # operator sets their own subnet
        # 3.7.0 RECENT TARGETS: a dropdown of the freshest IPs the feed
        # has actually SEEN - one click loads the scout's crosshairs.
        # Harvested from live event history, newest first, deduped,
        # self/loopback excluded (no sweeping our own reflection).
        recent_btn = tk.Canvas(bar, width=86, height=32, bg=BG,
                               highlightthickness=0, cursor="hand2")
        self._draw_pill_button(recent_btn, "▼ RECENT", ACCENT, ghost=True)
        recent_btn.bind("<Button-1>", lambda e: self._recent_targets_menu(e))
        recent_btn.pack(side=tk.LEFT, padx=(2, 6))

        self.nmap_profile = tk.StringVar(value="swift")
        tk.Label(bar, text="PROFILE", font=(MONO, 9, "bold"), fg=CYAN,
                 bg=BG).pack(side=tk.LEFT)
        # privilege: scouts run under the root seal via pkexec, the same
        # door BOUNCE uses — real -sS SYN sweeps, no lingering sudo.
        # If the operator declines the polkit prompt, the run aborts cleanly
        # and we fall back to an unprivileged -sT pass on the same profile.
        self._nmap_sudo = tk.BooleanVar(value=True)
        sudo_cbox = tk.Checkbutton(bar, text="ROOT SEAL", variable=self._nmap_sudo,
                                   font=(MONO, 9), fg=CYAN, bg=BG,
                                   selectcolor=PANEL, activebackground=BG,
                                   activeforeground=CYAN,
                                   highlightthickness=0, bd=0)
        sudo_cbox.pack(side=tk.LEFT, padx=(10, 0))

        prof_menu = ttk.OptionMenu(bar, self.nmap_profile, "swift",
                                   "swift", "deep", "ping sweep", "port sweep")
        prof_menu.config(width=11)
        prof_menu.pack(side=tk.LEFT, padx=(6, 10))

        fire_btn = tk.Canvas(bar, width=130, height=32, bg=BG,
                             highlightthickness=0, cursor="hand2")
        self._draw_pill_button(fire_btn, "🏹 SWEEP", CYAN, ghost=True)
        fire_btn.bind("<Button-1>", lambda e: self._nmap_fire())
        fire_btn.pack(side=tk.LEFT)

        stop_btn = tk.Canvas(bar, width=80, height=32, bg=BG,
                             highlightthickness=0, cursor="hand2")
        self._draw_pill_button(stop_btn, "■ HALT", RED, ghost=True)
        stop_btn.bind("<Button-1>", lambda e: self._nmap_kill())
        stop_btn.pack(side=tk.LEFT, padx=(8, 0))

        copy_btn = tk.Canvas(bar, width=110, height=32, bg=BG,
                             highlightthickness=0, cursor="hand2")
        self._draw_pill_button(copy_btn, "⧉ COPY SCAN", NEONG, ghost=True)
        copy_btn.bind("<Button-1>", lambda e: self._nmap_copy())
        copy_btn.pack(side=tk.RIGHT)

        rep_btn = tk.Canvas(bar, width=110, height=32, bg=BG,
                            highlightthickness=0, cursor="hand2")
        self._draw_pill_button(rep_btn, "▤ EXPORT BRIEF", NEONG, ghost=True)
        rep_btn.bind("<Button-1>", lambda e: self._nmap_export_brief())
        rep_btn.pack(side=tk.RIGHT, padx=(0, 8))

        hist_btn = tk.Canvas(bar, width=110, height=32, bg=BG,
                             highlightthickness=0, cursor="hand2")
        self._draw_pill_button(hist_btn, "⟲ PAST SWEEPS", AMBER, ghost=True)
        hist_btn.bind("<Button-1>", lambda e: self._nmap_recall())
        hist_btn.pack(side=tk.RIGHT, padx=(0, 8))

        csv_btn = tk.Canvas(bar, width=100, height=32, bg=BG,
                            highlightthickness=0, cursor="hand2")
        self._draw_pill_button(csv_btn, "⇩ CSV EXPORT", NEONG, ghost=True)
        csv_btn.bind("<Button-1>", lambda e: self._nmap_csv_export())
        csv_btn.pack(side=tk.RIGHT, padx=(0, 8))

        drift_btn = tk.Canvas(bar, width=130, height=32, bg=BG,
                              highlightthickness=0, cursor="hand2")
        self._draw_pill_button(drift_btn, "👁 DRIFT WATCH", AMBER, ghost=True)
        drift_btn.bind("<Button-1>", lambda e: self._nmap_drift_toggle())
        drift_btn.pack(side=tk.RIGHT, padx=(0, 8))
        self.nmap_drift_btn = drift_btn

        auto_btn = tk.Canvas(bar, width=140, height=32, bg=BG,
                             highlightthickness=0, cursor="hand2")
        self._draw_pill_button(auto_btn, "🎯 AUTOSWEEP", GRAY, ghost=True)
        auto_btn.bind("<Button-1>", lambda e: self._nmap_auto_toggle())
        auto_btn.pack(side=tk.RIGHT, padx=(0, 8))
        self.nmap_auto_btn = auto_btn

        self.nmap_status = tk.Label(parent, text="console idle — den is clean",
                                    font=(MONO, 9), fg=GRAY, bg=BG)
        self.nmap_status.pack(anchor="w", padx=10)

        body_frame = tk.Frame(parent, bg=BG)
        body_frame.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        sb = tk.Scrollbar(body_frame)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.nmap_text = tk.Text(body_frame, bg=PANEL, fg=FG, font=(MONO, 9),
                                 relief=tk.FLAT, bd=8, wrap=tk.NONE,
                                 yscrollcommand=sb.set)
        self.nmap_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.config(command=self.nmap_text.yview)
        self.nmap_text.insert(tk.END,
                              "┌─ WRAITH WIRE NMAP WING ─────────────────────┐\n"
                              "│ scouts rested, quivers full, awaiting aim.  │\n"
                              "│ profiles: swift (-sV top ports), deep       │\n"
                              "│ (-sV -A full range), ping sweep (-sn),       │\n"
                              "│ port sweep (-sT 1-1024, no root needed)      │\n"
                              "└─────────────────────────────────────────────┘\n")
        self.nmap_text.config(state=tk.DISABLED)

        self._nmap_proc = None
        self._nmap_q = queue.Queue()
        self.root.after(400, self._nmap_poll)
        self._nmap_drift_targets = {}   # ip -> {"base_portlist": [...],
                                        #      "nick": "...", "since": ts}
        self._nmap_drift_armed = False
        # 3.5.38.2 STRANGER RESPONSE: scouts auto-answer unknown-LAN trips
        self._nmap_auto_sweep_enabled = False   # opt-in, operator decides
        self._nmap_auto_queue = []

    def _nmap_load_history(self):
        """The scout annals: every sweep ever flown, newest first."""
        try:
            with open(self.NMAP_MEMORY) as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
        except Exception:
            pass
        return []

    def _nmap_persist(self, entry):
        """Append a sweep to the annals; cap at 50 (oldest purged first)."""
        try:
            data = self._nmap_load_history()
            data.append(entry)
            if len(data) > 50:
                data = data[-50:]
            with open(self.NMAP_MEMORY, "w") as f:
                json.dump(data, f, indent=1)
        except Exception as e:
            try:
                self.push_local("WARN", "SYSTEM",
                                "[NMAP] annals write failed: {}".format(e))
            except Exception:
                pass

    def _nmap_summarize(self, out_file):
        """Parse a finished sweep's artifact into structured intel:
        hosts alive, open ports, service guesses. Textbook-format agnostic."""
        summary = {"hosts_alive": 0, "open_ports": [], "services": []}
        try:
            with open(out_file, errors="replace") as f:
                text = f.read()
            for line in text.splitlines():
                # "Nmap done: 1 IP address (1 host up)"
                m = re.search(r"Nmap done:\s+(\d+) IP address.*?"
                              r"\((\d+) hosts? up\)", line)
                if m:
                    summary["hosts_alive"] = int(m.group(2))
                m = re.match(r"\s*(\d+(?:/\w+)?)\s+open\s+(\S+)\s*(.*)", line)
                if m:
                    summary["open_ports"].append(m.group(1))
                    service = "{} {}".format(m.group(2), m.group(3)).strip()
                    summary["services"].append(service)
        except Exception:
            pass
        return summary

    NMAP_PROFILES = {
        # swift: fast service probe, small port set — the usual stakeout blade
        "swift":     ["-sV", "--top-ports", "100", "-T4"],
        # deep: version + OS + scripts, full port range — the full dossier
        "deep":      ["-sV", "-A", "-p-", "-T4"],
        # ping sweep: who's alive on the street (no port touch)
        "ping sweep": ["-sn"],
        # port sweep: SYN-less connect scan, works WITHOUT root
        "port sweep": ["-sT", "-p", "1-1024", "-T4"],
    }

    def _recent_targets_menu(self, event):
        """3.7.0 RECENT TARGETS: harvest the newest unique IPs from live
        event history (newest-first). Self/loopback/ranges excluded;
        pick one and it lands in the target entry, primed to sweep."""
        seen, ips = set(), []
        for lv, ts, text in reversed(self.events):
            for m in IP_RE.finditer(str(text)):
                ip = m.group(0)
                if ip in seen:
                    continue
                if (ip.startswith(("127.", "0.", "255."))
                        or ip == "0.0.0.0"):
                    continue
                seen.add(ip)
                ips.append(ip)
                if len(ips) >= 12:
                    break
            if len(ips) >= 12:
                break
        menu = tk.Menu(self.root, tearoff=0, bg=PANEL, fg=FG,
                      activebackground=EDGE, activeforeground=FG,
                      font=(MONO, 9), bd=0)
        if not ips:
            menu.add_command(label="(no IPs seen on the wire yet)",
                             state=tk.DISABLED)
        for ip in ips:
            menu.add_command(
                label="{} — load into target".format(ip),
                command=lambda t=ip: self._set_nmap_target(t))
        self._active_menu = menu
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
            self._active_menu = None

    def _set_nmap_target(self, ip):
        self.nmap_target.delete(0, tk.END)
        self.nmap_target.insert(0, ip)
        self.push_local("INFO", "SYSTEM",
                        "Crosshairs loaded: {} — ready to sweep.".format(ip))

    def _nmap_fire(self, target=None, profile=None, unsealed=False):
        tgt = (target or self.nmap_target.get()).strip()
        prof = profile or self.nmap_profile.get()
        if not tgt:
            self._nmap_status_set("no target — nothing to sweep.", RED)
            return
        # 3.5.38.1 INJECTION GUARD: targets are hosts, never flags. Reject
        # leading dashes and anything outside strict host/CIDR charset.
        if tgt.startswith("-") or not re.match(r"^[A-Za-z0-9._:/-]+$", tgt):
            self._nmap_status_set(
                "invalid target '{}' — no flags ride through this box."
                .format(tgt), RED)
            self._nmap_print("# target rejected: '{}'. Letters, digits, dots, "
                             "colons, hyphens, slashes only — and never a "
                             "leading dash.\n".format(tgt), RED)
            return
        if not shutil.which("nmap"):
            self._nmap_status_set("nmap not found on this machine.", RED)
            self._nmap_print("# nmap binary missing — scouts unarmed.\n", RED)
            return
        # one sweep at a time; wolves hunt in sequence, not pile-ups
        if self._nmap_proc is not None and self._nmap_proc.poll() is None:
            self._nmap_status_set("a sweep is already in flight.", AMBER)
            return
        try:
            os.makedirs(self.NMAP_SAVE_DIR, exist_ok=True)
        except Exception as e:
            self._nmap_status_set("save dir failed: {}".format(e), RED)
        prof_args = self.NMAP_PROFILES.get(prof, self.NMAP_PROFILES["swift"])
        stamp = time.strftime("%Y%m%d_%H%M%S")
        slug = re.sub(r"[^0-9A-Za-z_.-]+", "_", tgt)[:48]
        fired_at = time.time()
        self._nmap_last_target = tgt
        self._nmap_last_prof = prof
        self._nmap_fired_at = fired_at
        out_file = os.path.join(self.NMAP_SAVE_DIR,
                                "wraith_{}_{}.txt".format(stamp, slug))
        # port sweep (-sT) needs no privileges; every other profile does
        args = ["nmap"] + prof_args + [tgt]
        root_seal = False
        if getattr(self, "_nmap_sudo", None) is not None and \
           self._nmap_sudo.get() and prof != "port sweep" and not unsealed:
            args = ["pkexec", "nmap"] + prof_args + [tgt]
            root_seal = True
        banner = "── SWEEP ▸ {} ▫ profile: {} ▫ {}{}\n".format(
            tgt, prof, out_file, " ▫ ROOT SEAL" if root_seal else "")
        self._nmap_print("\n" + banner, CYAN)
        self._nmap_status_set(
            "scouts loosed on {} ({}){}...".format(
                tgt, prof, " — confirm the polkit prompt" if root_seal else ""),
            CYAN)
        try:
            proc = subprocess.Popen(
                args + ["-oN", out_file],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, cwd=self.NMAP_SAVE_DIR)
        except Exception as e:
            self._nmap_status_set("launch failed: {}".format(e), RED)
            self._nmap_print("# launch failed: {}\n".format(e), RED)
            return
        self._nmap_proc = proc
        self._nmap_save_path = out_file

        # START-OF-SWEEP VOICE LINE
        try:
            self.audio.say("[nmap] scouts loosed on {}.".format(tgt))
        except Exception:
            pass

        root_seal_flag = root_seal  # closure snapshot for the reader thread

        def reader():
            try:
                for line in proc.stdout:
                    self._nmap_q.put(("line", line))
            except Exception:
                pass
            finally:
                rc = proc.returncode
                if rc is None:
                    # nmap finished but poll() not called yet: resolve now
                    try:
                        rc = proc.wait(timeout=5)
                    except Exception:
                        rc = 0
                # 3.5.38.1 FALLBACK GOVERNOR: only a *sealed* sweep exiting
                # 126/127 means the root seal was refused. Any other nonzero
                # exit is a genuine scan failure — report it and STOP.
                if root_seal_flag and rc in (126, 127):
                    self._nmap_q.put(("aborted", out_file))
                elif rc != 0:
                    self._nmap_q.put(("failed", out_file))
                else:
                    self._nmap_q.put(("done", out_file))

        threading.Thread(target=reader, daemon=True).start()

    def _nmap_kill(self):
        proc = getattr(self, "_nmap_proc", None)
        if proc is not None and proc.poll() is None:
            proc.terminate()
            self._nmap_status_set("halt called — scouts returning.", AMBER)
            self._nmap_print("# halt called mid-sweep.\n", AMBER)
        else:
            self._nmap_status_set("nothing in flight to halt.", GRAY)

    def _nmap_poll(self):
        try:
            while True:
                kind, payload = self._nmap_q.get_nowait()
                if kind == "line":
                    self._nmap_print(payload)
                elif kind == "done":
                    self._nmap_proc = None
                    summary = self._nmap_summarize(payload)
                    self._nmap_status_set(
                        "sweep complete — saved to {}".format(payload), GREEN)
                    self._nmap_print("── sweep complete ▸ {}\n".format(payload),
                                     GREEN)
                    # ANNALS: record what the scouts learned
                    port_list = ", ".join(summary["open_ports"][:12]) or "none"
                    self._nmap_print("⟐ intel: {} host(s) alive ▫ open: {}\n"
                                     .format(summary["hosts_alive"], port_list),
                                     AMBER)
                    try:
                        self.audio.say(
                            "[nmap] sweep complete. {} alive. open ports: "
                            "{}.".format(summary["hosts_alive"], port_list))
                    except Exception:
                        pass
                    self._nmap_persist({
                        "ts": getattr(self, "_nmap_fired_at", time.time()),
                        "target": getattr(self, "_nmap_last_target", "?"),
                        "profile": getattr(self, "_nmap_last_prof", "?"),
                        "outcome": "complete",
                        "file": payload,
                        "hosts_alive": summary["hosts_alive"],
                        "open_ports": summary["open_ports"][:25],
                        "elapsed": round(time.time() -
                                          getattr(self, "_nmap_fired_at",
                                                  time.time()), 1)})
                elif kind == "failed":
                    # 3.5.38.1: a genuine nmap failure (not a seal refusal).
                    # Report plainly and STOP — never auto-refire a failing
                    # sweep, that's how spawn loops are born.
                    self._nmap_proc = None
                    self._nmap_status_set(
                        "sweep FAILED (nmap exit ≠ 0) — check the output.",
                        RED)
                    self._nmap_print("# sweep failed — no artifact saved. "
                                     "No auto-retry; aim again.\n", RED)
                elif kind == "aborted":
                    self._nmap_proc = None
                    # polkit refusal reads as 126/127 exit codes: the operator
                    # (or the system) declined the root seal, not a scan error.
                    self._nmap_refused_fallback(payload)
                elif kind == "drift_result":
                    self._nmap_proc = None
                    tgt, lines = payload
                    self._nmap_drift_handle(tgt, lines)
                elif kind == "drift_skip":
                    self._nmap_proc = None
                    self._nmap_print("   patrol pass skipped for {} "
                                     "(sweep error) — retry next round.\n"
                                     .format(payload), GRAY)
        except queue.Empty:
            pass
        self.root.after(400, self._nmap_poll)

    def _nmap_auto_toggle(self):
        """🎯 AUTOSWEEP: opt-in doctrine. When armed, every NEIGHBOR-sensor
        stranger trip auto-dispatches a swift sweep at the newcomer —
        the den answers knocks on its own. Off by default: the operator
        decides when the scouts get autonomous authority."""
        self._nmap_auto_sweep_enabled = not self._nmap_auto_sweep_enabled
        on = self._nmap_auto_sweep_enabled
        self._draw_pill_button(self.nmap_auto_btn,
                               "🎯 AUTOSWEEP: ON" if on else "🎯 AUTOSWEEP",
                               GREEN if on else GRAY,
                               active=on, ghost=not on)
        self._nmap_print("── AUTOSWEEP {}. Strangers touching the LAN get "
                         "swept on arrival.{}\n".format(
                             "ARMED" if on else "standing down",
                             "" if on else " Scouts passive."), CYAN)
        self._nmap_status_set(
            "autosweep: {}".format("ON — strangers auto-swept" if on
                                   else "off"), GREEN if on else GRAY)

    def _nmap_export_brief(self):
        """▤ EXPORT BRIEF: render the scout annals into a printable HTML
        INTEL BRIEF — dark monospace, the den's house style. Every sweep
        on record, drift alarms ambered, sorted newest first.
        3.5.38.4 BUILD NOTE: the first draft used one giant .format() over
        a template full of CSS braces — KeyError on every export, swallowed
        by the except clause. The break ritual caught it. Now assembled by
        plain concatenation; CSS braces are nobody's business but CSS."""
        try:
            hist = self._nmap_load_history()
            import html as _h
            rows = []
            for ent in reversed(hist):
                drift = "DRIFT" in ent.get("outcome", "")
                when = time.strftime("%m-%d %H:%M",
                                     time.localtime(ent.get("ts", 0)))
                openclass = " class=\"drift\"" if drift else ""
                cells = ("<td>" + _h.escape(when) + "</td><td>"
                         + _h.escape(str(ent.get("target", "?"))) + "</td><td>"
                         + _h.escape(str(ent.get("profile", "?"))) + "</td><td>"
                         + _h.escape(", ".join(ent.get("open_ports", [])[:12])
                                      or "—") + "</td><td>"
                         + _h.escape(str(ent.get("outcome", "?"))[:80])
                         + "</td>")
                rows.append("<tr" + openclass + ">" + cells + "</tr>")
            body_rows = "".join(rows) or \
                "<tr><td colspan=\"5\">no sweeps flown yet</td></tr>"
            css = ("body{background:#0a0a12;color:#c8c8d4;"
                   "font-family:monospace;padding:24px;}"
                   "h1{color:#4fc3f7;border-bottom:1px solid #333;"
                   "padding-bottom:8px;}"
                   "table{border-collapse:collapse;width:100%;}"
                   "td,th{padding:6px 10px;border-bottom:1px solid #222;"
                   "text-align:left;}th{color:#4fc3f7;}"
                   "tr.drift td{color:#ffc107;}"
                   ".sub{color:#666;font-size:.9em;}")
            page = ("<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
                    "<title>WRAITH RECON BRIEF</title><style>" + css +
                    "</style></head><body>"
                    "<h1>▚▞ WRAITH RECON BRIEF — SCOUT ANNALS</h1>"
                    "<p class=\"sub\">generated "
                    + _h.escape(time.strftime("%Y-%m-%d %H:%M"))
                    + " &#9666; " + str(len(hist))
                    + " sweeps on record &#9666; amber rows = drift alarms</p>"
                    "<table><tr><th>WHEN</th><th>TARGET</th><th>PROFILE</th>"
                    "<th>OPEN PORTS</th><th>OUTCOME</th></tr>"
                    + body_rows + "</table></body></html>")
            out = os.path.join(self.NMAP_SAVE_DIR,
                               "recon_brief_{}.html".format(
                                   time.strftime("%Y%m%d_%H%M%S")))
            with open(out, "w") as f:
                f.write(page)
            self._nmap_print("▤ brief exported: {}\n".format(out), NEONG)
            self._nmap_status_set("recon brief exported — {}".format(out),
                                   NEONG)
        except Exception as e:
            self._nmap_print("# export failed: {}\n".format(e), RED)
            self._nmap_status_set("export failed: {}".format(e), RED)

    def _nmap_baselines_load(self):
        """3.5.38.4: baselines live on disk now — a respawn inherits the
        pack's patrol memory instead of re-learning from scratch."""
        try:
            with open(self.NMAP_BASELINES) as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return {}

    def _nmap_baselines_save(self):
        """Persist the drift watch-list + baselines. Atomic write."""
        try:
            tmp = self.NMAP_BASELINES + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self._nmap_drift_targets, f)
            os.replace(tmp, self.NMAP_BASELINES)
        except Exception as e:
            try:
                self.push_local("WARN", "SYSTEM",
                                "[NMAP] baseline save failed: {}".format(e))
            except Exception:
                pass

    def _nmap_drift_toggle(self):
        """👁 DRIFT WATCH: the headline feature — patrol every target the
        operator has swept before. On every pass, open ports get diffed
        against the remembered baseline; any change (new door = implant
        heartbeat; vanished door = service shutdown, still intel) triggers
        a WARN feed line + voice line. Auto-first-sweep of known targets
        seeds baselines without demanding a manual memory ritual."""
        ip = self.nmap_target.get().strip()
        if self._nmap_drift_armed:
            self._nmap_drift_armed = False
            self._nmap_print("# drift watch disarmed — patrol standing down.\n",
                             GRAY)
            self._nmap_status_set("drift watch: OFF", GRAY)
            self._draw_pill_button(self.nmap_drift_btn, "👁 DRIFT WATCH",
                                   AMBER, ghost=True)
            return
        self._nmap_drift_armed = True
        self._draw_pill_button(self.nmap_drift_btn, "👁 WATCHING", GREEN,
                               active=True)
        self._nmap_status_set(
            "drift watch armed — patrolling {} known target(s) every 30 min"
            .format(len(self._nmap_drift_targets)), GREEN)
        self._nmap_print("── DRIFT WATCH armed. Known targets: {}. Patrol "
                         "cadence: every 30 min. Baselines seed from the "
                         "annals on first pass.\n".format(
                             len(self._nmap_drift_targets)), AMBER)
        # 3.5.38.4: restore persisted baselines FIRST (survive respawns),
        # then top up from the annals as before
        try:
            saved = self._nmap_baselines_load()
            refused = 0
            for tgt, ent in saved.items():
                if not re.match(r"^[A-Za-z0-9._:/-]{1,45}$", str(tgt)):
                    refused += 1
                    continue
                # 3.5.38.6 RESTORE GATE: the baselines file is data, not
                # orders. A poisoned file must not aim patrols at hostile
                # or unknown hosts — every restored target passes the same
                # registry gate as a fresh seed: friend or graylist only.
                try:
                    cls = self.classify_ip(str(tgt))
                except Exception:
                    cls = None
                if cls not in ("friendly", "gray"):
                    refused += 1
                    continue
                if tgt not in self._nmap_drift_targets:
                    self._nmap_drift_targets[str(tgt)] = {
                        "base_portlist": ent.get("base_portlist"),
                        "nick": str(ent.get("nick", ""))[:24],
                        "since": float(ent.get("since", time.time()))}
            if refused:
                self._nmap_print("   restore gate refused {} poisoned/unknown "
                                 "target(s) — patrol roster stays household-"
                                 "safe.\n".format(refused), AMBER)
            if saved:
                self._nmap_print("   restored {} persisted baseline(s) from "
                                 "disk.\n".format(len(self._nmap_drift_targets)),
                                 GRAY)
        except Exception:
            pass
        self._nmap_baselines_save()
        # seed baselines: every distinct swept target from the annals
        hist = self._nmap_load_history()
        known_ips = []
        for ent in reversed(hist):
            tgt = ent.get("target", "")
            # skip housekeeping ranges and clearly-invalid entries
            if not tgt or tgt.startswith("127.") or "/" in tgt or \
               ":" in tgt:
                continue
            if tgt not in self._nmap_drift_targets and tgt not in known_ips:
                known_ips.append(tgt)
        for tgt in known_ips:
            if tgt not in self._nmap_drift_targets:
                self._nmap_drift_targets[tgt] = {
                    "base_portlist": None,   # seeds on first patrol pass
                    "nick": "", "since": time.time()}
        if known_ips:
            self._nmap_print("   seeded {} target(s) from scout annals; "
                             "first patrol seeds their baselines.\n".format(
                                 len(known_ips)), GRAY)
        # 3.5.38.5 HOUSEHOLD SEED: empty annals must not mean an empty
        # patrol. Fall back to the live LAN household (ip neigh), filtered
        # to household-safe targets: whitelisted friends and graylisted
        # watchees only — never strangers, never loopback. The pack
        # patrols its own furniture, not the unknown.
        if not self._nmap_drift_targets:
            seeded = []
            try:
                import subprocess as _sp
                out = self.run(["ip", "neigh"]) if hasattr(self, "run") else \
                      _sp.check_output(["ip", "neigh"], text=True)
                for line in out.splitlines():
                    parts = line.split()
                    if "lladdr" not in parts or "FAILED" in line \
                            or "INCOMPLETE" in line:
                        continue
                    ip = parts[0]
                    if ip.startswith("127.") or ":" in ip or "/" in ip:
                        continue
                    try:
                        cls = self.classify_ip(ip)
                    except Exception:
                        cls = None
                    if cls in ("friendly", "gray"):
                        if ip not in self._nmap_drift_targets:
                            self._nmap_drift_targets[ip] = {
                                "base_portlist": None,
                                "nick": "household", "since": time.time()}
                            seeded.append(ip)
            except Exception:
                pass
            if seeded:
                self._nmap_print("   annals empty — seeded {} household "
                                 "member(s) from the live LAN: {}.\n".format(
                                     len(seeded), ", ".join(seeded[:6])), GRAY)
            else:
                self._nmap_print("   no patrol targets found — the den is "
                                 "alone right now. Sweep something first, "
                                 "or wait for family to come home.\n", GRAY)
            # 3.5.38.5 FIX: the early save fired before seeding, so
            # freshly-seeded members (annals AND household) existed only
            # in RAM — a wolf death before first patrol lost them. Save
            # again AFTER seeding so the roster is durable at arm time.
            self._nmap_baselines_save()
        # first patrol pass fires in 10s so baselines seed immediately
        self.root.after(10000, self._nmap_drift_patrol)

    def _nmap_drift_patrol(self):
        """One patrol pass: re-sweep every watched target (unprivileged
        port sweep), diff open ports vs the remembered baseline, WARN on
        any drift. Re-queues itself while armed. Integrity: a sweep already
        in flight defers the pass (never stacks patrols)."""
        if not self._nmap_drift_armed:
            return
        # one sweep at a time; wolves hunt in sequence
        if self._nmap_proc is not None and self._nmap_proc.poll() is None:
            self.root.after(60000, self._nmap_drift_patrol)
            return
        ips = list(self._nmap_drift_targets.keys())
        if not ips:
            self.root.after(self.NMAP_DRIFT_MS, self._nmap_drift_patrol)
            return
        idx = getattr(self, "_nmap_drift_idx", 0) % len(ips)
        tgt = ips[idx]
        self._nmap_drift_idx = idx + 1   # round-robin: every target gets turns
        self._nmap_print("👁 patrol pass ▸ {}\n".format(tgt), GRAY)
        fired = time.time()
        proc = subprocess.Popen(
            ["nmap", "-sT", "-p", "1-1024", "-T4", tgt],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, cwd=self.NMAP_SAVE_DIR)

        def drift_reader():
            out_lines = []
            try:
                for line in proc.stdout:
                    self._nmap_q.put(("line", line))
                    out_lines.append(line)
            except Exception:
                pass
            finally:
                if proc.returncode not in (None, 0):
                    self._nmap_q.put(("drift_skip", tgt))
                else:
                    self._nmap_q.put(("drift_result", (tgt, out_lines)))

        threading.Thread(target=drift_reader, daemon=True).start()
        self._nmap_proc = proc
        self._nmap_drift_watch_now = (tgt, fired)
        self.root.after(self.NMAP_DRIFT_MS, self._nmap_drift_patrol)

    def _nmap_drift_handle(self, tgt, lines):
        """Called from _nmap_poll on drift_result: parse the fresh sweep,
        seed baseline if this is our first look, else diff for drift."""
        fresh = []
        for line in lines:
            m = re.match(r"\s*(\d+(?:/\w+)?)\s+open\s+(\S+)", line)
            if m:
                fresh.append(m.group(1))
        entry = self._nmap_drift_targets.get(tgt)
        if entry is None:
            return
        base = entry.get("base_portlist")
        if base is None:
            entry["base_portlist"] = fresh
            self._nmap_baselines_save()
            self._nmap_print("   baseline seeded for {}: [{}]\n".format(
                tgt, ", ".join(fresh) or "none"), GRAY)
            return
        if set(fresh) == set(base):
            self._nmap_print("   {} unchanged — {} open port(s) {}\n".format(
                tgt, len(fresh), fresh if fresh else ""), GRAY)
            return
        new_ports = [p for p in fresh if p not in base]
        gone_ports = [p for p in base if p not in fresh]
        entry["base_portlist"] = fresh
        self._nmap_baselines_save()
        self._nmap_print("⚠ DRIFT DETECTED on {} — new: {} | gone: {}\n"
                         .format(tgt, new_ports or "none", gone_ports or "none"),
                         AMBER)
        try:
            self.audio.say("[nmap] drift detected on {}. new ports: {}. "
                           "gone ports: {}.".format(
                               tgt,
                               " ".join(new_ports).replace("/", " ") or "none",
                           " ".join(gone_ports).replace("/", " ") or "none"))
        except Exception:
            pass
        try:
            self.push_local("WARN", "SYSTEM",
                            "[DRIFT] {} changed its attack surface — new: {} "
                            "| gone: {}. Could be an update, or an implant "
                            "heartbeat.".format(
                                tgt, new_ports or "none", gone_ports or "none"))
        except Exception:
            pass
        # ANNALS: drift events are first-class intel, recorded forever
        self._nmap_persist({
            "ts": time.time(), "target": tgt, "profile": "drift watch",
            "outcome": "DRIFT — new: {} | gone: {}".format(
                new_ports or "none", gone_ports or "none"),
            "file": "", "hosts_alive": 0, "open_ports": sorted(fresh)[:25],
            "elapsed": 0.0})

    def _nmap_csv_export(self):
        """⇩ CSV EXPORT: the annals, print-ready for humans and pivot-
        tables. Every sweep that ever flew: timestamp, target, profile,
        outcome, ports, elapsed. Evidence-grade, RFC-4180 quoted, saved
        next to the sweep artifacts in ~/pentools/scans/nmap_wraith/."""
        try:
            os.makedirs(self.NMAP_SAVE_DIR, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            out = os.path.join(self.NMAP_SAVE_DIR,
                               "wraith_annals_{}.csv".format(stamp))
            data = self._nmap_load_history()
            import csv as _csv
            with open(out, "w", newline="") as f:
                w = _csv.writer(f)
                w.writerow(["timestamp", "target", "profile", "outcome",
                            "open_ports", "elapsed_s", "artifact_file"])
                for e in data:
                    w.writerow([
                        time.strftime("%Y-%m-%d %H:%M:%S",
                                      time.localtime(e.get("ts", 0))),
                        e.get("target", ""),
                        e.get("profile", ""),
                        e.get("outcome", ""),
                        " ".join(e.get("open_ports", [])[:25]),
                        e.get("elapsed", ""),
                        e.get("file", "")])
            self._nmap_print("\n⇩ annals exported: {} ({} rows)\n".format(
                out, len(data)), NEONG)
            self._nmap_status_set(
                "CSV exported — {} rows to {}".format(len(data), out), NEONG)
        except Exception as e:
            self._nmap_print("# CSV export failed: {}\n".format(e), RED)
            self._nmap_status_set("CSV export failed: {}".format(e), RED)

    def _nmap_dossier(self, ip):
        """🗂 DOSSIER: every sweep ever flown against one target, plus its
        registry verdict and drift baseline, printed to the console.
        The one-question answer: 'what do we KNOW about this machine?'"""
        self._switch_tab("nmap")
        hist = self._nmap_load_history()
        rows = [e for e in hist if e.get("target") == ip]
        self._nmap_print("\n" + "═" * 62 + "\n", CYAN)
        self._nmap_print("🗂 DOSSIER ▸ {}\n".format(ip), CYAN)
        # registry verdict: which bucket does this IP live in?
        verdict = "unrated"
        try:
            for bucket in ("whitelist", "graylist", "blacklist", "bounced"):
                if ip in self.ipm.data.get(bucket, []):
                    verdict = bucket
                    break
        except Exception:
            pass
        drift = self._nmap_drift_targets.get(ip, {})
        baseline = drift.get("base_portlist")
        self._nmap_print("   registry verdict : {}\n".format(verdict), AMBER)
        if baseline is not None:
            self._nmap_print("   drift baseline  : [{}] (patrolled)\n".format(
                ", ".join(baseline) or "none"), AMBER)
        elif drift:
            self._nmap_print("   drift baseline  : pending first patrol\n", GRAY)
        if not rows:
            self._nmap_print("   no sweeps on record. Aim with SWEEP to open "
                             "this file.\n", GRAY)
        else:
            self._nmap_print("   {} sweep(s) on record:\n".format(len(rows)), FG)
            for ent in reversed(rows):
                when = time.strftime("%m-%d %H:%M", time.localtime(ent.get("ts", 0)))
                outcome = ent.get("outcome", "?")
                ports = ", ".join(ent.get("open_ports", [])[:10]) or "none"
                self._nmap_print("   {:<14} {:<10} {:<38.38} ports: {}\n"
                                 .format(when, ent.get("profile", "?")[:10],
                                         outcome[:38], ports))
            # 3.5.38.4 SWEEP-DIFF: how the target's doors moved over time
            prev = None
            diffs = []
            for ent in rows:              # chronological: oldest first
                cur = set(ent.get("open_ports", []))
                if prev is not None and cur != prev:
                    diffs.append("{} grew {} | lost {}".format(
                        time.strftime("%m-%d", time.localtime(ent.get("ts", 0))),
                        ",".join(sorted(cur - prev)) or "none",
                        ",".join(sorted(prev - cur)) or "none"))
                prev = cur
            if diffs:
                self._nmap_print("   ✎ SWEEP-DIFF (door history):\n", AMBER)
                for dl in diffs[-6:]:
                    self._nmap_print("      {}\n".format(dl), AMBER)
        self._nmap_print("═" * 62 + "\n", CYAN)
        self._nmap_status_set(
            "dossier for {} — {} sweep(s), verdict {}".format(
                ip, len(rows), verdict), CYAN)

    def _nmap_friendly_fire_check(self, ip):
        """3.5.38.2 FRIENDLY-FIRE GUARD: consult the registry before the
        scouts fly. Whitelisted targets get a heads-up banner, never a
        silent scan; gray/black/bounced get flagged as sanctioned intel.
        Returns True when the sweep should proceed."""
        try:
            buckets = {b: ip in self.ipm.data.get(b, [])
                       for b in ("whitelist", "graylist", "blacklist", "bounced")}
        except Exception:
            return True   # registry unreadable: don't block the operator
        if buckets.get("whitelist"):
            self._nmap_print("⚑ SANCTIONED TARGET — {} is whitelisted. "
                             "Sweeping a friend: intel only, treat findings "
                             "gently.\n".format(ip), AMBER)
        elif buckets.get("blacklist") or buckets.get("bounced"):
            self._nmap_print("⚑ HOSTILE REGISTRY — {} is {}/{}. Sweep with "
                             "prejudice; log everything.\n".format(
                                 ip, "blacklisted" if buckets.get("blacklist")
                                 else "bounced", ip), AMBER)
        elif buckets.get("graylist"):
            self._nmap_print("⚑ WATCHED — {} is graylisted. Quiet sweep, "
                             "loud notes.\n".format(ip), AMBER)
        return True

    def _nmap_stranger_auto_sweep(self, ip):
        """3.5.38.2 STRANGER RESPONSE: when the NEIGHBOR sensor flags an
        unknown LAN device, the scouts can answer on their own. Respect
        for in-flight sweeps; respects the injection guard + friendly-fire
        check; full drift+annals treatment of the result."""
        if not getattr(self, "_nmap_auto_sweep_enabled", False):
            return
        tgt = (ip or "").strip()
        if not tgt or tgt.startswith("-"):
            return
        if not re.match(r"^[A-Za-z0-9._:/-]+$", tgt):
            return
        if self._nmap_proc is not None and self._nmap_proc.poll() is None:
            # scouts busy: queue the stranger for the next free slot
            self._nmap_auto_queue.append(tgt)
            self._nmap_print("👁 auto-sweep: scouts busy — {} queued.\n"
                             .format(tgt), GRAY)
            return
        self._switch_tab("nmap")
        self._nmap_print("👁 STRANGER RESPONSE: unknown LAN device {} — "
                         "scouts dispatching.\n".format(tgt), AMBER)
        self._nmap_friendly_fire_check(tgt)
        self._nmap_fire(target=tgt, profile="swift")

    def _nmap_refused_fallback(self, out_file):
        """Operator declined the root seal (or pkexec failed): retarget the
        same sweep as an unprivileged -sT pass so the scouts still fly."""
        tgt = self.nmap_target.get().strip()
        prof = self.nmap_profile.get()
        # 3.5.38.1 FALLBACK GOVERNOR: one fallback per target per session —
        # a refusal re-fires once, never endlessly.
        if getattr(self, "_nmap_fb_last", None) == tgt:
            self._nmap_print("# fallback already tried for {} — standing "
                             "down to avoid a loop. Aim manually.\n".format(tgt),
                             RED)
            self._nmap_status_set(
                "fallback already used for {} — manual aim required.".format(tgt),
                RED)
            return
        self._nmap_fb_last = tgt
        self._nmap_print("# root seal refused — falling back to unprivileged "
                         "sweep (-sT).\n", AMBER)
        self._nmap_status_set(
            "root seal refused — unprivileged fallback sweep on {}...".format(tgt),
            AMBER)
        # ANNALS: the refusal itself is intel — record it before re-flying
        self._nmap_persist({
            "ts": time.time(), "target": tgt, "profile": prof,
            "outcome": "declined root seal — fell back to unprivileged -sT",
            "file": out_file, "hosts_alive": 0, "open_ports": [],
            "elapsed": 0.0})
        if prof == "ping sweep":
            # -sn never needed root; simply re-fly as-is unsealed
            self._nmap_fire(target=tgt, profile="ping sweep", unsealed=True)
        else:
            self._nmap_fire(target=tgt, profile="port sweep", unsealed=True)

    def _nmap_recall(self):
        """⟲ PAST SWEEPS: replay the scout annals into the console —
        every target, what answered, and where the artifact sleeps."""
        data = self._nmap_load_history()
        if not data:
            self._nmap_print("\n⟲ annals empty — no sweeps flown yet.\n",
                             GRAY)
            self._nmap_status_set("annals empty.", GRAY)
            return
        self._nmap_print("\n" + "─" * 62 + "\n", CYAN)
        self._nmap_print("⟲ SCOUT ANNALS — last {} sweeps\n".format(len(data)),
                         CYAN)
        for i, ent in enumerate(reversed(data), 1):
            when = time.strftime("%m-%d %H:%M", time.localtime(ent.get("ts", 0)))
            tgt = ent.get("target", "?")
            prof = ent.get("profile", "?")
            outcome = ent.get("outcome", "?")
            alive = ent.get("hosts_alive", "?")
            ports = ", ".join(ent.get("open_ports", [])[:8]) or "none"
            mark = "✓" if outcome == "complete" else "⊘"
            self._nmap_print("{} {:<18} {:<10} {:<14} alive:{} ports: {}\n"
                             .format(mark, tgt, prof, when, alive, ports))
        self._nmap_print("─" * 62 + "\n", CYAN)
        self._nmap_status_set(
            "{} sweeps on record — artifacts in ~/pentools/scans/nmap_wraith/"
            .format(len(data)), CYAN)

    def _nmap_print(self, text, color=None):
        t = getattr(self, "nmap_text", None)
        if t is None:
            return
        t.config(state=tk.NORMAL)
        t.insert(tk.END, text, color or FG)
        if color:
            try:
                t.tag_configure(color, foreground=color)
            except tk.TclError:
                pass
        t.see(tk.END)
        t.config(state=tk.DISABLED)

    def _nmap_status_set(self, msg, color=None):
        lbl = getattr(self, "nmap_status", None)
        if lbl is not None:
            lbl.config(text=msg, fg=color or FG)
        if color not in (RED, AMBER):
            try:
                self.push_local("INFO", "SYSTEM",
                                "[NMAP] {}".format(msg))
            except Exception:
                pass

    def _nmap_copy(self):
        t = getattr(self, "nmap_text", None)
        if t is None:
            return
        content = t.get("1.0", tk.END).strip()
        if content:
            self.root.clipboard_clear()
            self.root.clipboard_append(content)
            self._nmap_status_set("scan transcript copied to clipboard.", GREEN)

    def _nmap_sweep_suspect(self, ip):
        """Context-menu hook: one click, the suspect gets swept."""
        self._switch_tab("nmap")
        self.nmap_target.delete(0, tk.END)
        self.nmap_target.insert(0, ip)
        self.nmap_profile.set("swift")
        self._nmap_friendly_fire_check(ip)
        self._nmap_fire(target=ip, profile="swift")

    def toggle_arm(self):
        if not self.armed:
            import random as _ar
            # 3.6.11 NO PROMPT AT ARM: the grid announces itself in one
            # short quip - no trailing voice briefing, no scheduled
            # follow-up lines. The operator knows the doctrine by heart.
            self.hub._arm_say = lambda: (
                self.audio.say(_ar.choice([
                    "Grid armed. All sensors online.",
                    "Armed. Ten eyes open, {}. The treeline holds.".format(
                        (getattr(self, "soul", None) or {}).get("operator", "Ghost")),
                    "Grid armed. The decoys are hungry, the forge is lit.",
                    "Armed and watchful, {}. Let them knock.".format(
                        (getattr(self, "soul", None) or {}).get("operator", "Ghost")),
                ]), min_gap=0)
            )
            # geo callback: hostile contacts resolve to spoken coordinates
            self.hub.ui_geo_callback = self._speak_geo_strike
            # vital strip: egress sensor pipes its exit-IP sightings here
            self.hub.ui_exit_callback = lambda ip: setattr(self, "_last_exit_ip", ip)
            self.hub.start()
            self.armed = True
            self.started = time.time()
            self.trip_times.clear()
            self.state = self.STATE_ARMED
            self._repill(self.arm_btn, text="⭘ DISARM")
            self._set_state_visual(GREEN, "ARMED")
            self.push_local("INFO", "SYSTEM",
                            "GRID ARMED — 8 sensors spinning up, baselines forming...")
            # 3.6.1 THE ARM VOW: to arm is to swear. Sun Tzu: battles are
            # won before they are fought — this line is the swearing-in.
            # The UI lends her voice to the hub: the claw may speak
            # through it; the headless core (no UI) simply stays silent.
            try:
                self.hub.say_cb = lambda t: self.audio.say(t, min_gap=0)
            except Exception:
                pass
            self.audio.say(
                "The vow is spoken, {}. Sensors wake. What crosses this wire "
                "will be named, weighed, and remembered. The castle stands.".format(
                    (getattr(self, "soul", None) or {}).get("operator", "Ghost")),
                min_gap=0)
        else:
            self.hub.shutdown()
            self.armed = False
            self.state = self.STATE_ARMED
            self._repill(self.arm_btn, text="⚡ ARM THE GRID")
            self._repill(self.ack_btn, enabled=False)
            self.banner.config(text="")
            self._set_state_visual(GRAY, "DISARMED")
            self.push_local("INFO", "SYSTEM", "Grid disarmed. Sensors winding down.")
            import random as _dr
            self.audio.say(_dr.choice([
                "Grid disarmed.",
                "Standing down, {}. The wire rests. The forest remains yours.".format(
                    (getattr(self, "soul", None) or {}).get("operator", "Ghost")),
                "Disarmed. Sleep well, {}. I will remember everything.".format(
                    (getattr(self, "soul", None) or {}).get("operator", "Ghost")),
                "The lamps are lowered, {}. Call when you need the dark back.".format(
                    (getattr(self, "soul", None) or {}).get("operator", "Ghost")),
            ]), min_gap=0)

    def ack(self):
        self.acked_at = time.time()
        self.trip_times.clear()
        self.curse = 0            # attended wound heals — Ashitaka doctrine
        self._ember_alarming = False   # 3.5.13: re-arm Ember's alarm voice
        self.state = self.STATE_ARMED
        self._repill(self.ack_btn, enabled=False)
        self.banner.config(text="")
        self._set_state_visual(GREEN, "ARMED")
        self.push_local("INFO", "SYSTEM", "Alarm acknowledged. Grid re-armed.")
        import random as _akr
        self.audio.say(_akr.choice([
            "Acknowledged. Grid re-armed.",
            "Acknowledged, {}. The wound is noted and the wire is taut again.".format(
                (getattr(self, "soul", None) or {}).get("operator", "Ghost")),
            "Understood. Curse settled. Back to the watch.",
            "Acknowledged. The forest exhales, {}.".format(
                (getattr(self, "soul", None) or {}).get("operator", "Ghost")),
        ]), min_gap=0)
        # soul: occasional sass on ack
        try:
            self.soul["quip_mod"] -= 1
            if self.soul["quip_mod"] <= 0:
                import random as _r
                self.audio.say(_r.choice([
                    "Acknowledged. Try to keep it boring, {}.".format(self.soul["operator"]),
                    "Acknowledged. They didn't stand a chance, {}.".format(self.soul["operator"]),
                    "Back on watch. Coffee me later, {}.".format(self.soul["operator"]),
                ]), min_gap=0)
                self.soul["quip_mod"] = 3
            with open(self.cfg_path, "w") as f:
                json.dump(self.soul, f)
        except Exception:
            pass

    def cycle_mode(self):
        self.mode = {"AUTO": "ECO", "ECO": "FULL", "FULL": "AUTO"}[self.mode]
        self._repill(self.mode_btn, text="MODE: " + self.mode)
        self.apply_power_mode()
        self.push_local("INFO", "SYSTEM",
                        "Cadence mode -> {} (battery-aware polling)".format(self.mode))

    def apply_power_mode(self):
        if self.mode == "ECO":
            self.hub.scale = 2.5
        elif self.mode == "FULL":
            self.hub.scale = 0.5
        else:
            self.hub.scale = 1.0 if self.power_ac else 2.0
        self.power_lbl.config(
            text="power: {}{} // cadence x{}".format(
                "AC" if self.power_ac else "BATT",
                " ({}%)".format(self.batt_pct) if self.batt_pct is not None else "",
                self.hub.scale))

    def _sug_text(self):
        """3.7.2: pending council suggestions, cheap census for the pill."""
        try:
            cb = os.path.expanduser("~/.config/wraith_wire/casebook.json")
            d = json.load(open(cb))
            n = sum(1 for c in d.get("cases", {}).values()
                    if c.get("council_suggestion") and not c.get("suggestion_decided"))
            return "SUG: {}".format(n)
        except Exception:
            return "SUG: 0"

    def _sug_window(self):
        """3.7.2 TIERED SUGGESTION WINDOW: the pack advises, Ghost
        decides. Every undecided council suggestion gets a row with
        its tier, case, verdict - and Apply / Ignore under the
        operator's paw. Nothing lists by mistake ever again."""
        try:
            cb = os.path.expanduser("~/.config/wraith_wire/casebook.json")
            d = json.load(open(cb))
            pend = [(k, c) for k, c in sorted(d.get("cases", {}).items())
                    if c.get("council_suggestion") and not c.get("suggestion_decided")]
            if not pend:
                self.push_local("INFO", "SYSTEM", "COUNCIL: no pending suggestions - the pack's slate is clean.")
                return
            win = tk.Toplevel(self.root)
            win.title("Council Suggestions - awaiting your paw")
            win.configure(bg=BG, bd=1)
            tk.Label(win, text="THE PACK ADVISES - GHOST DECIDES",
                     font=(MONO, 9, "bold"), fg=ACCENT2, bg=BG).pack(pady=(8, 4))
            frm = tk.Frame(win, bg=BG); frm.pack(fill=tk.BOTH, expand=True)
            for k, c in pend[:10]:
                row = tk.Frame(frm, bg=BG); row.pack(fill=tk.X, padx=8, pady=3)
                sug = str(c.get("council_suggestion", "")).lower()
                tier_col = {"welcome": GREEN, "observe": GRAY,
                            "graylist": YELLOW, "blacklist": RED}.get(sug, GRAY)
                tk.Label(row, text=sug.upper(), font=(MONO, 9, "bold"),
                         fg=tier_col, bg=BG, width=10, anchor="w").pack(side=tk.LEFT)
                src_line = str(c.get("source") or "?")[:34]
                trig = str(c.get("trigger") or c.get("headline") or "")[:44]
                tk.Label(row, text="{} | {}".format(src_line, trig),
                         font=(MONO, 8), fg=FG, bg=BG, anchor="w").pack(side=tk.LEFT, padx=6)
                def _apply(k=k, sug=sug, win=win):
                    self._sug_apply(k, sug)
                    win.destroy()
                def _ignore(k=k, win=win):
                    self._sug_ignore(k)
                    win.destroy()
                tk.Button(row, text="APPLY", font=(MONO, 8, "bold"),
                          fg=BG, bg=tier_col, relief=tk.FLAT,
                          command=_apply).pack(side=tk.RIGHT, padx=2)
                tk.Button(row, text="IGNORE", font=(MONO, 8),
                          fg=FG, bg=GRAY, relief=tk.FLAT,
                          command=_ignore).pack(side=tk.RIGHT, padx=2)
            tk.Label(win, text="apply = stamp disposition | ignore = dismiss, forever",
                     font=(MONO, 8), fg=GRAY, bg=BG).pack(pady=(4, 8))
            win.protocol("WM_DELETE_WINDOW", win.destroy)
        except Exception as e:
            self.push_local("WARN", "SYSTEM", "suggestion window failed: {}".format(e))

    def _sug_apply(self, cid, sug):
        """The paw lands: suggestion becomes disposition, receipted."""
        try:
            cb = os.path.expanduser("~/.config/wraith_wire/casebook.json")
            d = json.load(open(cb))
            entry = d["cases"][cid]
            disp = {"welcome": "welcomed", "observe": "observe",
                    "graylist": "graylisted", "blacklist": "blacklisted"}.get(sug, "observe")
            entry["disposition"] = disp
            entry["verdict_ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            entry["verdict_by"] = "Ghost, by suggestion window"
            entry["suggestion_decided"] = True
            json.dump(d, open(cb, "w"), indent=2)
            self.push_local("INFO", "SYSTEM", "COURT: {} applied by operator paw -> {}".format(cid, disp))
        except Exception as e:
            self.push_local("WARN", "SYSTEM", "apply failed: {}".format(e))

    def _sug_ignore(self, cid):
        """Dismissed with a receipt."""
        try:
            cb = os.path.expanduser("~/.config/wraith_wire/casebook.json")
            d = json.load(open(cb))
            d["cases"][cid]["suggestion_decided"] = True
            json.dump(d, open(cb, "w"), indent=2)
            self.push_local("INFO", "SYSTEM", "COURT: {} dismissed by operator paw.".format(cid))
        except Exception as e:
            self.push_local("WARN", "SYSTEM", "ignore failed: {}".format(e))

    def _wall_text(self):
        """3.7.2: fail2ban wraith-hammer census, cheap enough for a pill."""
        try:
            out = os.popen(
                "sudo -n fail2ban-client status wraith-hammer 2>/dev/null "
                "| grep -oP 'Currently banned:[\\\\s]*[\\\\K]?[0-9]+'").read().strip()
            n = int(out) if out.isdigit() else -1
            if n < 0:
                return "WALL: ARMING"
            return "WALL: {}".format(n)
        except Exception:
            return "WALL: ARMING"

    def _wall_report(self):
        """Click the pill: full jail rundown into the live feed."""
        try:
            out = os.popen(
                "sudo -n fail2ban-client status wraith-hammer 2>/dev/null").read()
            if out.strip():
                self.push_local("INFO", "SYSTEM", "THE WALL: fail2ban wraith-hammer rundown:\n" + out.strip())
            else:
                self.push_local("WARN", "SYSTEM", "THE WALL: jail not answering (needs the fail2ban-client NOPASSWD grant) - bans still enforced.")
        except Exception as e:
            self.push_local("WARN", "SYSTEM", "WALL check failed: {}".format(e))

    def toggle_sound(self):
        self.audio.enabled = not self.audio.enabled
        self._repill(self.sound_btn, text="SND: ON" if self.audio.enabled else "SND: OFF",
                     col=GREEN if self.audio.enabled else GRAY)

    def sync_sensor(self, name):
        self.hub.enabled[name] = self.sensor_vars[name].get()
        # 3.8.4: bare-name toggle carries its own state — bright ink when
        # the sensor lives, faded gray when it sleeps
        try:
            sc = self.sensor_cards.get(name, {})
            chk = sc.get("chk")
            if chk is not None:
                chk.config(fg=FG if self.sensor_vars[name].get() else GRAY)
        except Exception:
            pass

    def set_filter(self, key):
        self.filter = key
        # 3.8.0: chips are organic pills — activation is a repaint; the
        # active chip's body tints toward its own level color
        import wraith_organic as _org
        for k, b in self.chip_buttons.items():
            col = getattr(b, "_chip_state", {}).get("col", FG)
            b._flat = (k != key)
            b._body = _org.mix(b._backdrop, col, 0.55) if k == key else b._body_base
            b._draw()
        self._render_feed()

    # ---------------- event pipeline ----------------
    def push_local(self, level, tag, text):
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        self.events.append((level, time.time(), text))
        self.feed_lines.append((level, "[{}] {}".format(stamp, text)))
        # 3.5.12 DUAL-WRITE: UI-local events (state changes, copy receipts,
        # operator actions) now persist to the file log too. Before, they
        # lived only in the in-memory feed — a reboot erased the story the
        # same moment it happened, and audits grepping the wire file came
        # up empty for events everyone had SEEN happen.
        try:
            with open(LOG_FILE, "a") as f:
                f.write("{} [{}] [{}] {}\n".format(
                    datetime.datetime.now().isoformat(), level, tag, text))
        except Exception:
            pass
        self._trim()
        self._render_feed()
        self.refresh_stats()

    def _trim(self):
        if len(self.feed_lines) > FEED_LIMIT:
            del self.feed_lines[:FEED_LIMIT - FEED_LIMIT // 4]
        # SECURITY PATCH (2.9.5 red-team II): the in-memory event history
        # was unbounded — a busy armed night bled RAM forever. Same doctrine
        # as the feed, gentler ceiling (history feeds the owl's tail).
        if len(self.events) > 4000:
            del self.events[:2000]

    def _line_visible(self, level, line):
        if getattr(self, "_sensor_focus", None):
            focus = self._sensor_focus.upper()
            if "[" + focus + "]" in line or focus in line:
                return True
            return False
        if self.focus_ip:
            return self.focus_ip in line
        return self.filter == "ALL" or self.filter == level

    def _insert_line(self, level, line):
        """Insert one line into the feed; tag any IPs with the clickable 'ip' tag."""
        self.feed.config(state=tk.NORMAL)
        start = self.feed.index("end-1c")
        self.feed.insert(tk.END, line + "\n", level)
        for m in IP_RE.finditer(line):
            a = "{}+{}c".format(start, m.start())
            b = "{}+{}c".format(start, m.end())
            self.feed.tag_add("ip", a, b)
        self.feed.see(tk.END)
        self.feed.config(state=tk.DISABLED)

    def _render_feed(self):
        self.feed.config(state=tk.NORMAL)
        self.feed.delete("1.0", tk.END)
        self.feed.config(state=tk.DISABLED)
        for level, line in self.feed_lines:
            if self._line_visible(level, line):
                self._insert_line(level, line)

    def _drain(self):
        try:
            while True:
                level, tag, text = self.q.get_nowait()
                self.feed_lines.append((level, text))
                self.events.append((level, time.time(), text))
                self._trim()
                if self._line_visible(level, text):
                    self._insert_line(level, text)
                if level == "TRIP":
                    self._register_trip(text)
                    # 2.9.2 FULL RELAY: collusion detected -> Ember announces
                    # aloud -> the fox relays to Moro -> Moro answers Ember.
                    # The conspiracy is now a three-voice conversation.
                    if "COLLUSION SIGNAL" in text and hasattr(self, "_ember_say"):
                        # 2.9.5 PATCH: the relay now runs on its own daemon —
                        # piper generation (seconds) must never stall the feed
                        # drain mid-storm. Same choreography, async legs.
                        def _collusion_relay(self=self, text=text):
                            try:
                                parts = text.split("COLLUSION SIGNAL:", 1)[1]
                                who, other = parts.split(" quoted gold salted for ")
                                other = other.split(" — ")[0]
                                self._ember_say(
                                    "Ghost, priority flag. {}{} is sharing stolen "
                                    "gold with {}. I have drawn the thread on the "
                                    "map and flagged both for the owl.".format(
                                        who.strip(),
                                        self._ember_geo_suffix(who.strip()),
                                        other.strip()))
                                # fox informs Moro; she answers Ember, not the fox
                                wolf = os.path.expanduser(
                                    "~/.local/bin/wolf_triage.py")
                                if os.path.exists(wolf):
                                    self.audio.say(
                                        "Moro — alliance confirmed by arithmetic. "
                                        "Take the scent; Ember has the details.",
                                        min_gap=0)
                                    subprocess.Popen(
                                        ["setsid", "python3", wolf,
                                         "--about-ember"],
                                        stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL,
                                        start_new_session=True)
                            except Exception:
                                pass
                        threading.Thread(target=_collusion_relay,
                                         daemon=True,
                                         name="collusion-relay").start()
                elif level == "WARN" and self.audio.enabled and self.tones_on:
                    self.audio.play(self.audio.warn)
                    if not self.sensor_muted.get(tag.lower(), False):
                        self.audio.say("Warning. " + text, min_gap=5)
                elif level == "INFO" and self.audio.enabled and self.armed \
                        and "Baseline" not in text and "baseline" not in text.lower() \
                        and "sentinel armed" not in text.lower():
                    if not self.sensor_muted.get(tag.lower(), False):
                        # kodama chirp: soft woodblock knock — the forest notices
                        self.audio.play(self.audio.kodama) if self.tones_on else None
                        self.audio.say(text, min_gap=4)
                self._prog_events += 1
                self._prog_done += 1
                self.refresh_stats()
                self._update_exit_label(tag, text)
        except queue.Empty:
            pass
        self.root.after(150, self._drain)

    def _update_exit_label(self, tag, text):
        if tag == "EGRESS" and "baseline" in text.lower():
            try:
                self.exit_lbl.config(text="exit: " + text.split(":", 1)[1].strip())
            except IndexError:
                pass

    # ---------------- soul: name, quips, night mode ----------------
    def _greeting(self):
        op = (getattr(self, "soul", None) or {}).get("operator", "Ghost")
        import random as _gr
        hour = datetime.datetime.now().hour
        if 0 <= hour < 6:
            return _gr.choice([
                "Nightfall, on watch. Whisper mode. Sleep, {} - I have the dark.".format(op),
                "The dark is mine tonight, {}. Nightfall, standing watch in silence.".format(op),
                "Nightfall takes the night shift, {}. Whisper mode engaged.".format(op),
            ])
        return _gr.choice([
            "Nightfall, on watch. The den is quiet, {}.".format(op),
            "Watch post taken, {}. Nightfall holds the wire.".format(op),
            "Nightfall online. All quiet along the treeline, {}.".format(op),
            "The glass is mine, {}. Nightfall, standing watch.".format(op),
        ])

    def _night_volume_check(self):
        """Midnight whisper: dip to 35% between 00:00 and 06:00, restore after."""
        try:
            hour = datetime.datetime.now().hour
            if 0 <= hour < 6:
                subprocess.Popen(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "0.35"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass

    def _night_volume_check_repeat(self):
        self._night_volume_check()
        self.root.after(1800000, self._night_volume_check_repeat)  # every 30 min

    def _schedule_debrief(self):
        """Speak a daily debrief at/after 12:00 once per day."""
        try:
            now = datetime.datetime.now()
            target = now.replace(hour=12, minute=0, second=0)
            if now >= target:
                key = now.strftime("%Y-%m-%d")
                last = self.soul.get("last_debrief", "")
                if last != key and self.armed:
                    self._do_debrief()
                    self.soul["last_debrief"] = key
                    with open(self.cfg_path, "w") as f:
                        json.dump(self.soul, f)
                self.root.after(3600000, self._schedule_debrief)
            else:
                self.root.after(int((target - now).total_seconds() * 1000) + 5000,
                                self._schedule_debrief)
        except Exception:
            self.root.after(3600000, self._schedule_debrief)

    def _do_debrief(self):
        """Count yesterday's events from her own log and speak the summary."""
        try:
            since = time.time() - 86400
            trips = warns = infos = 0
            with open(LOG_FILE) as f:
                for line in f:
                    if line.strip() and "[" + datetime.datetime.fromtimestamp(
                            os.path.getmtime(LOG_FILE)).strftime("%Y-%m-%d") not in line:
                        pass
                    ts = line.split(" ")[0][:10]
                    try:
                        if datetime.datetime.fromisoformat(ts).timestamp() < since:
                            continue
                    except ValueError:
                        continue
                    if "[TRIP]" in line:
                        trips += 1
                    elif "[WARN]" in line:
                        warns += 1
                    elif "[INFO]" in line:
                        infos += 1
            op = self.soul.get("operator", "Ghost")
            if trips == 0 and warns == 0:
                text = "Daily debrief, {}. The last twenty four hours were silent. The forest kept its peace.".format(op)
            else:
                text = "Daily debrief, {}. Last twenty four hours: {} tripwires, {} warnings, {} routine events.".format(
                    op, trips, warns, infos)
                if trips > 5:
                    text += " The iron smelled blood today, {}.".format(op)
            self.audio.say(text, min_gap=0)
        except Exception:
            pass

    # ---------------- per-sensor options menu ----------------
    def _sensor_menu(self, event, name):
        var = self.sensor_vars[name]
        menu = tk.Menu(self.root, tearoff=0, bg=PANEL, fg=FG,
                       activebackground=EDGE, activeforeground=FG,
                       font=(MONO, 9), bd=0)
        menu.add_command(label="{} {}".format(
            "Disable" if var.get() else "Enable", name.upper()),
            command=lambda: (var.set(not var.get()), self.sync_sensor(name)))
        menu.add_separator()
        menu.add_radiobutton(label="Voice: narrated",
                             value=0, variable=None)  # placeholder removed below
        menu.delete("end")
        # voice mute for this sensor
        if not hasattr(self, "sensor_muted"):
            self.sensor_muted = {}
        muted = self.sensor_muted.get(name, False)
        menu.add_checkbutton(label="Mute voice for {}".format(name.upper()),
                             command=lambda n=name: self._toggle_sensor_mute(n))
        menu.add_separator()
        menu.add_command(label="Focus feed: only {} events".format(name.upper()),
                         command=lambda: self._focus_sensor(name))
        menu.add_command(label="Copy last note",
                         command=lambda n=name: self.root.clipboard_clear() or
                         self.root.clipboard_append(
                             self.sensor_cards[n]["note"].cget("text")))
        self._active_menu = menu
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
            self._active_menu = None

    def _toggle_sensor_mute(self, name):
        if not hasattr(self, "sensor_muted"):
            self.sensor_muted = {}
        self.sensor_muted[name] = not self.sensor_muted.get(name, False)
        state = "muted" if self.sensor_muted[name] else "unmuted"
        self.push_local("INFO", "SYSTEM",
                        "{} voice {}".format(name.upper(), state))

    def _focus_sensor(self, name):
        """Focus the feed on this sensor's tag via its last-known note pattern."""
        self.focus_ip = None
        self.filter = "ALL"
        self._sensor_focus = name
        self.push_local("INFO", "SYSTEM",
                        "Feed focused on {} events.".format(name.upper()))
        # 3.8.0: chips are organic pills — sensor-focus dims them flat
        for k, b in self.chip_buttons.items():
            b._flat = True
            b._draw()

    # ---------------- expandable sensor drawers ----------------
    SENSOR_DOCS = {
        "decoy":    [("wall", "3.7.1 THE WALL: a host tripping 5+ decoys within 5 minutes is fail2ban-banned for 1 hour. The trip spool under /var/log/wraith feeds the wraith-hammer jail; every ban is receipted and reversible (unbanip)"),
                     ("count", "hits on bait ports 1337 / 4444 / 8080 / 31337 — armed means all bait sockets are bound and listening for scanners"),
                     ("alert", "TRIP = a remote host touched a bait port; WARN = local process poked it")],
        "watchdog": [("count", "new listening sockets since baseline — the #1 malware tell"),
                     ("status", "'N sockets' = total ports under watch right now")],
        "neighbor": [("count", "unknown MACs that appeared on the LAN since arming"),
                     ("status", "'N seen' = devices in the current ARP table")],
        "session":  [("count", "new interactive logins detected since arming"),
                     ("status", "'N active' = users logged in right now")],
        "usb":      [("count", "peripherals attached since baseline — rubber-ducky early warning"),
                     ("status", "'N attached' = USB devices currently enumerated")],
        "persist":  [("count", "changes to ssh keys, shell rc, cron, or user systemd — backdoor tell"),
                     ("status", "'clean' = fingerprints unchanged since arm"),
                     ("auditd", "3.7.1 KERNEL TATTLE: auditd watches ssh keys + shell rc at kernel speed — a privileged touch WARNs within one poll tick, not 30s. 'auditd eyes on' = the kernel layer is breathing")],
        "route":    [("count", "tunnel / killswitch / default-route events"),
                     ("status", "'vpn:X ks:X' = tunnel and killswitch presence flags")],
        "egress":   [("count", "public exit IP changes detected — leak / hijack indicator"),
                     ("status", "shows the current exit IP; compare to your VPN endpoint")],
        "forge":    [("pcap", "3.7.1 PACKET SNAPPER: every forge or mirror contact fires a 25-second dumpcap scoped to that host — the full packet exchange lands in the evidence vault beside the transcript (activates once the wireshark group is picked up at relogin)"),
                     ("count", "attacker commands logged at the tatara honeypot (port 2222) — log-only, nothing executes"),
                     ("status", "fake SSH-ish shell; every command an attacker types is recorded to the evidence vault")],
    }

    def _build_sensor_drawer(self, name, card, cardbg):
        """Detail drawer beneath each sensor header; click header to expand."""
        # 3.7.0 PARENT FIX: the drawer used to live INSIDE the round
        # card body - a fixed-height canvas that clips anything beyond
        # 62px, so even a successful pack showed NOTHING. New home:
        # the wrap column beneath the card, which grows to fit.
        wrap = self.sensor_cards[name]["wrap"]
        drawer = tk.Frame(wrap, bg=cardbg)
        card.drawer = drawer
        card.expanded = False
        card.card_canvas_holder = name
        hdr = self.sensor_cards[name]["note"]  # note label doubles as click hint
        # build selectable rows
        rows = {}
        for stat_key, stat_desc in self.SENSOR_DOCS.get(name, []):
            srow = tk.Frame(drawer, bg=cardbg, cursor="hand2")
            srow.pack(fill=tk.X, padx=(24, 8), pady=1)
            kl = tk.Label(srow, text=stat_key, font=(MONO, 9, "bold"),
                          fg=ACCENT2, bg=cardbg, width=9, anchor="w")
            kl.pack(side=tk.LEFT)
            # 3.7.0 READABLE DOCTRINE: the description is the POINT of
            # the drawer - pale gray ink at 8pt with a 190px wrap died
            # invisibly on the real display. Full-brightness ink,
            # readable size, wrap that fits the panel.
            dl = tk.Label(srow, text=stat_desc, font=(MONO, 9),
                          fg=FG, bg=cardbg, anchor="w",
                          wraplength=330, justify=tk.LEFT)
            dl.pack(side=tk.LEFT, fill=tk.X)
            def sel(e, r=srow, k=stat_key, nm=name, desc=stat_desc, bg=cardbg):
                for rr in rows.values():
                    rr.config(bg=bg)
                r.config(bg=EDGE)
                self.push_local("INFO", "SYSTEM",
                                "{} // {}: {}".format(nm.upper(), k, desc))
            for w in (srow, kl, dl):
                w.bind("<Button-1>", sel)
            rows[stat_key] = srow
        # 3.7.0 BIND REWIRE: the old local 'toggle' closure climbed
        # widget ancestry for an attribute nothing set - dead on
        # arrival, silently. Header clicks now route through the ONE
        # live path: _do_expand with its build-time references.
        note_w = self.sensor_cards[name]["note"]
        cnt_w = self.sensor_cards[name]["cnt"]
        chk_w = self.sensor_cards[name]["row_ref"] if "row_ref" in self.sensor_cards[name] else None
        note_w.bind("<Button-1>", lambda e, n=name: self._do_expand(n))
        cnt_w.bind("<Button-1>", lambda e, n=name: self._do_expand(n))
        note_w.config(cursor="hand2")
        cnt_w.config(cursor="hand2")
        self.sensor_cards[name]["drawer"] = drawer
        self.sensor_cards[name]["drawer_rows"] = rows
        # find the card canvas via note widget ancestry on first expand
        def first_expand_fix(e=None, n=name):
            w = note_w
            while w is not None:
                try:
                    if hasattr(w, "drawer"):
                        self._card_map = getattr(self, "_card_map", {})
                        self._card_map[n] = w
                        w.expanded = False
                        w.drawer = self.sensor_cards[n]["drawer"]
                        toggle(None, n)
                        return
                except Exception:
                    pass
                w = getattr(w, "master", None)
        self.sensor_cards[name]["expand"] = lambda e=None, n=name: self._do_expand(n)

    def _do_expand(self, name):
        """3.7.0 DRAWER FIX: the old version climbed widget ancestry
        hunting a 'drawer' attribute nothing ever set - the drawer
        could NEVER open. New law: references stored at build time;
        expand = pack after the card, collapse = pack_forget."""
        sc = self.sensor_cards.get(name, {})
        drawer = sc.get("drawer")
        wrap = sc.get("wrap")
        if drawer is None or wrap is None:
            return
        if sc.get("drawer_open"):
            drawer.pack_forget()
            sc["drawer_open"] = False
        else:
            # packs in the wrap column, beneath the card canvas - the
            # card body keeps its silhouette, the drawer grows freely.
            drawer.pack(fill=tk.X, padx=14, pady=(0, 4), after=sc.get("card_canv"))
            sc["drawer_open"] = True

    def toggle_ears(self):
        """True toggle: open ears if closed, close them if open."""
        flag_dir = os.path.expanduser("~/.config/wraith_wire")
        resume = os.path.join(flag_dir, "resume_ears")
        suspend = os.path.join(flag_dir, "suspend_ears")
        running = subprocess.run(["pgrep", "-f", "wraith_listener.py"],
                                 capture_output=True).returncode == 0
        # state: ears open iff resume flag exists OR listener mid-cycle;
        # we track open state via the app's own mirror
        if not running:
            self.push_local("WARN", "SYSTEM",
                            "Listener not running — start wraith_listener.py first.")
            self._draw_pill_button(self.ears_btn, "👂 EARS: DEAD", RED, ghost=True)
            return
        currently_open = getattr(self, "_ears_open", True)
        if currently_open:
            # CLOSE: write suspend flag; listener stops listening after current cycle
            with open(suspend, "w") as f:
                f.write("1")
            self._ears_open = False
            self._draw_pill_button(self.ears_btn, "👂 EARS: CLOSED", GRAY, ghost=True)
            self.push_local("INFO", "SYSTEM",
                            "Ears closed manually. Voice command offline until reopened.")
        else:
            # OPEN: resume flag reopens ears
            with open(resume, "w") as f:
                f.write("1")
            self._ears_open = True
            self._draw_pill_button(self.ears_btn, "👂 EARS: OPEN", ACCENT, ghost=True)
            self.push_local("INFO", "SYSTEM",
                            "Ears reopened. Nightfall is listening (one-shot).")

    # ================= 2.9 EMBER MODE: the spoken case worker ==============
    # "Nightfall, what do we know about the Osaka visitor?" — the operator
    # asks aloud; the fox queries every ledger she owns and speaks the
    # dossier. No cloud, no spinners with glasses: just the ledgers, the
    # voice, and the truth.
    # 2.9.1 EMBER PERSONIFIED: her own voice (Alba, en_GB Scottish female,
    # diphthong-surgery veteran), her own intro pool, and ADVANCED
    # COOPERATION: she announces alliances, summons the wolf on LODCARDS,
    # wakes the owl on request, files briefings to the casebook, and
    # briefs the operator on returning to the console.

    EMBER_VOICE = os.path.expanduser("~/piper/voices/en_GB-alba-medium.onnx")
    _EMBER_INTROS = [
        "Already pulled the file, Ghost.",
        "On it — give me two seconds. Done.",
        "You're going to like this one.",
        "Cross-referencing now... okay.",
        "Three databases, one question. My favorite kind of Tuesday.",
        "Hmm. The ledgers and I had a chat while you were asking.",
        "Careful what you wish for, Ghost — the wire has opinions.",
        "One moment. Filing and fibbing are different skills.",
    ]

    def _ember_say(self, text, min_gap=0):
        """Alba speaks — her own model, the fox's audio chain, one flock lock.
        Falls back to the fox voice if Alba's model is missing (a muted
        Ember is worse than a substitute-voiced Ember)."""
        try:
            import random as _gr
            import tempfile as _tf
            model = self.EMBER_VOICE
            if not (os.path.exists(model) and os.path.exists(model)):
                self.audio.say(text, min_gap=min_gap)
                return
            # 3.5.14 TMPDIR SCOPE FIX: tmpdir belongs to the audio stage
            # (self.audio.tmpdir), not the UI. The old self.tmpdir raised
            # AttributeError every single call — swallowed by the except,
            # demoting Ember to fox-voice camouflage. She was never mute
            # by choice; she was muted by a scope bug. Now she owns her voice.
            wav = os.path.join(self.audio.tmpdir, "ember_{}.wav".format(int(time.time() * 1000)))
            r = subprocess.run(
                [self.audio.piper_bin, "-m", model, "-f", wav,
                 "--length_scale", "1.05"],
                input=text.encode(), stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=30)
            if os.path.exists(wav) and os.path.getsize(wav) > 200:
                self.audio.play(wav)
                threading.Timer(20, lambda p=wav: (
                    os.unlink(p) if os.path.exists(p) else None)).start()
            else:
                self.audio.say(text, min_gap=min_gap)
        except Exception:
            try:
                self.audio.say(text, min_gap=min_gap)
            except Exception:
                pass

    def _ember_intro(self):
        import random as _gi
        return _gi.choice(self._EMBER_INTROS)

    def _ember_geo_suffix(self, ip):
        """2.9.3 spoken geography: follow every IP Ember reads with its
        location — ', located in <city>, <country>' — read from the local
        geopin ledger (instant, offline-safe). Honest when unmapped."""
        try:
            with open(os.path.expanduser("~/.config/wraith_wire/geopins.json")) as f:
                geo = json.load(f)
            for c in reversed(geo.get("contacts", [])):
                if c.get("ip") == ip and (c.get("city") or c.get("country")):
                    return ", located in {}, {}".format(
                        c.get("city", "unknown"), c.get("country", "unknown"))
        except Exception:
            pass
        return ", located in an unmapped location"

    def _ember_convene(self):
        """2.9.4 SEAMLESS COUNCIL: one verb convenes the entire den —
        the wolf triages in seconds, the professor deliberates in minutes,
        and Ember returns UNPROMPTED with the spoken synthesis the moment
        he seals his briefing. Single-flight guarded: one council per 10
        minutes; stampedes get a polite refusal, not a wolf queue."""
        now = time.time()
        if now < getattr(self, "_council_until", 0):
            self._ember_say("The council is already in session, Ghost. "
                           "The professor has not sealed his briefing yet.")
            return
        self._council_until = now + 600
        self._ember_say("Convening the council, Ghost. Calling Moro for the "
                        "fast grade and waking the professor for the deep "
                        "read. I will bring you the synthesis when he seals it.")
        try:
            self.emit("INFO", "COUNCIL",
                      "Council convened by voice — wolf grading, owl "
                      "deliberating, Ember standing by to synthesize.")
        except Exception:
            pass
        try:
            wolf = os.path.expanduser("~/.local/bin/wolf_triage.py")
            if os.path.exists(wolf):
                subprocess.Popen(["setsid", "python3", wolf],
                                 stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL,
                                 start_new_session=True)
        except Exception:
            pass
        owl_proc = None
        try:
            owl_proc = subprocess.Popen(
                ["setsid", "python3", self.OWL_SCRIPT],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)
        except Exception:
            pass
        if owl_proc is None:
            self._ember_say("The professor would not wake, Ghost. The wolf "
                            "grade stands alone on this one.")
            return

        def _synthesize(_n=[0]):
            _n[0] += 1
            if owl_proc.poll() is not None:
                try:
                    with open(os.path.expanduser(
                            "~/.config/wraith_wire/casebook.json")) as f:
                        cb = json.load(f)
                    cases = list(cb.get("cases", {}).items())
                    if cases:
                        cid, c = cases[-1]
                        self._ember_say(
                            "Council synthesis, Ghost. Case {}: graded {}. "
                            "Wolf says: {}. The owl counsels: {}. Moro holds "
                            "the trail. Filed, cross-referenced, and spoken.".format(
                                cid, c.get("severity", "unknown"),
                                # 3.5.23 FULL STATEMENTS: no more mid-sentence
                                # amputations — flatten newlines, speak it all.
                                (c.get("wolf") or "not yet").replace("\n", " "),
                                (c.get("owl") or "no verdict sealed").replace("\n", " ")))
                        try:
                            self.emit("INFO", "COUNCIL",
                                      "Council synthesis delivered — owl "
                                      "sealed, wolf on trail.")
                        except Exception:
                            pass
                        return
                except Exception:
                    pass
                self._ember_say("The owl sealed his briefing, Ghost, but the "
                                "casebook holds no fresh verdict. Filed what I could.")
                return
            if _n[0] > 50:   # ~8 minutes of patience, then honest surrender
                self._ember_say("The professor is still reading, Ghost. "
                                "You know how he is. I will file it when he lands.")
                return
            self.root.after(10000, _synthesize)
        self.root.after(10000, _synthesize)

    def _ember_answer(self, query):
        """Answer a free-text spoken question from the den's own ledgers.
        Doctrine: local files only, never fabricate, say 'no records' when
        the ledger is empty. Speak through the standard say() (voice lock,
        throttle, piper chain)."""
        q = (query or "").lower()
        if not q:
            self._ember_say("Ember mode online. Ask me about the case files.")
            return

        def _say_fragments(frags):
            self._ember_say(" ".join(frags))

        osa = any(w in q for w in ("osaka", "visitor", "intruder", "attacker",
                                   "guest", "who touched", "who's been"))

        # ---- 1. LOOM: appetite profiles ----
        loom = {}
        try:
            with open(os.path.expanduser("~/.config/wraith_wire/loom.json")) as f:
                loom = json.load(f)
        except Exception:
            loom = {}
        visitors = loom.get("visitors", {})
        frags = []
        if visitors:
            if osa or "craves" in q or "appetite" in q or "wants" in q:
                for ip, v in sorted(visitors.items(),
                                     key=lambda kv: -kv[1].get("visits", 0))[:3]:
                    app = ", ".join("{} ({})".format(c, n) for c, n in
                                     sorted(v.get("appetite", {}).items(),
                                            key=lambda kv: -kv[1])[:2]) or "unknown"
                    frags.append("{}{} — {} visits, craves {}. ".format(
                        ip, self._ember_geo_suffix(ip),
                        v.get("visits", 0), app))
        # ---- 2. CONSPIRACY: salt-proven alliances ----
        edges = []
        try:
            with open(os.path.expanduser("~/.config/wraith_wire/conspiracy.json")) as f:
                edges = json.load(f)
        except Exception:
            edges = []
        if edges:
            alli = "; ".join("{} allied with {}{}".format(
                a, b, self._ember_geo_suffix(b)) for a, b in edges[:3])
            frags.append("Confirmed alliances: {}. ".format(alli))
        # ---- 3. CASEBOOK: wolf/owl verdicts ----
        try:
            with open(os.path.expanduser("~/.config/wraith_wire/casebook.json")) as f:
                cb = json.load(f)
            cases = list(cb.get("cases", {}).items())
            if cases:
                cid, c = cases[-1]
                frags.append("Latest case {}: source {}{}. Wolf says {}. Owl says {}. ".format(
                    cid, c.get("source"), self._ember_geo_suffix(c.get("source") or ""),
                    (c.get("wolf") or "not yet").replace("\n", " "),
                    (c.get("owl") or "not yet").replace("\n", " ")))
        except Exception:
            pass
        # ---- 4. GEOPINS: where they came from ----
        geo = []
        try:
            with open(os.path.expanduser("~/.config/wraith_wire/geopins.json")) as f:
                geo = json.load(f).get("contacts", [])
        except Exception:
            pass
        if geo:
            last = geo[-1]
            frags.append("Most recent contact: {} from {}, {}. ".format(
                last.get("ip"), last.get("city"), last.get("country")))
        # ---- 5. CADENCE: known hands ----
        try:
            with open(os.path.expanduser("~/.config/wraith_wire/cadence.json")) as f:
                cad = json.load(f)
            hands = cad.get("hands", {})
            if hands:
                frags.append("{} sets of hands on file. ".format(len(hands)))
        except Exception:
            pass
        # ---- 6. CHRONO: foresight scores ----
        for ip, v in visitors.items():
            h, m = v.get("pred_hits", 0), v.get("pred_misses", 0)
            if h + m >= 3 and h >= 3 * m:
                frags.append("{}{} is readable: foresight {} of {}. ".format(
                    ip, self._ember_geo_suffix(ip), h, h + m))
                break

        # ---- ADVANCED COOPERATION VERBS ----
        # owl wake: "ember wake the owl" / "brief the owl" / "consult"
        if any(w in q for w in ("wake the owl", "brief the owl",
                                 "consult the owl", "wake him up",
                                 "get the owl", "summon the owl")):
            self._ember_say("Waking the professor now, Ghost. "
                             "He is slow, but he is thorough.")
            try:
                subprocess.Popen(
                    ["setsid", "python3", self.OWL_SCRIPT],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True)
            except Exception:
                pass
            return
        # wolf call: "call the wolf" / "set moro on it" / "wolf please"
        if any(w in q for w in ("call the wolf", "set moro", "wolf on it",
                                 "summon moro", "get the wolf",
                                 "wake the wolf")):
            self._ember_say("Calling Moro. She runs faster than I type.")
            try:
                wolf = os.path.expanduser("~/.local/bin/wolf_triage.py")
                if os.path.exists(wolf):
                    subprocess.Popen(["setsid", "python3", wolf],
                                     stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL,
                                     start_new_session=True)
            except Exception:
                pass
            return
        # ---- 2.9.4 THE COUNCIL VERB: "convene the council" — one spoken
        # phrase runs the whole den and Ember returns with the synthesis
        if any(w in q for w in ("convene the council", "convene", "call the council",
                                 "brief everyone", "full briefing", "committee",
                                 "council mode", "assemble the den")):
            self._ember_convene()
            return
        # verdict readback: "what's the verdict" — the freshest sealed ruling
        if any(w in q for w in ("what's the verdict", "what is the verdict",
                                 "the verdict", "verdict please",
                                 "what did the owl say", "what did the owl say about it")):
            try:
                with open(os.path.expanduser(
                        "~/.config/wraith_wire/casebook.json")) as f:
                    cb = json.load(f)
                cases = list(cb.get("cases", {}).items())
                if cases:
                    cid, c = cases[-1]
                    self._ember_say(
                        "Latest verdict, Ghost. Case {}: graded {}. Wolf: {}. "
                        "Owl: {}.".format(
                            cid, c.get("severity", "unknown"),
                            (c.get("wolf") or "not yet").replace("\n", " "),
                            (c.get("owl") or "not yet").replace("\n", " ")))
                else:
                    self._ember_say("The book is empty, Ghost. Quiet nights "
                                    "are findings too.")
            except Exception:
                self._ember_say("The casebook would not open, Ghost.")
            return
        # ---- 3.5 SALES DOSSIER: "what gold did we sell" — Ember reads
        # the weave ledger aloud: how many sales, to whom, what goods.
        if any(w in q for w in ("what gold", "what did we sell",
                                 "gold sold", "sales", "weave ledger")):
            try:
                with open(os.path.expanduser("~/.config/wraith_wire/loom.json")) as f:
                    wv = (json.load(f).get("weaves") or [])[-3:]
                nw = len(json.load(open(os.path.expanduser(
                    "~/.config/wraith_wire/loom.json"))).get("weaves") or [])
                if wv:
                    frags = ["{}. ".format(
                        w["at"] + " — " + w["ip"] + " bought " + w["goods"])
                        for w in reversed(wv)]
                    self._ember_say(self._ember_intro() +
                        " The loom has sold {} pieces of gold, Ghost. "
                        "Most recently: ".format(nw) + " ".join(frags)[:-1] +
                        ". Every sale carries a salt.")
                else:
                    self._ember_say(self._ember_intro() +
                        " The loom has sold no gold yet, Ghost. The shelves "
                        "are stocked but nobody's bought.")
            except Exception:
                self._ember_say(self._ember_intro() +
                    " The weave ledger is sealed, Ghost.")
            return

        # ---- 3.4 REPAIR KIT: the den's own physician. "doctor" walks the
        # den and speaks the diagnosis; "heal the den" lets the surgeon
        # work and reports what remains. What needs the operator's hands
        # is said honestly — the doctor never pretends.
        if any(w in q for w in ("doctor", "health check", "how's the den",
                                 "check the den")):
            try:
                import subprocess as _sp, sys as _sy
                rp = os.path.expanduser("~/.local/bin/wraith_repair.py")
                r = _sp.run([_sy.executable or "python3", rp, "--check"],
                            capture_output=True, text=True, timeout=30)
                out = r.stdout.strip().splitlines()
                joined = " ".join(out).lower()
                if r.returncode == 0 and "healthy" in joined and "[" not in joined:
                    self._ember_say(self._ember_intro() +
                        " The doctor walked the den, Ghost. Every wound "
                        "checked — the den is healthy.")
                else:
                    wounds = [l.strip() for l in out
                              if l.strip().startswith("[")]
                    self._ember_say(self._ember_intro() +
                        " The doctor found {} wounds, Ghost. ".format(len(wounds))
                        + ". ".join(wounds[:4]) + ". Say heal the den and the "
                        "surgeon goes to work.")
            except Exception:
                self._ember_say(self._ember_intro() +
                    " The doctor could not be summoned, Ghost.")
            return
        if any(w in q for w in ("heal the den", "fix the den", "repair the den")):
            try:
                import subprocess as _sp, sys as _sy
                rp = os.path.expanduser("~/.local/bin/wraith_repair.py")
                r = _sp.run([_sy.executable or "python3", rp, "--fix"],
                            capture_output=True, text=True, timeout=60)
                out = r.stdout.strip().splitlines()
                fixed = [l.strip().replace("FIXED: ", "")
                         for l in out if "FIXED:" in l]
                remains = [l.strip() for l in out if "REMAINS" in l]
                hands = [l.strip().replace("OPERATOR'S HANDS REQUIRED: ", "")
                         for l in out if "HANDS REQUIRED" in l]
                frag = self._ember_intro() + " The surgeon went to work, Ghost."
                if fixed:
                    frag += " {} repairs: {}.".format(len(fixed),
                        "; ".join(fixed[:3]))
                if remains:
                    frag += " {} wounds remain unhealed.".format(len(remains))
                if hands:
                    frag += " These wounds need YOUR hands: {}.".format(hands[0])
                if not fixed and not remains:
                    frag += " Nothing needed healing — the den was already whole."
                self._ember_say(frag)
            except Exception:
                self._ember_say(self._ember_intro() +
                    " The surgeon could not be summoned, Ghost.")
            return

        # ---- 3.2 SCENARIO DEBRIEF: "debrief the curtain" / "what happened
        # at the forge" — Ember tells the story of the last Curtain Fall
        # aloud from the newest sealed transcript, complete with the
        # visitor's dossier. Theater deserves a narrator.
        if any(w in q for w in ("debrief the curtain", "what happened at the forge",
                                 "curtain debrief", "tell me the curtain story")):
            told = False
            try:
                import glob as _gl
                ev = sorted(_gl.glob(os.path.expanduser(
                    "~/pentools/evidence/forge_*")), key=os.path.getmtime)
                if ev:
                    t = open(ev[-1]).read()
                    if "CURTAIN" in t:
                        lines = t.splitlines()
                        src_ip = next((l.split("source: ")[1] for l in lines
                                       if "source:" in l), "unknown")
                        n_cmd = sum(1 for l in lines if "[CMD]" in l)
                        got_gold = sum(1 for l in lines if "INTENT" in l
                                       and ("gold" in l or "Loom" in l))
                        cred_line = next((l for l in lines if "login:" in l and "INPUT" in l),
                                         "")
                        user = (cred_line.split("'")[1][:24] if "'" in cred_line
                                else "a stranger")
                        loomv = {}
                        try:
                            with self.hub.LOOM_LOCK:
                                dv = self.hub._loom_store()
                            loomv = dv["visitors"].get(src_ip, {})
                        except Exception:
                            pass
                        crave = ""
                        app = loomv.get("appetite") or {}
                        if app:
                            top = sorted(app.items(), key=lambda kv: -kv[1])[0]
                            crave = " They craved {}.".format(top[0])
                        self._ember_say(self._ember_intro() +
                            " Debrief, Ghost. The curtain fell on {} tonight. "
                            "They logged in as {} and ran {} commands before the "
                            "stage went dark. The forge sold them {} pieces of "
                            "gold first, and every keystroke is sealed in the "
                            "vault.{} They left believing the system died. "
                            "It did not.".format(
                                src_ip, user, n_cmd, got_gold, crave))
                        told = True
            except Exception:
                pass
            if not told:
                self._ember_say(self._ember_intro() +
                    " No curtain has fallen yet in my records, Ghost. "
                    "The stage has never needed one.")
            return

        # ---- 3.0 OMEN VERB: "what's the forecast" — Ember speaks the
        # threat outlook: revisit ETAs, cravings, storm-cadence read
        if any(w in q for w in ("forecast", "what's the forecast", "omen",
                                 "outlook", "threat picture", "who's coming back")):
            try:
                fc = self.hub._omen_forecast()
            except Exception:
                fc = []
            try:
                storms = self.hub._omen_storm_read()
            except Exception:
                storms = 0
            if fc:
                frags = []
                for e in fc[:3]:
                    frags.append("{} is on a {} cadence, {} visits, craves {}. ".format(
                        e["ip"], e["cadence_txt"], e["visits"], e["craves"]))
                if storms >= 3:
                    frags.append("Storm watch: {} flood rejections — a scanner "
                                 "has been hammering the doors. ".format(storms))
                frags.append("That is the forecast, Ghost.")
                self._ember_say(self._ember_intro() + " " + "".join(frags))
            else:
                self._ember_say("No repeating visitors on file, Ghost. The "
                                "forecast is clear skies and quiet wire.")
            return

        # ---- 2.9.2 WOLF RELAY: "tell the wolf" / "report to moro" — Ember
        # reads the dossier aloud, then Moro reacts to HER, voice to voice
        if any(w in q for w in ("tell the wolf", "report to moro", "wolf reaction",
                                 "what does the wolf say", "ask moro",
                                 "pass it to the wolf")):
            dossier = " ".join(frags) if frags else \
                "The ledgers are clean tonight, Ghost."
            self._ember_say(dossier)
            try:
                wolf = os.path.expanduser("~/.local/bin/wolf_triage.py")
                if os.path.exists(wolf):
                    import random as _gwr
                    subprocess.Popen(
                        ["setsid", "python3", wolf, "--about-ember"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        start_new_session=True)
            except Exception:
                pass
            return
        # casebook filing: "file it" / "log the case" / "open a case"
        if any(w in q for w in ("file it", "log the case", "open a case",
                                 "make a note", "note it")):
            self._ember_say("Filed to the casebook, Ghost. "
                             "Three minds, one record.")
            try:
                import oracle_common as _bkw
                _bkw.new_case("operator", "ember voice memo", "LOW")
            except Exception:
                pass
            return

        if frags:
            self._ember_say(self._ember_intro() + " " + " ".join(frags))
        else:
            self._ember_say("No records on the wire yet. The ledgers are clean. "
                             "Quiet nights are findings too, Ghost.")

    def _execute_voice_command(self, cmd):
        """Execute a command dispatched by the offline voice listener."""
        try:
            if isinstance(cmd, str) and cmd.startswith("banter:"):
                # 3.9.0 THE WATERING HOLE: detached oracle banter echoes
                # through the FULL pipeline — emit() gives feed + log +
                # receipts, unlike push_local (display-only, which is
                # why the dry-fire probe vanished without a trace).
                # Banter is chatter, not threat: INFO level, name in text.
                try:
                    _, who, text = cmd.split(":", 2)
                except ValueError:
                    who, text = "?", ""
                who_map = {"fox": "FOX", "wolf": "WOLF", "owl": "OWL"}
                # 3.5.38.3 DEDUPE: push_local dual-writes to feed AND file
                # log since 3.5.12 — the hand-rolled receipt below was a
                # relic from the push_local display-only era and wrote every
                # banter line TWICE to the wire log. One line, one record.
                # Prefix stripped too: tag comes from push_local's BANTER
                # tag, not baked into the text (kills the [[BANTER] [BANTER]]
                # doubling in the feed).
                line = "{}: {}".format(who_map.get(who, who.upper()), text)
                self.push_local("INFO", "BANTER", line)
                return
            if cmd == "arm":
                if not self.armed:
                    self.toggle_arm()  # speaks "Grid armed..." via its own path
                else:
                    self.audio.say("The grid is already armed.", min_gap=0)
            elif cmd == "disarm":
                if self.armed:
                    self.toggle_arm()  # speaks "Grid disarmed." via its own path
                else:
                    self.audio.say("The grid is already disarmed.", min_gap=0)
            elif cmd == "drift":
                self._nmap_drift_toggle()
            elif cmd == "autosweep":
                self._nmap_auto_toggle()
            elif cmd.startswith("sweep "):
                tgt = cmd.split(" ", 1)[1].strip()[:45]
                self._nmap_sweep_suspect(tgt)
            elif cmd == "brief":
                self._nmap_export_brief()
            elif cmd == "dossier":
                self._nmap_dossier(self.nmap_target.get().strip())
            elif cmd == "ack":
                if self.armed:
                    self.ack()
            elif cmd == "silence":
                self.audio.enabled = False
                try:
                    self._repill(self.sound_btn, text="SND: OFF")
                except Exception:
                    pass
                self.push_local("WARN", "SYSTEM",
                                "Voice silenced by voice. Restore with the SND button.")
            elif cmd == "ghost_protocol":
                # full ghost mode: window vanishes, voice silent, watch continues
                self.ghost_mode = True
                prev_enabled = self.audio.enabled
                self._ghost_prev_snd = prev_enabled
                self.audio.enabled = False
                try:
                    self._draw_pill_button(self.sound_btn, "SND: GHOST", GRAY, ghost=True)
                except Exception:
                    pass
                self.push_local("WARN", "SYSTEM",
                                "GHOST PROTOCOL — going ghost. Window withdrawing, "
                                "voice silent, sensors remain on watch. "
                                "Say 'Nightfall rise' to recall me.")
                self.root.withdraw()
            elif cmd == "rise":
                if getattr(self, "ghost_mode", False):
                    self.ghost_mode = False
                    self.audio.enabled = getattr(self, "_ghost_prev_snd", True)
                    try:
                        self._draw_pill_button(self.sound_btn,
                                               "SND: ON" if self.audio.enabled else "SND: OFF",
                                               GREEN if self.audio.enabled else GRAY,
                                               ghost=True)
                    except Exception:
                        pass
                    self.root.deiconify()
                    self.push_local("INFO", "SYSTEM",
                                    "Nightfall rises. Back on the glass. Ears open.")
                    import random as _rr
                    self.audio.say(_rr.choice([
                        "I have returned.",
                        "Nightfall rises. The glass is mine again, {}.".format(
                            (getattr(self, "soul", None) or {}).get("operator", "Ghost")),
                        "Back on watch. While I was away, the wire never blinked.",
                        "I am here, {}. The shadows kept my seat warm.".format(
                            (getattr(self, "soul", None) or {}).get("operator", "Ghost")),
                    ]), min_gap=0)
                    # recall restores everything: reopen ears for the next order
                    flag = os.path.expanduser("~/.config/wraith_wire/resume_ears")
                    self.root.after(1200, lambda: open(flag, "w").write("1"))
                else:
                    import random as _nr
                    self.audio.say(_nr.choice([
                        "I was never gone.",
                        "You cannot dismiss the night, {}. Only borrow it.".format(
                            (getattr(self, "soul", None) or {}).get("operator", "Ghost")),
                        "I am the dark's regular, {}. It takes more than a word to send me home.".format(
                            (getattr(self, "soul", None) or {}).get("operator", "Ghost")),
                        "Still here. The forest and I had a chat. You were mentioned.".format(
                            (getattr(self, "soul", None) or {}).get("operator", "Ghost")),
                    ]), min_gap=0)
            elif cmd == "ears_off":
                self.push_local("WARN", "SYSTEM",
                                "Ears closed (one-shot complete). "
                                "Reopen with the EARS button.")
                try:
                    self._draw_pill_button(self.ears_btn, "👂 EARS: CLOSED", GRAY, ghost=True)
                except Exception:
                    pass
                self._ears_open = False
                # GHOST-MODE GUARDRAIL: the EARS button is unreachable while the
                # window is withdrawn, so auto-reopen ears to prevent lockout.
                if getattr(self, "ghost_mode", False):
                    flag = os.path.expanduser("~/.config/wraith_wire/resume_ears")
                    self.root.after(1500, lambda: (
                        open(flag, "w").write("1"),
                        self.push_local("INFO", "SYSTEM",
                                         "Ghost mode: ears auto-reopened (no UI to click).")))
            elif cmd in ("status", "report"):
                self.audio.say(
                    "Status report. Grid is {}. Threat index {:.0f} out of 100. "
                    "{} trips in the last minute. Exit IP verified.".format(
                        "armed" if self.armed else "disarmed",
                        getattr(self, "threat_score", 0.0),
                        len(getattr(self, "trip_times", []))), min_gap=0)
                self.push_local("INFO", "SYSTEM",
                                "Voice status report delivered.")
        except Exception:
            pass

    def _remark_if_notable(self, name, count):
        """Lumo touch: speak a rare remark when a count hits a notable number."""
        try:
            remarks = self.sensor_cards[name].get("lucky_remarks", {})
            if count in remarks:
                self.audio.say(remarks[count], min_gap=0)
        except Exception:
            pass

    # ---------------- hostile IP geolocation ----------------
    # 3.6.0: resolved fresh at every launch — monthly DB refresh is a file drop
    GEO_DB_CITY = _geo_newest("dbip-city-lite")
    GEO_DB_ASN = _geo_newest("dbip-asn-lite")
    GEO_CACHE = os.path.expanduser("~/.config/wraith_wire/geo/cache.json")

    def _geo_cache_load(self):
        try:
            with open(self.GEO_CACHE) as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _geo_enrich(self, ip):
        """3.5.38.7 GEO-2-LITE: offline enrichment. DB-IP Lite mmdb files
        on disk answer every lookup; the den never phones a geo API.
        Private/loopback/link-local IPs return None without touching the
        DB. Cache-first: one IP, one lookup, forever (geo barely changes).
        Cache is data-not-orders: floats regex-gated, labels string-cleaned."""
        import ipaddress as _ipa
        try:
            addr = _ipa.ip_address(ip)
            if addr.is_private or addr.is_loopback or addr.is_link_local:
                return None
        except ValueError:
            return None
        cache = self._geo_cache_load()
        hit = cache.get(ip)
        if isinstance(hit, dict) and "lat" in hit:
            return hit
        if not os.path.exists(self.GEO_DB_CITY):
            return None
        rec = {"ip": ip, "ts": time.time()}
        try:
            def _mm(path, *keys):
                out = subprocess.run(
                    ["mmdblookup", "--file", path, "--ip", ip] + list(keys),
                    capture_output=True, text=True, timeout=10)
                if out.returncode != 0 or not out.stdout:
                    return None
                # mmdblookup emits bare scalars: '41.573700 <double>',
                # '"Chicago" <utf8_string>'. Grab the scalar, ignore the tag.
                for ln in out.stdout.splitlines():
                    ln = ln.strip()
                    m = re.match(r'^(?:"([^"]*)"|(\S+))\s*<'
                                 r'(utf8_string|double|uint32|uint16)>$', ln)
                    if m:
                        return m.group(1) if m.group(1) is not None else m.group(2)
                return None
            lat_raw = _mm(self.GEO_DB_CITY, "location", "latitude")
            lon_raw = _mm(self.GEO_DB_CITY, "location", "longitude")
            # sanitizer: coordinates must be real floats in worldly range
            try:
                lat = float(lat_raw)
                lon = float(lon_raw)
            except (TypeError, ValueError):
                return None
            if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
                return None
            rec.update({
                "lat": lat, "lon": lon,
                "city": (_mm(self.GEO_DB_CITY, "city", "names", "en") or "?")[:48],
                "country": (_mm(self.GEO_DB_CITY, "country", "names", "en") or "?")[:48],
                "region": (_mm(self.GEO_DB_CITY, "country", "iso_code") or "?")[:4],
                "asn": (_mm(self.GEO_DB_ASN, "autonomous_system_organization") or "?")[:64],
            })
        except Exception:
            return None
        try:
            cache[ip] = rec
            if len(cache) > 2000:
                keep = sorted(cache.items(), key=lambda kv: kv[1].get("ts", 0))[-1000:]
                cache = dict(keep)
            tmp = self.GEO_CACHE + ".tmp"
            with open(tmp, "w") as f:
                json.dump(cache, f, indent=1)
            os.replace(tmp, self.GEO_CACHE)
        except Exception:
            pass
        return rec

    def _geolocate(self, ip):
        """3.5.38.7: OFFLINE-FIRST geolocation. The DB-IP Lite database on
        disk answers; the old plaintext-HTTP ip-api call is retired (the
        2.9.5 trade no longer needs to be made — no third party learns who
        knocks). Missing DB or unmapped IP returns None, honestly."""
        rec = self._geo_enrich(ip)
        if rec is None:
            return None
        try:
            self._geo_pin_contact(rec.get("ip", ip), rec.get("city", "?"),
                                  rec.get("region", "?"), rec.get("country", "?"),
                                  rec.get("lat"), rec.get("lon"), "local-db")
        except Exception:
            pass
        return {"status": "success", "country": rec.get("country"),
                "regionName": rec.get("region"), "city": rec.get("city"),
                "lat": rec.get("lat"), "lon": rec.get("lon"),
                "isp": rec.get("asn")}

    def _speak_geo_strike(self, ip, port):
        """Announce a hostile contact with their approximate coordinates.
        3.5.38.12 EVENT FUSION: the FORGE TRIP already tells the operator
        who knocked — this narrator no longer re-narrates every contact.
        Per-IP 60s cooldown; the geo voice only re-speaks when it has
        something NEW to add (coordinates arrived, tier changed). One
        knock, one story; the narrator adds chapters, not echoes.
        3.5.38.12 TIER PROOF: the spoken line now names the registry tier
        (gray/hostile/unknown) — the graylist finally gets live contact
        proof in the feed instead of existing only in unit tests."""
        try:
            now = time.time()
            cls = self.hub.classify_ip(ip) if hasattr(self, "hub") else "unknown"
            last = getattr(self, "_geo_spoke", {}).get(ip, (0.0, ""))
            if now - last[0] < 60 and last[1] == cls:
                return   # fuse: forge already told this chapter
            if not hasattr(self, "_geo_spoke"):
                self._geo_spoke = {}
            self._geo_spoke[ip] = (now, cls)
        except Exception:
            cls = "unknown"
        geo = self._geolocate(ip)
        if geo:
            coord_text = "{}, {}, {}. Latitude {:.2f}, longitude {:.2f}. Provider: {}.".format(
                geo.get("city", "unknown"), geo.get("regionName", ""),
                geo.get("country", ""), geo.get("lat", 0.0), geo.get("lon", 0.0),
                geo.get("isp", "unknown"))
            self.push_local("TRIP", "GEO",
                            "HOSTILE {} [tier: {}] origin -> {}, {} ({:.4f}, {:.4f}) via {}".format(
                                ip, cls, geo.get("city", "?"), geo.get("country", "?"),
                                geo.get("lat", 0.0), geo.get("lon", 0.0),
                                geo.get("isp", "?")))
            import random as _r
            # 3.5.16 PAWPRINTS: the traced branch counts too.
            _ord = self._pawprint_ordinal(ip)
            self.audio.say(_r.choice([
                _ord + ". Hostile contact traced to " + coord_text,
                _ord + ". Uninvited guest detected, from " + coord_text + " The porch light is on.",
                _ord + ". Signal origin resolved. " + coord_text + " They have been formally noticed.",
                _ord + ". I see them. " + coord_text + " And I never forget a face.",
                # 3.5.37 tri-myth variants — same skeleton, deeper lore
                _ord + ". Contact traced. " + coord_text +
                " The patient ones are remembered, Ghost — and so is this one.",
                _ord + ". They come wearing a borrowed silhouette. " + coord_text +
                " The castle moves on the hour; they cannot say the same.",
                _ord + ". Kodama marked the tree. " + coord_text +
                " The forest counts every touch.",
            ]), min_gap=0)
        else:
            self.push_local("TRIP", "GEO",
                            "HOSTILE {} [tier: {}] origin -> local network / unresolvable".format(
                                ip, cls))
            # 3.5.16 PAWPRINTS: per-IP ordinal + a tail that lands clean.
            _ord = self._pawprint_ordinal(ip)
            import random as _r2
            self.audio.say(_r2.choice([
                "{} hostile contact from this address. Either way, they have left pawprints behind.".format(_ord),
                "{} contact from an unseen corner of the woods. No trace survives the Night Walkers' seal — but the pawprints do.".format(_ord),
                "{} contact from this address. The Lake holds what sinks into it; the ledger holds everything else.".format(_ord),
            ]), min_gap=0)
        try:
            self.hub.claw_consider(ip, "geo")
        except Exception:
            pass

    def _pawprint_ordinal(self, ip):
        """3.5.16: counts hostile contacts per source IP and returns the
        spoken ordinal — First, Second, Third... The den numbers every
        pawprint so the operator hears escalation even when the voice
        stays calm."""
        try:
            counts = getattr(self, "_pawprints", None)
            if counts is None:
                counts = {}
                self._pawprints = counts
            counts[ip] = counts.get(ip, 0) + 1
            n = counts[ip]
            _words = {1: "First", 2: "Second", 3: "Third", 4: "Fourth",
                      5: "Fifth", 6: "Sixth", 7: "Seventh", 8: "Eighth",
                      9: "Ninth", 10: "Tenth"}
            if n <= 10:
                return _words[n]
            return "Contact number {}".format(n)
        except Exception:
            return "First"

    def _register_trip(self, text=""):
        now = time.time()
        self.trip_times.append(now)
        self.curse = min(10, self.curse + 1)   # Cursed Arm: the mark spreads
        # SUMMON THE WOLF: on every TRIP, the middle oracle stirs — she
        # triages within seconds while the owl deliberates for minutes.
        # Detached + throttled: one summons per 3 minutes max, so a raid
        # storm doesn't stampede Moro into a queue of wolves.
        try:
            _now = time.time()
            if not hasattr(self, "_last_wolf_summons") or _now - getattr(self, "_last_wolf_summons") > 180:
                self._last_wolf_summons = _now
                wolf = os.path.expanduser("~/.local/bin/wolf_triage.py")
                if os.path.exists(wolf):
                    subprocess.Popen(["setsid", "python3", wolf],
                                     stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL,
                                     start_new_session=True)
        except Exception:
            pass
        # FOX REACTS TO THE WOLF (banter, once per summons window): the fox
        # gives a spoken nod while Moro starts her run — cross-reaction live.
        try:
            if time.time() - getattr(self, "_last_fox_on_wolf", 0) > 180:
                self._last_fox_on_wolf = time.time()
                wolf = os.path.expanduser("~/.local/bin/wolf_triage.py")
                if os.path.exists(wolf):
                    import random as _fwr
                    subprocess.Popen(
                        ["setsid", "python3", wolf, "--about-fox"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        start_new_session=True)
                    self.audio.say(_fwr.choice([
                        "Moro, take the scent. The wire is yours to run.",
                        "The wolf stirs. Good. My nose was getting lonely.",
                        "Wolf on the trail, {}. Two hunters, one quarry.".format(
                            (getattr(self, "soul", None) or {}).get("operator", "Ghost")),
                        "Run, Moro. I will hold the doors.",
                        # TASKING GRADE — operational cooperation: the fox
                        # hands her the assignment, not just a cheer
                        "Moro, tasking for you: grade the threat, mark the trail. I will pass your case to the owl.",
                        "Wolf assignment, {}. Run the scent, open the case. The professor takes it from there.".format(
                            (getattr(self, "soul", None) or {}).get("operator", "Ghost")),
                        "Your case, Moro: how bad, how fast, and do we wake the owl?",
                    ]), min_gap=0)
        except Exception:
            pass
        while self.trip_times and now - self.trip_times[0] > TRIP_WINDOW:
            self.trip_times.popleft()
        if self.state != self.STATE_ALARM:
            self.state = self.STATE_ALERT
            self.push_local("WARN", "SYSTEM",
                             "STATE CHANGE: ARMED -> ALERT ({} trips in {}s window)".format(
                                 len(self.trip_times), TRIP_WINDOW))
            self._set_state_visual(YELLOW, "ALERT")
            self.ack_btn.config(state=tk.NORMAL)
            try:
                self._repill(self.ack_btn, enabled=True)
            except Exception:
                pass
            if self.audio.enabled and self.tones_on:
                self.audio.play(self.audio.trip)
                # 3.5.15 SAME-SOURCE DOCTRINE: full announcement on a NEW
                # source, terse follow-up on repeats. An attacker hammering
                # one address should hear the forest acknowledge him once
                # and then just... keep being watched. New address = the
                # hunt gets announced again.
                import random as _r
                import re as _re2
                _ip_m = _re2.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", text)
                _src = _ip_m.group(0) if _ip_m else "unknown"
                if _src == getattr(self, "_last_announced_src", None):
                    self.audio.say(_r.choice([
                        "Same source. Still watched.",
                        "Same address. The wire remembers.",
                        "Same visitor. Eyes stay on him.",
                    ]) , min_gap=0)
                else:
                    self._last_announced_src = _src
                    self.audio.say(_r.choice([
                        "Tripwire crossed. Something touched the wire.",
                        "Contact. Investigating now.",
                        "The grid felt that one. Tripline activated.",
                        "Intrusion signature detected.",
                    ]) + " " + text, min_gap=0)
        if len(self.trip_times) >= TRIP_THRESHOLD:
            _was_alarm = (self.state == self.STATE_ALARM)
            self.state = self.STATE_ALARM
            if not _was_alarm:
                self.push_local("WARN", "SYSTEM",
                                "STATE CHANGE: ALERT -> ALARM ({} trips >= threshold {})".format(
                                    len(self.trip_times), TRIP_THRESHOLD))
            self._set_state_visual(RED, "⟢⟢ ALARM ⟣⟣")
            # 3.5.13 EMBER'S ALARM: the second voice now speaks at the
            # highest state — ALERT is the fox solo, ALARM is a duet.
            # Async leg (own daemon thread) so piper generation can never
            # stall the feed drain mid-storm; same doctrine as the
            # collusion relay. She speaks ONCE per ALARM engagement,
            # throttled by the existing siren's 12s min_gap spirit:
            # once per escalation, not once per trip.
            if not getattr(self, "_ember_alarming", False):
                self._ember_alarming = True
                def _ember_alarm(self=self):
                    try:
                        import random as _er
                        if hasattr(self, "_ember_say"):
                            self._ember_say(_er.choice([
                                "Multiple wires cut. This is not a wanderer — it is a raid.",
                                "The pattern is hostile. I am watching the seams.",
                                "They crossed three lines. Whatever they want, they want it badly.",
                                "This is a raid, not a knock. The pack is being woken.",
                            ]))
                    except Exception:
                        pass
                threading.Thread(target=_ember_alarm, daemon=True,
                                  name="ember-alarm").start()
            self.banner.config(text="⚠ MULTIPLE TRIPWIRES CROSSED — HOSTILE PATTERN ⚠")
            self.root.title("‼ WRAITH WIRE — ALARM")

        # 3.5.11 TITLE-STOMP FIX: the old unconditional reset here erased the
        # ALARM title set 2 lines above — red banners flashed for one frame
        # and died. Now the title yields to _title_status() in every state.
        if self.state != self.STATE_ALARM:
            self.root.title("Wraith Wire")
        # UI ADVANCEMENT: title-bar status — the window title itself reports state
        self._title_status()
        # 3.9.0 THE WATERING HOLE: prime the banter whisper clock once
        # at boot (15-min stagger, then randomized 20-45 min cadence)
        self._banter_prime()

    def _title_status(self):
        """Reflect armed state and threat in the window title bar."""
        try:
            threat = int(getattr(self, "threat_score", 0))
            if self.armed:
                self.root.title("Wraith Wire — ARMED [threat:{}]".format(threat))
            else:
                self.root.title("Wraith Wire — DISARMED")
        except Exception:
            pass
        self.root.after(5000, self._title_status)

    def _banter_whisper(self):
        """3.9.0 THE WATERING HOLE — the fox whispers and the pack
        chats. Fires wraith_banter.py detached on a randomized 20-45
        minute clock (presence, not dominance); the script gates itself
        (wolf's patience, stage lock, council live) so the whisper is
        only an invitation, never a shove."""
        import random as _bw
        try:
            bant = os.path.expanduser("~/.local/bin/wraith_banter.py")
            if os.path.exists(bant):
                subprocess.Popen(
                    ["setsid", "python3", bant],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True)
        except Exception:
            pass
        self.root.after(_bw.randint(20, 45) * 60 * 1000, self._banter_whisper)

    def _banter_prime(self):
        """Start the whisper clock (called once at boot, staggered so a
        fresh den doesn't chat in the operator's face immediately)."""
        self.root.after(15 * 60 * 1000, self._banter_whisper)

    def _set_state_visual(self, color, text=None):
        self.lamp.itemconfig(self.lamp_id, fill=color)
        self.state_lbl.config(fg=color)
        if text:
            self.state_lbl.config(text=text)
        self._lamp_color = color

    # ---------------- periodic ticks ----------------
    # ---- 2.4 WIRE-INTEGRITY HUD: the live % complete readout ------------------

    def _cpu_and_rss(self):
        """Sample this process's CPU % + RSS MB from /proc — the unfakeable
        ledger, no psutil dependency."""
        try:
            with open("/proc/self/stat") as f:
                parts = f.read().rsplit(")", 1)[1].split()
            utime, stime = int(parts[11]), int(parts[12])
            cpu_t = (utime + stime) / os.sysconf("SC_CLK_TCK")
            with open("/proc/self/statm") as f:
                rss_pages = int(f.read().split()[1])
            return cpu_t, rss_pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024)
        except Exception:
            return None, None

    def _tick_progress(self):
        """Every second: sample perf once. Every 150ms: repaint the subtitle
        with the LIVE percentage — a continuous readout, not a periodic dump."""
        now = time.time()
        # armored against the 2.4-era drift: init home may lag one tick
        last = getattr(self, "_prog_last", None)
        if last is None:
            self._prog_last = now
            self._prog_events = getattr(self, "_prog_events", 0)
            self._prog_done = getattr(self, "_prog_done", 0)
            self._hud_n = getattr(self, "_hud_n", 0)
            self._hud_cpu_pct = getattr(self, "_hud_cpu_pct", 0.0)
            self._hud_rss = getattr(self, "_hud_rss", 0.0)
            last = now
        if now - last >= 1.0:
            self._prog_last = now
            cpu_t, rss = self._cpu_and_rss()
            if cpu_t is not None:
                wall = now - self.started
                self._hud_cpu_pct = cpu_t / wall * 100.0
                self._hud_rss = rss
            self._hud_n = (self._hud_n + 1) % 4
        # ---- live percentage: what % of the watch is complete -----------------
        # The "job" is the standing 24h vigil. Percentage = uptime/86400.
        try:
            up = now - self.started
            pct = min(100.0, up / 864.0)          # /864 = 86400s/100
            if self.armed:
                act = "ARMED // {} events".format(self._prog_done)
                col = NEONG
            else:
                act = "standby // {} events".format(self._prog_done)
                col = GRAY
            n = getattr(self, "hub", None)
            sens = ""
            if n is not None:
                hot = sum(1 for v in n.enabled.values() if v)
                sens = "// {}/{} sensors".format(hot, len(n.enabled))
            ports = sum(1 for p in (1337, 2222, 5555) if p in DECOY_PORTS
                        or p in (FORGE_PORT, MIRROR_PORT))
            try:
                import subprocess as _sp
                bound = int(_sp.run(["ss", "-tln"], capture_output=True,
                                    text=True, timeout=2).stdout.count(":1337 ")) \
                        + _sp.run(["ss", "-tln"], capture_output=True,
                                  text=True, timeout=2).stdout.count(":2222 ") \
                        + _sp.run(["ss", "-tln"], capture_output=True,
                                  text=True, timeout=2).stdout.count(":5555 ")
            except Exception:
                bound = 0
            hud = "// WIRE {:05.1f}% {} {} // {} ports // cpu {:.0f}% // mem {:.0f}MB".format(
                pct, act, sens, 6 if self.armed else 0,
                self._hud_cpu_pct, self._hud_rss)
            # honest: bound count above is approximate; use armed state for ports
            self.hexcanvas.itemconfig(
                self.sublbl_id,
                text="// WIRE {pct:05.1f}% // {act} {sens} // {ports} ports // cpu {cpu:.0f}% // mem {mem:.0f}MB // tones {tn}".format(
                    pct=pct, act=act, sens=sens,
                    ports="6/6" if self.armed else "cold",
                    cpu=self._hud_cpu_pct, mem=self._hud_rss,
                    tn="ON" if self.tones_on else "OFF"))
            self.hexcanvas.itemconfig(self.sublbl_id, fill=col if self.armed else GRAY)
        except Exception:
            pass
        self.root.after(150, self._tick_progress)

    def _tick_slow(self):
        now = time.time()
        score = 0.0
        for level, ts, _ in self.events[-200:]:
            age = now - ts
            if age < 600:
                weight = {"TRIP": 40, "WARN": 12, "INFO": 2}.get(level, 0)
                score += weight * max(0.0, 1 - age / 600)
        self.threat_score = min(100.0, score)
        pct = self.threat_score / 100.0
        col = GREEN if pct < 0.25 else YELLOW if pct < 0.6 else RED
        self._draw_threat_gauge(pct, col)
        self.threat_canvas.itemconfig(
            self.threat_txt,
            text="{} — {}".format(
                self._odometer_roll(self.threat_canvas, "threat",
                                    getattr(self, "_threat_shown", 0.0), self.threat_score),
                "dormant" if pct < 0.25 else
                "elevated" if pct < 0.6 else "hostile"))
        self._threat_shown = self._odo_state.get("threat", self.threat_score)
        if self.state == self.STATE_ALARM and self.audio.enabled and self.tones_on \
                and now - getattr(self, "_last_siren", 0) > 3:
            self.audio.play(self.audio.siren)
            self.audio.say("Alarm. Multiple tripwires crossed.", min_gap=12)
            self._last_siren = now
        if self.armed:
            up = int(now - self.started)
            self.uptime_lbl.config(text="uptime: {:02d}:{:02d}:{:02d}".format(
                up // 3600, (up % 3600) // 60, up % 60))
        # NIGHTWALKER VIGIL: the god stands between midnight and 4am —
        # prime scanner hours get tightened cadence, announced once per phase
        hr = datetime.datetime.now().hour
        nightwalk = 0 <= hr < 4
        if nightwalk != getattr(self, "_vigil", False):
            self._vigil = nightwalk
            if nightwalk:
                self.hub.scale = min(self.hub.scale, 0.75)   # tighter cadence
                self.push_local("WARN", "SYSTEM",
                                "NIGHTWALKER RISES — vigil mode: sensor cadence tightened until 04:00.")
                self.audio.say("The Nightwalker rises. The god walks until dawn.", min_gap=0)
            else:
                self.apply_power_mode()   # restore doctrine cadence
                self.push_local("INFO", "SYSTEM",
                                "The Nightwalker lays down its head. Cadence restored.")

        # drain hostile-IP geolocation queue (max 2 per tick, non-blocking)
        try:
            cb = getattr(self.hub, "ui_geo_callback", None)
            for _ in range(2):
                ip, port = self.hub.geo_queue.get_nowait()
                if cb:
                    self.root.after(10, lambda i=ip, p=port: cb(i, p))
        except queue.Empty:
            pass
        except Exception:
            pass

        # poll voice-command folder (dispatched by wraith_listener.py)
        # one command per tick — prevents voice lines overlapping each other
        try:
            # EMERGENCY RECALL FLAG: touch ~/.config/wraith_wire/rise to un-ghost
            rise_flag = os.path.expanduser("~/.config/wraith_wire/rise")
            if os.path.exists(rise_flag):
                os.unlink(rise_flag)
                if getattr(self, "ghost_mode", False):
                    self._execute_voice_command("rise")
                else:
                    self.root.deiconify()
            cmd_dir = os.path.expanduser("~/.config/wraith_wire/cmd")
            for fname in sorted(os.listdir(cmd_dir)):
                if not fname.endswith(".cmd"):
                    continue
                with open(os.path.join(cmd_dir, fname)) as f:
                    cmd = f.read().strip()
                os.unlink(os.path.join(cmd_dir, fname))
                # 2.9 EMBER MODE: ember_* files carry a free-text query,
                # not a literal command — intent lives in the filename
                if fname.startswith("ember_") or fname.startswith("garcia_"):
                    try:
                        self._ember_answer(cmd)
                    except Exception:
                        pass
                else:
                    self._execute_voice_command(cmd)
                break  # single command per tick; remainder next tick
        except Exception:
            pass

        self.root.after(1000, self._tick_slow)

    def _tick_battery(self):
        self.power_ac = True
        self.batt_pct = None
        for b in glob.glob("/sys/class/power_supply/BAT*"):
            try:
                with open(b + "/capacity") as f:
                    self.batt_pct = int(f.read().strip())
                with open(b + "/status") as f:
                    self.power_ac = f.read().strip() != "Discharging"
                break
            except (OSError, ValueError):
                continue
        self.apply_power_mode()
        self.root.after(30000, self._tick_battery)

    def _pulse(self):
        if self.state in (self.STATE_ALERT, self.STATE_ALARM) and self.armed:
            phase = int(time.time() * (4 if self.state == self.STATE_ALARM else 2)) % 2
            col = (RED if phase else BG) if self.state == self.STATE_ALARM \
                else (YELLOW if phase else GRAY)
            self.lamp.itemconfig(self.lamp_id, fill=col)
            self.state_lbl.config(fg=col)
        self.root.after(250, self._pulse)

    # ---------------- organic pill buttons ----------------
    def _draw_pill_button(self, canvas, text, col, active=False, ghost=False, enabled=True):
        """Draw a rounded pill button on a canvas; remembers state for redraws."""
        canvas.delete("pill")
        w = int(canvas.cget("width"))
        h = int(canvas.cget("height"))
        r = h // 2
        if enabled:
            body = CARD if not ghost else PANEL
        else:
            body = PANEL
        edge = col if enabled else GRAY
        canvas.create_rectangle(r, 0, w - r, h, fill=body, outline="", tags="pill")
        canvas.create_rectangle(0, r, w, h - r, fill=body, outline="", tags="pill")
        canvas.create_oval(0, 0, 2 * r, h, fill=body, outline="", tags="pill")
        canvas.create_oval(w - 2 * r, 0, w, h, fill=body, outline="", tags="pill")
        # inner edge line, subtly luminous
        canvas.create_line(r, 2, w - r, 2, fill=edge, width=1, tags="pill")
        canvas.create_text(w / 2, h / 2, text=text, font=(MONO, 9, "bold"),
                           fill=edge if enabled else GRAY, tags="pill")
        canvas._pill_state = {"text": text, "col": col, "active": active,
                              "ghost": ghost, "enabled": enabled}

    def _repill(self, canvas, **overrides):
        st = getattr(canvas, "_pill_state", None)
        if st:
            st.update(overrides)
            self._draw_pill_button(canvas, st["text"], st["col"], st["active"],
                                   st["ghost"], st["enabled"])

    # ---------------- organic tabs ----------------
    def _draw_tabs(self, active):
        c = self.tab_canvas
        c.delete("tab")
        self._tab_regions = {}
        specs = [("feed", "LIVE FEED", NEONG), ("reg", "IP REGISTRY", ACCENT),
                 ("owl", "OWL", "#b58fd8"), ("map", "MAP", AMBER),
                 ("nmap", "NMAP", CYAN)]
        x = 14
        for name, label, col in specs:
            w = 8 * len(label) + 30
            is_on = (name == active)
            body = CARD if is_on else PANEL
            edge_col = col if is_on else EDGE
            r = 14
            hh = 28
            c.create_rectangle(x + r, 6, x + w - r, 6 + hh, fill=body, outline="",
                               tags="tab")
            c.create_rectangle(x, 6 + r, x + w, 6 + hh - r, fill=body, outline="",
                               tags="tab")
            for cx, cy in ((x + r, 6 + r), (x + w - r, 6 + r),
                           (x + r, 6 + hh - r), (x + w - r, 6 + hh - r)):
                c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=body,
                              outline="", tags="tab")
            # soft glow line under active tab
            if is_on:
                c.create_line(x + 10, 6 + hh + 3, x + w - 10, 6 + hh + 3,
                              fill=col, width=2, tags="tab")
            c.create_text(x + w / 2, 6 + hh / 2, text=label,
                          font=(MONO, 9, "bold"),
                          fill=col if is_on else GRAY, tags="tab")
            self._tab_regions[name] = (x, x + w)
            x += w + 10
        c.tag_bind("tab", "<Button-1>", self._tab_hit)

    # ---- 2.5 GLOBAL CONTACT MAP — where the wire gets touched ----------------
    #
    # Geography doctrine: canary tamper/read events originate HERE (they are
    # local files) — they pin to HOME with a counter, never a foreign pin.
    # Remote sources (decoy/forge/mirror contacts we could trace) pin at
    # their resolved city. Ledger persists across restarts.

    GEO_LEDGER = os.path.expanduser("~/.config/wraith_wire/geopins.json")
    GEO_LOCK = threading.Lock()

    # coarse equirectangular dot-matrix continents: (lon_range, lat_range)
    # _WORLD_DOTS retired in 2.7 — the cardboard continents served loyally
    # through v1.x–2.6; Natural Earth now draws the world. Rest easy, boxes.

    # ---- 2.7 REAL WORLD GEOMETRY: Natural Earth 110m land (public domain)
    # ---- 1-degree land mask, RLE+zlib+b64, decoded once into _LAND bytes.
    _NE_LAND_B64 = (
        "eNptl1lvXGcZx9/nrHNmxmN7HG9Z7axtmtqJna1JGq+1HceQmJi0hTYthCCxOFUplVhCWdoU"
        "p7gtKS0VUnpFJL5BlxtAYrkoNwguuOATsH6F4ff8z2mJELLOnPM++/687oTO//xloWmdMBYi"
        "s9Bv3WGY015+k3DAolBw6g+5ZaHL4jBpe0QX20BI7P6Q2S/gqYVx2xlqUCc2D+1PwKchFV0M"
        "zOCNwjEbAbcKfAN4Esx6eLJQtyJM2Ch0DruI/Jt813jn0EXQR6I5YpeBj4SGvYgckw7Huz0Z"
        "T4pNB+wTfG8LQzaIPdfADQhnNhz22Qr0jnsBXAEukW0u/yM57tceO897KIwI5zRdnJ+QnKLy"
        "yX1z/oJvg2fUlkXndh+2OrR7gJ+Q/JbsLPl6ZEtvRd8U3vUek5zShi47jL/78DMHH4ct1go7"
        "wJmN4/de2XEZ/BD6u8G3qhgn6PGnjh0uZ5sdBL9NMpznCjJqktNEX4Y9Od+O8xhnyO5B5qEw"
        "gL4IeF1wC+vQryjGCXCviDo5H0d+rPMwz3X5l8mHC8S2ydPGjy2cM+i2g/8KT46MVcWgIXiE"
        "rC7iUdhW9LnONGxKTk22nVNNJYpfDbsa1oeMkrYB7lX4I3QtwBfJtwJ8C/yE8O/g0znVkteW"
        "11Mv+CPYF4c7sqM7LEGTUS8Z9jah26jqoSCvvbyPgq9RDzH4LvA3kVMQ15ryVQ8Pyn735RHw"
        "uWL/Tdnteb+PpweabmzyHJ2SvbHikofnrS2asvba4X5ou+2kasNUf6neX0dHRs4jfD9E7Jwm"
        "5h1XeXc5ue0GvyOM4W/bjgOvV3Lz8JziNoqsUfooCoP4EsvPunrQ5TwPTWqzivs4zyA59pp1"
        "/pcVK6/vJeSXuKiqnVsVLqKmD/M9oPMksuIK1+JZlh+zitmk8rGp2n9cNj6k+CX6NjsaXhPd"
        "k+F4VVeem9vK75OS8xAxNNFOQBsLflpnpzlFf5X95nn+tOQ+EabsDL1i9GBZtw3itmZXw0np"
        "mtJ8ayHXc3lZNej6z0pOoR6LkNck7zF8GefP0kdngdU0z+r4mSHzk8hI0Oe4BvFNxJ9oltTA"
        "r9iXmXcz0HutlLMhld0RfRWHefVJA9wV0RWq30x5iRX7hDiW8yLGnsieIu6z0PULP4DMadW6"
        "19DT5HJOveMyPMbOP1PNr1i1+DlyulDN4obekfARsUuV/9Q+Tw0vyIYuZumabHd/roYHgPdS"
        "l2uysezVyL7ELF4MffTNZcVjnfm7yHxx2U3BIntGekaBb4Uvl09JeFS9/6z8GwG3A5prdkPn"
        "XuXSZSyGg8C7gS0J53n1GlzATlMuF+3bsqWF7zExGJPtCfF9QX406cmy3qaJXwRdTo18T3qa"
        "2k0zxD+CxzQ7ztj3xVe3S4K3lI8688Fz9yLx/xTfPq99V7kvNxV3Uy1OCdev2WnkwPv6ZfBt"
        "bDhDnUXwNfAv1Y6I7HXk5ZIf2Wnthz5ktfC9Rb687gvNe/ftOPgE3m7N3abq+zZ4n9+tav9N"
        "oMP3T49qsin73sK3pXBCcWkr912K4Y+gWaQvvKa3IKeJzmYlc069WmivtqHzOn2D82w4pZk2"
        "fA/8Tb7n1JeJbccWh7v8tzjPEs8RwbzOcmx3eyLV30l4PMfD0PVVO6qr6u03VY/Jxz3jvo1J"
        "Ryb6Nue0qv071U4o92OdmTUDTVztYFO9Nqv3T9XfbWimmO2lrl74BysdPxOsD11T3HUi8Q9U"
        "ub0DfBx/dgF3f1pVv77DbnxAO+0QMy/WPeIusEOalweZaZFy1cCXu/TAw/TIhGyONDfusjcf"
        "DnuZhyUsJ04/px9OAzte+ZFqH5u9HXYC363dkSn35X3q7bBL8/CU9kShenxD/KPQx9r7UTUH"
        "bgN3mcfgOaN5VeIa8j2xTfbTBPrPVvezuIpNohib7mkbzIMj2D2tved+FtT5mO4LM/D0aPc7"
        "fa3KX2TfrfBz8AxXPeZ3kxv08mHiMq/cFuL7FrF02PmP70ulDbF0xYrnTdmwzS5Utg0oxpF9"
        "g5g7/Dqwl8J95GQrc9q0SzaZV5PY7bNnVXPc7FXycbSCXQTmNbkJbJIY+Pxbkf5c+3OT2Dm/"
        "9+wy/eWw18iHwxJ4lzUvUmZ06f86s831Z8DOUXdezyPAnyGPR5mTNcGH7MecjzHTC85L0L9+"
        "z/kR8uR98x3sOaF7eEoMdyvGN9B7ErpcO30v9g2T737N4ll8eAXZZzWrYs4H7BYzaQo7vB/m"
        "OW/AO835InH66Hu1gs8wRy7x/UPkzeHXWtjP98A93/3Y1uS+vg/6PmZywx4lp34v8fMiuXxM"
        "+Szvu7e0l2P89V1W1o3P7Q30/AY5g9oHPfY7ZAwpRr36HtZ3yz6s6mg7vOvo+qfeTfsXsHX0"
        "/En3+bJWroP/I+dBnmepwT8DK78L+xvvrwH7OzHy9z/geU7/AT2l36eB3YL+L+SzE67y65u/"
        "Ex6HvhOuCVr+fhGqTvh/f2vI7IQvCO9Uv9eciNGTMRcS3Su6+b4jm5rU7jT9GttXyX2dnfaK"
        "ZkFKnPzutZP8rtoPNAsy8paoByN6JA2PUQO54OVMOU8dXqV//C71PrkvZ0pb97S69naKvgfD"
        "B9RSXfmIxG/o3U9/vgvfKvPvPeSt8L/Fr21/uMR8+y116/efC9w9UyLyB+ag760l7gQ1evJX"
        "1PMydnr/1MjtL9HxGfLxIbKuwPdXZHVsXlPQu2kLpwV07+LUsf/+/dv+A8AKANM="
    )
    _LAND = None   # bytearray(360*180), row-major, decoded lazily

    @classmethod
    def _land_mask(cls):
        """Decode the Natural Earth land mask once per process."""
        if cls._LAND is None:
            import base64 as _b64, zlib as _zl
            rle = _zl.decompress(_b64.b64decode(cls._NE_LAND_B64))
            arr = bytearray(360 * 180)
            pos = idx = 0
            while pos < len(rle):
                cnt, val = rle[pos], rle[pos + 1]
                if val:
                    for k in range(idx, idx + cnt):
                        arr[k] = 1
                idx += cnt
                pos += 2
            cls._LAND = arr
        return cls._LAND

    @staticmethod
    def _is_land(lat, lon):
        """True if the 1-degree cell containing (lat, lon) is land."""
        if TripwireUI._LAND is None:
            TripwireUI._land_mask()
        row = int((90.0 - lat) // 1.0)
        col = int((lon + 180.0) // 1.0)
        if 0 <= row < 180 and 0 <= col < 360:
            return TripwireUI._LAND[row * 360 + col] == 1
        return False

    def _geo_load(self):
        try:
            with open(self.GEO_LEDGER) as f:
                return json.load(f)
        except Exception:
            return {"contacts": [], "home_hits": 0}



    def _geo_save(self, d):
        tmp = self.GEO_LEDGER + ".tmp"
        with open(tmp, "w") as f:
            json.dump(d, f, indent=2)
        os.replace(tmp, self.GEO_LEDGER)

    def _geo_pin_contact(self, ip, city, region, country, lat, lon, tag):
        """Record a traced remote contact. Called from the geo worker."""
        with self.GEO_LOCK:
            d = self._geo_load()
            d["contacts"] = (d.get("contacts") or [])[-200:] + [{
                "ip": ip, "city": city, "region": region, "country": country,
                "lat": lat, "lon": lon, "tag": tag,
                "at": datetime.datetime.now().strftime("%m-%d %H:%M")}]
            self._geo_save(d)

    def _geo_pin_home(self, tag):
        """Canary/forge-home event: the touch happened HERE. Counted, pinned
        to home, never dressed up as a foreign origin."""
        with self.GEO_LOCK:
            d = self._geo_load()
            d["home_hits"] = d.get("home_hits", 0) + 1
            d["home_last"] = "{} {}".format(
                datetime.datetime.now().strftime("%m-%d %H:%M"), tag)
            self._geo_save(d)

    def _build_map_tab(self, parent):
        head = tk.Label(parent, text="GLOBAL CONTACT MAP // where the wire gets touched",
                        font=(MONO, 11, "bold"), fg=AMBER, bg=BG)
        head.pack(pady=(10, 2))
        sub = tk.Label(parent,
                       text="amber pins: traced remote sources // fox-fire ring: this den (canary & local events) // auto-refreshes on open",
                       font=(MONO, 8), fg=GRAY, bg=BG, wraplength=760)
        sub.pack(pady=(0, 4))
        self.map_canvas = tk.Canvas(parent, bg="#0a0b10", highlightthickness=0,
                                   highlightbackground=EDGE)
        self.map_canvas.pack(fill=tk.BOTH, expand=True, padx=14, pady=6)
        # E: crosshair HUD — live lat/lon readout at the operator's fingertip
        self._hud_x, self._hud_y = None, None
        self.map_canvas.bind("<Motion>", self._map_motion)
        # 3.5.3 ACTION PINS: right-click a pin -> BOUCE / BLACKLIST /
        # WHITELIST / SURVEY — the map becomes a weapon console
        self.map_canvas.bind("<Button-3>", self._map_pin_menu)
        # 3.5.5: left-click anywhere = click away (lift survey focus)
        self.map_canvas.bind("<Button-1>", self._map_click)
        self.map_canvas.bind("<Leave>", self._map_leave)
        self.map_stats = tk.Label(parent, text="", font=(MONO, 9), fg=FG, bg=BG)
        self.map_stats.pack(pady=(0, 10))
        # invisible fat ovals over each pin catch the cursor; keyed by canvas
        # id -> (x, y, lat, lon, count, dossier_text) for hover lookup
        self._pin_targets = {}   # canvas id -> (cx, cy, lat, lon, count, dossier_text)
        self._map_state = {"ticks": 0}
        # 3.5.26 ZOOM: viewport = {z: scale, x: pan-x, y: pan-y}. Wheel zooms
        # about the cursor; drag pans; double-click resets the globe.
        self._map_view = {"z": 1.0, "x": 0.0, "y": 0.0}
        self.map_canvas.bind("<MouseWheel>", self._map_wheel)
        self.map_canvas.bind("<Button-4>", self._map_wheel)   # X11 wheel up
        self.map_canvas.bind("<Button-5>", self._map_wheel)   # X11 wheel down
        self.map_canvas.bind("<Double-Button-1>", self._map_reset)
        self.map_canvas.bind("<ButtonPress-1>", self._map_drag_start)
        self.map_canvas.bind("<B1-Motion>", self._map_drag_move)

    def _map_wheel(self, event):
        """Zoom about the cursor: 1.0x -> 6.0x. Clamp keeps the globe sane."""
        try:
            step = 1.25 if event.num == 4 else 0.8
        except Exception:
            step = 1.25 if event.delta > 0 else 0.8
        if getattr(event, "delta", 0) < 0 or getattr(event, "num", 0) == 5:
            step = 0.8
        if getattr(event, "delta", 0) > 0 or getattr(event, "num", 0) == 4:
            step = 1.25
        v = self._map_view
        nz = v["z"] * step
        if nz < 1.0 or nz > 6.0:
            return
        c = self.map_canvas
        w = max(int(c.winfo_width()), 400)
        h = max(int(c.winfo_height()), 240)
        cx, cy = w / 2.0, h / 2.0
        # keep the geographic point under the cursor anchored:
        # solve pan so that the same world point stays under the cursor.
        mx, my = cx + (event.x - cx) * 1.0, cy + (event.y - cy) * 1.0
        # world coords of cursor point under old zoom
        wx = (event.x - cx - v["x"]) / v["z"] + cx
        wy = (event.y - cy - v["y"]) / v["z"] + cy
        v["x"] += (mx - (cx + (wx - cx) * nz + v["x"]))
        v["y"] += (my - (cy + (wy - cy) * nz + v["y"]))
        v["z"] = nz
        self._map_render()

    def _map_reset(self, event=None):
        self._map_view = {"z": 1.0, "x": 0.0, "y": 0.0}
        self._map_render()

    def _map_drag_start(self, event):
        self._map_drag = (event.x, event.y)

    def _map_drag_move(self, event):
        dx = event.x - self._map_drag[0]
        dy = event.y - self._map_drag[1]
        self._map_drag = (event.x, event.y)
        self._map_view["x"] += dx
        self._map_view["y"] += dy
        self._map_render()

    def _map_project(self, lat, lon, w, h):
        """Equirectangular: lon -180..180 -> x 0..w, lat 90..-90 -> y 0..h.
        3.5.26 ZOOM VIEWPORT: x/y run through the zoom transform —
        scale about the viewport center, offset the pan. The whole
        map (land, pins, arcs, web) inherits it through this one door."""
        vx = self._map_view.get("x", 0.0)
        vy = self._map_view.get("y", 0.0)
        z = self._map_view.get("z", 1.0)
        x = (lon + 180.0) / 360.0 * w
        y = (90.0 - lat) / 180.0 * h
        cx, cy = w / 2.0, h / 2.0
        return cx + (x - cx) * z + vx, cy + (y - cy) * z + vy

    def _map_render(self):
        c = getattr(self, "map_canvas", None)
        if c is None:
            return
        c.delete("all")
        self._pin_targets = {}
        w = max(int(c.winfo_width()), 400)
        h = max(int(c.winfo_height()), 240)
        c.config(width=w, height=h)
        # 2.7 REAL WORLD GEOMETRY: dots drawn only where Natural Earth says
        # land exists (1-degree mask, embedded, offline). Spacing adapts to
        # canvas width so big windows get finer coastlines.
        land = self._land_mask()
        deg_step = 1
        d = self._geo_load()
        seen = {}
        for p in d.get("contacts", []):
            key = (p.get("lat"), p.get("lon"))
            seen[key] = seen.get(key, 0) + 1
        heat = []
        for (lat, lon), n in seen.items():
            try:
                heat.append((float(lat), float(lon), n))
            except Exception:
                continue
        # pixel positions of heat sources, computed once
        heat_px = [(self._map_project(hlat, hlon, w, h), hn)
                   for hlat, hlon, hn in heat]
        # degree stride: shrink dots as the canvas grows (finer coastline)
        px_per_deg = w / 360.0
        if px_per_deg < 1.2:
            deg_step = 4
        elif px_per_deg < 2.4:
            deg_step = 2
        else:
            deg_step = 1
        for row in range(0, 180, deg_step):
            lat = 90.0 - (row + 0.5)
            base = row * 360
            for col in range(0, 360, deg_step):
                if not land[base + col]:
                    continue
                lon = -180.0 + (col + 0.5)
                x, y = self._map_project(lat, lon, w, h)
                warm = 0.0
                for (hx2, hy2), hn in heat_px:
                    dx, dy = x - hx2, y - hy2
                    dist2 = dx * dx + dy * dy
                    if dist2 < 3600:              # within 60px
                        warm += hn * (1.0 - dist2 / 3600.0)
                if warm > 0.15:
                    k = min(1.0, warm / 8.0)
                    r = int(44 + (232 - 44) * k)   # EDGE -> fox-fire
                    g = int(51 + (132 - 51) * k)
                    b = int(80 + (42 - 80) * k)
                    dot = "#{:02x}{:02x}{:02x}".format(r, g, b)
                else:
                    dot = EDGE
                c.create_oval(x - 1, y - 1, x + 1, y + 1, fill=dot,
                              outline="")
        # graticule equator line
        c.create_line(0, h / 2, w, h / 2, fill="#141827", dash=(2, 6))

        # C: trail arcs — the plasma-violet path each touch traveled to the den
        hx, hy = 14, h - 14
        home_n = d.get("home_hits", 0)
        for (lat, lon), n in seen.items():
            try:
                x, y = self._map_project(float(lat), float(lon), w, h)
            except Exception:
                continue
            mx = (x + hx) / 2.0
            my = min(y, hy) - abs(x - hx) * 0.22 - 10
            pts = []
            for tt in range(0, 25):
                u = tt / 24.0
                bx = (1 - u) ** 2 * x + 2 * (1 - u) * u * mx + u ** 2 * hx
                by = (1 - u) ** 2 * y + 2 * (1 - u) * u * my + u ** 2 * hy
                pts.extend((bx, by))
            c.create_line(*pts, smooth=True, splinesteps=24,
                          fill=PLASMA, width=1, dash=(3, 4))
        # load pins
        for (lat, lon), n in sorted(seen.items(), key=lambda kv: -kv[1]):
            try:
                x, y = self._map_project(float(lat), float(lon), w, h)
            except Exception:
                continue
            rr = 4 + min(n, 6)
            # A: pulse pin — slow breathing ring, ambient life
            phase = (self._map_state["ticks"] % 40) / 40.0
            puff = 1.0 + 0.35 * math.sin(phase * 2 * math.pi)
            c.create_oval(x - rr * puff, y - rr * puff, x + rr * puff,
                          y + rr * puff, outline=AMBER, width=1)
            c.create_oval(x - rr, y - rr, x + rr, y + rr, outline=AMBER,
                          width=2)
            c.create_oval(x - 2, y - 2, x + 2, y + 2, fill=AMBER, outline="")
            if n > 1:
                c.create_text(x, y - rr - 8, text="x{}".format(n),
                              font=(MONO, 7, "bold"), fill=AMBER)
            # B: dossier — build the interrogation card text now
            members = [p for p in d.get("contacts", [])
                       if (p.get("lat"), p.get("lon")) == (lat, lon)]
            dsr = "CONTACT ({}, {}) [x{}]".format(lat, lon, n)
            for m in members[:6]:
                dsr += "\n{} | {} | {} | {}".format(
                    m.get("at", "?"), m.get("ip", "?"),
                    "{}, {}".format(m.get("city", "?"), m.get("region", "?")),
                    m.get("country", "?"))
            if len(members) > 6:
                dsr += "\n(+{} more in ledger)".format(len(members) - 6)
            ips_here = sorted({m.get("ip", "?") for m in members})
            self._pin_targets[c.create_oval(
                x - rr - 4, y - rr - 4, x + rr + 4, y + rr + 4,
                fill="", outline="")] = (x, y, lat, lon, n, dsr, ips_here)

        # home ring (this den) — bottom-left anchoring to keep the map honest:
        # a local-origin event has a local-origin pin.
        c.create_oval(hx - 10, hy - 10, hx + 10, hy + 10, outline=ACCENT,
                      width=2)
        c.create_oval(hx - 3, hy - 3, hx + 3, hy + 3, fill=ACCENT, outline="")
        c.create_text(hx + 16, hy, anchor="w",
                      text="THIS DEN — {} local events{}".format(
                          home_n,
                          " // last: {}".format(d["home_last"])
                          if d.get("home_last") else ""),
                      font=(MONO, 8, "bold"), fill=ACCENT)
        # 2.8 CONSPIRACY WEB: colluders get threaded together — a living
        # plasma strand between attackers proven to share loot
        try:
            with open(os.path.expanduser(
                    "~/.config/wraith_wire/conspiracy.json")) as f:
                edges = json.load(f)
        except Exception:
            edges = []
        # map ip -> (x, y): index every contact entry by IP
        ip_xy = {}
        for p_entry in d.get("contacts", []):
            try:
                xy = self._map_project(float(p_entry["lat"]),
                                        float(p_entry["lon"]), w, h)
                ip_xy[p_entry["ip"]] = xy
            except Exception:
                continue
        conj_n = 0
        for a_ip, b_ip in edges:
            pa, pb = ip_xy.get(a_ip), ip_xy.get(b_ip)
            if pa is None or pb is None:
                continue
            conj_n += 1
            mx = (pa[0] + pb[0]) / 2.0
            my = min(pa[1], pb[1]) - abs(pa[0] - pb[0]) * 0.18 - 8
            pulse_w = 2 + int(2 * math.sin(
                self._map_state["ticks"] / 3.0))
            pts = []
            for tt in range(0, 17):
                u = tt / 16.0
                bx = (1-u)**2 * pa[0] + 2*(1-u)*u * mx + u**2 * pb[0]
                by = (1-u)**2 * pa[1] + 2*(1-u)*u * my + u**2 * pb[1]
                pts.extend((bx, by))
            c.create_line(*pts, smooth=True, splinesteps=16,
                          fill=PLASMA, width=pulse_w)
        c.create_text(w - 12, h - 12, anchor="se",
                      text="{} traced pins // {} contacts total{} // {} alliance{}".format(
                          len(seen), len(d.get("contacts", [])),
                          " // {} CONSPIRACY WEB".format(conj_n) if conj_n else "",
                          "ACTIVE" if conj_n else "",
                          " — colluders threaded" if conj_n else ""),
                      font=(MONO, 8), fill=GRAY)
        if not d.get("contacts") and not home_n:
            c.create_text(w / 2, h / 2 - 20,
                          text="the world has not touched the wire yet",
                          font=(MONO, 10, "italic"), fill=GRAY)
        # ---- 3.5.38.8 GEO LEGEND: the map's Rosetta Stone. Without it,
        # the amber rings and violet arcs are abstract; with it they are a
        # sentence the operator reads at a glance. Crystal-pane, low-left,
        # above THIS DEN anchor. Fold in live tallies + latest city.
        try:
            lex_head = [
                "GEO LEGEND",
                "pulse pin   source city (x{n})",
                "plasma arc  trail to this den",
                "heat glow   territory warming",
                "this den    local events only",
                "-",
            ]
            conts = d.get("contacts", [])
            stat_texts = ["{} contact{}".format(
                len(conts), "" if len(conts) == 1 else "s")]
            if conts:
                uniq_sources = len({(p.get("lat"), p.get("lon"))
                                    for p in conts})
                uniq_countries = len({p.get("country") for p in conts})
                stat_texts.append("{} source{}".format(
                    uniq_sources, "" if uniq_sources == 1 else "s"))
                stat_texts.append("{} countr{}".format(
                    uniq_countries, "y" if uniq_countries == 1 else "ies"))
                lastc = conts[-1]
                if lastc.get("city"):
                    stat_texts.append("latest: {}, {}".format(
                        lastc.get("city"), lastc.get("country")))
            body = "\n".join(lex_head) + " " + " ; ".join(stat_texts)
            lx, ly = 14, h - 190
            for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                c.create_text(lx + ox, ly + oy, anchor="nw", text=body,
                              font=(MONO, 8, "bold"), fill="#000000",
                              tags=("legend",))
            c.create_text(lx, ly, anchor="nw", text=body,
                          font=(MONO, 8, "bold"), fill="#dfe6f7",
                          tags=("legend",))
        except Exception:
            pass
        # F: auto-refresh — the map breathes while you watch it; render loop
        # only while the MAP tab is the active one, so the feed never funds it
        # dossier survives the breathing redraw: c.delete("all") killed
        # the card, so resurrect it at its post if the operator is mid-read
        if self._map_state.get("dossier_dsr") and \
           self._map_state.get("dossier_pos"):
            px, py = self._map_state["dossier_pos"]
            self._map_show_dossier(px, py, self._map_state["dossier_dsr"])
        if getattr(self, "active_tab", "") == "map":
            self._map_state["ticks"] += 1
            self._map_arm_timer()

    def _map_refresh_tick(self):
        """3.5.27 EVENT-DRIVEN MAP: the sentinel. Stats the ledger file
        (a syscall, not a JSON parse) and re-renders ONLY when a new
        contact or home event landed. On arrival: render + a 12-frame
        pulse burst so the fresh dot breathes, then sleep until the
        next dot. Idle cost: one stat() per tick. Zero redraws."""
        if getattr(self, "active_tab", "") != "map":
            return
        try:
            mtime = os.stat(self.GEO_LEDGER).st_mtime_ns
        except Exception:
            mtime = 0
        if mtime != self._map_state.get("mtime"):
            self._map_state["mtime"] = mtime
            # 3.5.28 STORM FIX: render immediately (the dot must show),
            # but refill the burst ONLY if it is empty — sustained
            # arrivals can no longer chain 150ms repaints forever.
            if self._map_state.get("burst", 0) <= 0:
                self._map_state["burst"] = 12       # pulse burst frames
                self._map_arm_timer(fast=True)
            else:
                self._map_arm_timer()               # mid-burst: next frame soon anyway
            self._map_render()
        elif self._map_state.get("burst", 0) > 0:
            self._map_state["burst"] -= 1
            self._map_state["ticks"] += 1          # breathe, fresh dot
            self._map_render()
            self._map_arm_timer(fast=True)
        else:
            self._map_arm_timer()                  # quiet sentinel

    def _map_arm_timer(self, fast=False):
        """Single-flight guard: cancel any pending tick before arming a new
        one, so switching tabs back and forth can't stack parallel loops.
        3.5.27: fast=True runs burst frames at 150ms; the quiet sentinel
        stats once a second — down from a 500ms full-redraw churn."""
        t = self._map_state.get("timer")
        if t is not None:
            try:
                self.root.after_cancel(t)
            except Exception:
                pass
        self._map_state["timer"] = self.root.after(
            150 if fast else 1000, self._map_refresh_tick)

    def _map_dossier_font(self):
        f = self._map_state.get("dfont")
        if f is None:
            import tkinter.font as _tkfont
            f = _tkfont.Font(family=MONO, size=8)
            self._map_state["dfont"] = f
        return f

    def _map_show_dossier(self, x, y, dsr):
        """B: dossier card drawn ON the canvas — briefing paper that can
        never be cut off by pack geometry (2.6.1 lesson: the stats label is
        a one-line HUD, not a filing cabinet)."""
        c = self.map_canvas
        self._map_hide_dossier()
        lines = dsr.split("\n")
        f = self._map_dossier_font()
        w = 0
        for ln in lines:
            w = max(w, f.measure(ln))
        w += 12
        lh = max(13, f.metrics("linespace"))
        hgt = 8 + lh * len(lines)
        cw = max(int(c.winfo_width()), 400)
        ch = max(int(c.winfo_height()), 240)
        cx = int(min(max(x + 14, 4), max(4, cw - w - 6)))
        cy = int(min(max(y - hgt - 10, 4), max(4, ch - hgt - 6)))
        ids = [c.create_rectangle(cx - 3, cy - 3, cx + w + 3, cy + hgt + 3,
                                  fill=CARD, outline=AMBER, width=1)]
        for i, ln in enumerate(lines):
            ids.append(c.create_text(cx + 6, cy + 4 + i * lh, anchor="w",
                                     text=ln, font=(MONO, 8),
                                     fill=AMBER if i == 0 else FG))
        self._map_state["dossier_id"] = ids
        self._map_state["dossier_dsr"] = dsr
        self._map_state["dossier_pos"] = (x, y)

    def _map_hide_dossier(self):
        c = getattr(self, "map_canvas", None)
        ids = self._map_state.get("dossier_id")
        if c is not None and ids:
            for i in ids:
                try:
                    c.delete(i)
                except Exception:
                    pass
        self._map_state["dossier_id"] = None
        self._map_state["dossier_dsr"] = None
        self._map_state.pop("dossier_pos", None)

    def _map_motion(self, event):
        c = self.map_canvas
        hit = None
        hit_xy = None
        for oid, val in self._pin_targets.items():
            x, y, n, dsr = val[0], val[1], val[4], val[5]
            if (event.x - x) ** 2 + (event.y - y) ** 2 <= (10 + 4 * n) ** 2:
                hit = dsr
                hit_xy = (x, y)
                break
        if hit is not None:
            c.config(cursor="crosshair")
            self._map_show_dossier(hit_xy[0], hit_xy[1], hit)
            self.map_stats.config(text=hit.split("\n")[0] + " // dossier on map")
        else:
            c.config(cursor="")
            self._map_hide_dossier()
            w = max(int(c.winfo_width()), 400)
            h = max(int(c.winfo_height()), 240)
            lon = (event.x / w) * 360.0 - 180.0
            lat = 90.0 - (event.y / h) * 180.0
            self.map_stats.config(
                text="// LAT {:+.2f} // LON {:+.2f} //".format(lat, lon))

    def _map_leave(self, event):
        self.map_canvas.config(cursor="")
        self._map_hide_dossier()
        self.map_stats.config(text="")

    def _map_pin_menu(self, event):
        """3.5.5 ACTION PINS: right-click an amber pin for the response
        console — BOUNCE/BLACKLIST/WHITELIST/SURVEY per source, plus
        REMOVE PIN to erase the location from the ledger. menu=None guard
        fixes the phantom-grab bug (grab_release on an unbuilt menu)."""
        menu = None
        try:
            hit = None
            for oid, val in self._pin_targets.items():
                x, y = val[0], val[1]
                if (event.x - x) ** 2 + (event.y - y) ** 2 <= 14 ** 2:
                    hit = val
                    break
            if not hit:
                return
            hit_ips, lat, lon = hit[6], hit[2], hit[3]
            menu = tk.Menu(self.root, tearoff=0, bg="#101216",
                           fg=FG, activebackground="#1c2230",
                           activeforeground=AMBER, relief="flat", bd=1)
            menu.add_command(state="disabled",
                             label="⟡ RESPONSE — {} source(s)".format(len(hit_ips)))
            menu.add_separator()
            menu.add_command(
                label="✕ REMOVE PIN — erase {} contact(s) from the ledger".format(len(hit_ips)),
                command=lambda la=lat, lo=lon: self._map_remove_pin(la, lo))
            menu.add_separator()
            for ip in hit_ips[:8]:
                menu.add_command(state="disabled", label="◎ " + ip)
                menu.add_command(label="   BOUNCE — firewall-drop at the door",
                                 command=lambda i=ip: self.do_bounce(i))
                menu.add_command(label="   BLACKLIST — every future knock = TRIP",
                                 command=lambda i=ip: self._ctx_blacklist(i))
                menu.add_command(label="   WHITELIST — forgive, stay quiet",
                                 command=lambda i=ip: self._ctx_whitelist(i))
                menu.add_command(label="   SURVEY — focus the whole feed on them",
                                 command=lambda i=ip: self._map_survey(i))
                # 3.5.8: intel + clipboard — the investigator's trio
                menu.add_command(label="   TRACE HISTORY — forge the Irontown dossier",
                                 command=lambda i=ip: self._map_trace_history(i))
                menu.add_command(label="   CONSULT THE OWL — targeted briefing on them",
                                 command=lambda i=ip: self._map_owl_focus(i))
                menu.add_command(label="   COPY IP — to the clipboard",
                                 command=lambda i=ip: self._map_copy_ip(i))
                menu.add_separator()
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            if menu is not None:
                try:
                    menu.grab_release()
                except Exception:
                    pass

    def _map_survey(self, ip):
        """SURVEY: turn the feed's eye onto one source."""
        self.set_focus(ip)
        self.push_local("INFO", "SYSTEM",
                        "SURVEY: the wire now watches {} alone. Feed focused.".format(ip))

    def _map_click(self, event):
        """3.5.5: left-click the map = click away. Lifts survey focus and
        any lingering dossier — nothing on this map holds you hostage."""
        try:
            if getattr(self, "focus_ip", None):
                self.set_focus(None)
                self.push_local("INFO", "SYSTEM",
                                "Survey lifted. The wire watches the whole forest again.")
        except Exception:
            pass
        try:
            self._map_hide_dossier()
        except Exception:
            pass

    def _map_remove_pin(self, lat, lon):
        """3.5.5 REMOVE PIN: erase every contact at this location from the
        geopins ledger, atomically, then redraw the world without them."""
        try:
            path = os.path.expanduser("~/.config/wraith_wire/geopins.json")
            with open(path) as f:
                d = json.load(f)
            before = len(d.get("contacts", []))
            d["contacts"] = [c for c in d.get("contacts", [])
                             if (c.get("lat"), c.get("lon")) != (lat, lon)]
            removed = before - len(d["contacts"])
            tmp = path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(d, f, indent=1)
            os.replace(tmp, path)
            self.push_local("WARN", "SYSTEM",
                            "PIN REMOVED: {} contact(s) erased from the map ledger.".format(removed))
            self._map_render()
        except Exception:
            pass

    # -------------- 3.5.8 THE INVESTIGATOR'S TRIO --------------------
    def _map_trace_history(self, ip):
        """TRACE HISTORY: forge the Irontown dossier for this source."""
        try:
            self._irontown_ledger(ip)
        except Exception:
            pass

    def _map_owl_focus(self, ip):
        """CONSULT THE OWL (focused): the scholar judges only this source."""
        try:
            subprocess.Popen(
                ["setsid", "python3", self.OWL_SCRIPT,
                 "--focus", ip, "--hours", "24"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)
            self.push_local("INFO", "SYSTEM",
                            "The owl begins a focused dig on {}. "
                            "Expect his verdict in ~75 seconds.".format(ip))
        except Exception:
            pass

    def _map_copy_ip(self, ip):
        """COPY IP: one click, the address rides the clipboard."""
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(ip)
            self.push_local("INFO", "SYSTEM",
                            "Copied {} to the clipboard.".format(ip))
        except Exception:
            pass

    def _tab_hit(self, event):
        for name, (x0, x1) in self._tab_regions.items():
            if x0 <= event.x <= x1:
                if name != self.active_tab:
                    self._switch_tab(name)
                return

    # ---------------- neon animations ----------------
    def _spawn_hex(self, n):
        w = 1200
        for _ in range(n):
            x = random.uniform(10, w - 30)
            cid = self.hexcanvas.create_text(
                x, -10, anchor="w", text=random.choice("0123456789ABCDEF") * 3,
                font=(MONO, 9), fill=random.choice([ACCENT, "#23353f", "#3c2a14", "#0b0b0f"]))
            self.hexcanvas.tag_lower(cid)
            self.hex_lines.append((cid, random.uniform(0.4, 1.6)))

    def _hex_tick(self):
        dead = []
        for cid, speed in self.hex_lines:
            self.hexcanvas.move(cid, 0, speed)
            y = self.hexcanvas.coords(cid)[1]
            if y > 70:
                dead.append((cid, speed))
        for cid, _ in dead:
            self.hexcanvas.delete(cid)
        self.hex_lines = [h for h in self.hex_lines if h[0] not in {d[0] for d in dead}]
        # ---- 3.5.1 SPINNER ECONOMY ---------------------------------------
        # The storm's density is no longer constant-cosmetic: 14 glyphs was
        # flat regardless of traffic. Density now grades with REAL drain
        # pressure: quiet den -> a calm drizzle (4-6 lines); active wire
        # (TRIPs/WARNs landing in the last 30s) -> full storm (up to 14).
        # The hex rain is the den's breathing rate — you can SEE a busy
        # night without reading a single log line.
        try:
            now = time.time()
            pressure = sum(1 for lv, ts, _ in self.events[-30:]
                           if now - ts < 30 and lv in ("TRIP", "WARN"))
            target = 4 + min(10, pressure * 2)
            self._spawn_hex(max(0, target - len(self.hex_lines)))
        except Exception:
            self._spawn_hex(max(0, 14 - len(self.hex_lines)))
        # glitch flicker: rare, subtle
        self.glitch_phase += 1
        if self.glitch_phase % 37 == 0 and self.title_ids:
            self.hexcanvas.itemconfig(self.title_ids[1], fill=random.choice(
                [NEONG, ACCENT, RED, ""]))
            self.hexcanvas.coords(
                self.title_ids[1],
                18 + random.uniform(-2.5, 2.5),
                32 + random.uniform(-1.5, 1.5))
        elif self.title_ids:
            self.hexcanvas.itemconfig(self.title_ids[1], fill=ACCENT)
        # ---- 3.5.1 RADAR EARNS ITS ROTATION ------------------------------
        # Was a decorative constant spin (phase*7 % 360) — cosmetic, blind
        # to the den. Now: the sweep speed grades with live threat. Base
        # turn slows when quiet (lazy watch); every TRIP/WARN in the last
        # 30s spins it hot AND stamps a fading blip on the scope at the
        # offending port's true bearing (port index around the circle:
        # 1337 at 12 o'clock, walking clockwise through the six doors).
        # Quiet scope = quiet wire, visible at a glance.
        try:
            import math as _m
            # ---- 3.8.6 THE FOX IN THE CORNER ------------------------------
            # She bobs, blinks, twitches an ear on her own clock; her eyes
            # answer the wire's — calm ivory in a quiet forest, burning
            # red for as long as any TRIP/WARN lives in the last 30s.
            t = time.time()
            bob = _m.sin(t * 1.3) * 1.2
            if t >= getattr(self, "_fox_blink_next", 0):
                if getattr(self, "_fox_blinking", False):
                    self._fox_blinking = False
                    self._fox_blink_next = t + random.uniform(2.5, 7.5)
                else:
                    self._fox_blinking = True
                    self._fox_blink_next = t + 0.15
            blink = getattr(self, "_fox_blinking", False)
            twitch = 1.5 if (t % 7.3) < 0.22 else 0.0
            hot = any(lv in ("TRIP", "WARN") and t - ts < 30
                      for lv, ts, _ in self.events[-40:])
            eye_col = RED if hot else "#f4e8dc"
            pup_col = BG
            for it in getattr(self, "_fox_items", []):
                try:
                    self.hexcanvas.delete(it)
                except Exception:
                    pass
            h = self.hexcanvas
            cx, cy = 1110.0, 32.0 + bob
            items = []
            # ears (+ twitch on the left one)
            items.append(h.create_polygon(
                cx - 13, cy - 10, cx - 17, cy - 27 + twitch,
                cx - 4, cy - 15, fill=ACCENT, outline=""))
            items.append(h.create_polygon(
                cx + 13, cy - 10, cx + 17, cy - 27,
                cx + 4, cy - 15, fill=ACCENT, outline=""))
            # inner ears
            items.append(h.create_polygon(
                cx - 12, cy - 11, cx - 14.5, cy - 21 + twitch * 0.7,
                cx - 6.5, cy - 14, fill="#3a2410", outline=""))
            items.append(h.create_polygon(
                cx + 12, cy - 11, cx + 14.5, cy - 21,
                cx + 6.5, cy - 14, fill="#3a2410", outline=""))
            # head
            items.append(h.create_oval(
                cx - 15, cy - 13, cx + 15, cy + 17,
                fill=ACCENT, outline=""))
            # cheek tufts
            items.append(h.create_polygon(
                cx - 15, cy - 2, cx - 20, cy + 2, cx - 14, cy + 6,
                fill=ACCENT, outline=""))
            items.append(h.create_polygon(
                cx + 15, cy - 2, cx + 20, cy + 2, cx + 14, cy + 6,
                fill=ACCENT, outline=""))
            # muzzle + nose
            items.append(h.create_oval(
                cx - 6, cy + 2, cx + 6, cy + 14,
                fill="#f4e8dc", outline=""))
            items.append(h.create_oval(
                cx - 2, cy + 3.5, cx + 2, cy + 7,
                fill=BG, outline=""))
            # eyes (blink = soft closed lashes)
            if blink:
                items.append(h.create_line(
                    cx - 9, cy - 2.5, cx - 4, cy - 2.5,
                    fill=eye_col, width=1))
                items.append(h.create_line(
                    cx + 4, cy - 2.5, cx + 9, cy - 2.5,
                    fill=eye_col, width=1))
            else:
                items.append(h.create_oval(
                    cx - 9, cy - 5, cx - 4, cy - 0.5,
                    fill=eye_col, outline=""))
                items.append(h.create_oval(
                    cx + 4, cy - 5, cx + 9, cy - 0.5,
                    fill=eye_col, outline=""))
                items.append(h.create_oval(
                    cx - 7.5, cy - 4, cx - 5.5, cy - 2,
                    fill=pup_col, outline=""))
                items.append(h.create_oval(
                    cx + 5.5, cy - 4, cx + 7.5, cy - 2,
                    fill=pup_col, outline=""))
            self._fox_items = items
        except Exception:
            pass
        # ANIMATION THROUBLE: when minimized, paint a heartbeat instead of a
        # full storm — the fox naps but never sleeps
        try:
            if self.root.state() == "iconic":
                self.root.after(2000, self._hex_tick)   # nap pace: 1 frame / 2s
                return
        except Exception:
            pass
        self.root.after(200, self._hex_tick)   # visible pace: was 120ms (~40% cooler)

    def _ticker_tick(self):
        w = self.ticker_canvas.winfo_width() or 1200
        text = self.ticker_text * 4
        if self.ticker_item:
            self.ticker_canvas.delete(self.ticker_item)
        self.ticker_pos = (self.ticker_pos + 2) % (len(self.ticker_text) * 2)
        self.ticker_item = self.ticker_canvas.create_text(
            w - self.ticker_pos, 11, anchor="w", text=text,
            font=(MONO, 8), fill=GRAY)
        if self.ticker_pos > len(self.ticker_text) * 2 - w:
            pass
        # throttle: a minimized wire scrolls its ticker at reading-pace, not panic-pace
        try:
            if self.root.state() == "iconic":
                self.root.after(1000, self._ticker_tick)
                return
        except Exception:
            pass
        self.root.after(90, self._ticker_tick)

    # ---------------- analog threat gauge ----------------
    def _draw_threat_gauge(self, pct, col):
        """3.8.9 THE SCOPE: the Forest Spirit gauge is retired — the
        threat meter is now a radar scope. Concentric range rings, a
        sweeping beam that spins on its own 180ms clock (smooth, not
        tied to the 2s threat tick), and every TRIP/WARN in the last
        60s is a real blip placed at its port's bearing, glowing as it
        fades. Ring + beam color answer the threat zone; blips burn
        red (trips) or cyan (warns)."""
        c = self.threat_canvas
        try:
            import math as _m
            # single animation loop — never stack timers
            aid = getattr(self, "_radar_after_id", None)
            if aid is not None:
                try:
                    self.root.after_cancel(aid)
                except Exception:
                    pass
            self._radar_after_id = self.root.after(
                180, lambda: self._draw_threat_gauge(
                    getattr(self, "threat_score", 0.0) / 100.0,
                    GREEN if pct < 0.25 else YELLOW if pct < 0.6 else RED))
            for item in getattr(self, "_gauge_items", []):
                c.delete(item)
            self._gauge_items = []
            w = max(90, int(c.winfo_width() or 240))
            cx, cy, r = w / 2.0, 44.0, 34.0
            # range rings (3) — outer ring tinted by threat zone
            for rr, rc in ((r, col), (r * 0.66, EDGE), (r * 0.33, EDGE)):
                self._gauge_items.append(c.create_oval(
                    cx - rr, cy - rr, cx + rr, cy + rr,
                    outline=rc, width=1))
            # crosshair
            self._gauge_items.append(c.create_line(
                cx - r, cy, cx + r, cy, fill=EDGE, width=1))
            self._gauge_items.append(c.create_line(
                cx, cy - r, cx, cy + r, fill=EDGE, width=1))
            # sweeping beam — wedge trailing the scan angle
            ang = (time.time() * 90.0) % 360          # 90 deg/sec
            a0 = _m.radians(ang)
            for k, tr in ((0, 1.0), (14, 0.55), (30, 0.3)):
                ak = _m.radians(ang - k)
                x2 = cx + r * _m.cos(ak)
                y2 = cy - r * _m.sin(ak)
                self._gauge_items.append(c.create_line(
                    cx, cy, x2, y2, fill=CYAN, width=2, stipple="gray50"
                    if tr < 1 else ""))
            # blips: real events, port bearing, age-fade
            _DEN_PORTS = (1337, 2222, 4444, 5555, 8080, 31337)
            now = time.time()
            import re as _re
            seen = {}
            for lv, ts, txt in self.events[-120:]:
                age = now - ts
                if lv not in ("TRIP", "WARN") or age > 60:
                    continue
                pm = _re.search(r"port (\d+)", txt)
                pnum = int(pm.group(1)) if pm else None
                key = (pnum, lv)
                if key in seen and seen[key] <= age:
                    continue
                seen[key] = age
            for (pnum, lv), age in seen.items():
                idx = _DEN_PORTS.index(pnum) if pnum in _DEN_PORTS else (
                    (int(str(pnum)[-3:]) * 7) % 360 if pnum else 0)
                b_ang = _m.radians(idx * 60 - 90)
                fade = 1.0 - age / 60.0
                rad = r * (0.45 + 0.4 * (1 - fade))     # drifts inward as it ages
                bx = cx + rad * _m.cos(b_ang)
                by = cy + rad * _m.sin(b_ang)
                bcol = RED if lv == "TRIP" else CYAN
                sz = 3 + 3 * fade
                self._gauge_items.append(c.create_oval(
                    bx - sz, by - sz, bx + sz, by + sz,
                    fill=bcol, outline=""))
                if fade > 0.35:                          # fresh blip: ping halo
                    self._gauge_items.append(c.create_oval(
                        bx - sz - 4, by - sz - 4, bx + sz + 4, by + sz + 4,
                        outline=bcol, width=1))
            # port bearings labelled around the ring (minimal ticks)
            for i, pnum in enumerate(_DEN_PORTS):
                la = _m.radians(i * 60 - 90)
                lx = cx + (r + 7) * _m.cos(la)
                ly = cy + (r + 7) * _m.sin(la)
                self._gauge_items.append(c.create_text(
                    lx, ly, text=str(pnum)[-2:], font=(MONO, 6), fill=GRAY))
        except Exception:
            pass

    def _odometer_roll(self, canvas, txt_id, current, target, fmt="{:03.0f}"):
        """Animate a displayed number rolling toward target (called from ticks)."""
        if not hasattr(self, "_odo_state"):
            self._odo_state = {}
        key = txt_id
        shown = self._odo_state.get(key, current)
        if shown != target:
            shown += (target - shown) * 0.4
            if abs(target - shown) < 0.5:
                shown = target
        self._odo_state[key] = shown
        return fmt.format(shown)

    def refresh_stats(self):
        for name, card in self.sensor_cards.items():
            st = self.hub.stats.get(name)
            if not st:
                continue
            self._remark_if_notable(name, st["count"])
            card["note"].config(text=st["note"])
            alive = st.get("alive", False) or name == "decoy"
            armed = self.sensor_vars[name].get()
            col = GREEN if (alive and armed) else (GRAY if not armed else YELLOW)
            if name == "decoy":
                col = GREEN if armed else GRAY
            card["dot_c"].itemconfig(card["dot"], fill=col)

    # ---------------- export ----------------
    def export_brief(self):
        ts = datetime.datetime.now()
        epoch = int(time.time())
        path = os.path.expanduser("~/wraith_brief_{}.html".format(epoch))
        counts = {"TRIP": 0, "WARN": 0, "INFO": 0}
        for level, _, _ in self.events:
            counts[level] = counts.get(level, 0) + 1
        rows = "\n".join(
            "<tr><td>{}</td><td class='{}'>{}</td><td>{}</td></tr>".format(
                datetime.datetime.fromtimestamp(e_ts).strftime("%H:%M:%S"),
                lvl.lower(), lvl, txt.replace("<", "&lt;"))
            for lvl, e_ts, txt in self.events[-120:])
        wl = ", ".join(self.ipm.data["whitelist"]) or "none"
        bl = ", ".join(self.ipm.data["blacklist"]) or "none"
        bo = ", ".join(self.ipm.data["bounced"]) or "none"
        html = """<!DOCTYPE html><html><head><meta charset="utf-8">
<title>Wraith Wire Intel Brief</title><style>
body{{background:#0a0e14;color:#c9d3dd;font-family:'DejaVu Sans Mono',monospace;margin:24px}}
h1{{color:{ACCENT};letter-spacing:2px}} h2{{color:#3fc6ff;border-bottom:1px solid #232b38}}
table{{border-collapse:collapse;width:100%}} td{{padding:3px 8px;border-bottom:1px solid #141a23}}
.trip{{color:{RED};font-weight:bold}} .warn{{color:{YELLOW}}} .info{{color:{GREEN}}}
.meta{{color:#78828e}}
</style></head><body>
<h1>WRAITH WIRE // INTEL BRIEF</h1>
<p class="meta">generated {ts} // the guardian // state {state} // threat index {threat:.0f}/100</p>
<h2>COUNTS</h2>
<p>TRIPS: {tr} &nbsp; WARNS: {wa} &nbsp; INFO: {inf}</p>
<h2>IP REGISTRY</h2>
<p class="meta">whitelist: {wl}<br/>blacklist: {bl}<br/>bounced: {bo}</p>
<h2>RECENT EVENTS (last 120)</h2>
<table>{rows}</table>
<p class="meta">posture: S-tier // sensors: 10 // wraith wire 2.0 — fox, wolf, owl in relay</p>
</body></html>""".format(ACCENT=ACCENT, RED=RED, YELLOW=YELLOW, GREEN=GREEN,
                         ts=ts, state=self.state, threat=self.threat_score,
                         tr=counts.get("TRIP", 0), wa=counts.get("WARN", 0),
                         inf=counts.get("INFO", 0), wl=wl, bl=bl, bo=bo, rows=rows)
        with open(path, "w") as f:
            f.write(html)
        self.push_local("INFO", "SYSTEM", "Intel brief exported -> {}".format(path))

    def on_close(self):
        self.hub.shutdown()
        self.root.destroy()



# ================= 2.7.2 FOX ERRORS: the fumble ledger, mechanized ==========
# Doctrine: an exception the code swallows is an exception your grep will
# never find. Tonight the fox limped for two hours because a Tk callback
# died whispering into a console nobody read. Never again. Every uncaught
# exception — main thread, worker thread, Tk callback — gets stamped to the
# error ledger with the truth: time, thread, and full traceback.

class FoxErrors:
    LOG_PATH = os.path.expanduser("~/.config/wraith_wire/errors.log")
    MAX_BYTES = 5 * 1024 * 1024     # rotate at 5MB, keep one elder file

    _lock = threading.Lock()

    @classmethod
    def log(cls, kind, exc_or_msg, where=""):
        """Append one entry to the error ledger. Never raises — a logger
        that crashes is a fire alarm that starts fires."""
        try:
            import traceback as _tb
            ts = datetime.datetime.now().strftime("%m-%d %H:%M:%S")
            tid = threading.current_thread().name
            if isinstance(exc_or_msg, BaseException):
                tb = "".join(_tb.format_exception(
                    type(exc_or_msg), exc_or_msg,
                    exc_or_msg.__traceback__)).rstrip()
                head = str(exc_or_msg)
            else:
                tb, head = "", str(exc_or_msg)
            entry = "[{}] [{}] [{}] {}\n{}\n---\n".format(
                ts, kind, tid, head, tb if tb else where)
            with cls._lock:
                try:
                    if os.path.exists(cls.LOG_PATH) and \
                       os.path.getsize(cls.LOG_PATH) > cls.MAX_BYTES:
                        os.replace(cls.LOG_PATH, cls.LOG_PATH + ".1")
                except Exception:
                    pass
                with open(cls.LOG_PATH, "a") as f:
                    f.write(entry)
        except Exception:
            pass    # last resort only: a broken logger must never kill the fox

    @classmethod
    def arm(cls, root=None):
        """Install every hook the fox has. Call once, at dawn."""
        # 1. worker threads: a dead sensor thread used to vanish silently
        import threading as _th
        _th.excepthook = lambda t: cls.log(
            "THREAD", t.exc_value,
            "in thread {} ({})".format(t.thread.name if t.thread else "?",
                                       t.exc_type.__name__))
        # 2. Tk callbacks: _drain/tick deaths used to whisper to the void
        if root is not None:
            root.report_callback_exception = lambda et, ev, tb: cls.log(
                "TK", ev, "".join(
                    __import__("traceback").format_tb(tb)))
        # 3. python warnings: deprecations and odd smells, recorded lightly
        import warnings as _w
        _w.showwarning = lambda msg, cat, fname, lineno, f=None, line=None: \
            cls.log("WARN", "{} ({}:{})".format(msg, fname.split("/")[-1], lineno))
        # 4. last-gasp audit marker: every fox dawn gets stamped, so the
        #    ledger also proves UPTIME, not just death
        cls.log("BOOT", "fox dawn — error ledger armed",
                "pid {}".format(os.getpid()))


if __name__ == "__main__":
    # SINGLETON GUARD v2: one wire, one fox. exe-verified liveness only —
    # a process counts as a senior ONLY if its /proc/exe is real python AND
    # its argv genuinely ends in wraith_wire.py. Shell/audit commands that
    # merely *mention* the name are phantoms and must not fool the guard.
    # (Learned live: cmdline-string matching matched my own audit shells.)
    try:
        me = os.getpid()
        seniors = []
        for pid in os.listdir("/proc"):
            if not pid.isdigit() or int(pid) == me:
                continue
            try:
                exe = os.readlink("/proc/%s/exe" % pid)
                if "python" not in exe:
                    continue
                argv = open("/proc/%s/cmdline" % pid, "rb").read().split(b"\0")
                if any(a.endswith(b"wraith_wire.py") for a in argv):
                    seniors.append(int(pid))
            except OSError:
                continue
        if seniors:
            print("[singleton] Wraith Wire already running (pid {}). "
                  "The wire is already taut — exiting.".format(sorted(seniors)[0]))
            import sys as _sys
            _sys.exit(0)
    except Exception:
        pass
    import time as _t; _t.sleep(1.5)   # let any dying predecessors release sockets
    import sys as _sys
    if "--headless" in _sys.argv:
        # 3.6.0 HEADLESS CORE: the wall stands without the lamp. Same
        # sensors, same emit/file-log/RemoteAlert spine — the Tk face is
        # optional. systemd (user) runs this; the singleton guard keeps
        # service and desktop from ever fighting over the decoy ports.
        import queue as _hq
        _q = _hq.Queue()
        _ipm = IpIntel()
        _hub = SensorHub(_q, _ipm)
        _hub.start()
        print("[headless] wraith core up — sensors spinning. Ctrl+C to stand down.",
              flush=True)
        import signal as _sg
        # 3.6.0 LIVE-FIRE FIX: shutdown() alone only lowers the sensors —
        # the main loop kept polling and the process IGNORED SIGTERM
        # (caught live: timeout 15 fired and the core lived on, immortal).
        # A service that cannot be stopped is a liability; the handler now
        # stands the hub down AND exits the process, hard and clean.
        def _headless_term(*_a):
            _hub.shutdown()
            os._exit(0)
        _sg.signal(_sg.SIGTERM, _headless_term)
        try:
            while True:
                try:
                    _q.get(timeout=1.0)
                except _hq.Empty:
                    pass
        except KeyboardInterrupt:
            pass
        _hub.shutdown()
        print("[headless] core stood down cleanly", flush=True)
        raise SystemExit(0)
    root = tk.Tk()
    FoxErrors.arm(root)      # 2.7.2: hooks live before any UI object exists
    ui = TripwireUI(root)
    root.after(300, ui._pulse)
    root.mainloop()
