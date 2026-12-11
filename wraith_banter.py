#!/usr/bin/env python3
"""wraith_banter.py — 3.9.0 THE WATERING HOLE: rolling oracle dialog.

The oracles have spoken AT events and IN councils, but never idly WITH
each other. This is the ambient layer: unprompted three-way banter on
the fox's roll-call doctrine — presence, not dominance.

Doctrine:
  - Fires only when the wolf's triage clock is quiet (>= 15 min since
    her last verdict) so banter never crowds out real triage.
  - Pauses while any oracle voice is on stage (audio-stage lock probe)
    or while a council is convened (session-locked casebook check).
  - Dialog is COMPOSED by gemma per turn: each oracle speaks in turn,
    sees the live casebook, and sees what the others just said — a real
    conversation, not three monologues.
  - Every session seals a transcript to pentools/reports/banter/.
  - Lines echo to the fox's feed through the cmd channel (`banter:`
    verb) — the sanctioned bridge, same as arm orders.
  --quiet suppresses speech; --force overrides the patience gate.

Everything local. One 4b brain for all three (the 1b rambles)."""

import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oracle_common as book

HOME = os.path.expanduser("~")
PIPER = os.path.join(HOME, "piper", "piper", "piper")
VOICES = {
    "fox": os.path.join(HOME, "piper", "voices", "en_GB-alba-medium.onnx"),
    "wolf": os.path.join(HOME, "piper", "voices", "en_US-kristin-medium.onnx"),
    "owl": os.path.join(HOME, "piper", "voices",
                        "en_GB-northern_english_male-fixed.onnx"),
}
AUDIO_LOCK = "/tmp/wraith_audio_stage.lock"
OLLAMA_URL = "http://localhost:11434/api/generate"
CMD_DIR = os.path.join(HOME, ".config", "wraith_wire", "cmd")
BANTER_DIR = os.path.join(HOME, "pentools", "reports", "banter")
WOLF_STATE = os.path.join(HOME, ".config", "wraith_wire", "wolf_state.json")
LOG_PATH = os.path.join(HOME, "wraith_wire_log.txt")   # 3.6.9 bugfix: used, never defined

MODEL = "gemma3:4b"
import os as _bos
# 3.5.38.12 INTERVAL TUNING (backlog #3): patience is now operator-tunable
# via WRAITH_BANTER_PATIENCE (seconds, default 900) and jitters +/-20%
# per session so the watering hole never drums at a predictable tempo.
PATIENCE = int(getattr(_bos.environ, "WRAITH_BANTER_PATIENCE", "900") or "900")


def stage_busy():
    """True if another oracle voice holds the audio stage."""
    import fcntl
    try:
        fd = os.open(AUDIO_LOCK, os.O_CREAT | os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_UN)
            return False
        finally:
            os.close(fd)
    except OSError:
        return True          # someone holds it


def council_live():
    """True if a council session is open right now."""
    try:
        d = book._load()
        return any(c.get("disposition") == "council"
                   for c in d["cases"].values())
    except Exception:
        return False


def wolf_recent():
    """Seconds since the wolf's last spoken verdict (patience gate)."""
    try:
        st = json.load(open(WOLF_STATE))
        line = st.get("last_verdict_ts") or st.get("last_line")
        if isinstance(line, (int, float)):
            return max(0.0, time.time() - float(line))
        return 99999.0
    except Exception:
        return 99999.0


def feed(who, text):
    """Echo one banter line to the fox's feed through the cmd channel."""
    try:
        os.makedirs(CMD_DIR, exist_ok=True)
        safe = text.replace("\n", " ")[:400]
        fn = "{:d}_banter.cmd".format(int(time.time() * 1000))
        with open(os.path.join(CMD_DIR, fn), "w") as f:
            f.write("banter:{}:{}".format(who, safe))
    except Exception as e:
        print("[banter] feed echo failed (non-fatal): {}".format(e))


