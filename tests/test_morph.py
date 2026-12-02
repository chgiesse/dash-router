import json
import shutil
import subprocess
from pathlib import Path

import pytest
from dash import html

from dash_router import ChildContainer, Morph, MorphGroup, RootContainer, SlotContainer, Transition, morph


def test_morph_single_and_multi_part_keys():
    assert morph("hero-title") == {"data-morph": "hero-title"}
    assert morph("order", 1003, child=".badge", alias=("row", 2)) == {
        "data-morph": "order:1003",
        "data-morph-child": ".badge",
        "data-morph-alias": "order@alias:row:2",
    }


def test_morph_requires_key():
    with pytest.raises(ValueError, match="at least one key part"):
        morph()


def test_morph_group_explicit_and_automatic_prefixes():
    explicit = morph.group("risk-step")
    assert isinstance(explicit, MorphGroup)
    assert explicit("abc", "fetch-data", child=".icon", alias=(0, "fetch-data")) == {
        "data-morph": "risk-step:abc:fetch-data",
        "data-morph-child": ".icon",
        "data-morph-alias": "risk-step@alias:0:fetch-data",
    }
    assert explicit.alias(0, "fetch-data", child=".icon") == {
        "data-morph": "risk-step@alias:0:fetch-data",
        "data-morph-child": ".icon",
    }

    auto_a = morph.group()
    auto_b = morph.group()
    assert auto_a.prefix != auto_b.prefix
    assert "test_morph:" in auto_a.prefix
    assert auto_a("id")["data-morph"].startswith(auto_a.prefix)
    assert auto_a(1, alias=0)["data-morph-alias"] == auto_a.alias(0)["data-morph"]


def test_morph_and_transition_components_wrap_containers_cleanly():
    child = ChildContainer(html.Div("a"), parent_id="orders")
    slot = SlotContainer(html.Div("b"), parent_id="orders", slot_name="table", keep_mounted=True)
    root = RootContainer()

    wrapped_root = Morph(Transition(root, type="fade-up", duration=220, mode="enter"), duration=280, stagger=15)
    assert wrapped_root._type == "Morph"
    assert wrapped_root._namespace == "dash_router"
    payload = wrapped_root.to_plotly_json()
    assert payload["props"]["disabled"] is False
    assert payload["props"]["duration"] == 280
    assert payload["props"]["stagger"] == 15

    transition_comp = payload["props"]["children"]
    assert isinstance(transition_comp, Transition)
    transition_payload = transition_comp.to_plotly_json()
    assert transition_payload["type"] == "Transition"
    assert transition_payload["props"]["type"] == "fade-up"
    assert transition_payload["props"]["duration"] == 220
    assert transition_payload["props"]["mode"] == "enter"
    assert transition_payload["props"]["easing"] == "ease-out"
    assert transition_payload["props"]["disabled"] is False

    composed = Morph([Transition(child), Transition(slot, disabled=True)], id="orders-morph")
    assert getattr(composed, "id") == "orders-morph"
    assert getattr(slot, "keepMounted") is True
    assert getattr(child, "keepMounted") is False


def test_bundle_exports_decoupled_components():
    if shutil.which("node") is None:
        pytest.skip("node is required for the bundle export test")

    bundle_path = Path(__file__).resolve().parents[1] / "src" / "dash_router" / "dash_router.min.js"
    script = f"""
    global.self = global;
    global.window = global;
    window.location = {{ pathname: "/", search: "", hash: "" }};
    window.history = {{ pushState: () => {{}}, replaceState: () => {{}} }};
    const Module = require("module");
    const origLoad = Module._load;
    Module._load = function(request, parent, isMain) {{
      if (request === "react") return {{
        Component: class {{}},
        memo: (c) => c,
        createContext: (v) => ({{ Provider: () => null, _defaultValue: v }}),
      }};
      return origLoad.call(this, request, parent, isMain);
    }};
    const pkg = require({json.dumps(str(bundle_path))});
    console.log(JSON.stringify(Object.keys(pkg).sort()));
    """
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == [
        "ChildContainer",
        "LazyContainer",
        "Morph",
        "RouteOverlay",
        "SlotContainer",
        "Transition",
        "UrlCommit",
        "UrlParam",
        "UrlSegment",
    ]


def test_bundle_does_not_contain_app_specific_probe():
    bundle_path = Path(__file__).resolve().parents[1] / "src" / "dash_router" / "dash_router.min.js"
    assert "report-step-check" not in bundle_path.read_text(encoding="utf-8")


