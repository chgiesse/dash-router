from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
from pathlib import Path
from textwrap import dedent
from typing import Any, cast

import pytest
from dash import Dash, html
from dash._utils import stringify_id
from dash.exceptions import PreventUpdate
from quart import Quart

from dash_router import (
    ChildContainer,
    DashRouter,
    Deny,
    LazyContainer,
    NavigationContext,
    Redirect,
    RootContainer,
    RouteTester,
)
from dash_router.components import LAZY_TYPE

JSON_HEADERS = {"Content-Type": "application/json"}


def _write(path: Path, code: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dedent(code).lstrip(), encoding="utf-8")


@pytest.fixture(autouse=True)
def _restore_global_callbacks():
    import dash._callback as dash_cb

    prev_map = dict(dash_cb.GLOBAL_CALLBACK_MAP)
    prev_list = list(dash_cb.GLOBAL_CALLBACK_LIST)
    yield
    dash_cb.GLOBAL_CALLBACK_MAP.clear()
    dash_cb.GLOBAL_CALLBACK_MAP.update(prev_map)
    dash_cb.GLOBAL_CALLBACK_LIST[:] = prev_list


def _make_quart_app(spec: dict[str, Any]) -> tuple[Quart, Dash, DashRouter]:
    server = Quart(__name__)
    app = Dash(__name__, server=cast(Any, server), use_pages=False, suppress_callback_exceptions=True)
    router = DashRouter.from_spec(spec, app=app, generate_stubs=False)
    app.layout = html.Div([RootContainer()])
    app._setup_server()
    return server, app, router


def _nav_key(app: Dash) -> str:
    return next(
        key for key in app.callback_map if RootContainer.ids.nav_store in str(app.callback_map[key]["inputs"])
    )


def _lazy_key(app: Dash) -> str:
    return next(key for key in app.callback_map if LAZY_TYPE in key)


def _nav_payload(
    key: str,
    pathname: str,
    committed: dict[str, Any] | None = None,
    *,
    search: str = "",
    mounted: list[Any] | None = None,
) -> dict[str, Any]:
    containers = mounted if mounted is not None else [RootContainer.ids.container]
    return {
        "output": key,
        "outputs": [
            [{"id": c, "property": "children"} for c in containers],
            {"id": RootContainer.ids.committed_store, "property": "data"},
        ],
        "inputs": [
            {
                "id": RootContainer.ids.nav_store,
                "property": "data",
                "value": {"pathname": pathname, "search": search, "n": 1},
            }
        ],
        "changedPropIds": [f"{RootContainer.ids.nav_store}.data"],
        "state": [{"id": RootContainer.ids.committed_store, "property": "data", "value": committed}],
    }


def _lazy_payload(key: str, lazy_id: dict[str, str], route_json: str) -> dict[str, Any]:
    return {
        "output": key,
        "outputs": {"id": lazy_id, "property": "children"},
        "inputs": [{"id": lazy_id, "property": "data-route", "value": route_json}],
        "changedPropIds": [f"{stringify_id(lazy_id)}.data-route"],
        "state": [{"id": lazy_id, "property": "id", "value": lazy_id}],
    }


async def _post_lines(client: Any, payload: dict[str, Any]) -> list[dict[str, Any]]:
    resp = await client.post("/_dash-update-component", data=json.dumps(payload), headers=JSON_HEADERS)
    assert resp.status_code == 200
    text = await resp.get_data(as_text=True)
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _find_lazy(tree: Any) -> list[dict[str, Any]]:
    if isinstance(tree, list):
        return [item for node in tree for item in _find_lazy(node)]
    if isinstance(tree, dict):
        props = tree.get("props") or {}
        found = [props] if isinstance(props.get("id"), dict) and props["id"].get("type") == LAZY_TYPE else []
        return found + _find_lazy(props.get("children"))
    return []


# ─── METADATA INTROSPECTION & ANCESTRY ────────────────────────────────────────