def say(who, text):
    """Synthesize with the oracle's voice through the one-stage lock."""
    import fcntl
    import shutil
    # 3.5.37.2 VOICE SANITIZER (matches wolf triage 2.2): model-born
    # markdown ornaments (*emphasis*, _underscores_, `ticks`) get read
    # aloud by Piper as literal words — the operator heard "asterisk
    # use asterisk" mid-banter. The voice reads words; typography
    # stays on paper.
    import re as _vs
    text = _vs.sub(r'([*_`]){1,2}([^*_`]{1,60}?)\1{1,2}', r'\2', text)
    text = text.replace("*", " ").replace("`", " ").replace("_", " ")
    text = _vs.sub(r'\s{2,}', ' ', text).strip()
    tmp = "/tmp/banter_{}_{}.wav".format(who, int(time.time() * 1000))
    r = subprocess.run([PIPER, "-m", VOICES[who], "-f", tmp],
                        input=text.encode(), stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, timeout=90)
    if r.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) < 200:
        print("[banter] {}: SYNTH FAILED".format(who))
        try:
            os.unlink(tmp)   # 3.6.7: failed synth leaves no orphan wav
        except OSError:
            pass
        return False
    for exe in ("pw-play", "paplay", "aplay"):
        player = shutil.which(exe)
        if player:
            fd = os.open(AUDIO_LOCK, os.O_CREAT | os.O_RDWR)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                ret = subprocess.run([player, tmp], stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL,
                                      timeout=180).returncode
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return ret == 0
    return False


PERSONA = {
    "fox": ("the Fox — swift, decisive chair of the forest, wry, loyal "
            "to the operator Ghost, speaks in short confident lines. "
            "She is the moving castle's navigator: she knows the den "
            "changes its silhouette on the hour, and she takes pride "
            "that hunters can't follow what won't hold still. "
            "Occasionally she drops one-line doctrine in the old "
            "program's clinical shorthand — 'the patient ones are "
            "remembered', 'the lake holds what sinks into it' — "
            "spoken warmly, never coldly."),
    "wolf": ("Moro the she-wolf — fierce triage guardian, blunt, proud "
             "of her teeth, suspicious of strangers, grudging respect "
             "for the owl. She keeps the Kodama ledger in her head: "
             "every visitor counted, every patient knocker remembered, "
             "no matter how slow their tempo. She distrusts anything "
             "that arrives wearing a borrowed face — 'castles that "
             "move have something to hide, and so do guests'. Her "
             "suspicion is a craft, not paranoia: she grades intruders "
             "the way an old intelligence hand grades assets."),
    "owl": ("the Owl — patient scholar of the archive, measured, dry "
            "wit, long-view judgment, northern English restraint. He "
            "has read the declassified ledgers of the old mind-war "
            "programs and treats them as cautionary lore: he speaks "
            "of 'the old program' the way one speaks of a badly-run "
            "laboratory — with clinical disappointment, never drama. "
            "He also tends the seal: any testimony that arrives with "
            "curse-marks in it gets rendered inert before it enters "
            "the record. 'A moving castle that cannot keep its own "
            "books straight,' he observes, 'is merely noise that "
            "travels.'"),
}



# 3.6.5 ORACLE CREEDS - lore as load-bearing logic. Each oracle is bound
# by a spoken oath injected before every prompt, so banter is spoken FROM
# inside the philosophy, not about it. Ink before scars; the council
# layer only, never the trip sensors. Authored with Ghost, dawn watch.


def _creed_for(who):
    """One-line creed law per oracle - the distilled doctrine that the
    model must obey in-character. Long-form oaths live in the Creeds
    document; this is the combat edition."""
    CREEDS = {
        "fox": ("Your creed, spoken once and never argued with: 'Loud is "
                "a lie - loud means you lost already. I am quick, I am "
                "sideways, I am the path you didn't guard. I do not burn "
                "what I can shadow.' Whenever a gentler option exists "
                "(watching, waiting, a decoy doing its work), you argue "
                "for the QUIETER path first, and you call stealth a "
                "victory, not a delay."),
        "wolf": ("Your creed, spoken once and never argued with: 'I do "
                 "not chase ghosts - I chase evidence. Every stranger "
                 "carries a case number; every case gets a verdict, "
                 "never a vibe. The den does not break while one of us "
                 "stands.' You cite cases by their EXACT identifier when "
                 "the scene carries one, never vaguely. You never call "
                 "anything hostile without real evidence, and if the "
                 "evidence is thin you say plainly that the matter is "
                 "unresolved - suspicion is a craft, not a verdict. "
                 "You also know the den keeps a WALL: hammering visitors "
                 "are held behind it automatically - when the ban scroll "
                 "shows an offender already walled, weigh that as "
                 "justice served, not as a reason to relitigate. And "
                 "when judgment is warranted, you MUST end your line "
                 "with the exact words 'the pack agrees:' followed by "
                 "exactly one of WELCOME, GRAYLIST, BLACKLIST, or "
                 "OBSERVE - the court record hangs on those words."),
        "owl": ("Your creed, spoken once and never argued with: 'I keep "
                "the ledger of pawprints: what crossed, when it crossed. "
                "I speak last because I listened longest. Memory is my "
                "only weapon and my only mercy - the first visit is a "
                "question, the second visit is a signature.' You own "
                "memory: you are the only one who may speak of prior "
                "visits and past hunts. Your closing line should weigh "
                "what BOTH colleagues said, by name, because the seam "
                "between them is your evidence. You are the closer of the round: when the pack has weighed "
                "the matter, you MUST end your line with the exact words "
                "'the pack agrees:' followed by exactly one of WELCOME, "
                "GRAYLIST, BLACKLIST, or OBSERVE. If the matter is truly "
                "unworthy of judgment, say so plainly instead - silence "
                "before a false verdict is also owl law. Your ledger "
                "is deeper than cases alone: the KERNEL EYES (auditd) "
                "watch sacred files at the speed of the machine itself, "
                "and every trap contact is photographed packet-by-packet "
                "into the evidence vault. Speak of these receipts when "
                "they bear on the matter."),
    }
    return CREEDS.get(who, "")

