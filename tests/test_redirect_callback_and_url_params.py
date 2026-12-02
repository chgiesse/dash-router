from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import sys
from enum import Enum
from pathlib import Path
from textwrap import dedent
from typing import Any, cast

import pytest
from dash import Dash, Input, Output, html, set_props
from dash._utils import stringify_id
from quart import Quart

from dash_router import (
    ChildContainer,
    DashRouter,
    Deny,
    NavigationContext,
    Redirect,
    RootContainer,
    RouteParams,
    Url,
    get_current_url,
    redirect_callback,
    url_for,
)
from dash_router.components import LAZY_TYPE
from dash_router.server._route_params import _KNOWN_PATH_PARAMS, register_known_path_params
from dash_router.server.navigation import register_active_tree

JSON_HEADERS = {"Content-Type": "application/json"}


def _write(path: Path, code: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dedent(code).lstrip(), encoding="utf-8")


@pytest.fixture(autouse=True)
def _restore_registries():
    import dash._callback as dash_cb

    import dash_router.server.navigation as nav_mod

    prev_tree = nav_mod._ACTIVE_TREE
    prev_params = _KNOWN_PATH_PARAMS
    prev_cb_map = dict(dash_cb.GLOBAL_CALLBACK_MAP)
    prev_cb_list = list(dash_cb.GLOBAL_CALLBACK_LIST)
    yield
    nav_mod._ACTIVE_TREE = prev_tree
    register_known_path_params(prev_params)
    dash_cb.GLOBAL_CALLBACK_MAP.clear()
    dash_cb.GLOBAL_CALLBACK_MAP.update(prev_cb_map)
    dash_cb.GLOBAL_CALLBACK_LIST[:] = prev_cb_list


class Section(str, Enum):
    SUMMARY = "summary"
    DETAILS = "details"


# --- Url.params / RouteParams / Url.route_id ------------------------------------------


def test_url_params_and_route_id_extract_and_convert_types():
    def _order_layout(order_id: int, children=None, **_):
        return html.Div(children)

    def _section_layout(order_id: int, section: Section, **_):
        return html.Div(f"{order_id}:{section.value}")

    def _user_layout(user_slug: str, **_):
        return html.Div(user_slug)

    def _docs_layout(rest: list[str], **_):
        return html.Div("/".join(rest))

    DashRouter.from_spec(
        {
            "orders": {
                "_order_id_": {
                    "layout": _order_layout,
                    "_section_": {"layout": _section_layout},
                }
            },
            "users": {"_user_slug_": {"layout": _user_layout}},
            "docs": {"_rest_": {"layout": _docs_layout}},
        }
    )

    url = Url.parse("/orders/1003/details?tab=all")
    assert url.route_id == "orders/[order_id]/[section]"
    assert isinstance(url.params, RouteParams)
    assert url.params.order_id == 1003
    assert isinstance(url.params.order_id, int)
    assert url.params.section is Section.DETAILS
    assert url.params["order_id"] == 1003
    assert dict(url.params) == {"order_id": 1003, "section": Section.DETAILS}
    # Known param on another route resolves to None rather than raising.
    assert url.params.user_slug is None
    # Genuine typo raises AttributeError.
    with pytest.raises(AttributeError, match="Unknown route parameter"):
        _ = url.params.not_a_real_param

    # Mutating the URL via `.to(...)` dynamically re-matches the new path.
    user_url = url.to("/users/ada")
    assert user_url.route_id == "users/[user_slug]"
    assert user_url.params.user_slug == "ada"
    assert user_url.params.order_id is None

    # Catch-all rest param.
    docs_url = Url.parse("/docs/guides/routing")
    assert docs_url.route_id == "docs/[__rest]"
    assert docs_url.params.rest == ["guides", "routing"]

    # Unmatched path.
    missing = Url.parse("/does-not-exist")
    assert missing.route_id is None
    assert len(missing.params) == 0


def test_url_params_respects_requests_pathname_prefix():
    def _item_layout(item_id: int, **_):
        return html.Div(str(item_id))

    router = DashRouter.from_spec({"items": {"_item_id_": {"layout": _item_layout}}})
    register_active_tree(router.tree, path_prefix="/app/")

    url = Url.parse("/app/items/77")
    assert url.route_id == "items/[item_id]"
    assert url.params.item_id == 77


