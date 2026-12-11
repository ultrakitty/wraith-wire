#!/usr/bin/env python3
"""oracle_common.py — the joint casebook of the forest's three minds.

Shared memory for fox, wolf, and owl: every TRIP-class incident opens a
case; each oracle writes its part; repeat offenders are recognizable.
Path: ~/.config/wraith_wire/casebook.json (atomic writes, doctrine)."""

import json
import os
import time

CASEBOOK = os.path.join(os.path.expanduser("~"), ".config", "wraith_wire", "casebook.json")


def _load():
    try:
        with open(CASEBOOK) as f:
            return json.load(f)
    except Exception:
        return {"next_id": 1, "cases": {}}


def _save(d):
    os.makedirs(os.path.dirname(CASEBOOK), exist_ok=True)
    tmp = CASEBOOK + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, indent=2)
    os.replace(tmp, CASEBOOK)


def new_case(source_ip, trigger, severity):
    """Open a case; returns its ID like CASE-007."""
    d = _load()
    cid = "CASE-{:03d}".format(d["next_id"])
    d["next_id"] += 1
    d["cases"][cid] = {
        "opened": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": source_ip, "trigger": trigger[:120],
        "severity": severity, "wolf": "", "owl": "", "owl_directives": {},
        "disposition": "open",
    }
    _save(d)
    return cid


def prior_cases(source_ip, exclude=None):
    """Old cases for this source — the recognition memory."""
    d = _load()
    return [(cid, c) for cid, c in sorted(d["cases"].items())
            if c.get("source") == source_ip and cid != exclude]


def record_wolf(cid, verdict, severity):
    d = _load()
    if cid in d["cases"]:
        d["cases"][cid]["wolf"] = verdict[:400]
        d["cases"][cid]["severity"] = severity
        _save(d)


def record_owl(cid_or_ip, verdict, directives):
    """Attach the owl's judgment to the matching open case."""
    d = _load()
    for cid, c in reversed(list(d["cases"].items())):
        if cid == cid_or_ip or (c.get("source") == cid_or_ip and not c.get("owl")):
            c["owl"] = verdict[:400]
            c["owl_directives"] = directives
            if c["disposition"] == "open":
                c["disposition"] = "advised"
            _save(d)
            return cid
    return None


def escalate_if_disagreement(ip):
    """Wolf said HIGH but the owl bounced nobody -> council convenes.
    Marks the case so it only fires once. Returns case id or None."""
    d = _load()
    for cid, c in reversed(list(d["cases"].items())):
        if (c.get("source") == ip and c.get("severity") == "high"
                and c.get("owl") and c.get("disposition") == "advised"
                and not (c.get("owl_directives") or {}).get("bounce")):
            c["disposition"] = "council"
            _save(d)
            return cid
    return None




def accord_yield(n=30):
    """3.7.0 MOVEMENT C — THE ACCORD LEDGER. Measures how often the wolf
    and the owl actually agreed on the last N adjudicated cases: accord
    is when the owl's judgment contained a bounce the wolf graded high,
    or when both went soft on a case the wolf graded low. Disagreements
    (the council trigger) count against the yield. Returns (percent,
    sample_size). Sample too small (<5) is honesty: 'too young to
    measure.'"""
    d = _load()
    adjudicated = [c for c in d["cases"].values()
                   if c.get("wolf") and c.get("owl")]
    adjudicated = adjudicated[-n:]
    if len(adjudicated) < 5:
        return None, len(adjudicated)
    agrees = 0
    for c in adjudicated:
        bounced = bool((c.get("owl_directives") or {}).get("bounce"))
        wolf_high = c.get("severity") == "high"
        if bounced == wolf_high:      # both strict, or both soft
            agrees += 1
    return round(100.0 * agrees / len(adjudicated)), len(adjudicated)


def loom_summary():
    """2.8: Loom alliances rendered for recent-cases context — presence,
    not dominance. Absent ledgers render as silence."""
    try:
        import os as _os
        conj_path = _os.path.expanduser("~/.config/wraith_wire/conspiracy.json")
        edges = json.load(open(conj_path))
        if not edges:
            return ""
        pairs = ", ".join("{}<->{}".format(a, b) for a, b in edges[:3])
        return " | LOOM alliances: " + pairs
    except Exception:
        return ""

def recent_summary(n=5, compact=False):
    """Compact casebook digest for prompts. compact=True squeezes each
    case to a single skeletal line — CID, source, severity, disposition —
    because the professor needs the pattern, not the prose. The wolf and
    owl still keep their full words in the casebook record itself."""
    d = _load()
    lines = []
    for cid, c in list(d["cases"].items())[-n:]:
        if compact:
            lines.append("{} src={} sev={} [{}]".format(
                cid, c.get("source"), c.get("severity"),
                c.get("disposition")))
        else:
            lines.append("{} src={} sev={} wolf='{}' owl='{}' [{}]".format(
                cid, c.get("source"), c.get("severity"),
                (c.get("wolf") or "-")[:80], (c.get("owl") or "-")[:80],
                c.get("disposition")))
    out = "\n".join(lines) if lines else "(no prior cases)"
    # 2.8: Loom alliances ride along — presence, not dominance
    out += loom_summary()
    return out

# ---- 2.1 PACK VOICE CONVENTION: digit-by-digit IP readback --------------
def digitize_ips(text):
    """Every oracle speaks an IPv4 address one number at a time:
    '104.22.3.4' becomes '1 0 4 dot 2 2 dot 3 dot 4'. The whole pack
    reads addresses identically — no more swallowed IPs ('an address')
    or mush-mouthed octets. Shared here so fox, wolf, and owl inherit
    one convention from the casebook they all already carry."""
    import re as _d
    def _each(m):
        return " dot ".join(
            " ".join(ch for ch in octet) for octet in m.group(0).split("."))
    return _d.sub(r"(?<![0-9.])(?:\d{1,3}\.){3}\d{1,3}(?![0-9.])", _each, text)