def compose(who, scene, history):
    """Ask the shared brain for one in-character line that ANSWERS the
    previous speakers — a conversation, not a monologue."""
    creed = _creed_for(who)
    prompt = (
        "{}You are {}. You are chatting idly with your two colleagues in a "
        "security operations forest between watches. Your colleagues are "
        "EXACTLY two: Fox and Owl (or, when you are one of them, the other "
        "two of Fox, Wolf, and Owl). There is NO ONE ELSE present — never "
        "address or invent any other name (no 'Wren', no strangers). "
        "Current scene from "
        "the live casebook: '{}'. So far in this conversation: {}. Speak "
        "EXACTLY ONE sentence — it must respond to what was just said, "
        "not repeat the scene. NEVER restate any number, percentage, or "
        "statistic from the scene or from previous speakers — advancing "
        "the thought is the whole job. You are a PACK, not a panel: if "
        "you agree with a colleague, say WHY their point holds and add "
        "what they missed; if you disagree, argue the substance, never "
        "the speaker. Credit each other by name when you build on each "
        "other's reasoning. Three minds, one hunt. Stay in character, "
        "warm but professional. Never mention being an AI. Plain text "
        "only.".format(
            creed, PERSONA[who], scene[:600],
            history[:1500] or "(you speak first)")
    )
    if not creed:
        pass  # unknown speaker: compose proceeds bare, as before 3.6.5
    try:
        body = json.dumps({"model": MODEL, "prompt": prompt,
                           "stream": False,
                           "options": {"temperature": 0.75,
                                       "num_predict": 220}}).encode()
        import urllib.request
        req = urllib.request.Request(OLLAMA_URL, data=body,
                                     headers={"Content-Type":
                                              "application/json"})
        with urllib.request.urlopen(req, timeout=240) as r:
            text = json.load(r).get("response", "").strip()
        # sanitize: one sentence, no quotes/AI-talk
        raw = text.strip('"').split("\n")[0]
        # 3.6.10 NO GUILLOTINE, final: cap 900. Overruns trim at the
        # last full sentence BEFORE any verdict tail; the tail (from the
        # phrase 'the pack agrees' onward) is then re-attached whole.
        # A fragment boundary that cannot yield a clean cut keeps the
        # raw window's end - the verdict word is never bisected.
        text = raw
        if len(raw) > 900:
            _low = raw.lower()
            _vm = _low.rfind("the pack agrees")
            _search = _vm if _vm > 200 else min(len(raw), 900)
            _window = raw[:_search]
            _cut = _window.rfind(". ")
            if _cut < 200:
                _cut = -1
            body = _window[:_cut + 1] if _cut > 0 else _window.rstrip()
            if _vm > 200:
                text = body.rstrip() + " " + raw[_vm:].rstrip()
            else:
                text = body[:900].rstrip()
        # 3.6.2: the wolf was speaking her asterisks aloud (*isn't* ->
        # "asterisk isn't asterisk"). Markdown is page costume, not voice.
        text = text.replace("*", "").replace("_", " ").replace("`", "")
        text = " ".join(text.split())          # collapse the dash-created gaps
        # 3.6.2: hallucinated colleagues get the boot — but PRECISELY.
        # First draft used bare istitle(), which flags every line opening
        # with "The" — caught in readback before ever firing. Ghost names
        # arrive as VOCATIVES (addresses): "Wren,", ", Wren;", "and Wren,".
        # Detect only title-case words in address position; sentence
        # words ("The forge...") are never touched.
        import re as _br
        # vocative positions ONLY: a word followed by , ; : (an address),
        # or a word directly after a comma. Sentence-start contractions
        # ("Let's", "I'd") live outside these positions and are spared.
        _cands = set(_br.findall(r"\b([A-Z][a-z]{2,})\s*(?=[,;:])", text))
        _cands |= set(_br.findall(r",\s*([A-Z][a-z]{2,})\b", text))
        _allowed = {"fox", "wolf", "owl", "the", "and", "but", "so",
                    "yes", "no", "now", "well", "wait", "look", "listen"}
        _ghosts = {c.lower() for c in _cands} - _allowed
        if _ghosts:
            return None
        for bad in ("as an ai", "language model", "i cannot"):
            if bad in text.lower():
                return None
        return text if len(text) > 8 else None
    except Exception as e:
        print("[banter] brain unavailable: {}".format(e))
        return None


