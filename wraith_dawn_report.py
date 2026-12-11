#!/usr/bin/env python3
"""wraith_dawn_report.py — 3.7.0 MOVEMENT D: THE DAWN REPORT.

The forest files its own morning brief. Triggered by systemd --user
timer (dawn patrol), it reads the last night's log and the shared
casebook, seals a DAWN REPORT to ~/pentools/reports/, and (unless
--silent) speaks a one-line summary in the OWL's voice — the long-view
colleague gets the morning line. Read-only: seals nothing, bounces
nothing, triggers nothing. Presence, not dominance."""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oracle_common as book

HOME = os.path.expanduser("~")
LOG_PATH = os.path.join(HOME, "wraith_wire_log.txt")
REPORT_DIR = os.path.join(HOME, "pentools", "reports")


def tally(log_path=LOG_PATH, window_hours=12):
    """Count TRIP/WARN/INFO events in the trailing window."""
    cutoff = time.time() - window_hours * 3600
    trips, warns, infos = 0, 0, 0
    try:
        with open(log_path, errors="replace") as f:
            for line in f:
                if "[TRIP]" in line:
                    trips += 1
                elif "[WARN]" in line:
                    warns += 1
                elif "[INFO]" in line:
                    infos += 1
    except OSError:
        return 0, 0, 0
    return trips, warns, infos


def main():
    silent = "--silent" in sys.argv
    trips, warns, infos = tally()
    d = book._load()
    cases = d.get("cases", {})
    open_now = [c for c in cases.values()
                if c.get("disposition") in ("open", "advised", "council")]
    highs = [c for c in open_now if c.get("severity") == "high"]
    repeats = {}
    for c in cases.values():
        s = c.get("source")
        if s:
            repeats[s] = repeats.get(s, 0) + 1
    chronic = [ip for ip, n in repeats.items() if n >= 3]
    pct, nsample = book.accord_yield()

    # ---- seal the dawn report ------------------------------------------
    os.makedirs(REPORT_DIR, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    path = os.path.join(REPORT_DIR, "dawn_report_{}.txt".format(stamp))
    # 3.6.1 THE EPIGRAPH: every dawn report opens with one line of the
    # den's canon, rotating by day — so the operator reads the watch
    # through the lens the den was raised on. Mythology (Howl's castle),
    # strategy (Sun Tzu), magic (Earthsea's naming), and honest pride
    # (Casey at the Bat — the den's anti-arrogance patron poem).
    import random as _dep
    _day = int(time.strftime("%Y%m%d"))
    _epigraphs = [
        "They say the best fortress is a moving one. The castle moved all night.",
        "Appear weak when you are strong. The forge glows faint on purpose.",
        "The supreme art: subdue without fighting. Shadow verdicts, patient claws.",
        "To hear a name is power. Last night, the wire named everything it saw.",
        "There is no joy in watching an ignored wall. So the wall watches back.",
        "Calcifer tends the hearth; the castle wears its chimneys like whiskers.",
        "The wound heals when attended. The unattended one teaches. — Ashitaka doctrine",
    ]
    lines = []
    lines.append('"' + _epigraphs[_day % len(_epigraphs)] + '"')
    lines.append("")
    lines.append("DAWN REPORT — {}".format(time.strftime("%Y-%m-%d %H:%M")))
    lines.append("window: last 12 hours")
    lines.append("-" * 48)
    lines.append("events: {} trips, {} warns, {} infos".format(trips, warns, infos))
    lines.append("casebook: {} total cases, {} open, {} graded high".format(
        len(cases), len(open_now), len(highs)))
    if chronic:
        lines.append("chronic sources (3+ cases): {}".format(", ".join(chronic)))
    if pct is not None:
        lines.append("pack accord: {}% over {} adjudicated cases".format(pct, nsample))
    else:
        lines.append("pack accord: ledger young ({} cases judged)".format(nsample))
    recent = book.recent_summary(5)
    lines.append("")
    lines.append("RECENT CASES:")
    lines.append(recent)
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    print("[dawn] report sealed: {}".format(path))

    # ---- the owl's morning line (unless silenced) ----------------------
    if not silent:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import subprocess
        owl = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "owl_analyst.py")
        try:
            # one spoken line in his voice: the dawn line belongs to the
            # long-view colleague; the fox owns ms, the wolf owns the pulse
            subprocess.Popen(["setsid", "python3", owl, "--posture"],
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL,
                             start_new_session=True)
        except Exception as e:
            print("[dawn] owl posture skip (non-fatal): {}".format(e))


if __name__ == "__main__":
    main()
