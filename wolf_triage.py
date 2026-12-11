#!/usr/bin/env python3
"""
THE WOLF — Moro, the middle oracle of the Wraith Wire forest.

Doctrine of the three speeds (operator's architecture):
  Fox    (wraith_wire.py) : reflex    — reacts in milliseconds, deterministic
  Wolf   (THIS SCRIPT)    : triage    — bridges the gap, 2-15 seconds, local
  Owl    (owl_analyst.py) : judgment  — full case review, 60-90s+ deliberation

Trigger: reads the wire's own trip journal for NEW entries since the last
scan; any fresh TRIP/WARN becomes her brief spoken triage verdict through
the one-stage audio lock. When there is nothing new, she stays silent —
a wolf who cries wolf is no wolf at all.

Personality: Moro, the she-wolf. Fierce, terse, protective. Her voice is
kristin-medium (operator-auditioned, crash-test-passed). She speaks
 SENTENCES, not essays — the deep analysis is the owl's meal, not hers.
Everything stays local: Ollama gemma3:1b (806MB, ~2s), zero cloud.
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.request

HOME = os.path.expanduser("~")
LOG_PATH = os.path.join(HOME, "wraith_wire_log.txt")
STATE_PATH = os.path.join(HOME, ".config", "wraith_wire", "wolf_state.json")
REPORT_DIR = os.path.join(HOME, "pentools", "reports")

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL = "gemma3:1b"          # fastest local brain; triage, not essays
MAX_EVENTS_PER_CONSULT = 8   # wolf reads the last burst, not the whole night
OWL_WAKE_COOLDOWN = 900      # 3.6.0: min seconds between HER owl-summons —
                             # the professor is expensive (75s); a noisy night
                             # must not drag him out of bed every few minutes.

PIPER = os.path.join(HOME, "piper", "piper", "piper")
VOICE = os.path.join(HOME, "piper", "voices", "en_US-kristin-medium.onnx")
AUDIO_LOCK = "/tmp/wraith_audio_stage.lock"   # one-stage rule — shared with fox & owl


def tail_trips(limit_hours=1, exclude_older_than=None):
    """Read new TRIP/WARN events from the wire's log since the last scan."""
    if not os.path.exists(LOG_PATH):
        return []
    events = []
    cutoff = time.time() - limit_hours * 3600
    try:
        with open(LOG_PATH, errors="replace") as f:
            for line in f:
                if "[TRIP]" not in line and "[WARN]" not in line:
                    continue
                # timestamps like 2026-12-05T09:35:00.000000
                ts_part = line.split(" ")[0]
                try:
                    ts = time.mktime(time.strptime(ts_part, "%Y-%m-%dT%H:%M:%S.%f"))
                except ValueError:
                    continue
                if ts < cutoff:
                    continue
                events.append(line.rstrip())
    except OSError:
        return []
    if exclude_older_than:
        events = [e for e in events if e > exclude_older_than]
    events = events[-MAX_EVENTS_PER_CONSULT:]
    return events


def load_state():
    try:
        with open(STATE_PATH) as f:
            return json.load(f)
    except Exception:
        return {"last_line": ""}


def save_state(state):
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, STATE_PATH)


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oracle_common as book   # the joint casebook of the three minds


def classify_severity(events):
    """Wolf's own grading: raid-scale activity = high, single knock = medium,
    test noise / localhost = low."""
    joined = " ".join(events).lower()
    n = len(events)
    if n >= 4 or "sweep" in joined or "forge" in joined and "credentials" in joined:
        return "high"
    if "local process" in joined or "test" in joined or "192.168." in joined:
        return "low"
    return "medium"