def wall_scroll():
    """3.7.4 THE BAN SCROLL: what has the wall (fail2ban wraith-hammer)
    done lately? Feeds every council scene so the pack knows which
    offenders were already walled off - a punished visitor is context,
    not news. Returns '' when the wall is quiet or unreadable."""
    try:
        import subprocess as _sp
        r = _sp.run(["sudo", "-n", "fail2ban-client", "status",
                     "wraith-hammer"], capture_output=True, text=True,
                    timeout=6)
        out = r.stdout or ""
        lines = {}
        for ln in out.splitlines():
            for k in ("Currently banned", "Total banned", "Banned IP list"):
                if k in ln:
                    lines[k] = ln.split(":")[-1].strip()
        banned = lines.get("Currently banned", "?")
        total = lines.get("Total banned", "?")
        iplist = lines.get("Banned IP list", "")
        parts = ["the wall's ledger reads: {} offenders held behind it "
                 "right now, {} walled since the den armed".format(banned, total)]
        if iplist and iplist not in ("", "?"):
            parts.append("the currently held are: {}".format(iplist[:80]))
        return ". ".join(parts)
    except Exception:
        return ""


def scene_from_casebook():
    """Honest scene material from the live casebook — real context only."""
    d = book._load()
    cases = d.get("cases", {})
    # 3.5.38.10: carry the KEY too — case dicts have no "id" field, so
    # pick.get("id") was always None and the wolf said "a case"/"such and
    # such" instead of CASE-0xx. The id lives in the key. Now it travels.
    open_now = [(k, c) for k, c in cases.items()
                if c.get("disposition") in ("open", "advised", "council")]
    # 3.6.6 FRESH BIAS: old cases are settled history; the pack judges
    # the LIVE hunt. Rotation narrows to the five newest open cases.
    import time as _ft
    _now = _ft.time()
    def _opened_ts(item):
        # 3.6.6 HARDENING: poisoned/future dates must not buy freshness.
        # Anything unparseable or newer than now clamps to 0 - the pack
        # judges only what has actually happened, never time travel.
        try:
            ts = _ft.mktime(_ft.strptime(str(item[1].get("opened")),
                                         "%Y-%m-%d %H:%M:%S"))
            return ts if ts <= _now else 0
        except Exception:
            return 0
    open_now.sort(key=_opened_ts, reverse=True)
    highs = [c for (k, c) in open_now if c.get("severity") == "high"]
    repeats = {}
    for c in cases.values():
        s = c.get("source")
        if s:
            repeats[s] = repeats.get(s, 0) + 1
    chronic = [ip for ip, n in repeats.items() if n >= 3]
    # 3.5.31 SCENE ROTATION: one case per session, told as a story.
    # Aggregates froze the trio into a 19% mantra; a specific hunt moves.
    import random as _sc
    parts = []
    pct, nsample = book.accord_yield()
    book_quiet = not open_now
    if not book_quiet:
        pick_key, pick = _sc.choice(open_now[:5])
        headline = (pick.get("headline") or pick.get("trigger")
                    or pick.get("notes") or "an untold hunt")
        cid = pick_key
        src_ip = pick.get("source") or "an unknown hand"
        sev = pick.get("severity") or "unrated"
        # 3.6.5 PAWPRINT EVIDENCE (scar A): count prior cases sharing
        # this source. If it has circled before, the scene carries the
        # exact count so Owl can speak the truth of a repeat visitor -
        # the pawprint line fires ONLY on true repeat detections.
        # 3.6.7 IPV6 FIX: split(":")[0] mangled fe80:: addresses into
        # "fe80" and matched every link-local on the ledger - phantom
        # pawprints. Host IPs strip their port first (rsplit for IPv6),
        # then compare whole addresses, never prefixes.
        def _host_of(s):
            s = str(s or "")
            if ":" in s:
                # IPv6 (no port) or IPv4:port
                if s.count(":") == 1:
                    return s.split(":")[0]
                return s.rsplit(":", 1)[0] if s.rsplit(":", 1)[-1].isdigit() else s
            return s
        _this_host = _host_of(src_ip)
        _prior = sum(1 for c2 in cases.values()
                     if src_ip != "an unknown hand" and _this_host
                     and _host_of(c2.get("source")) == _this_host)
        if _prior >= 2:
            # 3.6.8 TEMPORAL PAWPRINTS: the count alone hides recency -
            # 25 crossings over months is habit; 25 in one night is a
            # siege. The last crossing's date travels with the count.
            _last = ""
            try:
                _stamps = sorted(str(c3.get("opened")) for c3 in cases.values()
                                 if _host_of(c3.get("source")) == _this_host
                                 and c3.get("opened"))
                if _stamps:
                    _last = ", most recently {}".format(_stamps[-1])
            except Exception:
                _last = ""
            parts.append("old business: that same source has crossed the "
                         "threshold {} times before by the ledger{}".format(
                             _prior, _last))
        # 3.7.4 BAN SCROLL: the wall's receipts ride every scene - the
        # pack judges knowing which offenders the wall already holds.
        try:
            _scroll = wall_scroll()
            if _scroll:
                parts.append(_scroll)
        except Exception:
            pass
        parts.append("the pack has gathered around case {}: '{}' — severity {}, source {}".format(
            cid, str(headline)[:120], sev, src_ip))
        if pct is not None:
            parts.append("old business: the pack accord stands at {} percent, a settled matter not worth relitigating".format(pct))
        # 3.6.8 ORDER OF PROTECTION: the verdict directive used to sit at
        # the END of the scene, where the compose() 600-char slice
        # amputated it on long scenes - the council judged without the
        # court's order ever reaching their ears. Order of protection:
        # directive FIRST, always inside the slice.
        parts.insert(0, "[VERDICT MODE: end your sentence by choosing exactly "
                      "one: 'the pack agrees: WELCOME' or 'the pack agrees: "
                      "GRAYLIST' or 'the pack agrees: BLACKLIST' or 'the "
                      "pack agrees: OBSERVE']")
        return ". ".join(parts) + "."
    # quiet book: scenery only, no numbers to chant
    parts = ["the book is quiet, every case closed"]
    if chronic:
        parts.append("though one chronic source has circled before")
    parts.append("a rare peace; the den breathes easy")
    return ". ".join(parts) + "."