def test_route_params_stub_generation_and_basedpyright(tmp_path: Path):
    pages = tmp_path / "pages"
    stubs_dir = tmp_path / "typings"
    _write(
        pages / "orders" / "_order_id_" / "page.py",
        """
        from dash import html

        def page(order_id: int, **_):
            return html.Div(str(order_id))
        """,
    )
    _write(
        pages / "reports" / "_party_id_" / "page.py",
        """
        from dash import html

        def page(party_id: str, **_):
            return html.Div(party_id)
        """,
    )
    _write(
        pages / "docs" / "_rest_" / "page.py",
        """
        from dash import html

        def page(rest: list[str], **_):
            return html.Div("/".join(rest))
        """,
    )

    DashRouter(pages_folder=pages, generate_stubs=True, stubs_dir=stubs_dir)

    stub_file = stubs_dir / "dash_router-stubs" / "server" / "_route_params.pyi"
    assert stub_file.is_file()
    content = stub_file.read_text(encoding="utf-8")
    assert "def order_id(self) -> int | None: ..." in content
    assert "def party_id(self) -> str | None: ..." in content
    assert "def rest(self) -> list[str] | None: ..." in content

    pyright = shutil.which("basedpyright") or str(Path(sys.executable).parent / "basedpyright")
    if not Path(pyright).exists():
        pytest.skip("basedpyright not installed")

    _write(
        tmp_path / "check_params.py",
        """
        from dash_router import get_current_url

        url = get_current_url()
        oid: int | None = url.params.order_id
        pid: str | None = url.params.party_id
        rest: list[str] | None = url.params.rest
        bad = url.params.nonexistent_param
        """,
    )
    _write(
        tmp_path / "pyrightconfig.json",
        json.dumps(
            {
                "include": ["check_params.py"],
                "stubPath": "typings",
                "extraPaths": [str(Path(__file__).resolve().parents[1] / "src")],
                "pythonVersion": f"{sys.version_info.major}.{sys.version_info.minor}",
                "typeCheckingMode": "standard",
            }
        ),
    )

    proc = subprocess.run(
        [pyright, "--project", str(tmp_path / "pyrightconfig.json"), "--outputjson"],
        capture_output=True,
        text=True,
    )
    report = json.loads(proc.stdout)
    diagnostics = report.get("generalDiagnostics", [])
    assert len(diagnostics) == 1
    assert "nonexistent_param" in diagnostics[0]["message"]


# --- redirect_callback & Redirect (Quart integration) ---------------------------------


def _build_redirect_app(tmp_path: Path):
    pages = tmp_path / "pages"
    _write(
        pages / "reports" / "_party_id_" / "page.py",
        """
        from dash import html

        def page(party_id: str, children=None, **_):
            return html.Div([html.H1(f"Report {party_id}"), children], id="report-shell")
        """,
    )
    _write(
        pages / "reports" / "_party_id_" / "step_a" / "page.py",
        """
        from dash import html
        from dash_router import RouteConfig

        config = RouteConfig(title="Step A")

        def page(party_id: str, **_):
            return html.Div(f"Step A for {party_id}", id="step-a")
        """,
    )
    _write(
        pages / "reports" / "_party_id_" / "step_b" / "page.py",
        """
        from dash import html
        from dash_router import RouteConfig

        config = RouteConfig(title="Step B")

        def page(party_id: str, **_):
            return html.Div(f"Step B for {party_id}", id="step-b")
        """,
    )
    _write(
        pages / "reports" / "_party_id_" / "step_c" / "loading.py",
        """
        from dash import html

        def loading():
            return html.Div("Loading Step C...", id="step-c-skeleton")
        """,
    )
    _write(
        pages / "reports" / "_party_id_" / "step_c" / "page.py",
        """
        from dash import html
        from dash_router import RouteConfig

        config = RouteConfig(title="Step C")

        def page(party_id: str, **_):
            return html.Div(f"Step C for {party_id}", id="step-c")
        """,
    )

    quart_server = Quart(__name__)
    app = Dash(__name__, server=cast(Any, quart_server), use_pages=False, suppress_callback_exceptions=True)
    router = DashRouter(app, pages_folder=pages, generate_stubs=False)
    app.layout = html.Div(
        [
            RootContainer(),
            html.Button(id="stepper"),
            html.Button(id="save-btn"),
            html.Div(id="save-err"),
            html.Button(id="replace-btn"),
            html.Button(id="stream-btn"),
            html.Div(id="stream-status"),
            html.Div(id="toast"),
        ]
    )
    return quart_server, app, router