def test_ancestors_and_resolve_meta_across_is_root_and_default_child():
    router = DashRouter.from_spec(
        {
            "risk-management": {
                "meta": {"roles": ["Risk"], "section": "risk"},
                "default_child": "report-runner",
                "report-runner": {
                    "meta": {"section": "runner"},
                    "_party_id_": {
                        "is_root": True,
                        "default_child": "fetch-data",
                        "fetch-data": {},
                        "public-summary": {"meta": {"roles": []}},
                    },
                },
            },
            "admin": {
                "logs": {"is_static": True, "meta": {"roles": ["Admin"]}},
            },
        }
    )

    anc = router.tree.ancestors("risk-management/report-runner/[party_id]/fetch-data")
    assert [n.node_id for n in anc] == [
        "risk-management",
        "risk-management/report-runner",
        "risk-management/report-runner/[party_id]",
        "risk-management/report-runner/[party_id]/fetch-data",
    ]

    # Inherits across is_root=True and default_child
    assert router.resolve_meta("/risk-management", "roles") == ["Risk"]
    assert router.resolve_meta("/risk-management/report-runner/p1", "roles") == ["Risk"]
    assert router.resolve_meta("/risk-management/report-runner/p1/fetch-data", "roles") == ["Risk"]
    assert router.resolve_meta("/risk-management/report-runner/p1/fetch-data/", "roles") == ["Risk"]

    # Child explicitly opens route with empty roles
    assert router.resolve_meta("/risk-management/report-runner/p1/public-summary", "roles") == []

    # Additive inherit="all"
    assert router.resolve_meta("/risk-management/report-runner/p1/fetch-data", "section", inherit="all") == [
        "risk",
        "runner",
    ]
    assert router.resolve_meta("/risk-management/report-runner/p1/public-summary", "roles", inherit="all") == [
        ["Risk"],
        [],
    ]

    # Full merged meta dict when key=None
    assert router.resolve_meta("/risk-management/report-runner/p1/fetch-data") == {
        "roles": ["Risk"],
        "section": "runner",
    }

    # Static route & unmatched route
    assert router.resolve_meta("/admin/logs", "roles") == ["Admin"]
    assert router.resolve_meta("/admin/logs/", "roles") == ["Admin"]
    assert router.resolve_meta("/does-not-exist", "roles") is None
    assert router.resolve_meta("/does-not-exist", "roles", inherit="all") == []
    assert router.resolve_meta("/does-not-exist") == {}


def test_callback_ids_and_is_router_callback():
    _, app, router = _make_quart_app({"home": {}})
    cids = router.callback_ids
    assert len(cids) == 2
    assert _nav_key(app) in cids
    assert _lazy_key(app) in cids
    assert router.is_router_callback(_nav_key(app)) is True
    assert router.is_router_callback(_lazy_key(app)) is True
    assert router.is_router_callback("some-other-output.children") is False
    assert router.is_router_callback(f"{RootContainer.ids.nav_store}.data") is False


# ─── PER-ROUTE GUARDS & STUB NON-LEAKAGE ──────────────────────────────────────


def test_per_route_guard_signature_injects_ctx_and_typed_params_without_stub_leakage(tmp_path: Path):
    pages = tmp_path / "pages"
    stubs = tmp_path / "typings"
    seen: list[tuple[Any, ...]] = []

    _write(
        pages / "orders" / "_order_id_" / "page.py",
        """
        from __future__ import annotations
        from dash import html
        from dash_router import Deny, NavigationContext, RouteConfig

        def check_order(ctx: NavigationContext, order_id: int, mode: str = "view"):
            if order_id < 0 or mode == "forbidden":
                return Deny(html.Div(f"Blocked {order_id}:{mode}"), target="node")
            return None

        config = RouteConfig(guard=check_order, meta={"scope": "orders"})

        def page(order_id: int, **_):
            return html.Div(f"Order {order_id}")
        """,
    )

    router = DashRouter(pages_folder=pages, generate_stubs=True, stubs_dir=stubs)
    node = router.tree.nodes["orders/[order_id]"]
    # `ctx` must NOT leak into query inputs or generated url_for stubs
    assert "ctx" not in node.query.names
    assert "mode" in node.query.names

    stub_content = (stubs / "dash_router-stubs" / "server" / "_url_for.pyi").read_text(encoding="utf-8")
    assert "ctx" not in stub_content
    assert "mode:" in stub_content

    # Also test untyped `ctx` and custom-named `NavigationContext` parameter
    async def async_guard(context: NavigationContext, item_id: int):
        seen.append((context.url.pathname, item_id, context.meta("tag")))
        if item_id == 99:
            return Deny(html.Div("No 99"), target="node")
        return None

    def untyped_ctx_guard(ctx, item_id: int):
        seen.append(("untyped", ctx.node.node_id if ctx.node else None, item_id))
        return None

    spec_router = DashRouter.from_spec(
        {
            "items": {
                "meta": {"tag": "inventory"},
                "_item_id_": {
                    "guard": [async_guard, untyped_ctx_guard],
                    "layout": lambda item_id, **_: html.Div(f"Item {item_id}"),
                },
            }
        }
    )
    item_node = spec_router.tree.nodes["items/[item_id]"]
    assert "ctx" not in item_node.query.names
    assert "context" not in item_node.query.names

    tester = RouteTester(spec_router)
    ok = asyncio.run(tester.navigate(None, "/items/7"))
    assert ok.outcome is None
    assert seen == [("/items/7", 7, "inventory"), ("untyped", "items/[item_id]", 7)]

    blocked = asyncio.run(tester.navigate(None, "/items/99"))
    assert list(blocked.denied_nodes) == ["items/[item_id]"]
    assert cast(html.Div, blocked.denied_nodes["items/[item_id]"]).children == "No 99"


