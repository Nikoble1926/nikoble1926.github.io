# -*- coding: utf-8 -*-
"""FAQ parity guard - every Question in JSON-LD must be shown, as written, on the page.

Written 17 December 2026 (g28). Google requires FAQPage structured data to match
content visible on the page. Before g28, 86 of 262 JSON-LD questions did not:
38 were not on the page at all, 48 had a different answer from the one shown.
Nothing noticed, because nothing compared them.

Rules, for every Question in any application/ld+json block of every page:
  1. the question name matches the text of a visible question element:
       <dt> followed by <dd>                      -> answer = the <dd>
       <summary> inside <details>                 -> answer = the rest of the <details>
       <p><strong>Q</strong></p><p>A</p>          -> answer = the next element
       <p|div|li><strong>Q</strong> A</...>       -> answer = the text after the <strong>
       <h1> with a div.answer in the same parent  -> answer = the box, minus a "Label:" prefix
     Question comparison ignores case, a trailing ?/:, and hyphen vs en/em dash.
  2. acceptedAnswer.text EQUALS the paired visible answer after decoding entities,
     collapsing whitespace (nbsp included) and folding the curly apostrophe to '.
     Dashes and curly double quotes are NOT folded in answers: copy the page text.
  3. no ancestor of the visible question is hidden (display:none, visibility:hidden,
     [hidden], aria-hidden=true, sr-only / visually-hidden).
  4. no Amazon-style price in a JSON-LD answer or name: $d.dd / $d,ddd.dd.
     A bare threshold such as "$300" is allowed (category label, not a price read).
  5. a FAQPage with an empty mainEntity is an error; a block that does not parse is an error.

main() runs the selftest first and refuses to report on the real files if a case
that must fail does not, or a case that must pass does not.
Exit 1 on any failure.
"""
import io, sys, os, re, json
import lxml.html

if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

EXCLUDE_DIRS = {".git", "_drafts", "_templates", "_tools", ".wrangler"}
PRICE = re.compile(r"\$\s?\d[\d,]*\.\d{2}\b")
DASH = re.compile(r"\s*[-\u2010\u2011\u2012\u2013\u2014]\s*")


def ws(s):
    """page text as a reader sees it: whitespace (nbsp included) collapsed."""
    return re.sub(r"\s+", " ", s.replace("\u00a0", " ")).strip()


def norm(s):
    return ws(s).replace("\u2019", "'").replace("\u2018", "'")


def qkey(s):
    return re.sub(r"[\s?\uff1f:\uff1a]+$", "", DASH.sub("-", norm(s))).lower()


def text(el):
    return ws(el.text_content())


def hidden(el):
    while el is not None:
        st = (el.get("style") or "").replace(" ", "").lower()
        cl = (el.get("class") or "").lower()
        if ("display:none" in st or "visibility:hidden" in st or el.get("hidden") is not None
                or el.get("aria-hidden") == "true" or re.search(r"\b(sr-only|visually-hidden)\b", cl)):
            return True
        el = el.getparent()
    return False


def pairs(body):
    """yield (question_element, question_text, visible_answer_text) - texts as shown on the page."""
    for dt in body.iter("dt"):
        n = dt.getnext()
        if n is not None and n.tag == "dd":
            yield dt, text(dt), text(n)
    for sm in body.iter("summary"):
        d = sm.getparent()
        yield sm, text(sm), ws(" ".join(text(c) for c in d if c is not sm))
    for st in list(body.iter("strong")) + list(body.iter("b")):
        p = st.getparent()
        if p is None or p.tag not in ("p", "div", "li"):
            continue
        full, qt = text(p), text(st)
        if full == qt and p.tag == "p" and p.getnext() is not None:
            yield st, qt, text(p.getnext())
        elif (p.index(st) == 0 and not (p.text or "").strip() and full.startswith(qt)
              and ws(full[len(qt):])):
            yield st, qt, ws(full[len(qt):])
    for h in body.iter("h1"):
        par = h.getparent()
        box = par.xpath('.//div[contains(concat(" ",normalize-space(@class)," ")," answer ")]') if par is not None else []
        if box:
            b = box[0]
            t = text(b)
            s = b.find("strong")
            if s is not None and text(s).endswith(":") and t.startswith(text(s)):
                t = ws(t[len(text(s)):])
            yield h, text(h), t