def consult(events):
    """Ask the local wolf-brain for a terse triage verdict, informed by the
    shared casebook — she recognizes repeat offenders now."""
    priors = []
    try:
        ip_guess = None
        for chunk in events[-1].split():
            if chunk.count(".") == 3 and chunk[0].isdigit():
                ip_guess = chunk.strip(".:")
                break
        if ip_guess:
            priors = book.prior_cases(ip_guess)
    except Exception:
        pass
    # 3.5.37 PACK DOCTRINE — structural cooperation rules, injected
    # into every triage prompt: build on colleagues' reasoning, credit
    # by name, argue substance not speakers.
    pack_rules = (
        "\nPACK RULES: You are a PACK, not a panel. If the Fox's catch "
        "is sound, say what it tells you that she could not see from "
        "her fast post. If you disagree with a colleague, argue the "
        "substance, never the speaker. If an early ruling from the "
        "professor is mentioned in the alerts, treat it as citable "
        "precedent — build your verdict on top of it, do not summon "
        "him again.\n")
    prior_lines = ("\nPRIOR CASES for this source (you REMEMBER these):\n" +
                   "\n".join("{}: {} — {}".format(cid, c["trigger"][:60],
                                                  c["disposition"])
                             for cid, c in priors[-3:]) if priors
                   else "")
    prompt = (
        "You are Moro, the wolf guardian of a security tripwire forest. "
        "You are the FAST triage voice between two colleagues: the Fox (who "
        "detects in milliseconds and has just raised these alerts) and the "
        "Owl (who will do the deep analysis later). Your job: react to these "
        "alerts in your own fierce, terse wolf voice. ONE or TWO sentences "
        "maximum. Reference the Fox's catch approvingly (she is your "
        "companion). If events look routine/test traffic, say so bluntly. "
        "If the PRIOR CASES section shows this source has struck before, "
        "say so with recognition, CITING THE LITERAL CASE ID exactly as "
        "printed there — for example, if the prior case is CASE-007, say "
        "'this one again — CASE-007'. NEVER say 'such-and-such' or any "
        "placeholder; the real ID from PRIOR CASES must appear in your "
        "words, digit for digit. "
        "End EVERY verdict with an operational recommendation to the Fox: "
        "either 'wake the owl' (needs deep judgment), 'I will handle it' "
        "(wolf jurisdiction), or 'stand down' (test noise). Never mention "
        "being an AI. Example tone: 'The Fox struck first. This one smells "
        "of recon. I will watch its trail. Wake the owl.'\n\n"
        "ALERTS:\n" + "\n".join(events[-6:]) + prior_lines + pack_rules
    )
    body = json.dumps({
        "model": MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.5, "num_predict": 60},
    }).encode()
    req = urllib.request.Request(OLLAMA_URL, data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        data = json.load(r)
    text = data.get("response", "").strip()
    # sanitize: wolves do not ramble, but verdicts need room to breathe
    if len(text) > 500:
        text = text[:500].rsplit(".", 1)[0] + "."
    # 3.5.37 PACK DOCTRINE: if the wolf called for the owl but the
    # professor's early verdict is already sealed, replace the wake-up
    # call with a credit — praising the seated judge, not summoning
    # one who is already at the bench.
    try:
        # 3.5.37.1 path fix: the owl seals to REPORT_DIR (pentools/reports),
        # not the config dir — read the seal from where the professor
        # actually writes it, else the pack-credit can never fire.
        seal = json.load(open(os.path.expanduser(
            "~/pentools/reports/owl_early_verdict.json")))
        _sv = seal.get("verdict") or {}
        # the seal's verdict is a DICT (watch list + note), not a string —
        # build the citable ruling from its fields
        if isinstance(_sv, dict):
            _note = (_sv.get("note") or "").strip()
            _watch = ", ".join(_sv.get("watch") or [])
            ruling = _note or ("watch list: " + _watch if _watch else "")
        else:
            ruling = str(_sv or "").strip()
        if ruling and "wake the owl" in text.lower():
            text = re.sub(r"wake the owl\.?", "", text,
                          flags=re.IGNORECASE).strip()
            text += (" The professor's early ruling is already on the "
                     "record — I build on it.")
    except Exception:
        pass
    if "wake the owl" not in text.lower() and "stand down" not in text.lower() \
            and "i will handle" not in text.lower() \
            and "professor" not in text.lower():
        text += " Wake the owl."   # operational close is mandatory
    return text


def speak(text):
    """Wolf voice through the one-stage audio lock (shared with fox & owl)."""
    # 2.2 VOICE SANITIZER: model-born text can carry markdown ornaments
    # (*emphasis*, _underscores_, `ticks`) and Piper reads them aloud —
    # the operator heard the wolf say "asterist." The voice reads words;
    # the typography stays on paper.
    import re as _vx
    text = _vx.sub(r'([*_`]){1,2}([^*_`]{1,60}?)\1{1,2}', r'\2', text)
    text = text.replace("*", " ").replace("`", " ").replace("_", " ")
    # 2.1 pack voice convention: IPs digit by digit
    text = book.digitize_ips(text)
    text = _vx.sub(r'\s{2,}', ' ', text).strip()
    import fcntl
    import shutil
    import tempfile
    # SECURITY PATCH (2.9.5 red-team): predictable /tmp paths are symlink
    # race bait — a local attacker pre-creates /tmp/wolf_speech.wav as a
    # symlink and the wolf's playback overwrites its target. mkstemp is
    # O_EXCL: the filename cannot be pre-planted.
    _wfd, tmp = tempfile.mkstemp(prefix="wolf_", suffix=".wav")
    os.close(_wfd)
    r = subprocess.run([PIPER, "-m", VOICE, "-f", tmp],
                        input=text.encode(), stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, timeout=60)
    if r.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) < 200:
        return False
    for exe in ("pw-play", "paplay", "aplay"):
        player = shutil.which(exe)
        if player:
            fd = os.open(AUDIO_LOCK, os.O_CREAT | os.O_RDWR)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                ret = subprocess.run([player, tmp], stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL,
                                     timeout=120).returncode
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)
            # SECURITY PATCH (2.9.5 red-team): the wolf used to abandon her
            # speech wavs in /tmp forever — an unbounded disk bleed and
            # clutter other users could read. Scrub every exit path.
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return ret == 0
    try:
        os.unlink(tmp)
    except OSError:
        pass
    return False


