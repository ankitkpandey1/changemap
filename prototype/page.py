"""Prototype page builder: one clickable map of a change. No model is used.

Run through run.sh, which prepares base/, head/ and changed.txt in a work folder.
Everything here is a throwaway prototype; SPEC.md says what the real tool must do.
"""
from __future__ import annotations
import ast, html, json, os, pickle, subprocess, sys, warnings
from collections import defaultdict
from pathlib import Path

warnings.simplefilter("ignore")
sys.path.insert(0, str(Path(__file__).parent))
from index import Tree  # noqa: E402

OUT, TITLE, REPO, BSHA, HSHA = sys.argv[1:6]
base, head = Tree(Path("base")), Tree(Path("head"))


def is_test(p):
    return "/tests/" in p or "/test_" in p or p.startswith("tests/") or "conftest" in p


changed = [l.strip() for l in open("changed.txt") if l.strip().endswith(".py") and not is_test(l)]
mod = lambda rel: rel[:-3].replace("/", ".")
status = {}
for f in changed:
    m = mod(f)
    status[m] = "new" if m not in base.mods else "gone" if m not in head.mods else "changed"


def strip(m):
    p = m.split(".")
    if len(p) > 1 and p[0] == p[1]:
        p = p[2:] or p[:1]
    return p


short = lambda m: ".".join(strip(m)[-2:])
group = lambda m: strip(m)[-2] if len(strip(m)) > 1 else None
node = lambda m: m if m in status else "pkg:" + strip(m)[0]


def fn_edges(tree):
    out = defaultdict(list)
    names = defaultdict(set)  # arrow -> function pairs on it that were linked by name only
    for a, bs in tree.calls.items():
        ma = a.split(":")[0]
        for b in bs:
            mb = b.split(":")[0]
            if ma == mb or (ma not in status and mb not in status):
                continue
            na, nb = node(ma), node(mb)
            if na != nb:
                out[(na, nb)].append((a.split(":")[1], b.split(":")[1]))
                if (a, b) in tree.guessed:
                    names[(na, nb)].add((a.split(":")[1], b.split(":")[1]))
    return out, names


(eb, gb), (eh, gh) = fn_edges(base), fn_edges(head)
keys = [k for k in set(eb) | set(eh) if (k in eb) != (k in eh) or (k[0] in status and k[1] in status)]
hidden = len(set(eb) | set(eh)) - len(keys)
nodes = sorted({n for k in keys for n in k} | set(status))
nid = {n: f"n{i}" for i, n in enumerate(nodes)}


def consts(root, rel):
    p = Path(root) / rel
    out = {}
    if not p.exists():
        return out
    try:
        t = ast.parse(p.read_bytes())
    except SyntaxError:
        return out
    for n in ast.walk(t):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            name = n.targets[0].id
            if name.isupper() and isinstance(n.value, ast.Constant) and isinstance(n.value.value, (str, int)):
                v = repr(n.value.value)
                out[name] = v if len(v) <= 60 else v[:57] + "..."
    return out


def calls_of(tree, q):
    return sorted(short(c.split(":")[0]) + " · " + c.split(":")[1] for c in tree.calls.get(q, ()))


def same_but_docs(a, b):
    """True when two versions of a function differ only in docstrings and comments."""
    import textwrap

    def bare(src):
        tree = ast.parse(textwrap.dedent(src))
        for n in ast.walk(tree):
            body = getattr(n, "body", None)
            if isinstance(body, list) and body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                    and isinstance(body[0].value.value, str):
                body[0] = ast.Pass()
        return ast.dump(tree)
    try:
        return bool(a and b) and bare(a) == bare(b)
    except SyntaxError:
        return False


def source(side, d):
    """The text of one function, decorators included, as it is on that side."""
    try:
        lines = Path(side, d[0]).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    return "\n".join(lines[d[4] - 1:d[5]])


