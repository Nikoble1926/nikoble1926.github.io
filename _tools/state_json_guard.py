# -*- coding: utf-8 -*-
"""State JSON guard - every per-state file must agree with the master dataset.

Written 16 December 2026 (g25). The per-state files in data/states/ are not
generated: since 1-2 August 2026 they carry verification fields that were
written to them and never to data/plug-in-solar-laws.json, and on the same
days the master lost two utility lists that the per-state files kept. Nothing
noticed for four months, because nothing compared them.

The rule is asymmetric, because the harm is:
  - every key the master has, at any depth, must have the SAME value in the
    per-state file (last_updated excepted: in a per-state file it is the date
    the file was written);
  - a per-state file may carry extra keys ONLY from ALLOWED_EXTRA (provenance
    fields that exist only there, documented on /developers/). Any other extra
    key fails: that is how drift starts;
  - every master state has a file and every file has a master state;
  - data/states/index.json lists the same slugs, with the same state, status,
    page_url and file, count == number of states, and the same inherited keys.
    Its order is free.

Run with --selftest to exercise the failure paths on its own. main() runs them
first and refuses to report on the real files if a case that must fail does not.

Exit 1 on any failure.
"""
import io, sys, os, json, copy
import paths

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

INHERITED = ("schema_version", "last_updated", "source", "disclaimer", "license")
SKIP = {"last_updated"}
ALLOWED_EXTRA = (
    "source_file",
    "legislation.source_url_type",
    "legislation.verified_against_primary",
    "legislation.effective_note",
    "legislation.short_title_verbatim",
    "legislation.source_url_secondary",
    "main_utilities_source",
    "main_utilities_source_name",
    "main_utilities_verified",
)
INDEX_KEYS = ("state", "status", "page_url", "file")


def flat(o, p=""):
    """path -> leaf value. Lists of scalars are one leaf; lists of objects are indexed."""
    out = {}
    if isinstance(o, dict):
        if not o and p:
            out[p] = {}
        for k, v in o.items():
            out.update(flat(v, "%s.%s" % (p, k) if p else k))
    elif isinstance(o, list) and any(isinstance(x, (dict, list)) for x in o):
        for i, v in enumerate(o):
            out.update(flat(v, "%s[%d]" % (p, i)))
    else:
        out[p] = o
    return out


def allowed(path):
    return any(path == a or path.startswith(a + ".") or path.startswith(a + "[") for a in ALLOWED_EXTRA)


def check_state(master_rec, inherit, per):
    """list of problems for one state (empty = pass)"""
    exp = dict(inherit); exp.update(master_rec)
    fe, fp = flat(exp), flat(per)
    probs = []
    for k, v in fe.items():
        if k in SKIP:
            continue
        if k not in fp:
            probs.append("missing in per-state: %s" % k)
        elif fp[k] != v:
            probs.append("differs: %s  master=%r  per-state=%r" % (k, str(v)[:80], str(fp[k])[:80]))
    for k in fp:
        if k in fe or k in SKIP:
            continue
        if not allowed(k):
            probs.append("extra key not allowed: %s" % k)
    if per.get("source_file") != "/data/plug-in-solar-laws.json":
        probs.append("source_file is %r" % per.get("source_file"))
    return probs


def check_index(master, idx):
    probs = []
    inherit = {k: master[k] for k in INHERITED if k in master}
    for k, v in inherit.items():
        if k not in SKIP and idx.get(k) != v:
            probs.append("index.json inherited %s differs" % k)
    ms = {s["slug"]: s for s in master["states"]}
    rows = idx.get("states", [])
    if idx.get("count") != len(ms):
        probs.append("index.json count %r != %d" % (idx.get("count"), len(ms)))
    if len(rows) != len(ms):
        probs.append("index.json has %d rows, master %d" % (len(rows), len(ms)))
    seen = set()
    for r in rows:
        s = r.get("slug")
        if s in seen:
            probs.append("index.json duplicate slug %s" % s)
        seen.add(s)
        if s not in ms:
            probs.append("index.json slug not in master: %s" % s)
            continue
        want = dict(state=ms[s]["state"], status=ms[s]["status"], page_url=ms[s]["page_url"], file="/data/states/%s.json" % s)
        for k in INDEX_KEYS:
            if r.get(k) != want[k]:
                probs.append("index.json %s.%s differs" % (s, k))
    for s in ms:
        if s not in seen:
            probs.append("index.json missing slug %s" % s)
    return probs