# ─── DENY TARGETS & SUBTREE PRUNING ──────────────────────────────────────────


def test_deny_targets_root_shell_and_node_pruning():
    endpoint_calls: list[str] = []

    def make_ep(name: str):
        def ep(**_):
            endpoint_calls.append(name)
            return name

        return ep

    def deny_widget(ctx: NavigationContext):
        return Deny(html.Div("Widget Denied"), target="node")

    def deny_child(ctx: NavigationContext):
        return Deny(html.Div("Child Denied"), target="node")

    server, app, router = _make_quart_app(
        {
            "/": {"layout": lambda children=None, **_: html.Div([html.Header("AppShell"), children], id="app-shell")},
            "home": {"endpoint": make_ep("home")},
            "dashboard": {
                "endpoint": make_ep("dashboard"),
                "analytics": {"endpoint": make_ep("analytics")},
                "secret": {
                    "guard": deny_child,
                    "endpoint": make_ep("secret"),
                    "deep": {"endpoint": make_ep("deep")},
                },
                "widget_": {
                    "guard": deny_widget,
                    "endpoint": make_ep("widget"),
                    "layout": lambda **_: html.Div("Real Widget"),
                },
                "ok_": {
                    "endpoint": make_ep("ok_slot"),
                    "layout": lambda **_: html.Div("OK Slot"),
                },
            },
            "locked": {
                "endpoint": make_ep("locked"),
            },
        }
    )

    @router.before_navigate
    def gate_locked(ctx: NavigationContext):
        if ctx.url.pathname == "/locked":
            return Deny(html.Div("Locked Shell"), target="shell", title="Access Denied")
        if ctx.url.pathname == "/hard-locked":
            return Deny(html.Div("Hard Locked"), target="root", title="Blocked")
        return None

    async def _run() -> None:
        client = server.test_client()
        nav_key = _nav_key(app)
        root_k = stringify_id(RootContainer.ids.container)
        shell_child_k = stringify_id(ChildContainer.ids.container("/"))

        # 1. target="shell" on initial load keeps root shell mounted and puts deny content in its ChildContainer.
        resp = await client.post("/_dash-update-component", data=json.dumps(_nav_payload(nav_key, "/locked")), headers=JSON_HEADERS)
        assert resp.status_code == 200
        body = (await resp.get_json())["response"]
        assert "AppShell" in json.dumps(body[root_k]["children"])
        assert "Locked Shell" in json.dumps(body[root_k]["children"])
        assert body[RootContainer.ids.committed_store]["data"]["title"] == "Access Denied"
        assert "locked" not in endpoint_calls

        # 2. Navigating from shell-denied route to /home cleanly restores /home inside shell ChildContainer.
        committed_locked = body[RootContainer.ids.committed_store]["data"]
        mounted_shell = [RootContainer.ids.container, ChildContainer.ids.container("/")]
        resp_home = await client.post(
            "/_dash-update-component",
            data=json.dumps(_nav_payload(nav_key, "/home", committed_locked, mounted=mounted_shell)),
            headers=JSON_HEADERS,
        )
        body_home = (await resp_home.get_json())["response"]
        assert root_k not in body_home
        assert "home" in json.dumps(body_home[shell_child_k]["children"])
        assert "home" in endpoint_calls

        # 3. target="shell" when shell is ALREADY mounted patches ONLY shell ChildContainer.
        committed_home = body_home[RootContainer.ids.committed_store]["data"]
        resp_shell_again = await client.post(
            "/_dash-update-component",
            data=json.dumps(_nav_payload(nav_key, "/locked", committed_home, mounted=mounted_shell)),
            headers=JSON_HEADERS,
        )
        body_shell_again = (await resp_shell_again.get_json())["response"]
        assert root_k not in body_shell_again
        assert "Locked Shell" in json.dumps(body_shell_again[shell_child_k]["children"])

        # 4. target="root" replaces RootContainer completely.
        resp_root = await client.post(
            "/_dash-update-component",
            data=json.dumps(_nav_payload(nav_key, "/hard-locked", committed_home, mounted=mounted_shell)),
            headers=JSON_HEADERS,
        )
        body_root = (await resp_root.get_json())["response"]
        assert "Hard Locked" in json.dumps(body_root[root_k]["children"])
        assert "AppShell" not in json.dumps(body_root[root_k]["children"])
        assert body_root[RootContainer.ids.committed_store]["data"]["title"] == "Blocked"

        # 5. target="node" on child + slot prunes their subtrees (no api.py runs) while siblings/parents render!
        endpoint_calls.clear()
        resp_dash = await client.post(
            "/_dash-update-component",
            data=json.dumps(_nav_payload(nav_key, "/dashboard/secret/deep", None)),
            headers=JSON_HEADERS,
        )
        body_dash = (await resp_dash.get_json())["response"]
        rendered = json.dumps(body_dash[root_k]["children"])
        assert "AppShell" in rendered
        assert "Child Denied" in rendered
        assert "Widget Denied" in rendered
        assert "OK Slot" in rendered
        assert "Real Widget" not in rendered
        assert endpoint_calls == ["dashboard", "ok_slot"]

    asyncio.run(_run())


