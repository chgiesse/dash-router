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
        "SlotContainer",
        "Transition",
        "UrlCommit",
        "UrlParam",
        "UrlSegment",
    ]