def selftest():
    ok = True

    def want(label, cond):
        nonlocal ok
        print("     %s %s" % ("ok  " if cond else "FAIL", label))
        if not cond:
            ok = False

    inherit = {"schema_version": "1.0", "last_updated": "2026-12-16", "source": "s", "disclaimer": "d", "license": {"name": "CC"}}
    rec = {"state": "X", "slug": "x", "status": "st", "main_utilities": ["A"], "page_url": "u",
           "legislation": {"bill": "HB 1", "notes": "n", "certification_requirement": {"note": "c"}}}
    per = dict(inherit); per.update(copy.deepcopy(rec)); per["source_file"] = "/data/plug-in-solar-laws.json"
    print("  selftest: per-state vs master")
    want("identical passes", not check_state(rec, inherit, per))
    p2 = copy.deepcopy(per); p2["legislation"]["verified_against_primary"] = {"date": "2026-08-01", "confirmed": ["x"]}
    p2["main_utilities_source"] = "https://x"; p2["legislation"]["source_url_type"] = "primary"
    want("allowed extra keys pass", not check_state(rec, inherit, p2))
    p3 = copy.deepcopy(per); p3["last_updated"] = "2026-07-02"
    want("only last_updated different passes", not check_state(rec, inherit, p3))
    p4 = copy.deepcopy(per); p4["legislation"]["certification_requirement"]["note"] = "c2"
    want("changed shared nested value MUST fail", bool(check_state(rec, inherit, p4)))
    p5 = copy.deepcopy(per); p5["main_utilities"] = []
    want("changed shared list MUST fail", bool(check_state(rec, inherit, p5)))
    p6 = copy.deepcopy(per); del p6["legislation"]["bill"]
    want("shared key missing in per-state MUST fail", bool(check_state(rec, inherit, p6)))
    p7 = copy.deepcopy(per); p7["legislation"]["surprise"] = 1
    want("unknown extra key MUST fail", bool(check_state(rec, inherit, p7)))
    p8 = copy.deepcopy(per); p8["source_file"] = "/elsewhere.json"
    want("wrong source_file MUST fail", bool(check_state(rec, inherit, p8)))
    print("  selftest: index.json")
    m = dict(inherit); m["states"] = [rec, dict(rec, slug="y", state="Y", page_url="v")]
    rows = [{"slug": s["slug"], "state": s["state"], "status": s["status"], "page_url": s["page_url"], "file": "/data/states/%s.json" % s["slug"]} for s in m["states"]]
    good = dict(inherit); good["count"] = 2; good["states"] = rows
    want("matching index passes", not check_index(m, good))
    rev = copy.deepcopy(good); rev["states"] = list(reversed(rev["states"]))
    want("different order passes", not check_index(m, rev))
    b1 = copy.deepcopy(good); b1["states"][0]["status"] = "old"
    want("index status differs MUST fail", bool(check_index(m, b1)))
    b2 = copy.deepcopy(good); b2["count"] = 3
    want("wrong count MUST fail", bool(check_index(m, b2)))
    b3 = copy.deepcopy(good); b3["states"] = b3["states"][:1]
    want("missing slug MUST fail", bool(check_index(m, b3)))
    print("  selftest: %s" % ("all cases behaved" if ok else "A CASE DID NOT BEHAVE"))
    return ok


def main():
    print("state json guard - data/states/*.json and index.json against data/plug-in-solar-laws.json")
    print("")
    if not selftest():
        print("")
        print("SELFTEST FAILED - refusing to report on the real files")
        return 1
    if "--selftest" in sys.argv:
        return 0
    print("")
    repo = paths.SITES["US"]["repo"]
    ddir = os.path.join(repo, "data")
    master = json.load(open(os.path.join(ddir, "plug-in-solar-laws.json"), encoding="utf-8"))
    inherit = {k: master[k] for k in INHERITED if k in master}
    sdir = os.path.join(ddir, "states")
    files = {f[:-5] for f in os.listdir(sdir) if f.endswith(".json") and f != "index.json"}
    slugs = [s["slug"] for s in master["states"]]
    fail = 0
    for s in sorted(files - set(slugs)):
        print("  FAIL  %-22s file with no master record" % s); fail += 1
    passed = 0
    for rec in master["states"]:
        s = rec["slug"]; p = os.path.join(sdir, s + ".json")
        if not os.path.exists(p):
            print("  FAIL  %-22s no per-state file" % s); fail += 1; continue
        probs = check_state(rec, inherit, json.load(open(p, encoding="utf-8")))
        if probs:
            fail += 1
            print("  FAIL  %-22s %d problem(s)" % (s, len(probs)))
            for q in probs:
                print("          - %s" % q)
        else:
            passed += 1
    ip = check_index(master, json.load(open(os.path.join(sdir, "index.json"), encoding="utf-8")))
    for q in ip:
        print("  FAIL  index.json  %s" % q)
    fail += len(ip)
    print("")
    print("states checked: %d | passed: %d | failed: %d | index.json problems: %d"
          % (len(slugs), passed, len(slugs) - passed, len(ip)))
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