def test_bare_component_shorthand_and_prevent_update():
    # Without a root shell, before_navigate bare component falls back to target="root"
    server, app, router = _make_quart_app({"a": {}, "b": {}})

    @router.before_navigate
    def hook(ctx: NavigationContext):
        if ctx.url.pathname == "/a":
            return html.Div("Bare Denied")
        if ctx.url.pathname == "/b":
            raise PreventUpdate
        return None

    async def _run() -> None:
        client = server.test_client()
        nav_key = _nav_key(app)
        root_k = stringify_id(RootContainer.ids.container)

        resp_a = await client.post("/_dash-update-component", data=json.dumps(_nav_payload(nav_key, "/a")), headers=JSON_HEADERS)
        assert resp_a.status_code == 200
        assert "Bare Denied" in json.dumps((await resp_a.get_json())["response"][root_k]["children"])

        resp_b = await client.post("/_dash-update-component", data=json.dumps(_nav_payload(nav_key, "/b")), headers=JSON_HEADERS)
        assert resp_b.status_code == 204

    asyncio.run(_run())


def test_is_root_ancestor_guard_enforced_before_endpoints():
    called: list[str] = []

    def parent_guard(ctx: NavigationContext):
        called.append(f"guard:{ctx.node.node_id if ctx.node else None}")
        return Deny(html.Div("Denied by ancestor"), target="node")

    def ep(**_):
        called.append("endpoint")
        return "secret"

    router = DashRouter.from_spec(
        {
            "section": {
                "guard": parent_guard,
                "_item_id_": {
                    "is_root": True,
                    "endpoint": ep,
                },
            }
        }
    )
    tester = RouteTester(router)
    res = asyncio.run(tester.navigate(None, "/section/42"))
    assert isinstance(res.outcome, Deny)
    assert res.outcome.target == "root"
    assert called == ["guard:section"]


# ─── REDIRECTS (SPA, CYCLE DETECTION, EXTERNAL) ──────────────────────────────