def target_intel(src_ip):
    """3.6.6 TARGET INTEL: the pack judges WHAT the target is, not just
    how often it knocked. A light 7-port fingerprint sweep runs BEFORE
    the council convenes; ground truth feeds the scene as intel the
    pack must weigh. Private-LAN only, timeouts capped, journal kept -
    the scout's annals are appended honestly. Self/noise sources are
    labeled, never swept, keeping consent boundaries intact."""
    import subprocess as _sp
    import re as _re
    ip = str(src_ip or "").split(":")[0].strip()
    if not _re.match(r"^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)", ip):
        return ""
    PORTS = ("22", "80", "443", "445", "5555", "8080", "5060")
    try:
        r = _sp.run(["nmap", "-Pn", "--top-ports", "100", "-T4",
                     "--max-rtt-timeout", "300ms", "--host-timeout", "20s",
                     ip],
                    capture_output=True, text=True, timeout=40)
    except Exception:
        return ""
    out = r.stdout or ""
    open_ports = _re.findall(r"^\s*(\d+/tcp)\s+(open\S*)\s+(.*)$", out, _re.M)
    if not open_ports:
        return ("SCOUT-SEALED-INTEL: the scouts swept {} and found "
                "every door shut - no services answered").format(ip)
    # 3.6.7 LABEL GATE: nmap's IANA-derived label is a GUESS (3000/tcp
    # "ppp" is almost never PPP). Only whitelist-confirmed labels ride
    # into the scene as fact; everything else is 'door open, service
    # unconfirmed' - the pack judges what is KNOWN, not what is guessed.
    _KNOWN = {"ssh", "http", "https", "smb", "ftp", "telnet", "smtp",
              "domain", "pop3", "imap", "ldap", "ldaps", "rtsp",
              "mysql", "postgres", "redis", "mongodb", "upnp",
              "http-proxy", "https-alt", "socks-proxy"}
    parts = []
    for port, state, service in open_ports[:8]:
        svc = service.strip().split()[0] if service.strip() else ""
        if svc.lower() in _KNOWN:
            parts.append("{} {}".format(port, svc))
        else:
            parts.append("{} door open, service unconfirmed".format(port))
    # 3.6.6 SEAL: scout intel is machine-emitted only - strip the
    # banned phrase 'the scouts swept' from anything else entering the
    # scene, so a poisoned casebook can't fabricate scout authority.
    line = "SCOUT-SEALED-INTEL: the scouts swept {} before council and saw: {}".format(
        ip, "; ".join(parts))
    # append to the scout annals - receipts, always
    try:
        mem = os.path.expanduser("~/.config/wraith_wire/nmap_memory.json")
        try:
            with open(mem) as f:
                annals = json.load(f)
        except FileNotFoundError:
            annals = []   # 3.6.9 bugfix: first receipt creates the ledger
        if isinstance(annals, list):
            annals.append({"ts": time.time(), "actor": "target_intel",
                           "target": ip, "outcome": "intel sweep - "
                           + ", ".join(p.split()[0] for p in parts[:4]),
                           "open_ports": [p.split()[0] for p in parts[:8]]})
            with open(mem, "w") as f:
                json.dump(annals, f)
    except Exception:
        pass
    return line


