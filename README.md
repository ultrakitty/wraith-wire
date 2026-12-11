# WRAITH WIRE — Phantom Grid

A tripwire console for your Linux machine: fox detects, wolf triages,
owl judges, council rules, **operator decides**.

Eight sensors watch your den — decoy honey-ports (1337, 4444, 8080,
31337), a log-only forge honeypot on 2222, a payload mirror on 5555,
plus watchdog, neighbor-LAN, session, USB, persistence, route, and
egress sensors. Every IP in the live feed is right-clickable:
whitelist / graylist / blacklist / bounce (firewall drop via pkexec) /
focus (full history) / copy. Escalation runs ARMED → ALERT → ALARM
(3+ trips per minute) with siren. Optional TTS oracle crew (fox,
wolf, owl) narrates events through local Piper voices. Receive-only
philosophy: it listens, records, and warns — the only active response
(bounce) requires your explicit paw per-IP.

## Requirements

- Linux, Python 3.10+
- tkinter (desktop UI): Fedora `sudo dnf install python3-tkinter`,
  Debian/Ubuntu `sudo apt install python3-tk`
- ntfy for remote alerts (any self-hosted or public instance) — edit
  `~/.config/wraith_wire/remote_alert.json` after first run; the
  topic is auto-generated and is the secret, keep it private
- Optional: nmap (sweep tool), fail2ban (THE WALL integration),
  Piper TTS + voices for the oracle speech, offline MaxMind DB-IP
  Lite city/ASN databases in `~/.config/wraith_wire/geo/` (monthly
  refresh; the resolver always picks the newest file)

Optional dependencies, all fail-soft:

| Need | Install | Without it |
|---|---|---|
| Voice ears (speech-to-text) | `pip install vosk` + Vosk small-model unpacked to `~/vosk-models/vosk-model-small-en-us-0.15` | Listener won't run; console unaffected |
| Oracle brains (wolf triage) | A local LLM HTTP endpoint (edit the URL in wolf_triage.py) | Wolf stays quiet; sensors unaffected |
| THE WALL | fail2ban + a `fail2ban-client` sudo grant | Wall pill shows ARMING |
| IP bounce | pkexec policy for firewall-cmd | Bounce button prompts, still works if granted |
| Geo enrichment | DB-IP Lite city/ASN mmdb in `~/.config/wraith_wire/geo/` (monthly refresh; resolver picks newest) | No location lines in feed |

## Install

Put the seven `.py` files anywhere (e.g. `~/.local/bin/`) and run:

    python3 wraith_wire.py

Or run headless (no UI, sensors only — ideal for a systemd user
service):

    python3 wraith_wire.py --headless

On first run Wraith creates `~/.config/wraith_wire/` with a virgin
casebook, empty registries, and a sealed persistence baseline of
*your* system files. Nothing phones home except the ntfy topic
you configure.

## The crew

| Script | Role |
|---|---|
| wraith_wire.py | The console: sensors, escalation, IP intelligence, UI |
| wraith_listener.py | Voice-command ears (optional; needs Piper) |
| wraith_banter.py | Oracle dialog engine |
| wolf_triage.py | Wolf triage (needs a local LLM endpoint) |
| wraith_dawn_report.py | Morning briefing generator |
| wraith_organic.py | Organic ambient events |
| oracle_common.py | Shared casebook library (imported by core + sidecars) |
| ssh_sim.py | SSH handshake simulator (the Forge speaks a true sshd) |
| wraith_repair.py | Doctor: verifies dependencies (piper, voices) |

Wraith is deliberately conservative about its Oracle brain: if the
local LLM endpoint is missing, sensors keep running and the console
simply stays quieter. Missing Piper voices degrade to silent mode.
It fails soft, always.

## Doctrine

- Watch, record, warn. Evidence files before side effects.
- One Wraith per machine (singleton guard) — desktop and headless
  service share the same ports.
- Greylisting exists because a warning is not an accusation.

## Ethics

Built for watching **your own** machines and networks. Pointing it
at systems you don't own or administer is against its design intent
and likely your local law.

---

Written by Pegasus, with Lumo (Proton AI). If you protect people and
can use this, take it.