def collect(o, acc, faqs):
    if isinstance(o, list):
        for x in o:
            collect(x, acc, faqs)
    elif isinstance(o, dict):
        t = o.get("@type")
        if t == "FAQPage":
            faqs.append(o)
        if t == "Question":
            a = o.get("acceptedAnswer") or {}
            acc.append((o.get("name", ""), a.get("text", "") if isinstance(a, dict) else ""))
        for k, v in o.items():
            if k != "acceptedAnswer":
                collect(v, acc, faqs)


def visible_map(doc):
    for b in doc.xpath("//script|//style|//noscript|//template"):
        b.getparent().remove(b)
    body = doc.find("body") if doc.find("body") is not None else doc
    vis = {}
    for qe, qt, a in pairs(body):
        vis.setdefault(qkey(qt), []).append((qe, qt, a))
    return vis


def check_html(raw, label="page", count=False):
    errs = []
    doc = lxml.html.fromstring(raw)
    acc, faqs = [], []
    for s in doc.xpath('//script[@type="application/ld+json"]'):
        try:
            collect(json.loads(s.text_content()), acc, faqs)
        except Exception as e:
            errs.append("%s: JSON-LD parse error %s" % (label, e))
    for f in faqs:
        if not f.get("mainEntity"):
            errs.append("%s: empty FAQPage" % label)
    if not acc:
        return (errs, 0) if count else errs
    vis = visible_map(doc)
    for q, a in acc:
        if PRICE.search(a) or PRICE.search(q):
            errs.append("%s: PRICE in JSON-LD question: %r" % (label, q))
        c = [x for x in vis.get(qkey(q), []) if not hidden(x[0])]
        if not c:
            errs.append("%s: K1 question not visible: %r" % (label, q))
        elif not any(norm(a) == norm(va) for _, _, va in c):
            errs.append("%s: K2 answer differs from visible: %r" % (label, q))
    return (errs, len(acc)) if count else errs


def run(repo):
    errs, nq = [], 0
    for dp, dn, fn in os.walk(repo):
        dn[:] = [d for d in dn if d not in EXCLUDE_DIRS]
        for f in fn:
            if f.endswith(".html"):
                p = os.path.join(dp, f)
                raw = open(p, "rb").read().decode("utf-8")
                if "Question" in raw:
                    e, n = check_html(raw, os.path.relpath(p, repo).replace("\\", "/"), count=True)
                    errs += e; nq += n
    return errs, nq


def _page(jl, body):
    return '<html><head><script type="application/ld+json">%s</script></head><body>%s</body></html>' % (json.dumps(jl), body)