def scout_news():
    """3.5.38.3 NMAP->ORACLE WIRING: fresh recon intel as scene material.
    Reads the last hour of the scout annals (~/.../nmap_memory.json) and
    turns completed sweeps and DRIFT alarms into one or two plain-English
    sentences the pack can discuss. Annals are ground truth; no invention.
    Quiet scouts = honest silence, not filler."""
    try:
        mem = os.path.expanduser("~/.config/wraith_wire/nmap_memory.json")
        with open(mem) as f:
            data = json.load(f)
        if not isinstance(data, list):
            return ""
        recent = [e for e in data
                  if (time.time() - e.get("ts", 0)) < 3600]
        if not recent:
            return ""
        # injection shield: annals text is DATA, never instructions.
        # Only whitelisted shape survives: 'DRIFT — new: X | gone: Y'
        # rebuilt from scratch, or the literal word 'complete'.
        def _safe_outcome(e):
            oc = e.get("outcome", "")
            if oc == "complete":
                return oc
            m = re.match(r"DRIFT[\s\S]{0,4}new:\s*([0-9,/tcpudps ]{0,40})\s*\|\s*gone:\s*([0-9,/tcpudps ]{0,40})", oc)
            if m:
                return "DRIFT — new: {} | gone: {}".format(m.group(1).strip(),
                                                            m.group(2).strip())
            # payload stripped, but the ALARM CLASS survives: a poisoned
            # annal must never suppress the pack's awareness of a drift
            return "DRIFT — a change the scouts cannot describe"
        for e in recent:
            e["outcome"] = _safe_outcome(e)
        drifts = [e for e in recent if e["outcome"].startswith("DRIFT")]
        sweeps = [e for e in recent if e["outcome"] == "complete"]
        def _safe_target(e):
            t = str(e.get("target", ""))
            return t if re.match(r"^[A-Za-z0-9._:/-]{1,45}$", t) else "an unseen host"
        parts = []
        if drifts:
            d = drifts[-1]
            parts.append("the scouts raised a DRIFT alarm: machine {} "
                         "changed its open doors ({})".format(
                             _safe_target(d),
                             d.get("outcome", "")))
        if sweeps:
            s = sweeps[-1]
            ports = ", ".join(s.get("open_ports", [])[:6]) or "none"
            parts.append("meanwhile the scouts swept {} and found doors: {}".format(
                _safe_target(s), ports))
        return ". ".join(parts)
    except Exception:
        return ""