def test_spa_redirect_cycle_detection_and_external_redirect():
    server, app, router = _make_quart_app(
        {
            "home": {},
            "login": {},
            "old": {},
            "loop-a": {},
            "loop-b": {},
            "sso": {},
        }
    )
    after_seen: list[str] = []

    @router.before_navigate
    def redirector(ctx: NavigationContext):
        p = ctx.url.pathname
        if p == "/old":
            return Redirect("/home", history="replace")
        if p == "/loop-a":
            return Redirect("/loop-b")
        if p == "/loop-b":
            return Redirect("/loop-a")
        if p == "/sso":
            return Redirect("https://idp.example.com/authorize?client=1", history="replace", external=True)
        return None

    @router.after_navigate
    def track(ctx: NavigationContext):
        after_seen.append(ctx.url.pathname)

    async def _run() -> None:
        client = server.test_client()
        nav_key = _nav_key(app)
        root_k = stringify_id(RootContainer.ids.container)

        # 1. SPA redirect renders destination and sets history="replace"
        resp = await client.post("/_dash-update-component", data=json.dumps(_nav_payload(nav_key, "/old")), headers=JSON_HEADERS)
        assert resp.status_code == 200
        body = (await resp.get_json())["response"]
        assert "home" in json.dumps(body[root_k]["children"])
        committed_home = body[RootContainer.ids.committed_store]["data"]
        assert committed_home["url"] == "/home"
        assert committed_home["history"] == "replace"
        assert after_seen == ["/home"]

        # 2. SPA redirect back to already-committed /home still emits committed_store with history="replace"
        resp_same = await client.post(
            "/_dash-update-component",
            data=json.dumps(_nav_payload(nav_key, "/old", committed_home)),
            headers=JSON_HEADERS,
        )
        assert resp_same.status_code == 200
        same_body = (await resp_same.get_json())["response"]
        assert same_body[RootContainer.ids.committed_store]["data"]["href"] == "/home"
        assert same_body[RootContainer.ids.committed_store]["data"]["history"] == "replace"

        # 3. External redirect emits external_href in committed_store without modifying containers
        resp_ext = await client.post("/_dash-update-component", data=json.dumps(_nav_payload(nav_key, "/sso")), headers=JSON_HEADERS)
        assert resp_ext.status_code == 200
        ext_body = (await resp_ext.get_json())["response"]
        assert root_k not in ext_body
        assert ext_body[RootContainer.ids.committed_store]["data"]["external_href"] == "https://idp.example.com/authorize?client=1"
        assert ext_body[RootContainer.ids.committed_store]["data"]["history"] == "replace"

        # 4. Redirect cycle exceeds max 5 hops
        tester = RouteTester(router)
        with pytest.raises(RuntimeError, match="Maximum redirect depth"):
            await tester.navigate(None, "/loop-a")

    asyncio.run(_run())


def test_clientside_external_redirect_calls_location_replace_or_assign():
    if shutil.which("node") is None:
        pytest.skip("node is required")

    server, _, _ = _make_quart_app({"home": {}})

    async def _scripts() -> str:
        html_doc = await (await server.test_client().get("/home")).get_data(as_text=True)
        return "\n".join(
            s
            for s in re.findall(r"<script[^>]*>(.*?)</script>", html_doc, re.DOTALL)
            if "_dashprivate_clientside_funcs" in s
        )

    inline_scripts = asyncio.run(_scripts())
    script = f"""
    global.window = global;
    const assigned = [];
    const replaced = [];
    window.dash_clientside = {{ no_update: Symbol("no_update") }};
    global.document = {{ title: "init" }};
    window.location = {{
        pathname: "/home",
        search: "",
        hash: "",
        assign: (u) => assigned.push(u),
        replace: (u) => replaced.push(u),
    }};
    window.history = {{ pushState: () => {{}}, replaceState: () => {{}} }};
    window.CustomEvent = class {{ constructor(n) {{ this.type = n; }} }};
    window.dispatchEvent = () => {{}};

    {inline_scripts}

    const funcs = Object.values(window.dash_clientside._dashprivate_clientside_funcs);
    const committedHandler = funcs.find(fn => fn.toString().includes("external_href"));
    committedHandler({{ external_href: "https://idp.example/login", history: "replace" }});
    committedHandler({{ external_href: "https://idp.example/logout", history: "push" }});
    console.log(JSON.stringify({{ assigned, replaced }}));
    """
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == {
        "assigned": ["https://idp.example/logout"],
        "replaced": ["https://idp.example/login"],
    }


# ─── LAZY LOAD GUARD ENFORCEMENT ─────────────────────────────────────────────


