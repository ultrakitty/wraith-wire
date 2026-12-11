#!/usr/bin/env python3
"""WRAITH LISTENER — offline voice assistant daemon for Wraith Wire.
Wake word: 'wraith' + command. Recognizes:
  wraith arm | wraith disarm | wraith status |
  wraith acknowledge | wraith report | wraith silence
Dispatches via command files in ~/.config/wraith_wire/cmd/
Transcripts: ~/.config/wraith_wire/voice_log
"""
import json
import os
import queue
import subprocess
import sys
import threading
import time

CMD_DIR = os.path.expanduser("~/.config/wraith_wire/cmd")
LOG = os.path.expanduser("~/.config/wraith_wire/voice_log")
RESUME_FLAG = os.path.expanduser("~/.config/wraith_wire/resume_ears")
SUSPEND_FLAG = os.path.expanduser("~/.config/wraith_wire/suspend_ears")
MODEL = os.path.expanduser("~/vosk-models/vosk-model-small-en-us-0.15")
os.makedirs(CMD_DIR, exist_ok=True)

stop_event = threading.Event()

COMMANDS = {
    "ember": ("ember", None),          # 2.9 EMBER MODE: pass phrase
    "arm": ("arm", "Grid armed by voice."),
    "disarm": ("disarm", "Standing down by voice."),
    "status": ("status", None),
    "acknowledge": ("ack", "Acknowledged by voice."),
    "ack": ("ack", "Acknowledged by voice."),
    "report": ("report", None),
    "silence": ("silence", "Voice silenced by voice. Ironic."),
    # "rise": ("rise", "App recalled from ghost mode."),  # BENCHED with Ghost Protocol
}

# Vosk transcription aliases — how the small model often mishears commands
ALIASES = {
    "garcia": "ember",          # legacy spoken name still honored
    "garcia mode": "ember",
    "amber": "ember",           # vosk small-model mishears
    "ember mode": "ember",
    "ember": "ember",
    "emberz": "ember",
    "ember's": "ember",
    "gracia": "ember",
    "gosh a": "ember",
    "gosh ahh": "ember",
    "gasa": "ember",
    "karcsi a": "ember",
    "what do we know": "ember",        # natural phrasing routes to query
    "what do you know": "ember",
    "on": "arm",        # "arm the grid" -> "on the grid"
    "calm": "arm",      # "arm" softened
    "don": "arm",
    "barm": "arm",
    "harmon": "arm",
    "disarmed": "disarm",
    "this arm": "disarm",
    "stand down": "disarm",
    "state us": "status",
    "stat us": "status",
    "statue": "status",
    "repair": "report",
    "silence us": "silence",
    "acknowledge": "ack",
    "acknowledge us": "ack",
}


def log(txt):
    try:
        with open(LOG, "a") as f:
            f.write("{} {}\n".format(time.strftime("%Y-%m-%dT%H:%M:%S"), txt))
    except OSError:
        pass


def dispatch(cmd, phrase=None):
    name = "{}_{:.0f}.cmd".format(cmd, time.time())
    path = os.path.join(CMD_DIR, name)
    with open(path, "w") as f:
        f.write(phrase if (cmd == "ember" and phrase) else cmd)
    log("DISPATCH {}{}".format(cmd, " | phrase={!r}".format(phrase) if phrase else ""))


def audio_gen(stop_evt=None):
    """Yield raw 16kHz mono PCM chunks from arecord; terminates when stop_evt set."""
    proc = subprocess.Popen(
        ["arecord", "-q", "-D", "default", "-f", "S16_LE", "-r", "16000",
         "-c", "1", "-t", "raw"],
        stdout=subprocess.PIPE, bufsize=4000)
    try:
        while True:
            if stop_evt is not None and stop_evt.is_set():
                break
            chunk = proc.stdout.read(4000)
            if not chunk:
                if stop_evt is not None:
                    break
                time.sleep(0.05)
                continue
            yield chunk
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def main():
    from vosk import Model, KaldiRecognizer
    print("loading model...", flush=True)
    model = Model(MODEL)
    print("LISTENER ONLINE — one-shot mode: one command per wake, then ears close.",
          flush=True)
    log("LISTENER ONLINE (one-shot)")

    while True:
        # ears open: listen until one Nightfall command executes, then close
        rec = KaldiRecognizer(model, 16000)
        rec.SetWords(True)
        stop = False
        for chunk in audio_gen(stop_event):
            if stop_event.is_set():
                stop = True
                break
            if rec.AcceptWaveform(chunk):
                try:
                    res = json.loads(rec.Result())
                except ValueError:
                    continue
                text = res.get("text", "").strip().lower()
                if not text:
                    continue
                log("HEARD " + text)
                words = text.split()
                # GHOST PROTOCOL + RISE: BENCHED pending battle testing.
                # Re-enable by restoring the trigger below:
                # if "protocol" in words and ("ghost" in words or "girls" in words
                #                             or "toast" in words):
                #     log("GHOST PROTOCOL — ghost mode engaged")
                #     dispatch("ghost_protocol")
                if False and ("protocol" in words and "ghost" in words):
                    pass
                # wake-word gate: 'nightfall' anywhere in the phrase
                if "nightfall" in words or "night" in words or "nightfall," in words:
                    phrase = " ".join(words)
                    fired = False
                    for spoken, (cmd, _) in COMMANDS.items():
                        if spoken in words:
                            # 2.9 EMBER: the query rides along with the intent
                            q = " ".join(words).replace("nightfall", "").strip() \
                                if cmd == "ember" else None
                            dispatch(cmd, q)
                            fired = True
                            break
                    if not fired:
                        for alias, canonical in ALIASES.items():
                            if (" " in alias and alias in phrase) or alias in words:
                                q = " ".join(words).replace("nightfall", "").strip() \
                                    if canonical == "ember" else None
                                dispatch(canonical, q)
                                fired = True
                                break
                    if fired:
                        # ONE-SHOT: command executed, ears close until resumed
                        log("ONE-SHOT — command dispatched, ears closing")
                        dispatch("ears_off")
                        stop = True
                        break
                # partial-result logging only while ears open
            else:
                try:
                    part = json.loads(rec.PartialResult()).get("partial", "").strip()
                    if len(part) > 3:
                        log("PARTIAL " + part.lower())
                except Exception:
                    pass
            if stop:
                break
        # ears closed: idle-wait until resume file appears, then listen again
        log("EARS CLOSED — waiting for resume")
        print("EARS CLOSED — waiting for resume signal", flush=True)
        while not stop_event.is_set():
            # SUSPEND FLAG: manual close request — sleep until resume flag
            if os.path.exists(SUSPEND_FLAG):
                try:
                    os.unlink(SUSPEND_FLAG)
                except OSError:
                    pass
                log("MANUAL SUSPEND — ears staying closed until resume")
            if os.path.exists(RESUME_FLAG):
                try:
                    os.unlink(RESUME_FLAG)
                except OSError:
                    pass
                log("RESUME — ears reopening")
                print("EARS OPEN", flush=True)
                stop_event.clear()
                break
            time.sleep(0.5)
        if stop_event.is_set() and stop:
            # full stop requested via close word: stay closed
            while not os.path.exists(RESUME_FLAG):
                time.sleep(0.5)
            try:
                os.unlink(RESUME_FLAG)
            except OSError:
                pass
            log("RESUME — ears reopening")
            stop_event.clear()


if __name__ == "__main__":
    main()