WOLF_ASIDES = [
    "The owl reads. The wolf waits. Impatiently.",
    "He has been turning those pages a while now. I could have smelled the answer by now.",
    "While he thinks, nothing crosses my watch.",
    "Slow feathers, sharp eyes. Take your time, old owl. The forest is mine to hold.",
    "The owl deliberates. I prowl. Between us, the night is covered.",
    "Patience is his craft. Speed is mine. The wire needs both.",
    "He weighs the evidence. I weigh the silence. Both are heavy tonight.",
    "Go on, professor. Read your papers. The teeth stay sharp meanwhile.",
]

# CROSS-REACTION BANTER: Moro replies to specific colleagues' lines.
# --about-fox: she reacts to one of the fox's announcements (pride/praise)
# --about-owl-verdict: she reacts to his sealed briefing (skeptic/approval)
WOLF_ON_FOX = [
    "Well barked, Fox. Even the leaves heard that one.",
    "Fast as ever. The Fox announces before I even finish growling.",
    "Good catch, Fox. I will add it to the trail I am already following.",
    "Sharp eyes, Foxy. She never misses a twig snapping.",
    "The Fox speaks, the forest listens. As it should be.",
    "Not bad for the smallest hunter in the wood, Fox. Not bad.",
]
# 2.9.2 --about-ember: Moro answers the case worker's briefing — the
# newest voice in the den earns the wolf's wary respect.
WOLF_ON_EMBER = [
    "Filed and flattered, Ember. Rare to see paperwork move that fast.",
    "Solid work, new blood. Now let me do the part with teeth.",
    "The Scottish one is quick. Quicker than the professor, anyway.",
    "Numbers do not lie, and neither do I — nice arithmetic, Ember.",
    "Keep the files, Ember. I will keep the trail. We split the night.",
    "Good briefing. I was already three steps down the scent, but good briefing.",
]

WOLF_ON_OWL_VERDICT = [
    "The feathered one finally landed. Only took him a season.",
    "Verbose, professor. But you are not wrong.",
    "Hmph. The owl's judgment stands. For once we agree on the hour.",
    "Long wind, long wait, right answer. Typical owl.",
    "So the scholar concurs. The wire and the book agree tonight.",
]


def aside():
    """Spoken wolf-commentary while the owl deliberates. No state change,
    no verdict — just Moro holding the stage during the long think."""
    import random
    line = random.choice(WOLF_ASIDES)
    print("[wolf] aside: {}".format(line))
    return 0 if speak(line) else 1