def test_morph_flights_are_isolated_and_respect_nested_keep_mounted():
    if shutil.which("node") is None:
        pytest.skip("node is required for the morph runtime test")

    pkg_dir = Path(__file__).resolve().parents[1]
    nm_dir = pkg_dir / "node_modules"
    if not (nm_dir / "typescript").is_dir():
        pytest.skip("packages/dash-router/node_modules/typescript is required for the morph runtime test")

    script = f"""
    const fs = require("fs");
    const path = require("path");
    const Module = require("module");
    const pkgDir = {json.dumps(str(pkg_dir))};
    const nmDir = {json.dumps(str(nm_dir))};
    module.paths.unshift(nmDir);
    const ts = require(path.join(nmDir, "typescript"));

    const origResolve = Module._resolveFilename;
    Module._resolveFilename = function(req, parent, isMain, opts) {{
      if (req === "props/dash") return path.join(pkgDir, "src/ts/props/dash.ts");
      if (parent && parent.filename && parent.filename.startsWith(path.join(pkgDir, "src/ts")) && req.startsWith(".")) {{
        const base = path.resolve(path.dirname(parent.filename), req);
        for (const ext of ["", ".ts", ".tsx"]) {{
          if (fs.existsSync(base + ext) && fs.statSync(base + ext).isFile()) return base + ext;
        }}
      }}
      return origResolve.call(this, req, parent, isMain, opts);
    }};
    for (const ext of [".ts", ".tsx"]) {{
      Module._extensions[ext] = function(mod, filename) {{
        const src = fs.readFileSync(filename, "utf8");
        const out = ts.transpileModule(src, {{
          fileName: filename,
          compilerOptions: {{
            module: ts.ModuleKind.CommonJS,
            target: ts.ScriptTarget.ES2018,
            jsx: ts.JsxEmit.React,
            esModuleInterop: true,
          }},
        }});
        return mod._compile(out.outputText, filename);
      }};
    }}

    // Minimal DOM + WAAPI mock
    const attrs = new Map();
    const bodyChildren = [];
    const makeEl = (tag, morphKey, rect) => {{
      const el = {{
        tagName: tag.toUpperCase(),
        style: {{
          setProperty() {{}},
          removeProperty() {{}},
          visibility: "",
        }},
        _attrs: new Map(morphKey ? [["data-morph", morphKey]] : []),
        _rect: rect || {{ left: 0, top: 0, right: 20, bottom: 20, width: 20, height: 20 }},
        _children: [],
        parentNode: null,
        getAttribute(k) {{ return this._attrs.get(k) || null; }},
        setAttribute(k, v) {{ this._attrs.set(k, String(v)); }},
        removeAttribute(k) {{ this._attrs.delete(k); }},
        getBoundingClientRect() {{ return this._rect; }},
        querySelector(sel) {{
          if (sel === "[aria-hidden=\\"true\\"]") return null;
          if (sel.includes("data-lazy-resolved")) return null;
          return null;
        }},
        querySelectorAll(sel) {{
          if (sel === "[data-morph]") {{
            const out = [];
            const walk = (n) => {{
              if (n._attrs && n._attrs.has("data-morph")) out.push(n);
              (n._children || []).forEach(walk);
            }};
            walk(this);
            return out;
          }}
          return [];
        }},
        append(...nodes) {{ nodes.forEach(n => {{ n.parentNode = this; this._children.push(n); }}); }},
        cloneNode() {{ return makeEl(this.tagName, this.getAttribute("data-morph"), this._rect); }},
        remove() {{
          this.removed = true;
          const idx = bodyChildren.indexOf(this);
          if (idx >= 0) bodyChildren.splice(idx, 1);
        }},
        animate() {{
          let resolveFin;
          const anim = {{
            cancelled: false,
            finished: new Promise((r) => {{ resolveFin = r; }}),
            cancel() {{ this.cancelled = true; resolveFin(); }},
            _finish() {{ resolveFin(); }},
          }};
          createdAnims.push(anim);
          return anim;
        }},
      }};
      return el;
    }};

    const createdAnims = [];
    global.window = global;
    window.innerWidth = 1000;
    window.innerHeight = 1000;
    window.matchMedia = () => ({{ matches: false }});
    global.getComputedStyle = () => ({{
      visibility: "visible",
      backgroundColor: "rgb(0,0,0)",
      borderTopColor: "rgb(0,0,0)",
      color: "rgb(255,255,255)",
      borderTopStyle: "none",
      borderTopWidth: "0px",
      borderTopLeftRadius: "0px",
      fontSize: "14px",
      fontWeight: "400",
    }});
    global.document = {{
      documentElement: {{
        setAttribute(k, v) {{ attrs.set(k, v); }},
        removeAttribute(k) {{ attrs.delete(k); }},
        getAttribute(k) {{ return attrs.get(k) || null; }},
      }},
      body: {{
        appendChild(el) {{ bodyChildren.push(el); }},
      }},
      createElement(tag) {{ return makeEl(tag); }},
    }};

    const morphMod = require(path.join(pkgDir, "src/ts/utils/morph.ts"));
    const {{ MorphFlight, captureMorphs, getActiveMorphKeys }} = morphMod;

    // 1. Sibling MorphFlights do not cancel each other and coordinate data-morphing on <html>.
    const scopeA = makeEl("div");
    scopeA.append(makeEl("div", "key-a", {{ left: 10, top: 10, right: 30, bottom: 30, width: 20, height: 20 }}));
    const scopeB = makeEl("div");
    scopeB.append(makeEl("div", "key-b", {{ left: 10, top: 50, right: 30, bottom: 70, width: 20, height: 20 }}));

    const snapA = captureMorphs(scopeA);
    const snapB = captureMorphs(scopeB);
    scopeA._children[0]._rect = {{ left: 200, top: 10, right: 220, bottom: 30, width: 20, height: 20 }};
    scopeB._children[0]._rect = {{ left: 200, top: 50, right: 220, bottom: 70, width: 20, height: 20 }};

    const flightA = new MorphFlight();
    const flightB = new MorphFlight();
    flightA.start(snapA, scopeA, {{ duration: 200 }});
    const animsA = createdAnims.slice();
    flightB.start(snapB, scopeB, {{ duration: 200 }});
    const animsB = createdAnims.slice(animsA.length);

    const ghostAStillAlive = bodyChildren.length === 2 && !animsA.some(a => a.cancelled);
    const activeKeysBoth = Array.from(getActiveMorphKeys() || []).sort();
    const attrWhileBoth = attrs.get("data-morphing");

    // Finish flightA while flightB is still active -> data-morphing must stay "true".
    animsA.forEach(a => a._finish());
    (async () => {{
      await new Promise(r => setTimeout(r, 10));
      const attrAfterA = attrs.get("data-morphing");
      const ghostBStillAlive = bodyChildren.length === 1 && !animsB.some(a => a.cancelled);
      animsB.forEach(a => a._finish());
      await new Promise(r => setTimeout(r, 10));
      const attrAfterBoth = attrs.get("data-morphing") || null;

      // 2. MorphBase does not fire startMorph prematurely when a nested keepMounted container holds.
      let starts = 0;
      const origStart = MorphFlight.prototype.start;
      MorphFlight.prototype.start = function() {{ starts += 1; }};
      const MorphComp = require(path.join(pkgDir, "src/ts/components/Morph.tsx")).default;
      const morphEl = MorphComp({{ children: "old" }});
      const inst = new morphEl.type(morphEl.props);
      inst.rootRef.current = scopeA;

      // Case 2a: nested container holds (holding=true) -> MorphBase.componentDidUpdate must NOT call start()
      const t1 = inst.getSnapshotBeforeUpdate({{ children: "older", disabled: false }});
      const childTok = inst.controller.beforeSwap();
      inst.controller.afterSwap(childTok, scopeA, true);
      inst.componentDidUpdate({{ children: "older", disabled: false }}, null, t1);
      const startsWhileHolding = starts;
      inst.controller.afterReveal(childTok, scopeA);
      const startsAfterReveal = starts;

      // Case 2b: no nested container participated -> MorphBase.componentDidUpdate starts immediately
      const t2 = inst.getSnapshotBeforeUpdate({{ children: "old2", disabled: false }});
      inst.componentDidUpdate({{ children: "old2", disabled: false }}, null, t2);
      const startsPlainSwap = starts;

      MorphFlight.prototype.start = origStart;
      flightA.dispose();
      flightB.dispose();

      // 3. TransitionBase skips its own animation when a nested RouteContainer swaps/holds in the same commit.
      const TransitionComp = require(path.join(pkgDir, "src/ts/components/Transition.tsx")).default;
      const transEl = TransitionComp({{ children: "old", mode: "enter" }});
      const tInst = new transEl.type(transEl.props);
      const tRoot = makeEl("div");
      const tContent = makeEl("div");
      tContent.childNodes = [{{ nodeType: 1 }}];
      tInst.rootRef.current = tRoot;
      tInst.contentRef.current = tContent;

      // Case 3a: nested container notifies swap -> TransitionBase must not start its own activeTransition
      const ts1 = tInst.getSnapshotBeforeUpdate({{ children: "older", mode: "enter" }});
      tInst.controller.notifyNestedSwap();
      tInst.componentDidUpdate({{ children: "older", mode: "enter" }}, null, ts1);
      const transActiveWhenNested = tInst.activeTransition !== null;

      // Case 3b: plain swap (no nested container) -> TransitionBase starts its own transition
      const ts2 = tInst.getSnapshotBeforeUpdate({{ children: "older2", mode: "enter" }});
      tInst.componentDidUpdate({{ children: "older2", mode: "enter" }}, null, ts2);
      const transActiveOnPlainSwap = tInst.activeTransition !== null;
      if (tInst.activeTransition) tInst.activeTransition.cancel();

      console.log(JSON.stringify({{
        ghostAStillAlive,
        activeKeysBoth,
        attrWhileBoth,
        attrAfterA,
        ghostBStillAlive,
        attrAfterBoth,
        startsWhileHolding,
        startsAfterReveal,
        startsPlainSwap,
        transActiveWhenNested,
        transActiveOnPlainSwap,
      }}));
    }})();
    """
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out == {
        "ghostAStillAlive": True,
        "activeKeysBoth": ["key-a", "key-b"],
        "attrWhileBoth": "true",
        "attrAfterA": "true",
        "ghostBStillAlive": True,
        "attrAfterBoth": None,
        "startsWhileHolding": 0,
        "startsAfterReveal": 1,
        "startsPlainSwap": 2,
        "transActiveWhenNested": False,
        "transActiveOnPlainSwap": True,
    }
