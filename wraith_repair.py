#!/usr/bin/env python3
"""WRAITH WIRE 3.4 REPAIR KIT — the den's own doctor.

Doctrine:
  - Never auto-arms, never touches the six ports, never speaks to
    the network. Structure heals; souls do not travel in or out.
  - Broken ledgers are QUARANTINED to drill_archive and reseeded
    pristine — never fabricated, never silently discarded.
  - What only the operator's hands can fix (missing voices, vosk
    model, ollama) is reported, not pretended.

Usage:
  wraith_repair.py --check    # diagnose only
  wraith_repair.py --fix      # repair, then re-verify
Exit codes: 0 healthy, 1 ailments (check) or unfixable remains (fix).
"""
import os, sys, json, glob, time, shutil, subprocess, datetime

HOME = os.path.expanduser("~")
BIN = os.path.join(HOME, ".local", "bin")
CFG = os.path.join(HOME, ".config", "wraith_wire")
ARCHIVE = os.path.join(CFG, "drill_archive")
REPAIR_LOG = os.path.join(CFG, "repair_log")
EVIDENCE = os.path.join(HOME, "pentools", "evidence")
REPORTS = os.path.join(HOME, "pentools", "reports")

SEEDS = {
    # 3.5.9: production truth — weaves is a LIST (Ledger Pass capped it
    # at 50); the old dict seed would flag healthy looms as corrupt
    "loom.json": {"visitors": {}, "weaves": []},
    "conspiracy.json": [],
    "casebook.json": {"next_id": 1, "cases": {}},
    "cadence.json": {"next_id": 1, "hands": {}},
    # 3.5.9: the TRUE registry shape, verbatim from IpIntel.__init__ —
    # the old seed ("visits": [], "next_id": 1) belonged to a different
    # organ entirely and would have reseeded files the app cannot read.
    "registry.json": {"whitelist": [], "blacklist": [], "bounced": [],
                      "visits": {}, "pairs": {}, "sessions": {},
                      "last_contact": {}, "ports_seen": {}},
    "geopins.json": {"contacts": [], "home_hits": 0},
    # 3.5.9: the wolf's memory cursor — corrupt = she re-barks forever
    "wolf_state.json": {"cursor": None, "last_owl_wake": 0.0},
    # 3.5.9: ntfy seat of the PHONE EARS — topic is secret; we reseed
    # the FRAME only (disabled) and leave the topic to operator hands
    "remote_alert.json": {"enabled": False, "topic": ""},
}

def _stamp():
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

def _log(text):
    try:
        with open(REPAIR_LOG, "a") as f:
            f.write("{} {}\n".format(
                datetime.datetime.now().strftime("%m-%d %H:%M:%S"), text))
    except Exception:
        pass

ailments = []          # (severity, wound, fix_action_or_None)
def ail(sev, wound, fix=None):
    ailments.append((sev, wound, fix))

def _load_json(path):
    try:
        with open(path) as f:
            return True, json.load(f)
    except FileNotFoundError:
        return False, None
    except Exception:
        return False, "corrupt"

def _deep_shape_ok(data, seed):
    """3.5.9: nested integrity, TWO ways. The old checker compared only
    the one-deep INNER shapes — and an empty seed dict ({"visits": {}})
    taught it nothing, so a registry with visits as a LIST passed as
    healthy. Caught by the poisoned-well acceptance test. Now:
    (a) every top-level seed key must exist in data with the same TYPE
    (a seed dict means the data value must be a dict, an empty seed dict
    included — emptiness teaches type, not absence);
    (b) then the old one-deep inner check, still depth-capped."""
    if not isinstance(data, dict) or not isinstance(seed, dict):
        return True                     # shallow seeds checked by caller
    try:
        # (a) top-level key/type contract
        for k, sv in seed.items():
            if k not in data:
                continue                # missing keys are legal (sparse ledgers)
            if not isinstance(data[k], type(sv)):
                return False
        # (b) one-deep inner shapes
        seed_inner = {}
        for sv in seed.values():
            if isinstance(sv, dict):
                for ik, iv in sv.items():
                    seed_inner[ik] = type(iv)
        if seed_inner:
            for dv in data.values():
                if not isinstance(dv, dict):
                    continue
                for k, tv in dv.items():
                    tk = seed_inner.get(k)
                    if tk is not None and not isinstance(tv, tk):
                        return False
    except Exception:
        return False
    return True