def _find_cb_key(app: Dash, input_id: str) -> str:
    app._setup_server()
    return next(key for key in app.callback_map if any(inp["id"] == input_id for inp in app.callback_map[key]["inputs"]))


def test_redirect_callback_routes_and_updates_committed_in_single_request(tmp_path: Path):
    quart_server, app, _router = _build_redirect_app(tmp_path)

    @redirect_callback(Input("stepper", "n_clicks"), prevent_initial_call=True)
    def _on_step(clicks: int | None) -> str | None:
        if not clicks:
            set_props("toast", {"children": "no-op"})
            return None
        # Reads party_id directly from global context without State(location, ...)
        party_id = get_current_url().params.party_id
        assert party_id is not None
        if clicks == 1:
            return url_for("reports/[party_id]/step-b", party_id=party_id)
        if clicks == 2:
            return url_for("reports/[party_id]/step-c", party_id=party_id)
        return None

    @redirect_callback(
        Output("save-err", "children"),
        Input("save-btn", "n_clicks"),
        prevent_initial_call=True,
    )
    def _on_save(clicks: int | None):
        if clicks == 1:
            return "Invalid form", None
        party_id = get_current_url().params.party_id
        assert party_id is not None
        return "", f"{url_for('reports/[party_id]/step-b', party_id=party_id)}#summary"

    @redirect_callback(Input("replace-btn", "n_clicks"), prevent_initial_call=True)
    def _on_replace(_clicks: int | None) -> Redirect:
        party_id = get_current_url().params.party_id
        assert party_id is not None
        return Redirect(url_for("reports/[party_id]/step-b", party_id=party_id), history="replace")

    @redirect_callback(Input("stream-btn", "n_clicks"), prevent_initial_call=True)
    async def _on_stream(_clicks: int | None):
        party_id = get_current_url().params.party_id
        assert party_id is not None
        set_props("stream-status", {"children": f"working:{party_id}"})
        yield None
        yield url_for("reports/[party_id]/step-b", party_id=party_id)

    async def _run() -> None:
        client = quart_server.test_client()
        mounted = [RootContainer.ids.container, ChildContainer.ids.container("reports/[party_id]")]
        committed_a = {"url": "/reports/rep-1/step-a", "href": "/reports/rep-1/step-a", "seq": 1, "extra": {}}

        # 1. Pure redirect callback: navigates step-a -> step-b in one request.
        step_key = _find_cb_key(app, "stepper")
        resp = await client.post(
            "/_dash-update-component",
            data=json.dumps(
                {
                    "output": step_key,
                    "outputs": [
                        [{"id": c, "property": "children"} for c in mounted],
                        {"id": RootContainer.ids.committed_store, "property": "data"},
                    ],
                    "inputs": [{"id": "stepper", "property": "n_clicks", "value": 1}],
                    "changedPropIds": ["stepper.n_clicks"],
                    "state": [{"id": RootContainer.ids.committed_store, "property": "data", "value": committed_a}],
                }
            ),
            headers=JSON_HEADERS,
        )
        assert resp.status_code == 200
        body = (await resp.get_json())["response"]
        child_key = stringify_id(ChildContainer.ids.container("reports/[party_id]"))
        assert stringify_id(RootContainer.ids.container) not in body
        assert "Step B for rep-1" in json.dumps(body[child_key]["children"])
        assert body[RootContainer.ids.committed_store]["data"] == {
            "url": "/reports/rep-1/step-b",
            "href": "/reports/rep-1/step-b",
            "seq": 2,
            "extra": {},
            "title": "Step B",
            "history": "push",
        }

        # 2. Returning None does not navigate and preserves set_props sideUpdate.
        resp_noop = await client.post(
            "/_dash-update-component",
            data=json.dumps(
                {
                    "output": step_key,
                    "outputs": [
                        [{"id": c, "property": "children"} for c in mounted],
                        {"id": RootContainer.ids.committed_store, "property": "data"},
                    ],
                    "inputs": [{"id": "stepper", "property": "n_clicks", "value": 0}],
                    "changedPropIds": ["stepper.n_clicks"],
                    "state": [{"id": RootContainer.ids.committed_store, "property": "data", "value": committed_a}],
                }
            ),
            headers=JSON_HEADERS,
        )
        assert resp_noop.status_code == 200
        noop_json = await resp_noop.get_json()
        assert noop_json["sideUpdate"]["toast"] == {"children": "no-op"}
        assert noop_json["response"] == {}

        # 3. Redirect to a route with loading.py mounts a LazyContainer skeleton.
        resp_lazy = await client.post(
            "/_dash-update-component",
            data=json.dumps(
                {
                    "output": step_key,
                    "outputs": [
                        [{"id": c, "property": "children"} for c in mounted],
                        {"id": RootContainer.ids.committed_store, "property": "data"},
                    ],
                    "inputs": [{"id": "stepper", "property": "n_clicks", "value": 2}],
                    "changedPropIds": ["stepper.n_clicks"],
                    "state": [{"id": RootContainer.ids.committed_store, "property": "data", "value": committed_a}],
                }
            ),
            headers=JSON_HEADERS,
        )
        assert resp_lazy.status_code == 200
        lazy_body = (await resp_lazy.get_json())["response"]
        assert "Loading Step C..." in json.dumps(lazy_body[child_key]["children"])
        assert LAZY_TYPE in json.dumps(lazy_body[child_key]["children"])

        # 4. User Output + optional redirect (validation error vs redirect with #hash).
        save_key = _find_cb_key(app, "save-btn")
        resp_err = await client.post(
            "/_dash-update-component",
            data=json.dumps(
                {
                    "output": save_key,
                    "outputs": [
                        {"id": "save-err", "property": "children"},
                        [{"id": c, "property": "children"} for c in mounted],
                        {"id": RootContainer.ids.committed_store, "property": "data"},
                    ],
                    "inputs": [{"id": "save-btn", "property": "n_clicks", "value": 1}],
                    "changedPropIds": ["save-btn.n_clicks"],
                    "state": [{"id": RootContainer.ids.committed_store, "property": "data", "value": committed_a}],
                }
            ),
            headers=JSON_HEADERS,
        )
        assert resp_err.status_code == 200
        err_body = (await resp_err.get_json())["response"]
        assert err_body["save-err"] == {"children": "Invalid form"}
        assert RootContainer.ids.committed_store not in err_body

        resp_ok = await client.post(
            "/_dash-update-component",
            data=json.dumps(
                {
                    "output": save_key,
                    "outputs": [
                        {"id": "save-err", "property": "children"},
                        [{"id": c, "property": "children"} for c in mounted],
                        {"id": RootContainer.ids.committed_store, "property": "data"},
                    ],
                    "inputs": [{"id": "save-btn", "property": "n_clicks", "value": 2}],
                    "changedPropIds": ["save-btn.n_clicks"],
                    "state": [{"id": RootContainer.ids.committed_store, "property": "data", "value": committed_a}],
                }
            ),
            headers=JSON_HEADERS,
        )
        assert resp_ok.status_code == 200
        ok_body = (await resp_ok.get_json())["response"]
        assert ok_body["save-err"] == {"children": ""}
        assert ok_body[RootContainer.ids.committed_store]["data"]["hash"] == "#summary"
        assert "Step B for rep-1" in json.dumps(ok_body[child_key]["children"])

        # 5. Redirect(..., history="replace").
        replace_key = _find_cb_key(app, "replace-btn")
        resp_rep = await client.post(
            "/_dash-update-component",
            data=json.dumps(
                {
                    "output": replace_key,
                    "outputs": [
                        [{"id": c, "property": "children"} for c in mounted],
                        {"id": RootContainer.ids.committed_store, "property": "data"},
                    ],
                    "inputs": [{"id": "replace-btn", "property": "n_clicks", "value": 1}],
                    "changedPropIds": ["replace-btn.n_clicks"],
                    "state": [{"id": RootContainer.ids.committed_store, "property": "data", "value": committed_a}],
                }
            ),
            headers=JSON_HEADERS,
        )
        assert resp_rep.status_code == 200
        rep_body = (await resp_rep.get_json())["response"]
        assert rep_body[RootContainer.ids.committed_store]["data"]["history"] == "replace"

        # 6. Streaming async-generator redirect callback.
        stream_key = _find_cb_key(app, "stream-btn")
        resp_stream = await client.post(
            "/_dash-update-component",
            data=json.dumps(
                {
                    "output": stream_key,
                    "outputs": [
                        [{"id": c, "property": "children"} for c in mounted],
                        {"id": RootContainer.ids.committed_store, "property": "data"},
                    ],
                    "inputs": [{"id": "stream-btn", "property": "n_clicks", "value": 1}],
                    "changedPropIds": ["stream-btn.n_clicks"],
                    "state": [{"id": RootContainer.ids.committed_store, "property": "data", "value": committed_a}],
                }
            ),
            headers=JSON_HEADERS,
        )
        assert resp_stream.status_code == 200
        lines = [json.loads(line) for line in (await resp_stream.get_data(as_text=True)).splitlines() if line.strip()]
        assert lines[-1] == {"done": True}
        assert lines[0]["sideUpdate"]["stream-status"] == {"children": "working:rep-1"}
        assert "Step B for rep-1" in json.dumps(lines[1]["response"][child_key]["children"])
        assert lines[1]["response"][RootContainer.ids.committed_store]["data"]["href"] == "/reports/rep-1/step-b"

    asyncio.run(_run())


