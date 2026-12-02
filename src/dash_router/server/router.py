import inspect
import json
import logging
import sys
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any, Literal

from dash import ALL, MATCH, Dash, Input, Output, State, callback_context, no_update
from dash.exceptions import PreventUpdate

from ..components import CONTAINER_TYPE, LAZY_TYPE, RootContainer, container_key
from ._route_params import register_known_path_params
from ._url_for import register_route_queries
from .core.execution import render_lazy, render_patches
from .core.matcher import MatchedTree, TransitionPlan, match_url, plan_transition, resolve_targets
from .core.params import parse_url, start_callable
from .core.tree import RouteTree
from .navigation import (
    _CURRENT_HREF,
    _CURRENT_ROUTER,
    collect_route_path_params,
    collect_route_query_keys,
    default_stubs_dir,
    generate_navigation_typing,
    register_active_tree,
)
from .types import ComponentTree, ErrorLayout

logger = logging.getLogger("dash_router")

_LAZY_DONE = object()

type RouteGuard = Callable[[str], Awaitable[ComponentTree | None] | ComponentTree | None]


class DashRouter:
    """File-system nested & parallel router for Dash 4.5+ on an async backend (Quart, FastAPI).

    Every URL change of the router's `dcc.Location` (links, `navigate()`, `UrlParam`, back /
    forward) runs one plain `Output(ALL)` callback. It diffs the new URL against the committed
    one and updates only the containers that changed, deferring `loading.py` boundaries and
    generator layouts to `LazyContainer`s loaded via a `MATCH` streaming callback.
    """

    def __init__(
        self,
        app: Dash | None = None,
        pages_folder: str | Path = "pages",
        *,
        tree: RouteTree | None = None,
        not_found_layout: ErrorLayout | ComponentTree | None = None,
        ignore_empty_folders: bool = False,
        generate_stubs: bool | None = None,
        stubs_dir: Path | None = None,
    ) -> None:
        if app is not None and not isinstance(app, Dash):
            raise TypeError(f"Expected a Dash instance, got {type(app).__name__}.")
        self.app = app
        self.not_found_layout = not_found_layout
        self._pages_folder: Path | None = _resolve_pages_path(app, pages_folder).resolve() if tree is None else None
        self._ignore_empty_folders = ignore_empty_folders
        self._generate_stubs = generate_stubs
        self._stubs_dir = stubs_dir
        self._excluded_inputs = _routing_input_names(app)
        self._bound_callback_ids: list[str] = []
        self._bound_inline_scripts: list[str] = []
        self._guards: list[RouteGuard] = []
        self.tree = tree or RouteTree.from_folder(
            self._pages_folder,  # type: ignore[arg-type]
            ignore_empty_folders=ignore_empty_folders,
            default_error_layout=getattr(app, "_on_error", None),
        )
        self._sync_navigation_typing()
        if app is not None:
            self._bind(app)

    def add_guard(self, guard: RouteGuard) -> None:
        """Register a server-side route guard called before rendering a route (navigation or redirect).

        Return `None` to allow the navigation, or a Dash component tree to render in `RootContainer` instead.
        """
        self._guards.append(guard)

    @classmethod
    def from_spec(
        cls,
        spec: Mapping[str, Any],
        app: Dash | None = None,
        not_found_layout: ErrorLayout | ComponentTree | None = None,
        *,
        generate_stubs: bool | None = None,
        stubs_dir: Path | None = None,
    ) -> "DashRouter":
        return cls(
            app,
            tree=RouteTree.from_spec(spec),
            not_found_layout=not_found_layout,
            generate_stubs=generate_stubs,
            stubs_dir=stubs_dir,
        )

    def reload(self) -> RouteTree:
        """Re-scan `pages_folder` and refresh route metadata and `url_for` type stubs."""
        if self._pages_folder is None:
            return self.tree
        self.tree = RouteTree.from_folder(
            self._pages_folder,
            ignore_empty_folders=self._ignore_empty_folders,
            default_error_layout=getattr(self.app, "_on_error", None),
        )
        self._sync_navigation_typing()
        return self.tree

    def _sync_navigation_typing(self) -> None:
        register_route_queries(collect_route_query_keys(self.tree, excluded_inputs=self._excluded_inputs))
        register_known_path_params(collect_route_path_params(self.tree))
        register_active_tree(self.tree, path_prefix=self._path_prefix())
        should_generate = (self._pages_folder is not None) if self._generate_stubs is None else self._generate_stubs
        if not should_generate:
            return
        out_dir = (
            self._stubs_dir
            if self._stubs_dir is not None
            else (default_stubs_dir(self._pages_folder) if self._pages_folder is not None else None)
        )
        project_root = out_dir.resolve().parent if out_dir is not None else None
        try:
            generate_navigation_typing(
                self.tree,
                output_dir=out_dir,
                excluded_inputs=self._excluded_inputs,
                project_root=project_root,
            )
        except OSError as exc:
            if self._generate_stubs is True:
                raise
            logger.debug("Skipping automatic dash_router stub generation: %s", exc)

    def match(self, url: str, extra_inputs: Mapping[str, Any] | None = None) -> MatchedTree | None:
        return match_url(self.tree, url, extra_inputs)

    def plan(
        self,
        old_url: str | None,
        new_url: str,
        extra_inputs: Mapping[str, Any] | None = None,
        prev_extra_inputs: Mapping[str, Any] | None = None,
    ) -> TransitionPlan:
        return plan_transition(self.tree, old_url, new_url, extra_inputs, prev_extra_inputs)

    # ─── DASH WIRING ─────────────────────────────────────────────────────────

    def _unbind(self, app: Dash) -> None:
        ids = set(self._bound_callback_ids)
        if ids:
            for cid in ids:
                app.callback_map.pop(cid, None)
            app._callback_list[:] = [cb for cb in app._callback_list if cb.get("output") not in ids]
            self._bound_callback_ids.clear()
        if self._bound_inline_scripts:
            inline_scripts = getattr(app, "_inline_scripts", None)
            if isinstance(inline_scripts, list):
                for script in self._bound_inline_scripts:
                    if script in inline_scripts:
                        inline_scripts.remove(script)
            self._bound_inline_scripts.clear()

    def _bind(self, app: Dash) -> None:
        prev = getattr(app, "router", None)
        if prev is self and self._bound_callback_ids:
            return
        if isinstance(prev, DashRouter) and prev is not self:
            prev._unbind(app)
        setattr(app, "router", self)
        before_keys = set(app.callback_map)
        before_scripts = len(getattr(app, "_inline_scripts", ()))
        app.clientside_callback(
            """
            function(d) {
                if (!d) return;
                if (d.title) document.title = d.title;
                if (d.history && d.href) {
                    const target = d.href + (d.hash || '');
                    const current = window.location.pathname + window.location.search + (d.hash ? window.location.hash : '');
                    if (target !== current) {
                        if (d.history === 'replace') window.history.replaceState({}, '', target);
                        else window.history.pushState({}, '', target);
                        window.dispatchEvent(new CustomEvent('_dashprivate_pushstate'));
                    }
                }
            }
            """,
            Input(RootContainer.ids.committed_store, "data"),
            prevent_initial_call=True,
            hidden=True,
        )
        routing_inputs = getattr(app, "routing_callback_inputs", None)
        extra_inputs_map = routing_inputs if isinstance(routing_inputs, dict) else {}
        gate_input_keys = [k for k, dep in extra_inputs_map.items() if isinstance(dep, Input)]

        gate_inputs: list[Input] = [
            Input(RootContainer.ids.location, "pathname"),
            Input(RootContainer.ids.location, "search"),
            *(extra_inputs_map[k] for k in gate_input_keys),
        ]
        gate_states: list[State] = [
            State(RootContainer.ids.committed_store, "data"),
            State(RootContainer.ids.nav_store, "data"),
        ]
        gate_js = f"""
        function(pathname, search) {{
            const extraKeys = {json.dumps(gate_input_keys)};
            const committed = arguments[2 + extraKeys.length];
            const prevNav = arguments[3 + extraKeys.length];
            const path = (typeof pathname === 'string' ? pathname : (window.location && window.location.pathname)) || '/';
            const qs = (typeof search === 'string' ? search : (window.location && window.location.search)) || '';
            const href = path + qs;
            if (committed && committed.href === href) {{
                const prevExtra = committed.extra || {{}};
                let same = true;
                for (let i = 0; i < extraKeys.length; i++) {{
                    if (prevExtra[extraKeys[i]] !== arguments[2 + i]) {{
                        same = false;
                        break;
                    }}
                }}
                if (same) return window.dash_clientside.no_update;
            }}
            if (!committed && prevNav && prevNav.pathname === path && prevNav.search === qs) {{
                const prevExtra = prevNav.extra || {{}};
                let same = true;
                for (let i = 0; i < extraKeys.length; i++) {{
                    if (prevExtra[extraKeys[i]] !== arguments[2 + i]) {{
                        same = false;
                        break;
                    }}
                }}
                if (same) return window.dash_clientside.no_update;
            }}
            const extra = {{}};
            for (let i = 0; i < extraKeys.length; i++) {{
                extra[extraKeys[i]] = arguments[2 + i];
            }}
            window.__dashRouterNavSeq = (window.__dashRouterNavSeq || 0) + 1;
            return {{ pathname: path, search: qs, extra: extra, n: window.__dashRouterNavSeq }};
        }}
        """
        app.clientside_callback(
            gate_js,
            Output(RootContainer.ids.nav_store, "data"),
            gate_inputs,
            gate_states,
            prevent_initial_call=False,
            hidden=True,
        )

        inputs: dict[str, Any] = {
            "nav_": Input(RootContainer.ids.nav_store, "data"),
            "committed_": State(RootContainer.ids.committed_store, "data"),
        }
        for key, dep in extra_inputs_map.items():
            inputs[key] = State(dep.component_id, dep.component_property)
        app.callback(
            Output({"type": CONTAINER_TYPE, "index": ALL}, "children"),
            Output(RootContainer.ids.committed_store, "data"),
            inputs=inputs,
            prevent_initial_call=True,
            hidden=True,
        )(self._navigate)
        app.callback(
            Output({"type": LAZY_TYPE, "index": MATCH}, "children"),
            Input({"type": LAZY_TYPE, "index": MATCH}, "data-route"),
            State({"type": LAZY_TYPE, "index": MATCH}, "id"),
            stream=True,
            prevent_initial_call=False,
            hidden=True,
        )(self._load_lazy)
        self._bound_callback_ids = [k for k in app.callback_map if k not in before_keys]
        inline_scripts = getattr(app, "_inline_scripts", None)
        if isinstance(inline_scripts, list):
            self._bound_inline_scripts = inline_scripts[before_scripts:]

    async def _navigate(
        self, nav_: dict[str, Any] | None, committed_: dict[str, Any] | None, **extra: Any
    ) -> tuple[list[Any], dict[str, Any]]:
        if not isinstance(nav_, dict):
            raise PreventUpdate
        raw_specs = callback_context.outputs_grouping[0]
        container_specs: list[dict[str, Any]] = [raw_specs] if isinstance(raw_specs, dict) else list(raw_specs or [])
        result = await self._execute_navigation(
            pathname_=nav_.get("pathname"),
            search_=nav_.get("search"),
            committed_=committed_,
            container_specs=container_specs,
            extra=extra,
        )
        if result is None:
            raise PreventUpdate
        return result

    async def _execute_navigation(
        self,
        *,
        pathname_: str | None,
        search_: str | None,
        committed_: dict[str, Any] | None,
        container_specs: list[dict[str, Any]],
        extra: dict[str, Any],
        history: Literal["push", "replace"] | None = None,
        hash_: str | None = None,
    ) -> tuple[list[Any], dict[str, Any]] | None:
        url = self._route_url(pathname_, search_)
        committed = committed_ if isinstance(committed_, dict) else {}
        if committed.get("url") == url and committed.get("extra", {}) == extra and not hash_:
            return None

        seq = int(committed.get("seq") or 0) + 1
        # `href` is the address as the browser shows it: the client compares it with `location` to tell
        # whether a navigation is still in flight or already rendered by a redirect callback.
        href = self._browser_href(pathname_, search_)

        href_token = _CURRENT_HREF.set(href)
        router_token = _CURRENT_ROUTER.set(self)
        try:
            for guard in self._guards:
                denied = guard(url)
                if inspect.isawaitable(denied):
                    denied = await denied
                if denied is not None:
                    root_key = container_key(RootContainer.ids.container)
                    containers_out = [
                        denied if container_key(spec["id"]) == root_key else no_update for spec in container_specs
                    ]
                    committed_data: dict[str, Any] = {"url": url, "href": href, "seq": seq, "extra": extra}
                    if history is not None:
                        committed_data["history"] = history
                    return containers_out, committed_data

            existing_keys = {container_key(spec["id"]) for spec in container_specs}
            plan = self.plan(committed.get("url"), url, extra or None, committed.get("extra"))
            patches = resolve_targets(plan, existing_keys)
            updates = await render_patches(
                self.tree,
                plan,
                patches,
                nav_seq=seq,
                extra_inputs=extra or None,
                not_found_layout=self.not_found_layout,
                path_prefix=self._path_prefix(),
            )
            by_key = {container_key(upd.container_id): upd.children for upd in updates}
            containers_out = [by_key.get(container_key(spec["id"]), no_update) for spec in container_specs]

            committed_data = {"url": url, "href": href, "seq": seq, "extra": extra}
            if (title := self._title(plan)) is not None:
                committed_data["title"] = title
            if history is not None:
                committed_data["history"] = history
            if hash_:
                committed_data["hash"] = hash_
            return containers_out, committed_data
        finally:
            _CURRENT_HREF.reset(href_token)
            _CURRENT_ROUTER.reset(router_token)

    async def _load_lazy(self, route_json: str | None, component_id: dict[str, Any] | None) -> AsyncIterator[Any]:
        if not route_json:
            return
        payload = json.loads(route_json)
        index = (component_id or {}).get("index", "")
        nav_seq = int(index.rsplit("@", 1)[1]) if "@" in index and index.rsplit("@", 1)[1].isdigit() else 0
        gen = render_lazy(
            self.tree,
            payload["node_id"],
            payload["url"],
            payload.get("extra"),
            nav_seq=nav_seq,
            path_prefix=self._path_prefix(),
        )
        try:
            while True:
                href_token = _CURRENT_HREF.set(payload["url"])
                router_token = _CURRENT_ROUTER.set(self)
                try:
                    item = await anext(gen, _LAZY_DONE)
                finally:
                    _CURRENT_HREF.reset(href_token)
                    _CURRENT_ROUTER.reset(router_token)
                if item is _LAZY_DONE:
                    break
                yield item
        finally:
            await gen.aclose()

    def _path_prefix(self) -> str:
        return getattr(getattr(self.app, "config", None), "requests_pathname_prefix", None) or "/"

    def _browser_href(self, pathname: str | None, search: str | None) -> str:
        path = pathname or "/"
        base = self._path_prefix().rstrip("/")
        if base and not (path == base or path.startswith(base + "/")):
            path = base + "/" + path.lstrip("/")
        return path + (search or "")

    def _route_url(self, pathname: str | None, search: str | None) -> str:
        path = pathname or "/"
        base = self._path_prefix().rstrip("/")
        if base and (path == base or path.startswith(base + "/")):
            path = "/" + path[len(base) :].lstrip("/")
        return parse_url(path)[0] + (search or "")

    def _title(self, plan: TransitionPlan) -> str | None:
        """Title of the deepest node on the main route chain that sets one."""
        title: str | None = None
        matched = plan.new_tree.root if plan.new_tree is not None else None
        while matched is not None:
            node = self.tree.nodes[matched.node_id]
            configured = node.config.title
            if isinstance(configured, str):
                title = configured
            elif configured is not None:
                try:
                    title = str(start_callable(configured, node.title_sig, raw_vars=matched.variables))
                except Exception:
                    pass
            matched = matched.child
        return title


def _routing_input_names(app: Dash | None) -> frozenset[str]:
    if app is None:
        return frozenset()
    routing_inputs = getattr(app, "routing_callback_inputs", None)
    return frozenset(routing_inputs) if isinstance(routing_inputs, dict) else frozenset()


def _resolve_pages_path(app: Dash | None, pages_folder: str | Path) -> Path:
    raw = Path(pages_folder)
    if raw.is_absolute() or raw.exists() or app is None:
        return raw
    configured = getattr(app.config, "pages_folder", None)
    if configured and Path(configured).exists():
        return Path(configured)
    module = sys.modules.get(getattr(app.config, "name", None) or "")
    module_file = getattr(module, "__file__", None)
    if module_file and (candidate := Path(module_file).resolve().parent / raw).exists():
        return candidate
    return raw