def _faq(*qa):
    return {"@context": "https://schema.org", "@type": "FAQPage",
            "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in qa]}


def selftest():
    P = [
        ("dt/dd identical", _page(_faq(("Is it legal?", "Yes, mostly.")), "<dl><dt>Is it legal?</dt><dd>Yes, mostly.</dd></dl>")),
        ("p>strong + p", _page(_faq(("Q one?", "Answer one.")), "<p><strong>Q one?</strong></p><p>Answer one.</p>")),
        ("summary/details", _page(_faq(("Q two?", "Answer two.")), "<details><summary>Q two?</summary><p>Answer two.</p></details>")),
        ("h1 + div.answer, Q differs only in case", _page(_faq(("Is plug-in solar legal in X?", "Gray area.")),
            '<article><h1>Is Plug-In Solar Legal in X?</h1><div class="answer"><strong>Quick answer:</strong> Gray area.</div></article>')),
        ("entities / nbsp / curly apostrophe", _page(_faq(("It's 18\u00a2 \u2014 EIA", "Don't worry \u2014 18\u00a2/kWh.")),
            "<dl><dt>It&rsquo;s 18&cent; &mdash; EIA</dt><dd>Don&rsquo;t&nbsp;worry &mdash;  18&cent;/kWh.</dd></dl>")),
        ("gap (i): question hyphen vs em dash", _page(_faq(("Renters - A or B?", "Only in Utah.")),
            "<dl><dt>Renters &mdash; A or B?</dt><dd>Only in Utah.</dd></dl>")),
        ("gap (ii): div > strong Q + inline answer", _page(_faq(("Is it legal in the US?", "It depends on your state.")),
            '<div class="answer"><strong>Is it legal in the US?</strong> It depends on your state.</div>')),
        ("$300 threshold allowed", _page(_faq(("Under $300?", "Yes, under $300.")), "<dl><dt>Under $300?</dt><dd>Yes, under $300.</dd></dl>")),
        ("no JSON-LD FAQ at all", "<html><body><dl><dt>Q?</dt><dd>A.</dd></dl></body></html>"),
    ]
    F = [
        ("K1 question not on page", _page(_faq(("Hidden?", "Yes.")), "<p>nothing</p>")),
        ("K1 question in display:none", _page(_faq(("Q?", "A.")), '<div style="display: none"><dl><dt>Q?</dt><dd>A.</dd></dl></div>')),
        ("K2 one word differs", _page(_faq(("Q?", "Check before installing.")), "<dl><dt>Q?</dt><dd>Check first.</dd></dl>")),
        ("K2 JSON-LD has an extra sentence", _page(_faq(("Q?", "A. More.")), "<dl><dt>Q?</dt><dd>A.</dd></dl>")),
        ("K2 answer hyphen vs em dash (not folded)", _page(_faq(("Q?", "Yes - fine.")), "<dl><dt>Q?</dt><dd>Yes &mdash; fine.</dd></dl>")),
        ("gap (ii) inline answer differs", _page(_faq(("Q?", "It depends.")), "<div><strong>Q?</strong> It does not depend.</div>")),
        ("price $1,795.00 in JSON-LD", _page(_faq(("Q?", "It is $1,795.00 today.")), "<dl><dt>Q?</dt><dd>It is $1,795.00 today.</dd></dl>")),
        ("price $9.99 in JSON-LD", _page(_faq(("Q?", "Only $9.99.")), "<dl><dt>Q?</dt><dd>Only $9.99.</dd></dl>")),
        ("empty FAQPage", _page({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": []}, "<p>x</p>")),
        ("heading + paragraph is not a pair", _page(_faq(("Q?", "A.")), "<h3>Q?</h3><p>A.</p>")),
        ("JSON-LD parse error", '<html><head><script type="application/ld+json">{bad</script></head><body></body></html>'),
    ]
    ok = True
    for n, h in P:
        e = check_html(h, n); r = not e; ok &= r
        print("  %s must-pass: %s %s" % ("ok  " if r else "XX  ", n, "" if r else e))
    for n, h in F:
        e = check_html(h, n); r = bool(e); ok &= r
        print("  %s must-fail: %s" % ("ok  " if r else "XX  ", n))
    print("  selftest: %d must-pass, %d must-fail: %s" % (len(P), len(F), "all cases behaved" if ok else "A CASE DID NOT BEHAVE"))
    return ok


def main():
    if not selftest():
        print("SELFTEST FAILED - refusing to report on the real files")
        return 1
    if "--selftest" in sys.argv:
        return 0
    if len(sys.argv) > 1 and not sys.argv[1].startswith("--"):
        repo = sys.argv[1]
    else:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import paths
        repo = paths.SITES["US"]["repo"]
    errs, nq = run(repo)
    for e in errs:
        print("  " + e)
    print("faq_parity_guard: %d JSON-LD questions checked, %d failures" % (nq, len(errs)))
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