def test_load_lazy_enforces_before_navigate_ancestor_guards_and_redirects():
    endpoint_calls: list[str] = []
    state = {"mode": "allow"}

    def ancestor_guard(ctx: NavigationContext):
        if state["mode"] == "deny-node":
            return Deny(html.Div("Lazy Ancestor Denied"), target="node")
        if state["mode"] == "deny-root":
            return Deny(html.Div("Lazy Root Denied"), target="root")
        if state["mode"] == "redirect-spa":
            return Redirect("/login")
        if state["mode"] == "redirect-ext":
            return Redirect("https://idp.example/auth", history="replace", external=True)
        return None

    def lazy_ep(**_):
        endpoint_calls.append("lazy_ep")
        return "secret-data"

    server, app, router = _make_quart_app(
        {
            "login": {},
            "secure": {
                "guard": ancestor_guard,
                "_id_": {
                    "is_root": True,
                    "loading": html.Div("Loading..."),
                    "endpoint": lazy_ep,
                    "layout": lambda data=None, **_: html.Div(f"Loaded:{data}"),
                },
            },
        }
    )

    @router.before_navigate
    def nav_hook(ctx: NavigationContext):
        if state["mode"] == "deny-before-nav" and ctx.source == "lazy":
            return Deny(html.Div("Lazy BeforeNav Denied"), target="root")
        return None

    async def _run() -> None:
        client = server.test_client()
        nav_key = _nav_key(app)
        lazy_key = _lazy_key(app)
        root_k = stringify_id(RootContainer.ids.container)

        # Initial navigation while allowed mounts LazyContainer skeleton.
        resp = await client.post("/_dash-update-component", data=json.dumps(_nav_payload(nav_key, "/secure/123")), headers=JSON_HEADERS)
        root_children = (await resp.get_json())["response"][root_k]["children"]
        [lazy] = _find_lazy(root_children)
        assert lazy["id"] == LazyContainer.ids.container("secure/[id]@1")

        # 1. Ancestor guard denies with target="node" -> renders inside LazyContainer, api.py never runs.
        state["mode"] = "deny-node"
        lines = await _post_lines(client, _lazy_payload(lazy_key, lazy["id"], lazy["data-route"]))
        assert "Lazy Ancestor Denied" in json.dumps(lines[0]["response"])
        assert endpoint_calls == []

        # 2. Ancestor guard denies with target="root" -> sideUpdate replaces RootContainer, api.py never runs.
        state["mode"] = "deny-root"
        lines = await _post_lines(client, _lazy_payload(lazy_key, lazy["id"], lazy["data-route"]))
        assert "Lazy Root Denied" in json.dumps(lines[0]["sideUpdate"][root_k]["children"])
        assert endpoint_calls == []

        # 3. before_navigate(source="lazy") blocks before api.py runs.
        state["mode"] = "deny-before-nav"
        lines = await _post_lines(client, _lazy_payload(lazy_key, lazy["id"], lazy["data-route"]))
        assert "Lazy BeforeNav Denied" in json.dumps(lines[0]["sideUpdate"][root_k]["children"])
        assert endpoint_calls == []

        # 4. SPA Redirect inside _load_lazy triggers set_props on RootContainer.ids.location.
        state["mode"] = "redirect-spa"
        lines = await _post_lines(client, _lazy_payload(lazy_key, lazy["id"], lazy["data-route"]))
        assert lines[0]["sideUpdate"][RootContainer.ids.location] == {"href": "/login"}
        assert endpoint_calls == []

        # 5. External Redirect inside _load_lazy triggers set_props on RootContainer.ids.committed_store.
        state["mode"] = "redirect-ext"
        lines = await _post_lines(client, _lazy_payload(lazy_key, lazy["id"], lazy["data-route"]))
        assert lines[0]["sideUpdate"][RootContainer.ids.committed_store] == {
            "data": {"external_href": "https://idp.example/auth", "history": "replace"}
        }
        assert endpoint_calls == []

        # 6. Allowed -> runs api.py and yields content.
        state["mode"] = "allow"
        lines = await _post_lines(client, _lazy_payload(lazy_key, lazy["id"], lazy["data-route"]))
        assert "Loaded:secret-data" in json.dumps(lines[0]["response"])
        assert endpoint_calls == ["lazy_ep"]

    asyncio.run(_run())


# ─── ON_ERROR HOOKS ──────────────────────────────────────────────────────────