def whole(side, rel):
    """The text of a whole file on one side, or None when it is not there."""
    try:
        return Path(side, rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


ext_called = {b for t in (base, head) for a, bs in t.calls.items() for b in bs if a.split(":")[0] != b.split(":")[0]}
mods = {}
for m, st in status.items():
    rel = m.replace(".", "/") + ".py"
    fns = []
    bq = {q.split(":")[1]: q for q in base.defs if q.split(":")[0] == m}
    hq = {q.split(":")[1]: q for q in head.defs if q.split(":")[0] == m}
    for name in sorted(set(bq) | set(hq)):
        b, h = bq.get(name), hq.get(name)
        if b and h and base.defs[b][2] == head.defs[h][2]:
            continue
        kind = "new" if not b else "gone" if not h else ("sig" if base.defs[b][3] != head.defs[h][3] else "body")
        route = (head.entries.get(h) or base.entries.get(b) or (None, None))[1]
        fns.append(dict(name=name, kind=kind, route=route, main=bool(route) or (b in ext_called) or (h in ext_called) or not name.split('.')[-1].startswith('_'),
                        before=f"{name}({base.defs[b][3]})" if b else None, now=f"{name}({head.defs[h][3]})" if h else None,
                        bline=base.defs[b][1] if b else None, hline=head.defs[h][1] if h else None,
                        cb=calls_of(base, b) if b else [], ch=calls_of(head, h) if h else [],
                        missed=sorted(set(head.missed.get(h, []))) if h else sorted(set(base.missed.get(b, []))),
                        guessed=sorted(short(t.split(":")[0]) + " · " + t.split(":")[1] for t in (head.calls.get(h, ()) if h else base.calls.get(b, ())) if ((h or b), t) in (head if h else base).guessed),
                        src_before=source("base", base.defs[b]) if b else None, src_now=source("head", head.defs[h]) if h else None))
    for f in fns:
        f["docs_only"] = same_but_docs(f["src_before"], f["src_now"])
    cb, ch = consts("base", rel), consts("head", rel)
    mods[nid[m]] = dict(name=short(m), leaf=strip(m)[-1], group=group(m), file=rel, status=st, fns=fns,
                        file_before=whole("base", rel), file_now=whole("head", rel),
                        consts=[[k, ch[k]] for k in sorted(set(ch) - set(cb))] if cb else [])
for n in nodes:
    if n.startswith("pkg:"):
        mods[nid[n]] = dict(name=n[4:], leaf=n[4:], group=None, file=None, status="other", fns=[], consts=[])

pkg = lambda m: m.rsplit(".", 1)[0]
pk_before = {(pkg(a.split(":")[0]), pkg(b.split(":")[0])) for a, bs in base.calls.items() for b in bs}
first_pairs = {(node(a.split(":")[0]), node(b.split(":")[0])) for a, bs in head.calls.items() for b in bs
               if a.split(":")[0] in status and pkg(a.split(":")[0]) != pkg(b.split(":")[0])
               and (pkg(a.split(":")[0]), pkg(b.split(":")[0])) not in pk_before}
edges = {}
for i, k in enumerate(sorted(keys)):
    when = "both" if k in eb and k in eh else "before" if k in eb else "now"
    edges[f"e{i}"] = dict(a=nid[k[0]], b=nid[k[1]], when=when, first=k in first_pairs,
                          before=sorted(set(eb.get(k, []))), now=sorted(set(eh.get(k, []))),
                          guessed=sorted(gb.get(k, set()) | gh.get(k, set())))

ekey = {(nodes_k[0], nodes_k[1]): eid for eid, nodes_k in ((eid, k) for eid, k in zip([f"e{i}" for i in range(len(keys))], sorted(keys)))}


def flow(tree, q):
    """Boxes and arrows on the map that this entry point reaches, following calls through touched modules."""
    if q not in tree.defs:
        return dict(nodes=[], edges=[])
    seen, stack, ns, es = {q}, [q], set(), set()
    while stack:
        a = stack.pop()
        ma = a.split(":")[0]
        na = node(ma)
        if na in nid:
            ns.add(nid[na])
        if ma not in status and a != q:
            continue
        for b in tree.calls.get(a, ()):
            nb = node(b.split(":")[0])
            if nb in nid:
                ns.add(nid[nb])
                if (na, nb) in ekey:
                    es.add(ekey[(na, nb)])
            if b not in seen:
                seen.add(b)
                stack.append(b)
    return dict(nodes=sorted(ns), edges=sorted(es))


rt = lambda t, q: [t.entries[q][1], q.split(":")[1], nid.get(q.split(":")[0]), dict(before=flow(base, q), now=flow(head, q))]
gone_routes = sorted((rt(base, q) for q in base.entries if q not in head.entries), key=lambda r: r[:2])
new_routes = sorted((rt(head, q) for q in head.entries if q not in base.entries), key=lambda r: r[:2])
changed_defs = {q for q in head.defs if q not in base.defs or head.defs[q][2] != base.defs[q][2]}
touched_routes = sorted((rt(head, q) for q in head.entries
                         if head.entries[q][0] == "route" and q in base.entries and (q in changed_defs or head.calls.get(q, set()) & changed_defs)), key=lambda r: r[:2])



def steps(tree, other, start):
    """What an entry point runs, in the order the calls are written. Depth first, each function once."""
    out, seen = [], set()

    def walk(q, depth, guess=False):
        if q in seen or len(out) >= 16 or depth > 4:
            return
        seen.add(q)
        m, fn = q.split(":")
        n = node(m)
        st = "same" if q in other.defs and other.defs[q][2] == tree.defs[q][2] else ("changed" if q in other.defs else "only")
        out.append(dict(m=nid.get(n), mod=short(m) if m in status else n[4:], fn=fn, d=depth, st=st, **({"g": True} if guess else {})))
        for _, t in sorted(set(tree.ordered.get(q, ()))):
            walk(t, depth + 1, (q, t) in tree.guessed)
    walk(start, 0)
    return out


def flows():
    """Entry points the change adds, removes, moves or reaches into, each with its steps before and now."""
    bl = {v[1]: q for q, v in base.entries.items()}
    hl = {v[1]: q for q, v in head.entries.items()}
    out = []
    for lab in sorted(set(bl) | set(hl)):
        b, h = bl.get(lab), hl.get(lab)
        before = steps(base, head, b) if b else []
        now = steps(head, base, h) if h else []
        state = "added" if not b else "removed" if not h else "moved" if b != h else "touched"
        if state == "touched" and all(s["st"] == "same" for s in before + now):
            continue
        kind = (head.entries.get(h) or base.entries.get(b))[0]
        out.append(dict(label=lab, kind=kind, state=state, before=before, now=now))
    order = ['moved', 'added', 'removed', 'touched']
    return sorted(out, key=lambda f: (order.index(f['state']), -len(f['before']) - len(f['now']), f['label']))


# ---- one layout for every view; boxes grouped by package -------------------
FILL = {"new": "#d9f2e1", "gone": "#fbdcdc", "changed": "#fff3d6", "other": "#ffffff"}
LINE = {"new": "#1c7a3e", "gone": "#b3261e", "changed": "#b98900", "other": "#aab2bd"}


def label(m):
    c = defaultdict(int)
    for f in m["fns"]:
        c["chg" if f["kind"] in ("sig", "body") else f["kind"]] += 1
    parts = []
    if c["new"]:
        parts.append(f'<FONT COLOR="#1c7a3e">+{c["new"]}</FONT>')
    if c["gone"]:
        parts.append(f'<FONT COLOR="#b3261e">−{c["gone"]}</FONT>')
    if c["chg"]:
        parts.append(f'<FONT COLOR="#8a6100">~{c["chg"]}</FONT>')
    name = m["leaf"] if m["group"] else m["name"]
    if m["status"] == "other":
        return f"<{name}>"
    return f'<<B>{name}</B>' + (f'<BR/><FONT POINT-SIZE="11">{"  ".join(parts)}</FONT>' if parts else "") + ">"


d = ['digraph g { rankdir=' + os.environ.get('RANKDIR', 'LR') + '; bgcolor="transparent"; nodesep=0.18; ranksep=0.75; compound=true; fontname="Helvetica";',
     'node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=13, margin="0.16,0.08"];',
     'edge [arrowsize=0.7];']
groups = defaultdict(list)
for n in nodes:
    groups[mods[nid[n]]["group"]].append(n)


def node_line(n):
    m = mods[nid[n]]
    extra = ', fontsize=13, fontcolor="#3d4654", margin="0.12,0.06"' if m["status"] == "other" else f', fontsize={14 + min(9, len(m["fns"]) // 5)}'
    return f'"{nid[n]}" [id="{nid[n]}", class="node st-{m["status"]}", label={label(m)}, fillcolor="{FILL[m["status"]]}", color="{LINE[m["status"]]}"{extra}];'


for gi, (g, ns) in enumerate(sorted(groups.items(), key=lambda kv: kv[0] or "")):
    if g and len(ns) > 1:
        d.append(f'subgraph cluster_{gi} {{ label="{g}"; labeljust=l; fontsize=14; fontcolor="#5b6470"; style="rounded,filled"; fillcolor="#f0f2f5"; color="#d5dae1"; margin=14;')
        d += [node_line(n) for n in ns]
        d.append("}")
    else:
        for n in ns:
            if g:  # lone module in its package: keep the full short name
                mods[nid[n]]["group"] = None
            d.append(node_line(n))
for eid, e in edges.items():
    c = {"both": "#aab2bd", "before": "#b3261e", "now": "#1c7a3e"}[e["when"]]
    d.append(f'"{e["a"]}" -> "{e["b"]}" [id="{eid}", class="edge w-{e["when"]}", color="{c}", penwidth={1.1 if e["when"] == "both" else 2}];')
d.append("}")
r = subprocess.run(["dot", "-Tsvg"], input="\n".join(d), capture_output=True, text=True)
if "<svg" not in r.stdout:
    sys.exit("dot failed: " + r.stderr[:500])
svg = r.stdout[r.stdout.index("<svg"):]

assert head.followed_sites + head.guessed_sites + head.unresolved == head.total, "reader totals do not add up"
DATA = dict(mods=mods, edges=edges, gone_routes=gone_routes, new_routes=new_routes, touched_routes=touched_routes,
            repo=REPO, bsha=BSHA, hsha=HSHA, hidden=hidden, flows=flows(), reader=dict(followed=head.followed_sites, guessed=head.guessed_sites, missed=head.unresolved),
            counts={k: sum(1 for v in status.values() if v == k) for k in ("new", "gone", "changed")})
if os.environ.get("CHANGEMAP_JSON"):  # the data alone, for the React page in web/
    DATA["title"] = sys.argv[2] if len(sys.argv) > 2 else ""
    Path(os.environ["CHANGEMAP_JSON"]).write_text(json.dumps(DATA))
page = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>changemap prototype</title><style>
*{box-sizing:border-box} html,body{height:100%;margin:0}
:root{--fg:#1d2330;--mut:#5b6470;--line:#dfe3e8;--bg:#f6f7f9;--red:#b3261e;--green:#1c7a3e;--amber:#8a6100;--blue:#1a5fb4}
body{background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,Segoe UI,Helvetica,Arial,sans-serif;display:flex;flex-direction:column}
header{padding:10px 16px;background:#fff;border-bottom:1px solid var(--line);display:flex;gap:12px;align-items:center;flex-wrap:wrap}
h1{font-size:16px;margin:0;max-width:46ch;white-space:nowrap;overflow:hidden;text-overflow:ellipsis} .mut{color:var(--mut)}
button{font:inherit;color:inherit}
.seg{display:inline-flex;border:1px solid #cfd5dc;border-radius:8px;overflow:hidden}
.seg button{padding:6px 14px;border:0;background:#fff;cursor:pointer;border-right:1px solid #cfd5dc}.seg button:last-child{border-right:0}
.seg button.on{background:var(--fg);color:#fff} .seg button:hover:not(.on){background:#eef0f3}
#q{font:inherit;padding:6px 10px;border:1px solid #cfd5dc;border-radius:8px;width:230px;margin-left:auto}
#q:focus,button:focus-visible{outline:2px solid var(--blue);outline-offset:1px}
.chips{display:flex;gap:8px;flex-wrap:wrap;padding:8px 16px;background:#fff;border-bottom:1px solid var(--line);align-items:center}
.chip{padding:5px 12px;border:1px solid #cfd5dc;background:#fff;border-radius:999px;cursor:pointer}.chip:hover{background:#eef0f3}
.chip b{font-size:15px;margin-right:2px}.chip.on{background:var(--fg);color:#fff;border-color:var(--fg)} .chip[disabled]{opacity:.45;cursor:default}
.key{margin-left:auto;font-size:12.5px;color:var(--mut);display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.sw{display:inline-block;width:12px;height:12px;border-radius:3px;border:1.5px solid;vertical-align:-2px;margin-right:4px}
#wrap{flex:1;display:flex;min-height:0} #map{flex:1;overflow:hidden;position:relative;cursor:grab;background:#fbfbfc}
#map.drag{cursor:grabbing} #map svg{position:absolute;left:0;top:0;transform-origin:0 0}
#side{width:440px;max-width:46vw;background:#fff;border-left:1px solid var(--line);overflow:auto}
.crumb{position:sticky;top:0;background:#fff;padding:10px 16px 8px;border-bottom:1px solid #eef0f3;font-size:13px;z-index:2}
.crumb a{color:var(--blue);text-decoration:none}.crumb a:hover{text-decoration:underline} .body{padding:12px 16px 30px}
#side h2{font-size:17px;margin:0 0 4px;word-break:break-word} #side h3{font-size:12px;margin:18px 0 6px;color:var(--mut);text-transform:uppercase;letter-spacing:.04em}
.tag{display:inline-block;padding:0 8px;border-radius:999px;font-size:12px;border:1px solid;white-space:nowrap;font-weight:500}
.t-new{background:#d9f2e1;border-color:var(--green)}.t-gone{background:#fbdcdc;border-color:var(--red)}.t-changed,.t-sig,.t-body{background:#fff3d6;border-color:#b98900}.t-other{background:#fff;border-color:#aab2bd}
.row{display:block;width:100%;text-align:left;background:none;border:0;border-bottom:1px solid #eef0f3;padding:7px 6px;cursor:pointer;border-radius:4px}
.row:hover{background:#f1f4f8} .row.flat{cursor:default}.row.flat:hover{background:none}
code,.sig{font:12.5px/1.45 ui-monospace,Menlo,Consolas,monospace;word-break:break-word} .one{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.del{color:var(--red);text-decoration:line-through} .add{color:var(--green)} a{color:var(--blue)}
details{border:1px solid #e6e9ee;border-radius:8px;margin:8px 0;overflow:hidden} summary{padding:8px 10px;cursor:pointer;background:#f8f9fb;font-weight:600;user-select:none}
details .row{padding-left:12px}
.bar{display:inline-block;height:8px;border-radius:4px;vertical-align:middle;margin-right:1px}
.stat{display:grid;grid-template-columns:repeat(2,1fr);gap:8px;margin:10px 0}.stat div{border:1px solid #e6e9ee;border-radius:8px;padding:8px 10px}.stat b{font-size:20px;display:block}
.node,.edge{cursor:pointer;transition:opacity .15s} .dim{opacity:.1}
.node:hover>path,.node:hover>polygon{stroke-width:2.6px} .edge:hover>path:not(.hit){stroke-width:4px}
.sel>path:not(.hit),.sel>polygon{stroke-width:3.6px} .hit{stroke:transparent!important;stroke-width:16px;fill:none}
body[data-mode=before] .st-new, body[data-mode=before] .w-now{display:none}
body[data-mode=now] .st-gone, body[data-mode=now] .w-before{display:none}
.zoom{position:absolute;right:12px;top:12px;display:flex;flex-direction:column;border:1px solid #cfd5dc;border-radius:8px;overflow:hidden;background:#fff}
.zoom button{border:0;background:#fff;width:34px;height:32px;cursor:pointer;font-size:17px;border-bottom:1px solid #e6e9ee}.zoom button:last-child{border:0;font-size:11px}.zoom button:hover{background:#eef0f3}
.hint{position:absolute;left:12px;bottom:10px;background:#ffffffe6;padding:5px 10px;border-radius:6px;font-size:12px;color:var(--mut);border:1px solid #e6e9ee}
#tip{position:fixed;pointer-events:none;background:#1d2330;color:#fff;padding:6px 10px;border-radius:6px;font-size:12.5px;max-width:320px;display:none;z-index:9;box-shadow:0 4px 14px #0003}
kbd{font:11px ui-monospace,monospace;border:1px solid #cfd5dc;border-radius:4px;padding:0 4px;background:#f8f9fb}
</style></head><body data-mode="change">
<header><h1 title="__TITLE__">__TITLE__</h1><span class="mut">__BSHA__ → __HSHA__</span>
<span class="seg" role="tablist"><button data-m="before">Before</button><button data-m="now">Now</button><button data-m="change" class="on">What changed</button></span>
<input id="q" type="search" placeholder="Find a module or function  ( / )" autocomplete="off"></header>
<div class="chips"><span id="chips" style="display:contents"></span>
<span class="key"><span><i class="sw" style="background:#fbdcdc;border-color:#b3261e"></i>deleted</span><span><i class="sw" style="background:#d9f2e1;border-color:#1c7a3e"></i>new</span><span><i class="sw" style="background:#fff3d6;border-color:#b98900"></i>changed</span><span><i class="sw" style="background:#fff;border-color:#aab2bd"></i>not edited</span><span>functions: <b style="color:#1c7a3e">+</b>added <b style="color:#b3261e">−</b>removed <b style="color:#8a6100">~</b>changed</span></span></div>
<div id="wrap"><div id="map">__SVG__
<div class="zoom"><button id="zi" title="Zoom in">+</button><button id="zo" title="Zoom out">−</button><button id="zf" title="Show the whole map">Fit</button></div>
<div class="hint">Click a box or an arrow · scroll to zoom · drag to move · <kbd>Esc</kbd> back to overview</div></div><div id="side"></div></div><div id="tip"></div>
<script>const D=__DATA__;
const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)],side=$('#side'),svg=$('#map svg'),map=$('#map'),tip=$('#tip');
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const WORD={new:'new',gone:'deleted',changed:'changed',other:'not edited',sig:'signature changed',body:'code inside changed'};
const KINDS=[['gone','Deleted functions'],['new','New functions'],['sig','Signature changed'],['body','Same signature, code inside changed']];
const W={before:'only before',now:'only now',both:'before and now'};
const E=Object.entries(D.edges),edgesOf=id=>E.filter(([k,e])=>e.a==id||e.b==id);
const code=(file,line,sha,text)=>file?`<a target="_blank" rel="noopener" href="${D.repo}/blob/${sha}/${file}${line?'#L'+line:''}">${text}</a>`:'';
const tag=(st,t)=>`<span class="tag t-${st}">${esc(t||WORD[st])}</span>`;
const modTag=id=>D.mods[id]?tag(D.mods[id].status,D.mods[id].name):'';
const cnt=m=>{const c={new:0,gone:0,chg:0};m.fns.forEach(f=>c[f.kind=='sig'||f.kind=='body'?'chg':f.kind]++);return c};
function render(crumbs,body){side.innerHTML=`<div class="crumb">${crumbs.map((c,i)=>i<crumbs.length-1?`<a href="#" data-go="${c[1]}">${esc(c[0])}</a> › `:`<b>${esc(c[0])}</b>`).join('')}</div><div class="body">${body}</div>`;side.scrollTop=0}
function clearSel(){$$('.sel').forEach(e=>e.classList.remove('sel'));$$('.dim').forEach(e=>e.classList.remove('dim'));$$('.chip.on').forEach(e=>e.classList.remove('on'))}
function focus(ids){const keep=new Set(ids);$$('.node,.edge').forEach(g=>g.classList.toggle('dim',!keep.has(g.id)))}
function reveal(id){const el=document.getElementById(id);if(!el)return;const r=el.getBoundingClientRect(),m=map.getBoundingClientRect();
 if(r.left<m.left+20||r.right>m.right-20||r.top<m.top+20||r.bottom>m.bottom-20){x+=m.left+m.width/2-(r.left+r.width/2);y+=m.top+m.height/2-(r.top+r.height/2);apply(true)}}
function go(h){location.hash=h}
function overview(){clearSel();const c=D.counts,first=E.filter(([k,e])=>e.first).length;
 const top=Object.entries(D.mods).filter(([k,m])=>m.fns.length).sort((a,b)=>b[1].fns.length-a[1].fns.length),mx=top.length?top[0][1].fns.length:1;
 render([['Overview','']],`<h2>What this change is</h2>
 <div class="stat"><div><b>${c.new} / ${c.gone} / ${c.changed}</b>modules new / deleted / changed</div><div><b>${D.gone_routes.length} / ${D.new_routes.length}</b>API routes removed / added</div>
 <div><b>${D.touched_routes.length}</b>routes that call changed code directly</div><div><b>${first}</b>links made for the first time</div></div>
 ${[['gone','Deleted'],['new','New']].map(([st,t])=>{const ms=Object.entries(D.mods).filter(([k,m])=>m.status==st);return ms.length?`<h3>${t}</h3><div style="line-height:2">${ms.map(([k])=>`<a href="#" data-go="${k}" style="text-decoration:none">${modTag(k)}</a>`).join(' ')}</div>`:''}).join('')}
 <h3>Where most of the change is</h3>`+top.slice(0,10).map(([k,m])=>{const n=cnt(m),w=v=>Math.max(v?3:0,Math.round(120*v/mx));
 return `<button class="row" data-go="${k}">${modTag(k)} <span class="mut" style="float:right">${m.fns.length} functions</span><br>
 <i class="bar" style="width:${w(n.new)}px;background:#1c7a3e"></i><i class="bar" style="width:${w(n.gone)}px;background:#b3261e"></i><i class="bar" style="width:${w(n.chg)}px;background:#d9a300"></i></button>`}).join('')
 +(top.length>10?`<p class="mut">and ${top.length-10} more modules with smaller changes. Use the search box to find one.</p>`:'')
 +`<h3>How this page was made</h3><p class="mut">A script compared the two commits. No AI model was used, so it costs no tokens. ${D.hidden} links that are the same before and now are left out to keep the map readable. Calls made through a variable or a parent class cannot be followed and are missing.</p>`)}
function routes(title,list,key){clearSel();$('#chip-'+key).classList.add('on');const ids=[...new Set(list.map(r=>r[2]).filter(Boolean))];focus(ids.flatMap(id=>[id,...edgesOf(id).map(([k])=>k)]));if(ids[0])reveal(ids[0]);
 render([['Overview',''],[title,'']],`<h2>${title}</h2><p class="mut">Click a route to see what it reaches. Paths are shown without the controller's own prefix.${key=='touched'?' Only routes one call away from changed code are counted; routes further away are not listed.':''}</p>`+list.map((r,i)=>`<button class="row" data-go="${key}/${i}"><code>${esc(r[0])}</code><br><span class="mut">${esc(r[1])}</span> ${modTag(r[2])}</button>`).join(''))}
const RT={gone:['API routes removed','gone_routes'],added:['API routes added','new_routes'],touched:['Routes that call changed code directly','touched_routes']};
function showFlow(key,i){const r=D[RT[key][1]][i];if(!r)return overview();clearSel();const b=r[3].before,n=r[3].now,bn=new Set(b.nodes),nn=new Set(n.nodes);
 const md=document.body.dataset.mode;focus(md=='before'?[...b.nodes,...b.edges]:md=='now'?[...n.nodes,...n.edges]:[...b.nodes,...n.nodes,...b.edges,...n.edges]);if(r[2]){document.getElementById(r[2]).classList.add('sel');reveal(r[2])}
 const all=[...new Set([...b.nodes,...n.nodes])].filter(id=>id!=r[2]),grp=(t,ids,cls)=>ids.length?`<h3>${t} (${ids.length})</h3>`+ids.map(id=>`<button class="row" data-go="${id}"><span class="${cls}">${modTag(id)}</span></button>`).join(''):'';
 render([['Overview',''],[RT[key][0],key],[r[0],'']],`<h2><code style="font-size:15px">${esc(r[0])}</code></h2><div class="mut">${esc(r[1])} ${r[2]?`in <a href="#" data-go="${r[2]}">${esc(D.mods[r[2]].name)}</a>`:''}</div>
 <p>The lit part of the map is what this route reaches, following calls through the changed code. <b>Showing: ${md=='before'?'before the change':md=='now'?'after the change':'before and after together'}.</b> Use Before / Now at the top to see one side.</p>`
 +grp('Reached only before',all.filter(id=>bn.has(id)&&!nn.has(id)),'')+grp('Reached only now',all.filter(id=>!bn.has(id)&&nn.has(id)),'')+grp('Reached before and now',all.filter(id=>bn.has(id)&&nn.has(id)),'')
 +(all.length?'':'<p class="mut">The script could not follow any call from this route into the rest of the map.</p>'))}
function names(){clearSel();$('#chip-names').classList.add('on');const ms=Object.entries(D.mods).filter(([k,m])=>m.consts.length);focus(ms.map(([k])=>k));
 render([['Overview',''],['New named values','']],`<h2>New named values</h2><p class="mut">New constants in files that already existed: job names, limits, keys. A new background job usually shows up here.</p>`+ms.map(([k,m])=>`<h3><a href="#" data-go="${k}" style="text-decoration:none">${modTag(k)}</a></h3>`+m.consts.map(c=>`<div class="row flat"><code>${esc(c[0])} = ${esc(c[1])}</code></div>`).join('')).join(''))}
function firsts(){clearSel();$('#chip-first').classList.add('on');const es=E.filter(([k,e])=>e.first);focus(es.flatMap(([k,e])=>[k,e.a,e.b]));
 render([['Overview',''],['First-time links','']],`<h2>Done here for the first time</h2><p class="mut">These two parts had no call between them before this change.</p>`+es.map(([k,e])=>`<button class="row" data-go="${k}">${modTag(e.a)} now calls ${modTag(e.b)}</button>`).join(''))}
function fnRow(id,f,i){return `<button class="row" data-go="${id}/${i}" title="${esc(f.now||f.before)}">${f.route?`<b>${esc(f.route)}</b><br>`:''}${f.kind=='sig'?`<span class="sig one del">${esc(f.before)}</span><span class="sig one add">${esc(f.now)}</span>`:`<span class="sig one">${esc(f.now||f.before)}</span>`}</button>`}
function showMod(id){const m=D.mods[id];if(!m)return overview();clearSel();const es=edgesOf(id);focus([id,...es.flatMap(([k,e])=>[k,e.a,e.b])]);document.getElementById(id).classList.add('sel');reveal(id);
 const sha=m.status=='gone'?D.bsha:D.hsha;let h=`<h2>${esc(m.name)} ${tag(m.status)}</h2><div class="mut">${m.file?esc(m.file)+' · '+code(m.file,null,sha,'open code'):'A part of the system this change did not edit. It is on the map because changed code calls it.'}</div>`;
 for(const [k,t] of KINDS){const fs=m.fns.map((f,i)=>[f,i]).filter(([f])=>f.kind==k);const mn=fs.filter(([f])=>f.main),hp=fs.filter(([f])=>!f.main);
 if(fs.length)h+=`<details open><summary>${tag(k=='gone'?'gone':k=='new'?'new':'changed',fs.length)} ${t}</summary>${mn.map(([f,i])=>fnRow(id,f,i)).join('')}${hp.length?`<details style="margin:6px 8px"><summary style="font-weight:400">${hp.length} internal helpers</summary>${hp.map(([f,i])=>fnRow(id,f,i)).join('')}</details>`:''}</details>`}
 if(m.consts.length)h+=`<details open><summary>${tag('new',m.consts.length)} New named values</summary>${m.consts.map(c=>`<div class="row flat"><code>${esc(c[0])} = ${esc(c[1])}</code></div>`).join('')}</details>`;
 const lst=(t,a,o)=>a.length?`<h3>${t}</h3>`+a.map(([k,e])=>`<button class="row" data-go="${k}">${modTag(o(e))} <span class="mut" style="float:right">${W[e.when]}${e.first?' · first time':''}</span></button>`).join(''):'';
 render([['Overview',''],[m.name,'']],h+lst('Calls',es.filter(([k,e])=>e.a==id),e=>e.b)+lst('Is called by',es.filter(([k,e])=>e.b==id),e=>e.a))}
function showFn(id,i){const m=D.mods[id],f=m&&m.fns[i];if(!f)return showMod(id);clearSel();const es=edgesOf(id);focus([id,...es.flatMap(([k,e])=>[k,e.a,e.b])]);document.getElementById(id).classList.add('sel');
 const b=new Set(f.cb),n=new Set(f.ch),all=[...new Set([...f.cb,...f.ch])].sort((p,q)=>(b.has(p)&&n.has(p))-(b.has(q)&&n.has(q))||p.localeCompare(q));
 render([['Overview',''],[m.name,id],[f.name,'']],`<h2>${esc(f.name)} ${tag(f.kind=='gone'?'gone':f.kind=='new'?'new':'changed',WORD[f.kind])}</h2>
 <div class="mut">${[f.bline?code(m.file,f.bline,D.bsha,'code before'):'',f.hline?code(m.file,f.hline,D.hsha,'code now'):''].filter(Boolean).join(' · ')}</div>
 ${f.route?`<p>API route: <b>${esc(f.route)}</b></p>`:''}
 ${f.before&&f.kind!='new'?`<h3>Before</h3><span class="sig ${f.kind=='sig'||f.kind=='gone'?'del':''}">${esc(f.before)}</span>`:''}${f.now&&f.kind!='gone'?`<h3>Now</h3><span class="sig ${f.kind=='sig'||f.kind=='new'?'add':''}">${esc(f.now)}</span>`:''}
 <h3>What it calls</h3>`+(all.length?all.map(c=>`<div class="row flat"><span class="${b.has(c)&&!n.has(c)?'del':(!b.has(c)&&n.has(c)?'add':'')}">${esc(c)}</span> <span class="mut" style="float:right">${b.has(c)&&n.has(c)?'before and now':b.has(c)?'only before':'only now'}</span></div>`).join(''):'<p class="mut">No calls into this codebase that the script could follow.</p>'))}
function showEdge(k){const e=D.edges[k];if(!e)return overview();clearSel();focus([k,e.a,e.b]);document.getElementById(k).classList.add('sel');reveal(e.a);
 const T={before:'This link existed only before the change.',now:'This link exists only after the change.',both:'This link exists before and after.'};
 const part=(t,a,cls)=>a.length?`<h3>${t} (${a.length})</h3>`+a.map(p=>`<div class="row flat ${cls}"><code>${esc(p[0])}</code> → <code>${esc(p[1])}</code></div>`).join(''):'';
 const bs=new Set(e.before.map(String)),ns=new Set(e.now.map(String));
 render([['Overview',''],[D.mods[e.a].name,e.a],['calls '+D.mods[e.b].name,'']],`<h2><a href="#" data-go="${e.a}" style="text-decoration:none">${modTag(e.a)}</a> calls <a href="#" data-go="${e.b}" style="text-decoration:none">${modTag(e.b)}</a></h2><p>${T[e.when]}${e.first?' These two parts never called each other before.':''}</p>`
 +part('Calls removed',e.before.filter(p=>!ns.has(String(p))),'del')+part('Calls added',e.now.filter(p=>!bs.has(String(p))),'add')+part('Calls on both sides',e.now.filter(p=>bs.has(String(p))),''))}
function search(q){q=q.trim().toLowerCase();if(!q)return route();clearSel();const ms=[],fs=[];
 for(const [id,m] of Object.entries(D.mods)){if(m.name.toLowerCase().includes(q))ms.push(id);m.fns.forEach((f,i)=>{if(f.name.toLowerCase().includes(q)||(f.route||'').toLowerCase().includes(q))fs.push([id,f,i])})}
 focus([...new Set([...ms,...fs.map(r=>r[0])])]);
 render([['Overview',''],['Search','']],`<h2>${ms.length+fs.length} found for "${esc(q)}"</h2>`+(ms.length?`<h3>Modules</h3>`+ms.map(id=>`<button class="row" data-go="${id}">${modTag(id)}</button>`).join(''):'')
 +(fs.length?`<h3>Functions</h3>`+fs.slice(0,80).map(([id,f,i])=>`<button class="row" data-go="${id}/${i}">${tag(f.kind=='gone'?'gone':f.kind=='new'?'new':'changed',WORD[f.kind])} <code>${esc(f.name)}</code> <span class="mut">in ${esc(D.mods[id].name)}</span></button>`).join(''):'')
 +(!ms.length&&!fs.length?'<p class="mut">Nothing on this page matches. Only modules and functions that this change touched are listed.</p>':''))}
function route(){const h=decodeURIComponent(location.hash.slice(1)),[a,b]=h.split('/');
 if(RT[a]&&b!==undefined)showFlow(a,+b);else if(h=='gone')routes('API routes removed',D.gone_routes,'gone');else if(h=='added')routes('API routes added',D.new_routes,'added');else if(h=='touched')routes('Routes that call changed code directly',D.touched_routes,'touched');
 else if(h=='first')firsts();else if(h=='names')names();else if(D.mods[a]&&b!==undefined)showFn(a,+b);else if(D.mods[a])showMod(a);else if(D.edges[a])showEdge(a);else overview()}
$('#chips').innerHTML=[['gone',D.gone_routes.length,'API routes removed'],['added',D.new_routes.length,'API routes added'],['touched',D.touched_routes.length,'routes that call changed code directly'],['first',E.filter(([k,e])=>e.first).length,'first-time links'],['names',Object.values(D.mods).reduce((n,m)=>n+m.consts.length,0),'new named values']]
 .map(([k,n,t])=>`<button class="chip" id="chip-${k}" data-go="${k}" ${n?'':'disabled'}><b>${n}</b> ${t}</button>`).join('');
document.addEventListener('click',ev=>{const g=ev.target.closest('[data-go]');if(!g||g.disabled)return;ev.preventDefault();$('#q').value='';const h=g.dataset.go;if(location.hash.slice(1)==h)route();else go(h)});
$$('.seg button').forEach(b=>b.onclick=()=>{document.body.dataset.mode=b.dataset.m;$$('.seg button').forEach(x=>x.classList.toggle('on',x==b));if(!$('#q').value)route()});
$('#q').addEventListener('input',ev=>search(ev.target.value));
document.addEventListener('keydown',ev=>{const inq=document.activeElement==$('#q');if(ev.key=='Escape'){$('#q').value='';$('#q').blur();if(location.hash.length>1)go('');else route()}else if(ev.key=='/'&&!inq){ev.preventDefault();$('#q').focus()}
 else if(!inq&&'123'.includes(ev.key))$$('.seg button')[+ev.key-1].click()});
// wider click target for arrows
$$('.edge').forEach(g=>{const p=g.querySelector('path');if(p){const c=p.cloneNode();c.setAttribute('class','hit');g.appendChild(c)}});
$$('.node title,.edge title,.cluster title').forEach(t=>t.remove());
let moved=false;svg.addEventListener('click',ev=>{if(moved)return;const g=ev.target.closest('.node,.edge');$('#q').value='';go(g?g.id:'')});
svg.addEventListener('mousemove',ev=>{const g=ev.target.closest('.node,.edge');if(!g||drag){tip.style.display='none';return}let t;
 if(D.mods[g.id]){const m=D.mods[g.id],c=cnt(m);t=`<b>${esc(m.name)}</b> · ${WORD[m.status]}`+(m.fns.length?`<br>${c.new} functions added, ${c.gone} removed, ${c.chg} changed`:'')}
 else{const e=D.edges[g.id];t=`<b>${esc(D.mods[e.a].name)}</b> calls <b>${esc(D.mods[e.b].name)}</b><br>${W[e.when]}${e.first?' · first time':''}`}
 tip.innerHTML=t;tip.style.display='block';tip.style.left=Math.min(ev.clientX+14,innerWidth-330)+'px';tip.style.top=ev.clientY+16+'px'});
svg.addEventListener('mouseleave',()=>tip.style.display='none');
// pan and zoom
let s=1,x=10,y=10;function apply(smooth){svg.style.transition=smooth?'transform .25s':'none';svg.style.transform=`translate(${x}px,${y}px) scale(${s})`}
function fit(){const w=svg.width.baseVal.value,h=svg.height.baseVal.value;s=Math.min(map.clientWidth/w,map.clientHeight/h,1.4)*0.96;x=(map.clientWidth-w*s)/2;y=(map.clientHeight-h*s)/2;apply(true)}
function zoom(k,px,py,smooth){k=Math.min(Math.max(s*k,0.15),4)/s;x=px-(px-x)*k;y=py-(py-y)*k;s*=k;apply(smooth)}
map.addEventListener('wheel',ev=>{ev.preventDefault();const r=map.getBoundingClientRect();zoom(ev.deltaY<0?1.15:1/1.15,ev.clientX-r.left,ev.clientY-r.top)},{passive:false});
$('#zi').onclick=()=>zoom(1.3,map.clientWidth/2,map.clientHeight/2,true);$('#zo').onclick=()=>zoom(1/1.3,map.clientWidth/2,map.clientHeight/2,true);$('#zf').onclick=fit;
let drag=null;map.addEventListener('mousedown',ev=>{if(ev.target.closest('.zoom'))return;drag=[ev.clientX-x,ev.clientY-y,ev.clientX,ev.clientY];moved=false});
window.addEventListener('mousemove',ev=>{if(!drag)return;if(Math.abs(ev.clientX-drag[2])+Math.abs(ev.clientY-drag[3])>4){moved=true;map.classList.add('drag')}x=ev.clientX-drag[0];y=ev.clientY-drag[1];apply()});
window.addEventListener('mouseup',()=>{drag=null;map.classList.remove('drag');setTimeout(()=>moved=false,0)});window.addEventListener('resize',fit);
window.addEventListener('hashchange',route);fit();svg.style.transition='none';route();
</script></body></html>"""
page = (page.replace("__TITLE__", html.escape(TITLE)).replace("__BSHA__", BSHA[:7]).replace("__HSHA__", HSHA[:7])
        .replace("__SVG__", svg).replace("__DATA__", json.dumps(DATA).replace("</", "<\\/")))
open(OUT, "w").write(page)
print("modules:", len(nodes), "links:", len(edges), "bytes:", len(page))