def test_router_guard_blocks_unauthorized_redirect_target(tmp_path: Path):
    quart_server, app, router = _build_redirect_app(tmp_path)

    @router.before_navigate
    async def _guard(ctx: NavigationContext):
        if ctx.url.pathname.endswith("/step-b"):
            return Deny(html.Div("Access Denied", id="denied"), target="root")
        return None

    @redirect_callback(Input("stepper", "n_clicks"), prevent_initial_call=True)
    def _go(_clicks: int | None) -> str:
        return "/reports/rep-1/step-b"

    async def _run() -> None:
        client = quart_server.test_client()
        mounted = [RootContainer.ids.container, ChildContainer.ids.container("reports/[party_id]")]
        committed_a = {"url": "/reports/rep-1/step-a", "href": "/reports/rep-1/step-a", "seq": 1, "extra": {}}
        step_key = _find_cb_key(app, "stepper")
        resp = await client.post(
            "/_dash-update-component",
            data=json.dumps(
                {
                    "output": step_key,
                    "outputs": [
                        [{"id": c, "property": "children"} for c in mounted],
                        {"id": RootContainer.ids.committed_store, "property": "data"},
                    ],
                    "inputs": [{"id": "stepper", "property": "n_clicks", "value": 1}],
                    "changedPropIds": ["stepper.n_clicks"],
                    "state": [{"id": RootContainer.ids.committed_store, "property": "data", "value": committed_a}],
                }
            ),
            headers=JSON_HEADERS,
        )
        assert resp.status_code == 200
        body = (await resp.get_json())["response"]
        root_key = stringify_id(RootContainer.ids.container)
        assert "Access Denied" in json.dumps(body[root_key]["children"])

    asyncio.run(_run())