def test_on_error_handles_api_page_guard_and_lazy_errors_with_fallthrough():
    def bad_api(**_):
        raise PermissionError("no db user")

    def bad_page(**_):
        raise PermissionError("page forbidden")

    def unhandled_api(**_):
        raise ValueError("boom")

    def bad_guard(ctx: NavigationContext):
        raise PermissionError("guard forbidden")

    server, app, router = _make_quart_app(
        {
            "api-perm": {"endpoint": bad_api},
            "page-perm": {"layout": bad_page},
            "guard-perm": {"guard": bad_guard},
            "lazy-perm": {"loading": html.Div("Loading"), "endpoint": bad_api},
            "fallback": {
                "endpoint": unhandled_api,
                "error": lambda exc, **_: html.Div(f"RouteError:{exc}"),
            },
        }
    )

    seen_errors: list[tuple[str | None, str]] = []

    @router.on_error
    def first_handler(ctx: NavigationContext, exc: BaseException):
        seen_errors.append((ctx.node.node_id if ctx.node else None, type(exc).__name__))
        if isinstance(exc, PermissionError):
            return Deny(html.Div(f"Handled:{exc}"), target="root")
        return None  # fall through

    async def _run() -> None:
        client = server.test_client()
        nav_key = _nav_key(app)
        lazy_key = _lazy_key(app)
        root_k = stringify_id(RootContainer.ids.container)

        # 1. PermissionError in api.py
        resp = await client.post("/_dash-update-component", data=json.dumps(_nav_payload(nav_key, "/api-perm")), headers=JSON_HEADERS)
        assert "Handled:no db user" in json.dumps((await resp.get_json())["response"][root_k]["children"])

        # 2. PermissionError in page.py
        resp = await client.post("/_dash-update-component", data=json.dumps(_nav_payload(nav_key, "/page-perm")), headers=JSON_HEADERS)
        assert "Handled:page forbidden" in json.dumps((await resp.get_json())["response"][root_k]["children"])

        # 3. PermissionError in guard
        resp = await client.post("/_dash-update-component", data=json.dumps(_nav_payload(nav_key, "/guard-perm")), headers=JSON_HEADERS)
        assert "Handled:guard forbidden" in json.dumps((await resp.get_json())["response"][root_k]["children"])

        # 4. Unhandled ValueError falls through to node error_layout
        resp = await client.post("/_dash-update-component", data=json.dumps(_nav_payload(nav_key, "/fallback")), headers=JSON_HEADERS)
        assert "RouteError:boom" in json.dumps((await resp.get_json())["response"][root_k]["children"])

        # 5. PermissionError inside _load_lazy handled by on_error via sideUpdate
        resp_lazy = await client.post("/_dash-update-component", data=json.dumps(_nav_payload(nav_key, "/lazy-perm")), headers=JSON_HEADERS)
        [lazy] = _find_lazy((await resp_lazy.get_json())["response"][root_k]["children"])
        lines = await _post_lines(client, _lazy_payload(lazy_key, lazy["id"], lazy["data-route"]))
        assert "Handled:no db user" in json.dumps(lines[0]["sideUpdate"][root_k]["children"])

        assert seen_errors == [
            ("api-perm", "PermissionError"),
            ("page-perm", "PermissionError"),
            ("guard-perm", "PermissionError"),
            ("fallback", "ValueError"),
            ("lazy-perm", "PermissionError"),
        ]

    asyncio.run(_run())


def test_after_navigate_and_route_tester_run_hooks():
    events: list[str] = []
    router = DashRouter.from_spec(
        {
            "open": {"layout": lambda **_: html.Div("Open Page")},
            "closed": {"guard": lambda ctx: Deny(html.Div("Closed"), target="root")},
        }
    )

    @router.after_navigate
    async def on_after(ctx: NavigationContext):
        events.append(ctx.url.pathname)

    tester = RouteTester(router)

    # render(run_hooks=True) evaluates hooks/guards
    updates_open = asyncio.run(tester.transition(None, "/open").render(run_hooks=True))
    assert "Open Page" in str(updates_open[0].children)
    assert events == ["/open"]

    updates_closed = asyncio.run(tester.transition(None, "/closed").render(run_hooks=True))
    assert "Closed" in str(updates_closed[0].children)
    # after_navigate does not fire when navigation is denied
    assert events == ["/open"]