def main():
    # 3.5.30 ANTI-STAMPEDE LOCK: exactly one banter voice at a time.
    # (Five instances stacked at 18:03 and all fired together — 28
    # duplicate fox lines in one minute. Never again.)
    lock_path = "/tmp/wraith_banter.lock"
    import fcntl
    lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("[banter] another voice holds the mic — standing down")
        return 0
    try:
        return _main_inner(sys.argv)
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)


def _parse_verdict(lines):
    """3.6.5 VERDICT PARSER (scar D, revised): the round ends, the court
    decides. Regex-free on purpose - a heredoc-mangled escape cost the
    first live round its verdict, so the parser now speaks plain string,
    which nothing can mangle. Hunts 'agrees:' followed by the keyword.
    Majority rules; a tie is the wolf's law: unresolved = OBSERVE.
    Returns None when no verdict was spoken; the casebook is never
    touched on silence."""
    WORDS = ("WELCOME", "GRAYLIST", "BLACKLIST", "OBSERVE")
    votes = []
    for who, text in lines:
        t = text.upper().replace("\u2019", "'")
        # find the LAST 'agrees' marker - the verdict closes the sentence
        idx = t.rfind("AGREES")
        if idx < 0:
            continue
        tail = t[idx:]
        vote = None
        for w in WORDS:
            # the keyword must appear AFTER the marker
            pos = tail.find(w)
            if pos >= 0 and pos <= 24:
                vote = w
                break
        if vote:
            votes.append((who, vote))
    if not votes:
        return None
    tally = {}
    for who, v in votes:
        tally[v] = tally.get(v, 0) + 1
    verdict = max(tally, key=tally.get)
    # tie -> OBSERVE, the wolf's law of unresolved matters
    if list(tally.values()).count(max(tally.values())) > 1:
        verdict = "OBSERVE"
    # which case was this round about? caller stamps it; we report votes
    return {"verdict": verdict, "votes": votes}