def test_clientside_gate_suppresses_second_navigate_after_redirect(tmp_path: Path):
    """End-to-end JS verification of the clientside committed-store sync + nav_store gate."""
    if shutil.which("node") is None:
        pytest.skip("node is required")

    quart_server, app, _router = _build_redirect_app(tmp_path)

    async def _get_scripts() -> str:
        html_doc = await (await quart_server.test_client().get("/reports/rep-1/step-a")).get_data(as_text=True)
        return "\n".join(
            s
            for s in re.findall(r"<script[^>]*>(.*?)</script>", html_doc, re.DOTALL)
            if "_dashprivate_clientside_funcs" in s
        )

    inline_scripts = asyncio.run(_get_scripts())

    script = f"""
    global.window = global;
    const pushed = [];
    const replaced = [];
    let pushEvents = 0;
    const NO_UPDATE = Symbol("no_update");
    window.dash_clientside = {{ no_update: NO_UPDATE }};
    global.document = {{ title: "init" }};
    window.location = {{ pathname: "/reports/rep-1/step-a", search: "", hash: "" }};
    window.history = {{
        pushState: (_s, _t, url) => {{
            pushed.push(url);
            const [p, rest = ""] = url.split("?");
            const [q, h = ""] = rest.split("#");
            window.location.pathname = p;
            window.location.search = q ? "?" + q : "";
            window.location.hash = h ? "#" + h : "";
        }},
        replaceState: (_s, _t, url) => {{
            replaced.push(url);
            window.location.pathname = url;
            window.location.search = "";
        }},
    }};
    window.CustomEvent = class {{ constructor(name) {{ this.type = name; }} }};
    window.dispatchEvent = (evt) => {{ if (evt.type === "_dashprivate_pushstate") pushEvents++; }};

    {inline_scripts}

    const funcs = Object.values(window.dash_clientside._dashprivate_clientside_funcs);
    // Find committed_store handler and nav_store gate by their signatures/behavior.
    const committedHandler = funcs.find(fn => fn.toString().includes("document.title"));
    const navGate = funcs.find(fn => fn.toString().includes("__dashRouterNavSeq"));

    // 1. Initial load: gate dispatches nav payload.
    const nav1 = navGate("/reports/rep-1/step-a", "", null, null);
    // 2. Duplicate hydration of same initial URL before commit is suppressed.
    const nav1Dup = navGate("/reports/rep-1/step-a", "", null, nav1);

    // 3. Normal _navigate response (no `history` key) updates title, never touches history.
    const committedA = {{ url: "/reports/rep-1/step-a", href: "/reports/rep-1/step-a", seq: 1, extra: {{}}, title: "Step A" }};
    committedHandler(committedA);
    const pushedAfterNormal = pushed.length;

    // 4. Redirect callback response (with `history: "push"`) pushes URL + dispatches event.
    const committedB = {{ url: "/reports/rep-1/step-b", href: "/reports/rep-1/step-b", seq: 2, extra: {{}}, title: "Step B", history: "push" }};
    committedHandler(committedB);
    // 5. Location notifies the gate with the new URL: gate suppresses `_navigate` (returns no_update).
    const gateAfterRedirect = navGate(window.location.pathname, window.location.search, committedB, nav1);

    // 6. Redirect with history="replace".
    const committedC = {{ url: "/reports/rep-1/step-c", href: "/reports/rep-1/step-c", seq: 3, extra: {{}}, title: "Step C", history: "replace" }};
    committedHandler(committedC);
    const gateAfterReplace = navGate(window.location.pathname, window.location.search, committedC, nav1);

    // 7. User clicks a link to step-a: gate allows `_navigate` through.
    const gateAfterLink = navGate("/reports/rep-1/step-a", "", committedC, nav1);

    console.log(JSON.stringify({{
        nav1Pathname: nav1.pathname,
        nav1DupSuppressed: nav1Dup === NO_UPDATE,
        pushedAfterNormal,
        pushed,
        replaced,
        pushEvents,
        title: document.title,
        gateAfterRedirectSuppressed: gateAfterRedirect === NO_UPDATE,
        gateAfterReplaceSuppressed: gateAfterReplace === NO_UPDATE,
        gateAfterLinkPathname: gateAfterLink.pathname,
    }}));
    """

    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert result == {
        "nav1Pathname": "/reports/rep-1/step-a",
        "nav1DupSuppressed": True,
        "pushedAfterNormal": 0,
        "pushed": ["/reports/rep-1/step-b"],
        "replaced": ["/reports/rep-1/step-c"],
        "pushEvents": 2,
        "title": "Step C",
        "gateAfterRedirectSuppressed": True,
        "gateAfterReplaceSuppressed": True,
        "gateAfterLinkPathname": "/reports/rep-1/step-a",
    }