# ---------------- DOCTOR PASS ----------------
def doctor():
    # 1. ledgers: exist, parse, structurally sane
    for name, seed in SEEDS.items():
        p = os.path.join(CFG, name)
        ok, data = _load_json(p)
        if not ok and data is None:
            ail("CRIT", "{} missing".format(name),
                "quarantine-none + reseed pristine")
        elif not ok:
            ail("CRIT", "{} corrupt (unparseable)".format(name),
                "quarantine broken + reseed pristine")
        elif not isinstance(data, type(seed)):
            ail("CRIT", "{} wrong shape ({} != {})".format(
                name, type(data).__name__, type(seed).__name__),
                "quarantine + reseed pristine")
        elif not _deep_shape_ok(data, seed):
            ail("CRIT", "{} nested corruption (inner shape wrong)".format(name),
                "quarantine + reseed pristine")

    # 2. chambers exist
    for d, why in ((CFG, "config chamber"), (os.path.join(CFG, "cmd"), "cmd spool"),
                   (EVIDENCE, "evidence vault"), (REPORTS, "reports shelf"),
                   (ARCHIVE, "drill archive"),
                   (os.path.join(HOME, "Documents/personal"), "canary garden")):
        if not os.path.isdir(d):
            ail("HIGH", "{} missing ({})".format(why, d), "mkdir:{}".format(d))

    # 3. perms drift
    for d in (CFG, os.path.join(CFG, "cmd"), EVIDENCE):
        if os.path.isdir(d) and (os.stat(d).st_mode & 0o777) != 0o700:
            ail("MED", "perms drifted on {} ({})".format(
                d, oct(os.stat(d).st_mode & 0o777)), "chmod:{}".format(d))

    # 4. stale audio stage lock: no fox/listener alive but lock present
    lock = "/tmp/wraith_audio_stage.lock"
    if os.path.exists(lock):
        den_alive = False
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            try:
                cmd = open("/proc/{}/cmdline".format(pid), "rb").read().decode(errors="replace")
            except OSError:
                continue
            if "wraith_wire.py" in cmd or "wraith_listener.py" in cmd:
                den_alive = True
                break
        if not den_alive:
            ail("LOW", "stale audio stage lock (den asleep)", "unlink lock")
        else:
            ailments.append(("INFO", "audio stage lock held (den awake — healthy)", None))

    # 5. fossil wavs in /tmp (>1h old)
    fossils = [f for f in glob.glob("/tmp/*.wav")
               if (time.time() - os.path.getmtime(f)) > 3600
               and any(k in f for k in ("wraith", "wolf", "owl", "ember", "council", "fox"))]
    if fossils:
        ail("LOW", "{} fossil wavs in /tmp".format(len(fossils)), "unlink fossils")

    # 6. stuck cmd files (>30 min old)
    stuck = [f for f in glob.glob(os.path.join(CFG, "cmd", "*"))
             if (time.time() - os.path.getmtime(f)) > 1800]
    if stuck:
        ail("MED", "{} stuck cmd files".format(len(stuck)), "quarantine to archive")

    # 7. giant logs (>5MB rotate)
    for lg in (os.path.join(HOME, "wraith_wire_log.txt"),
               os.path.join(CFG, "fox_console.log")):
        if os.path.exists(lg) and os.path.getsize(lg) > 5 * 1024 * 1024:
            ail("LOW", "{} oversized ({}KB)".format(
                os.path.basename(lg), os.path.getsize(lg)//1024), "rotate to archive")

    # 9. 3.4.1 WOUND: diary coherence — the dawn record must parse and
    # BOOT stamps must be followed by their pid line + '---' separator
    elog = os.path.join(CFG, "errors.log")
    if os.path.exists(elog):
        try:
            lines = [l.strip() for l in open(elog).read().splitlines()]
            boots = [n for n, l in enumerate(lines)
                     if l.startswith("[") and "BOOT" in l]
            broken_dawn = False
            for n in boots:
                # expect a pid line right after, then '---'
                if n + 2 >= len(lines) or not lines[n+1].startswith("pid ") \
                        or lines[n+2] != "---":
                    broken_dawn = True
            if broken_dawn:
                ail("MED", "diary dawn-record malformed (BOOT/pid/--- rhythm broken)",
                    "rewrite diary: current dawn only")
        except Exception:
            ail("MED", "diary unreadable", "rewrite diary: current dawn only")

    # 10. 3.4.1 WOUND: git vault honesty — the working tree should be clean;
    # a dirty tree means shipped code and vaulted code have diverged.
    # Only checked when a vault exists (fleet dens may have none).
    import subprocess as _sp
    try:
        r = _sp.run(["git", "-C", BIN, "status", "--porcelain"],
                    capture_output=True, text=True, timeout=10)
        if r.returncode == 0 and r.stdout.strip():
            dirty = [l.strip() for l in r.stdout.splitlines() if not l.strip().endswith(".bak_v25")]
            if dirty:
                ail("LOW", "vault divergence: {} uncommitted changes".format(len(dirty)),
                    "operator commit")
        else:
            pass                     # clean tree, or no vault — healthy
    except Exception:
        pass                         # git absent or no repo — not a wound

    # 11. 3.4.1 WOUND: fleet kit coherence — when the kit exists, its
    # citizens must match the mother den byte-for-byte, or the fleet
    # ships stale code. Reported as LOW (operator decides when to sync).
    KITCHECK = os.path.join(HOME, "wraith_fleet_kit")
    if os.path.isdir(KITCHECK):
        drifted = []
        for f in ("wraith_wire.py", "wraith_listener.py", "wolf_triage.py",
                  "owl_analyst.py", "oracle_common.py", "council.py",
                  "wraith_repair.py", "wraith_preflight.py"):
            a, b = os.path.join(HOME, ".local/bin", f), os.path.join(KITCHECK, f)
            if os.path.exists(a) and os.path.exists(b):
                if open(a, "rb").read() != open(b, "rb").read():
                    drifted.append(f)
        if drifted:
            ailments.append(("LOW", "fleet kit drifted on {} — tarball is stale".format(
                ", ".join(drifted)), "operator sync"))

    # 8. organs only the operator can restore — report, never pretend
    if not os.path.isdir(os.path.join(HOME, "vosk-models/vosk-model-small-en-us-0.15")):
        ailments.append(("HANDS", "vosk model absent — ears need the operator", None))
    if not os.access(os.path.join(HOME, "piper/piper/piper"), os.X_OK):
        ailments.append(("HANDS", "piper binary absent — voices need the operator", None))
    for v in ("sef-low.onnx", "en_GB-alba-medium.onnx",
              "en_US-kristin-medium.onnx", "en_GB-northern_english_male-fixed.onnx"):
        if not os.path.exists(os.path.join(HOME, "piper/voices", v)):
            ailments.append(("HANDS", "voice {} absent".format(v), None))

# ---------------- SURGERY ----------------
def surgeon(fix_log):
    os.makedirs(ARCHIVE, exist_ok=True)
    stamp = _stamp()
    for sev, wound, fix in ailments:
        if fix is None:
            continue
        done = None
        if "reseed" in fix or fix == "quarantine-none + reseed pristine":
            name = wound.split()[0]
            # 3.5.9: wolf cursor + remote_alert reseed loses state the
            # operator may want back — same quarantine-first rule applies,
            # so nothing is ever silently discarded.
            p = os.path.join(CFG, name)
            if os.path.exists(p):
                q = os.path.join(ARCHIVE, "quarantine_{}_{}".format(name, stamp))
                shutil.move(p, q)
                fix_log.append("quarantined broken {} -> {}".format(name, q.split("/")[-1]))
            with open(p, "w") as f:
                json.dump(SEEDS[name], f, indent=1)
            done = "reseeded {} pristine".format(name)
        elif fix.startswith("mkdir:"):
            d = fix.split(":", 1)[1]
            os.makedirs(d, exist_ok=True)
            os.chmod(d, 0o700)
            done = "rebuilt {} at 700".format(d)
        elif fix.startswith("chmod:"):
            d = fix.split(":", 1)[1]
            os.chmod(d, 0o700)
            done = "restored 700 on {}".format(d)
        elif fix == "rewrite diary: current dawn only":
            # find the CURRENT fox's pid, rebuild a minimal honest diary
            cur = None
            for pid in os.listdir("/proc"):
                if not pid.isdigit():
                    continue
                try:
                    cmd = open("/proc/{}/cmdline".format(pid), "rb").read().decode(errors="replace")
                except OSError:
                    continue
                if "wraith_wire.py" in cmd and "python3" in cmd:
                    cur = pid
                    break
            ts = datetime.datetime.now().strftime("%m-%d %H:%M:%S")
            path = os.path.join(CFG, "errors.log")
            if os.path.exists(path):
                shutil.move(path, os.path.join(ARCHIVE, "diary_quarantine_{}".format(stamp)))
            with open(path, "w") as f:
                if cur:
                    f.write("[{}] [BOOT] [MainThread] fox dawn — error ledger armed\npid {}\n---\n".format(ts, cur))
                else:
                    f.write("[{}] [BOOT] [MainThread] fox dawn (asleep or unknown pid)\n---\n".format(ts))
            done = "diary rewritten: current dawn only"
        elif fix == "unlink lock":
            try:
                os.remove("/tmp/wraith_audio_stage.lock")
                done = "stale lock removed"
            except OSError:
                pass
        elif fix == "unlink fossils":
            for f in [x for x in glob.glob("/tmp/*.wav")
                      if (time.time() - os.path.getmtime(x)) > 3600
                      and any(k in x for k in ("wraith","wolf","owl","ember","council","fox"))]:
                try:
                    os.remove(f)
                except OSError:
                    pass
            done = "fossil wavs cleaned"
        elif fix.startswith("quarantine to archive"):
            for f in [x for x in glob.glob(os.path.join(CFG, "cmd", "*"))
                      if (time.time() - os.path.getmtime(x)) > 1800]:
                shutil.move(f, os.path.join(ARCHIVE, "stuckcmd_{}_{}".format(
                    os.path.basename(f), stamp)))
            done = "stuck cmds quarantined"
        elif fix.startswith("rotate"):
            lg = os.path.join(HOME, "wraith_wire_log.txt") if "wire" in wound \
                else os.path.join(CFG, "fox_console.log")
            shutil.move(lg, os.path.join(ARCHIVE, "rotate_{}_{}".format(
                os.path.basename(lg), stamp)))
            open(lg, "w").close()
            done = "rotated {}".format(os.path.basename(lg))
        if done:
            fix_log.append(done)

def main():
    mode = "--fix" if "--fix" in sys.argv else "--check"
    doctor()
    fixable = [a for a in ailments if a[2]]
    hands = [a for a in ailments if a[0] == "HANDS"]
    info = [a for a in ailments if a[0] == "INFO"]
    wounded = [a for a in ailments if a[0] not in ("INFO",)]

    print("== WRAITH REPAIR KIT — {} PASS ==".format(mode.upper()))
    if not ailments:
        print("  the den is healthy. No wounds found.")
        _log("check: healthy")
        return 0
    for sev, wound, _ in ailments:
        print("  [{}] {}".format(sev, wound))

    if mode == "--check":
        _log("check: {} ailments".format(len(wounded)))
        return 0 if not wounded else 1

    # fix mode
    fix_log = []
    surgeon(fix_log)
    for line in fix_log:
        print("  FIXED:", line)
    # re-verify
    ailments.clear()
    doctor()
    still = [a for a in ailments if a[0] not in ("INFO", "HANDS")]
    for sev, wound, _ in still:
        print("  REMAINS [{}]: {}".format(sev, wound))
    for sev, wound, _ in hands:
        print("  OPERATOR'S HANDS REQUIRED: {}".format(wound))
    verdict = "repaired: {} fixes".format(len(fix_log)) if not still \
        else "partial: {} remain".format(len(still))
    print("== DOCTOR: {} ==".format(verdict))
    _log("fix: {} ailments, {} repairs, {} remain".format(
        len(wounded), len(fix_log), len(still)))
    return 0 if not still else 1

if __name__ == "__main__":
    sys.exit(main())