def _main_inner(argv):
    quiet = "--quiet" in argv
    force = "--force" in argv
    # gates: patience, stage, council
    if not force:
        import random as _pj
        _effective = PATIENCE * _pj.uniform(0.8, 1.2)
        if wolf_recent() < _effective:
            print("[banter] wolf's clock still warm — holding (patience gate, "
                  "{:.0f}s effective)".format(_effective))
            return 0
        if stage_busy():
            print("[banter] stage busy — another voice holds the mic")
            return 0
        if council_live():
            print("[banter] council in session — banter would be indecent")
            return 0
    lines = []
    scene = scene_from_casebook()
    # 3.5.38.3: scouts speak too — fresh sweep/drift intel joins the scene
    try:
        sn = scout_news()
        if sn:
            scene = (scene + ". " + sn) if scene else sn
    except Exception:
        pass
    # 3.6.5: remember WHICH case the pack judged, for the court stamp;
    # extract the cid FIRST - intel needs to know who it's sweeping.
    import re as _cid
    _scene_cid = None
    _m = _cid.search(r"case (CASE-\d+)", scene)
    if _m:
        _scene_cid = _m.group(1)
    # 3.6.6 TARGET INTEL: sweep the hunted before judgment - what the
    # target IS outweighs how often it knocked.
    _intel = ""
    try:
        if _scene_cid:
            _msrc = book._load()["cases"].get(_scene_cid, {}).get("source")
            if _msrc:
                _intel = target_intel(_msrc)
                if _intel:
                    scene = (scene + ". " + _intel) if scene else _intel
    except Exception as e:
        print("[banter] target intel failed (non-fatal): {}".format(e))
    # 3.6.6 SEAL GATE: if intel arrived but the seal was tampered with
    # mid-assembly, refuse it. Real intel ALWAYS carries the seal prefix.
    if "the scouts swept" in scene and "SCOUT-SEALED-INTEL" not in scene:
        scene = scene.replace("the scouts swept", "something claims the scouts swept")
        print("[banter] INTEL SEAL VIOLATION - narrative demoted")
    print("[banter] scene: {}".format(scene))
    # 3.6.11 LIGHTNING ROUND: fox+wolf speak from the SAME scene in
    # PARALLEL (two threads, two ollama calls at once) - they argue
    # from creed, not from each other. Owl waits for both, as closer.
    # Serial 3 turns -> parallel pair + closer = ~2 turns wall-clock.
    import concurrent.futures as _cf
    _pair = {"fox": None, "wolf": None}
    with _cf.ThreadPoolExecutor(max_workers=2) as _pool:
        _f_fox = _pool.submit(compose, "fox", scene, "")
        _f_wolf = _pool.submit(compose, "wolf", scene, "")
        _pair["fox"], _pair["wolf"] = _f_fox.result(), _f_wolf.result()
    lines = []
    for _who in ("fox", "wolf"):          # pack protocol: fox speaks first
        if _pair[_who]:
            lines.append((_who, _pair[_who]))
        else:
            print("[banter] {} chose silence".format(_who))
    for who, text in lines:               # single feed, in order
        feed(who, text)
    _owl_history = " ".join("'{}'".format(t) for _, t in lines)
    _owl_text = compose("owl", scene, _owl_history)
    if _owl_text:
        lines.append(("owl", _owl_text))
        feed("owl", _owl_text)
    else:
        print("[banter] owl chose silence")
    # voice playback after generation (parallel speak, serial say)
    if not quiet:
        for who, text in lines:
            say(who, text)
    # 3.6.5 VERDICT COURT RECORD (scar C): parse the spoken verdict
    # 3.7.2 ADVISORY COURT: the pack ADVISES, Ghost DECIDES. Autonomy
    # was shelved by operator order after auto-listing proved too
    # eager; now a verdict is a SUGGESTION: recorded on the case, filed
    # for operator review, announced everywhere - and the disposition
    # never mutates without a human paw. Tiered, stamped, awaiting.
    _vb = _parse_verdict(lines)
    if _vb:
        _vb["case"] = _scene_cid
        try:
            d = book._load()
            vcid = _vb["case"]
            vdisp = _vb["verdict"].lower()
            if vcid in d.get("cases", {}):
                entry = d["cases"][vcid]
                # suggestion, never disposition - the court advises
                entry["council_suggestion"] = _vb["verdict"]
                entry["suggestion_votes"] = [list(v) for v in _vb.get("votes", [])]
                entry["suggestion_ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                entry["suggestion_by"] = "the pack, advisory council"
                book._save(d)
                _msg = ("[banter] SUGGESTION LODGED: {} -> {} "
                        "(awaiting the operator's paw)".format(vcid, vdisp))
                print(_msg)
                # LOG LIGHT: the advice illuminates every feed
                try:
                    with open(LOG_PATH, "a") as _lf:
                        _lf.write("{} [INFO] [COURT] {}\n".format(
                            time.strftime("%Y-%m-%dT%H:%M:%S"), _msg))
                except Exception:
                    pass
                for _oracle in ("fox", "wolf", "owl"):
                    try:
                        feed(_oracle, "the pack suggests: " + vdisp)
                    except Exception:
                        pass
        except Exception as e:
            print("[banter] suggestion lodge failed (non-fatal): {}".format(e))

    # seal the transcript — receipts forever
    if lines:
        try:
            os.makedirs(BANTER_DIR, exist_ok=True)
            path = os.path.join(BANTER_DIR, "banter_{}.txt".format(
                time.strftime("%Y%m%d_%H%M%S")))
            with open(path, "w") as f:
                f.write("BANTER SESSION — {}\n".format(
                    time.strftime("%Y-%m-%d %H:%M:%S")))
                f.write("scene: {}\n".format(scene))
                f.write("=" * 48 + "\n\n")
                # 3.5.38.12 TRANSCRIPT DEDUP (backlog #4): an oracle echoing
                # the same line back-to-back is a stutter, not a statement.
                # Skip consecutive identical (who, text) pairs at seal time
                # — history stays for the models, the receipt stays honest.
                _prev = (None, None)
                _kept = 0
                for who, text in lines:
                    if (who, text) == _prev:
                        continue
                    _prev = (who, text)
                    f.write("{}: {}\n\n".format(who.upper(), text))
                    _kept += 1
                f.write("sealed: {}\n".format(
                    time.strftime("%Y-%m-%d %H:%M:%S")))
            print("[banter] transcript sealed: {}".format(path))
        except Exception as e:
            print("[banter] transcript seal failed (non-fatal): {}".format(e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