def react(subject):
    """Cross-reaction banter: --about-fox reacts to her announcement,
    --about-owl-verdict reacts to his sealed briefing, --about-ember
    answers the case worker's briefing (2.9.2)."""
    import random
    if subject == "fox":
        pool = WOLF_ON_FOX
    elif subject == "ember":
        pool = WOLF_ON_EMBER
    else:
        pool = WOLF_ON_OWL_VERDICT
    line = random.choice(pool)
    print("[wolf] reacts to {}: {}".format(subject, line))
    return 0 if speak(line) else 1


def main():
    if "--aside" in sys.argv:
        sys.exit(aside())
    if "--status" in sys.argv:
        # ---- v1.65 WOLF STATUS REPORT — a spoken field briefing -------
        # Reads open cases from the shared book and speaks a summary to
        # the operator on demand. The wolf's own voice, her own desk.
        d = book._load()
        open_cases = [c for c in d["cases"].values()
                      if c.get("disposition") in ("open", "advised", "council")]
        if not open_cases:
            speak("The wire is quiet, {}. No open cases. The pack rests, "
                  "but the ears stay up.".format(
                      d.get("operator", "operator")))
        else:
            lines = ["{} open case{} on the book.".format(
                len(open_cases), "s" if len(open_cases) > 1 else "")]
            for cid, c in sorted(d["cases"].items()):
                if c.get("disposition") in ("open", "advised", "council"):
                    lines.append("{}: source {}, graded {}. {}.".format(
                        cid, c.get("source", "unknown"),
                        c.get("severity", "unknown"),
                        "awaiting the owl" if c.get("disposition") == "open"
                        else "with the professor" if c.get("disposition") == "advised"
                        else "before the council"))
            speak(". ".join(lines[:4]))
        sys.exit(0)
    if "--about-fox" in sys.argv:
        sys.exit(react("fox"))
    if "--about-ember" in sys.argv:
        sys.exit(react("ember"))
    if "--about-owl-verdict" in sys.argv:
        sys.exit(react("owl"))
    if "--hunt" in sys.argv:
        # ---- 3.7.0 MOVEMENT A: THE FOCUSED HUNT -----------------------
        # Pack hunt leg: the operator (or the fox's ops menu) sends the
        # whole pack at one target; the wolf's part is a focused triage
        # on THIS source's trail, not the whole night's noise. Speaks her
        # read in her own voice; opens no case (the owl owns the deep
        # file on hunts); advances no cursor.
        ip = sys.argv[sys.argv.index("--hunt") + 1] if \
            len(sys.argv) > sys.argv.index("--hunt") + 1 else None
        if not ip:
            print("[wolf] --hunt needs a target IP")
            sys.exit(1)
        priors = book.prior_cases(ip)
        trail = [e for e in tail_trips(limit_hours=24)
                 if ip in e][-6:]
        focus = trail if trail else ["no fresh wire trail for {} in 24h "
                                     "(registry memory only)".format(ip)]
        focus = focus + ["PRIORS: {} case{} on this source in the book "
                         "({} high)".format(
                             len(priors), "s" if len(priors) != 1 else "",
                             sum(1 for _, c in priors
                                 if c.get("severity") == "high"))]
        try:
            verdict = consult(focus)
        except Exception as e:
            print("[wolf] hunt brain unavailable: {}".format(e))
            speak("The nose is blocked, but the trail is marked. "
                  "The owl will read it.")
            sys.exit(0)
        print("[wolf] hunt verdict on {}: {}".format(ip, verdict))
        speak(verdict)
        sys.exit(0)
    state = load_state()
    events = tail_trips(limit_hours=1, exclude_older_than=state.get("last_line"))
    if not events:
        print("[wolf] nothing new on the wire. The forest breathes.")
        sys.exit(0)

    print("[wolf] {} new trips/warns — Moro stirs.".format(len(events)))
    try:
        verdict = consult(events)
    except Exception as e:
        print("[wolf] brain unavailable: {}".format(e))
        sys.exit(1)
    if not verdict:
        print("[wolf] the wolf chose silence.")
        state["last_line"] = events[-1]
        save_state(state)
        sys.exit(0)

    # ---- SHARED CASE MEMORY: open the case, write her part --------------
    try:
        sev = classify_severity(events)
        src = None
        for chunk in events[-1].split():
            if chunk.count(".") == 3 and chunk[0].isdigit():
                src = chunk.strip(".:")
                break
        cid = book.new_case(src or "unknown", events[-1], sev)
        book.record_wolf(cid, verdict, sev)
        print("[wolf] case opened: {}".format(cid))
    except Exception as e:
        print("[wolf] casebook miss (non-fatal): {}".format(e))

    print("[wolf] verdict: {}".format(verdict))

    # ---- 2.1 PACK AWARENESS: if the professor has already sealed an early
    # verdict, cite it in her triage report — the wolf reports WITH the
    # owl's judgment, not beside it. Old file (>10 min) is stale counsel;
    # she ignores it and judges with her own nose.
    try:
        import datetime as _dt
        _ev_path = os.path.join(REPORT_DIR, "owl_early_verdict.json")
        if os.path.exists(_ev_path):
            age = time.time() - os.path.getmtime(_ev_path)
            if age < 600:
                with open(_ev_path) as f:
                    ev = json.load(f)["verdict"]
                _b = ev.get("bounce") or []
                _w = ev.get("watch") or []
                cite = "The professor's early verdict: "
                if _b:
                    cite += "bounce {}; ".format(", ".join(_b))
                if _w:
                    cite += "watch {}; ".format(", ".join(_w))
                cite += ev.get("note", "") or ""
                verdict = (verdict + " " + cite).strip()
                print("[wolf] citing early verdict: {}".format(ev.get("note", "")))
    except Exception as e:
        print("[wolf] early-verdict cite (non-fatal): {}".format(e))

    os.makedirs(REPORT_DIR, exist_ok=True)

    # ---- OPERATIONAL HANDOFF: her 'wake the owl' becomes real -----
    # For sessions before v1.65, the recommendation was theater — the owl
    # only woke when a human summoned him. Now she signs her own summons.
    # 2.0 fix: only when wake is her FINAL word. Her verdicts can carry
    # both phrases mid-sentence; the last recommendation is the ruling.
    # ('stand down' last = no summons, no contradiction.)
    tail_check = verdict.lower().rsplit("wake the owl", 1)[-1]
    wake_final = "wake the owl" in verdict.lower() and \
        "stand down" not in tail_check
    # ---- 3.6.0 THE SUMMONS FUSE: her wake is real, but the professor's ---
    # door does not open on every bark. Two fuses stack:
    #   (a) the singleton guard inside owl_analyst.py refuses to run if
    #       another deliberation is in session (v1.65), AND
    #   (b) this cooldown: a fresh 1b triage can land while the 4b owl is
    #       still chewing the LAST batch — the wolf must not bang on the
    #       door every 2-15s cycle just because trips kept coming.
    # Persisted in wolf_state.last_owl_wake; survives the wolf's restarts.
    now = time.time()
    try:
        last_wake = float(state.get("last_owl_wake", 0))
    except (TypeError, ValueError):
        last_wake = 0.0
    if wake_final and (now - last_wake) < OWL_WAKE_COOLDOWN:
        wake_final = False
        print("[wolf] owl-summons fused: last wake {:.0f}s ago "
              "(cooldown {})".format(now - last_wake, OWL_WAKE_COOLDOWN))
        try:
            speak("The owl already deliberates. I hold the line until he lands.")
        except Exception:
            pass
    if wake_final:
        try:
            owl_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "owl_analyst.py")
            subprocess.Popen(["setsid", "python3", owl_path, "--hours", "1"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
            state["last_owl_wake"] = now
            print("[wolf] THE OWL IS WOKEN — on her recommendation")
            try:
                speak("The owl is woken. He will weigh what I have smelled.")
            except Exception:
                pass
        except Exception as e:
            print("[wolf] owl wake failed (non-fatal): {}".format(e))
    stamp = time.strftime("%Y%m%d_%H%M%S")
    rpath = os.path.join(REPORT_DIR, "wolf_triage_{}.txt".format(stamp))
    with open(rpath, "w") as f:
        f.write("WOLF TRIAGE — {}\ntriggered by {} alerts\n"
                "----------------------------------------\n\n{}\n".format(
                    time.strftime("%Y-%m-%d %H:%M"), len(events), verdict))

    if speak(verdict):
        print("[wolf] spoken (one-stage lock respected)")
        state["last_line"] = events[-1]
        save_state(state)
    else:
        print("[wolf] voice failed — paper verdict stands, will retry on next stir")
        # do NOT advance state — retry next cycle


if __name__ == "__main__":
    main()
