import inspect
import json
import logging
import sys
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, Literal, overload
from urllib.parse import urlsplit

from dash import ALL, MATCH, Dash, Input, Output, State, callback_context, no_update, set_props
from dash.exceptions import PreventUpdate

from ..components import CONTAINER_TYPE, LAZY_TYPE, ChildContainer, RootContainer, SlotContainer, container_key
from ._route_params import register_known_path_params
from ._url_for import register_route_queries
from .core.execution import NavigationAbort, render_error, render_lazy, render_patches
from .core.matcher import (
    MatchedNode,
    MatchedTree,
    PatchOp,
    PatchTarget,
    TransitionPlan,
    match_url,
    plan_transition,
    resolve_targets,
)
from .core.params import invoke, parse_url, start_callable
from .core.tree import RouteNode, RouteTree
from .hooks import (
    AfterNavigateHook,
    BeforeNavigateHook,
    BeforeNodeHook,
    Deny,
    DenyTarget,
    NavigationContext,
    OnErrorHook,
    build_navigation_context,
    normalize_hook_outcome,
    resolve_meta_from_chain,
)
from .navigation import (
    _CURRENT_HREF,
    _CURRENT_ROUTER,
    collect_route_path_params,
    collect_route_query_keys,
    default_stubs_dir,
    generate_navigation_typing,
    register_active_tree,
)
from .redirect import Redirect
from .types import ComponentTree, ErrorLayout, NavigationSource

logger = logging.getLogger("dash_router")

_LAZY_DONE = object()
_MAX_REDIRECT_HOPS = 5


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
        self._server_callback_ids: frozenset[str] = frozenset()
        self._bound_inline_scripts: list[str] = []
        self._before_navigate_hooks: list[BeforeNavigateHook] = []
        self._before_node_hooks: list[BeforeNodeHook] = []
        self._on_error_hooks: list[OnErrorHook] = []
        self._after_navigate_hooks: list[AfterNavigateHook] = []
        self.tree = tree or RouteTree.from_folder(
            self._pages_folder,  # type: ignore[arg-type]
            ignore_empty_folders=ignore_empty_folders,
            default_error_layout=getattr(app, "_on_error", None),
        )
        self._sync_navigation_typing()
        if app is not None:
            self._bind(app)

    # ─── LIFECYCLE HOOKS ─────────────────────────────────────────────────────

    @overload
    def before_navigate(self, fn: BeforeNavigateHook) -> BeforeNavigateHook: ...

    @overload
    def before_navigate(self, fn: None = None) -> Callable[[BeforeNavigateHook], BeforeNavigateHook]: ...

    def before_navigate(
        self, fn: BeforeNavigateHook | None = None
    ) -> BeforeNavigateHook | Callable[[BeforeNavigateHook], BeforeNavigateHook]:
        """Register a hook called once per navigation, redirect, or lazy load before any endpoint runs."""

        def register(hook: BeforeNavigateHook) -> BeforeNavigateHook:
            self._before_navigate_hooks.append(hook)
            return hook

        return register(fn) if fn is not None else register

    @overload
    def before_node(self, fn: BeforeNodeHook) -> BeforeNodeHook: ...

    @overload
    def before_node(self, fn: None = None) -> Callable[[BeforeNodeHook], BeforeNodeHook]: ...

    def before_node(
        self, fn: BeforeNodeHook | None = None
    ) -> BeforeNodeHook | Callable[[BeforeNodeHook], BeforeNodeHook]:
        """Register a hook evaluated top-down for each active route node before endpoints run."""

        def register(hook: BeforeNodeHook) -> BeforeNodeHook:
            self._before_node_hooks.append(hook)
            return hook

        return register(fn) if fn is not None else register

    @overload
    def on_error(self, fn: OnErrorHook) -> OnErrorHook: ...

    @overload
    def on_error(self, fn: None = None) -> Callable[[OnErrorHook], OnErrorHook]: ...

    def on_error(self, fn: OnErrorHook | None = None) -> OnErrorHook | Callable[[OnErrorHook], OnErrorHook]:
        """Register an error handler called when an endpoint, layout, or guard raises an exception."""

        def register(hook: OnErrorHook) -> OnErrorHook:
            self._on_error_hooks.append(hook)
            return hook

        return register(fn) if fn is not None else register

    @overload
    def after_navigate(self, fn: AfterNavigateHook) -> AfterNavigateHook: ...

    @overload
    def after_navigate(self, fn: None = None) -> Callable[[AfterNavigateHook], AfterNavigateHook]: ...

    def after_navigate(
        self, fn: AfterNavigateHook | None = None
    ) -> AfterNavigateHook | Callable[[AfterNavigateHook], AfterNavigateHook]:
        """Register a hook called after a navigation or redirect completes."""

        def register(hook: AfterNavigateHook) -> AfterNavigateHook:
            self._after_navigate_hooks.append(hook)
            return hook

        return register(fn) if fn is not None else register

    # ─── INTROSPECTION ───────────────────────────────────────────────────────

    @property
    def callback_ids(self) -> frozenset[str]:
        """Read-only set of bound server router callback IDs (`_navigate`, `_load_lazy`)."""
        return self._server_callback_ids

    def is_router_callback(self, callback_id: str) -> bool:
        """Return `True` if `callback_id` is one of this router's bound server callbacks."""
        return callback_id in self._server_callback_ids

    def resolve_meta(
        self,
        url: str,
        key: str | None = None,
        *,
        inherit: Literal["nearest", "all"] = "nearest",
    ) -> Any:
        """Resolve `RouteConfig.meta` for `url` using `self.match(url)` and `tree.ancestors(...)`.

        Includes `default_child` expansion and walks `parent_id` across `is_root=True`.
        """
        parts = urlsplit(url)
        route_url = self._route_url(parts.path or "/", f"?{parts.query}" if parts.query else "")
        matched = self.match(route_url)
        if matched is None:
            return resolve_meta_from_chain((), key, None, inherit=inherit)
        leaf = matched.root
        while leaf.child is not None:
            leaf = leaf.child
        chain = self.tree.ancestors(leaf.node_id)
        return resolve_meta_from_chain(chain, key, None, inherit=inherit)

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
        """Re-scan `pages_folder` and refresh route metadata and `url_for` stubs."""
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
        self._server_callback_ids = frozenset()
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
                if (d.external_href) {
                    if (d.history === 'replace') window.location.replace(d.external_href);
                    else window.location.assign(d.external_href);
                    return;
                }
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

        before_server_keys = set(app.callback_map)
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
        self._server_callback_ids = frozenset(k for k in app.callback_map if k not in before_server_keys)
        self._bound_callback_ids = [k for k in app.callback_map if k not in before_keys]
        inline_scripts = getattr(app, "_inline_scripts", None)
        if isinstance(inline_scripts, list):
            self._bound_inline_scripts = inline_scripts[before_scripts:]

    # ─── HOOK EXECUTION ──────────────────────────────────────────────────────

    async def _run_on_error(
        self, ctx: NavigationContext, exc: BaseException, *, default_target: DenyTarget = "node"
    ) -> Deny | Redirect | None:
        for hook in self._on_error_hooks:
            raw = hook(ctx, exc)
            if inspect.isawaitable(raw):
                raw = await raw
            outcome = normalize_hook_outcome(raw, default_target=default_target)
            if outcome is not None:
                return outcome
        return None

    async def _run_before_navigate(self, ctx: NavigationContext) -> Deny | Redirect | None:
        for hook in self._before_navigate_hooks:
            try:
                raw = hook(ctx)
                if inspect.isawaitable(raw):
                    raw = await raw
            except PreventUpdate:
                raise
            except Exception as exc:
                handled = await self._run_on_error(ctx, exc, default_target="shell")
                if handled is not None:
                    return handled
                raise
            outcome = normalize_hook_outcome(raw, default_target="shell")
            if outcome is not None:
                return outcome
        return None

    async def _run_node_hooks(
        self, base_ctx: NavigationContext, node: RouteNode, raw_vars: dict[str, Any]
    ) -> Deny | Redirect | None:
        node_ctx = replace(base_ctx, node=node)
        for hook in self._before_node_hooks:
            try:
                raw = hook(node_ctx)
                if inspect.isawaitable(raw):
                    raw = await raw
            except PreventUpdate:
                raise
            except Exception as exc:
                handled = await self._run_on_error(node_ctx, exc, default_target="node")
                if handled is not None:
                    return handled
                return Deny(await render_error(self.tree, node, exc, raw_vars), target="node")
            outcome = normalize_hook_outcome(raw, default_target="node")
            if outcome is not None:
                return outcome

        for guard, sig in zip(node.guards, node.guard_sigs, strict=True):
            injected: dict[str, Any] = {name: node_ctx for name in sig.context_params}
            if sig.accepts_var_kwargs and "ctx" not in injected:
                injected["ctx"] = node_ctx
            try:
                raw = await invoke(guard, sig, raw_vars=raw_vars, injected=injected)
            except PreventUpdate:
                raise
            except Exception as exc:
                handled = await self._run_on_error(node_ctx, exc, default_target="node")
                if handled is not None:
                    return handled
                return Deny(await render_error(self.tree, node, exc, raw_vars), target="node")
            outcome = normalize_hook_outcome(raw, default_target="node")
            if outcome is not None:
                return outcome
        return None

    async def _evaluate_matched_guards(
        self, base_ctx: NavigationContext, matched_tree: MatchedTree
    ) -> tuple[Deny | Redirect | None, dict[str, ComponentTree]]:
        """Evaluate `before_node` hooks and per-route guards top-down before `fetch_endpoints`."""
        denied_nodes: dict[str, ComponentTree] = {}
        visited: set[str] = set()

        def top_fallback_target(node_id: str) -> DenyTarget:
            if self.tree.root_shell_id is not None and node_id != self.tree.root_shell_id:
                return "shell"
            return "root"

        async def visit(mnode: MatchedNode, *, is_top: bool) -> Deny | Redirect | None:
            if mnode.mode == "empty":
                return None

            # Evaluate any RouteTree ancestors skipped by `is_root=True` before evaluating `mnode`.
            for anc in self.tree.ancestors(mnode.node_id)[:-1]:
                if anc.node_id in visited:
                    continue
                visited.add(anc.node_id)
                outcome = await self._run_node_hooks(base_ctx, anc, mnode.variables)
                if outcome is None:
                    continue
                if isinstance(outcome, Redirect) or outcome.target in ("root", "shell"):
                    return outcome
                if is_top:
                    return Deny(outcome.content, target=top_fallback_target(mnode.node_id), title=outcome.title)
                denied_nodes[mnode.node_id] = outcome.content
                return None

            if mnode.node_id not in visited:
                visited.add(mnode.node_id)
                rnode = self.tree.nodes[mnode.node_id]
                outcome = await self._run_node_hooks(base_ctx, rnode, mnode.variables)
                if outcome is not None:
                    if isinstance(outcome, Redirect) or outcome.target in ("root", "shell"):
                        return outcome
                    if is_top:
                        return Deny(outcome.content, target=top_fallback_target(mnode.node_id), title=outcome.title)
                    denied_nodes[mnode.node_id] = outcome.content
                    return None

            if mnode.child is not None:
                child_outcome = await visit(mnode.child, is_top=False)
                if child_outcome is not None:
                    return child_outcome
            for slot in mnode.slots.values():
                slot_outcome = await visit(slot, is_top=False)
                if slot_outcome is not None:
                    return slot_outcome
            return None

        short_circuit = await visit(matched_tree.root, is_top=True)
        return short_circuit, denied_nodes

    async def _run_after_navigate(self, ctx: NavigationContext) -> None:
        for hook in self._after_navigate_hooks:
            res = hook(ctx)
            if inspect.isawaitable(res):
                await res

    # ─── NAVIGATION ──────────────────────────────────────────────────────────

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
            source="navigate",
        )
        if result is None:
            raise PreventUpdate
        return result

    async def _render_deny_response(
        self,
        deny: Deny,
        *,
        container_specs: list[dict[str, Any]],
        url: str,
        href: str,
        seq: int,
        extra: dict[str, Any],
        history: Literal["push", "replace"] | None,
        hash_: str | None,
        matched_tree: MatchedTree | None,
    ) -> tuple[list[Any], dict[str, Any]]:
        target = deny.target
        if target == "node":
            target = "shell" if self.tree.root_shell_id is not None else "root"
        if target == "shell" and self.tree.root_shell_id is None:
            target = "root"

        existing_keys = {container_key(spec["id"]) for spec in container_specs}
        if target == "shell" and self.tree.root_shell_id is not None:
            shell_id = self.tree.root_shell_id
            shell_child_key = container_key(ChildContainer.ids.container(shell_id))
            if shell_child_key in existing_keys:
                containers_out = [
                    deny.content if container_key(spec["id"]) == shell_child_key else no_update
                    for spec in container_specs
                ]
            else:
                shell_node = self.tree.nodes[shell_id]
                shell_vars = (
                    matched_tree.root.variables
                    if (matched_tree is not None and matched_tree.root.node_id == shell_id)
                    else {}
                )
                base = self._path_prefix().rstrip("/")
                injected: dict[str, Any] = {}
                if shell_node.accepts_children or shell_node.has_child_routes:
                    injected["children"] = ChildContainer(
                        deny.content, shell_id, base=base, keep_mounted=shell_node.config.keep_mounted
                    )
                for slot_name in shell_node.slots:
                    injected[slot_name] = SlotContainer(None, shell_id, slot_name, base=base)
                if shell_node.endpoint is not None:
                    try:
                        injected["data"] = await invoke(shell_node.endpoint, shell_node.endpoint_sig, raw_vars=shell_vars)
                    except Exception:
                        injected["data"] = None
                else:
                    injected["data"] = None
                shell_rendered = await invoke(
                    shell_node.layout, shell_node.layout_sig, raw_vars=shell_vars, injected=injected
                )
                root_key = container_key(RootContainer.ids.container)
                containers_out = [
                    shell_rendered if container_key(spec["id"]) == root_key else no_update for spec in container_specs
                ]
            committed_data: dict[str, Any] = {
                "url": url,
                "href": href,
                "seq": seq,
                "extra": extra,
                "denied_target": "shell",
            }
        else:
            root_key = container_key(RootContainer.ids.container)
            containers_out = [
                deny.content if container_key(spec["id"]) == root_key else no_update for spec in container_specs
            ]
            committed_data = {
                "url": url,
                "href": href,
                "seq": seq,
                "extra": extra,
                "denied_target": "root",
            }

        if deny.title is not None:
            committed_data["title"] = deny.title
        if history is not None:
            committed_data["history"] = history
        if hash_:
            committed_data["hash"] = hash_
        return containers_out, committed_data

    async def _handle_redirect_outcome(
        self,
        redirect: Redirect,
        *,
        committed_: dict[str, Any] | None,
        container_specs: list[dict[str, Any]],
        extra: dict[str, Any],
        seq: int,
        _redirect_depth: int,
    ) -> tuple[list[Any], dict[str, Any]] | None:
        target_href = str(redirect.url)
        if redirect.external:
            committed_data: dict[str, Any] = {
                "external_href": target_href,
                "history": redirect.history,
                "seq": seq,
            }
            return [no_update] * len(container_specs), committed_data

        if _redirect_depth >= _MAX_REDIRECT_HOPS:
            raise RuntimeError(
                f"Maximum redirect depth ({_MAX_REDIRECT_HOPS}) exceeded while redirecting to {target_href!r}."
            )

        parts = urlsplit(target_href)
        if parts.scheme or parts.netloc:
            raise ValueError(
                f"SPA Redirect only supports app-relative URLs (use external=True for full URLs), got {target_href!r}."
            )
        return await self._execute_navigation(
            pathname_=parts.path or "/",
            search_=f"?{parts.query}" if parts.query else "",
            committed_=committed_,
            container_specs=container_specs,
            extra=extra,
            history=redirect.history,
            hash_=f"#{parts.fragment}" if parts.fragment else None,
            source="redirect",
            _redirect_depth=_redirect_depth + 1,
        )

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
        source: NavigationSource = "navigate",
        _redirect_depth: int = 0,
    ) -> tuple[list[Any], dict[str, Any]] | None:
        url = self._route_url(pathname_, search_)
        committed = committed_ if isinstance(committed_, dict) else {}
        if _redirect_depth == 0 and committed.get("url") == url and committed.get("extra", {}) == extra and not hash_:
            return None

        seq = int(committed.get("seq") or 0) + 1
        # `href` is the address as the browser shows it: the client compares it with `location` to tell
        # whether a navigation is still in flight or already rendered by a redirect callback.
        href = self._browser_href(pathname_, search_)

        href_token = _CURRENT_HREF.set(href)
        router_token = _CURRENT_ROUTER.set(self)
        try:
            prev_denied_target = committed.get("denied_target")
            old_url_for_plan = None if prev_denied_target == "root" else committed.get("url")
            plan = self.plan(old_url_for_plan, url, extra or None, committed.get("extra"))
            base_ctx = build_navigation_context(
                self.tree,
                url,
                plan.new_tree,
                source=source,
                extra=extra,
                committed_url=committed.get("url"),
            )

            # 1. Global before_navigate hooks (after match_url, before any api.py runs).
            nav_outcome = await self._run_before_navigate(base_ctx)
            if isinstance(nav_outcome, Redirect):
                return await self._handle_redirect_outcome(
                    nav_outcome,
                    committed_=committed_,
                    container_specs=container_specs,
                    extra=extra,
                    seq=seq,
                    _redirect_depth=_redirect_depth,
                )
            if isinstance(nav_outcome, Deny):
                return await self._render_deny_response(
                    nav_outcome,
                    container_specs=container_specs,
                    url=url,
                    href=href,
                    seq=seq,
                    extra=extra,
                    history=history,
                    hash_=hash_,
                    matched_tree=plan.new_tree,
                )

            # 2. Top-down before_node hooks & per-route guards (before fetch_endpoints).
            denied_nodes: dict[str, ComponentTree] = {}
            if plan.new_tree is not None:
                node_outcome, denied_nodes = await self._evaluate_matched_guards(base_ctx, plan.new_tree)
                if isinstance(node_outcome, Redirect):
                    return await self._handle_redirect_outcome(
                        node_outcome,
                        committed_=committed_,
                        container_specs=container_specs,
                        extra=extra,
                        seq=seq,
                        _redirect_depth=_redirect_depth,
                    )
                if isinstance(node_outcome, Deny):
                    return await self._render_deny_response(
                        node_outcome,
                        container_specs=container_specs,
                        url=url,
                        href=href,
                        seq=seq,
                        extra=extra,
                        history=history,
                        hash_=hash_,
                        matched_tree=plan.new_tree,
                    )

            # 3. Adjust patches if prior navigation was shell-denied or node-denied state changed.
            patches = list(plan.patches)
            if (
                prev_denied_target == "shell"
                and self.tree.root_shell_id is not None
                and plan.new_tree is not None
                and plan.new_tree.root.node_id == self.tree.root_shell_id
            ):
                shell_target = PatchTarget.child(self.tree.root_shell_id)
                patches = [PatchOp(shell_target, plan.new_tree.root.child)]
            else:
                prev_denied = set(committed.get("denied") or ())
                changed_denied = prev_denied ^ set(denied_nodes)
                if changed_denied and plan.new_tree is not None:
                    patches = _augment_patches_for_nodes(plan.new_tree.root, patches, changed_denied)

            existing_keys = {container_key(spec["id"]) for spec in container_specs}
            resolved_patches = resolve_targets(
                TransitionPlan(plan.old_url, plan.new_url, plan.old_tree, plan.new_tree, patches),
                existing_keys,
            )

            async def _error_handler(node: RouteNode, exc: BaseException, _vars: dict[str, Any]) -> Any:
                return await self._run_on_error(replace(base_ctx, node=node), exc, default_target="node")

            try:
                updates = await render_patches(
                    self.tree,
                    plan,
                    resolved_patches,
                    nav_seq=seq,
                    extra_inputs=extra or None,
                    not_found_layout=self.not_found_layout,
                    path_prefix=self._path_prefix(),
                    denied_nodes=denied_nodes or None,
                    error_handler=_error_handler if self._on_error_hooks else None,
                )
            except NavigationAbort as abort:
                outcome = abort.outcome
                if isinstance(outcome, Redirect):
                    return await self._handle_redirect_outcome(
                        outcome,
                        committed_=committed_,
                        container_specs=container_specs,
                        extra=extra,
                        seq=seq,
                        _redirect_depth=_redirect_depth,
                    )
                if isinstance(outcome, Deny):
                    return await self._render_deny_response(
                        outcome,
                        container_specs=container_specs,
                        url=url,
                        href=href,
                        seq=seq,
                        extra=extra,
                        history=history,
                        hash_=hash_,
                        matched_tree=plan.new_tree,
                    )
                raise

            by_key = {container_key(upd.container_id): upd.children for upd in updates}
            containers_out = [by_key.get(container_key(spec["id"]), no_update) for spec in container_specs]

            committed_data = {"url": url, "href": href, "seq": seq, "extra": extra}
            if denied_nodes:
                committed_data["denied"] = sorted(denied_nodes)
            if (title := self._title(plan)) is not None:
                committed_data["title"] = title
            if history is not None:
                committed_data["history"] = history
            if hash_:
                committed_data["hash"] = hash_

            await self._run_after_navigate(base_ctx)
            return containers_out, committed_data
        finally:
            _CURRENT_HREF.reset(href_token)
            _CURRENT_ROUTER.reset(router_token)

    def _emit_lazy_outcome(self, outcome: Deny | Redirect) -> Any:
        if isinstance(outcome, Redirect):
            if outcome.external:
                set_props(
                    RootContainer.ids.committed_store,
                    {"data": {"external_href": str(outcome.url), "history": outcome.history}},
                )
            else:
                set_props(RootContainer.ids.location, {"href": str(outcome.url)})
            return no_update
        if outcome.target == "node":
            return outcome.content
        if outcome.target == "shell" and self.tree.root_shell_id is not None:
            set_props(ChildContainer.ids.container(self.tree.root_shell_id), {"children": outcome.content})
            return no_update
        set_props(RootContainer.ids.container, {"children": outcome.content})
        return no_update

    async def _evaluate_lazy_guards(
        self,
        base_ctx: NavigationContext,
        matched_tree: MatchedTree,
        matched: MatchedNode,
    ) -> tuple[Deny | Redirect | None, dict[str, ComponentTree]]:
        """Validate ancestor chain + subtree guards for a lazy-loaded node before `fetch_endpoints`."""
        denied_nodes: dict[str, ComponentTree] = {}
        node_id = matched.node_id

        # 1. Validate the entire RouteTree ancestor chain of `node_id` (root -> parent).
        for anc in self.tree.ancestors(node_id)[:-1]:
            m_anc = matched_tree.root.find_node(anc.node_id)
            anc_vars = m_anc.variables if m_anc is not None else {**matched_tree.query_params, **matched.path_vars}
            outcome = await self._run_node_hooks(base_ctx, anc, anc_vars)
            if outcome is not None:
                return outcome, {}

        # 2. Validate `matched` and its subtree top-down.
        async def visit(mnode: MatchedNode, *, is_lazy_root: bool) -> Deny | Redirect | None:
            if mnode.mode == "empty":
                return None
            rnode = self.tree.nodes[mnode.node_id]
            outcome = await self._run_node_hooks(base_ctx, rnode, mnode.variables)
            if outcome is not None:
                if is_lazy_root or isinstance(outcome, Redirect) or outcome.target in ("root", "shell"):
                    return outcome
                denied_nodes[mnode.node_id] = outcome.content
                return None
            if mnode.child is not None:
                res = await visit(mnode.child, is_lazy_root=False)
                if res is not None:
                    return res
            for slot in mnode.slots.values():
                res = await visit(slot, is_lazy_root=False)
                if res is not None:
                    return res
            return None

        short_circuit = await visit(matched, is_lazy_root=True)
        return short_circuit, denied_nodes

    async def _load_lazy(self, route_json: str | None, component_id: dict[str, Any] | None) -> AsyncIterator[Any]:
        if not route_json:
            return
        payload = json.loads(route_json)
        node_id: str = payload["node_id"]
        raw_url: str = payload["url"]
        extra: dict[str, Any] = payload.get("extra") or {}
        index = (component_id or {}).get("index", "")
        nav_seq = int(index.rsplit("@", 1)[1]) if "@" in index and index.rsplit("@", 1)[1].isdigit() else 0

        href_token = _CURRENT_HREF.set(raw_url)
        router_token = _CURRENT_ROUTER.set(self)
        try:
            matched_tree = match_url(self.tree, raw_url, extra or None)
            base_ctx = build_navigation_context(
                self.tree,
                raw_url,
                matched_tree,
                source="lazy",
                extra=extra,
                committed_url=None,
            )

            # 1. Global before_navigate hooks (source="lazy").
            nav_outcome = await self._run_before_navigate(base_ctx)
            if nav_outcome is not None:
                result = self._emit_lazy_outcome(nav_outcome)
                yield result
                return

            matched = matched_tree.root.find_node(node_id) if matched_tree is not None else None
            if matched is None or matched.mode != "page" or matched.omitted:
                yield None
                return

            # 2. Ancestor chain + lazy subtree before_node hooks & per-route guards.
            assert matched_tree is not None
            guard_outcome, denied_nodes = await self._evaluate_lazy_guards(base_ctx, matched_tree, matched)
            if guard_outcome is not None:
                result = self._emit_lazy_outcome(guard_outcome)
                yield result
                return
        finally:
            _CURRENT_HREF.reset(href_token)
            _CURRENT_ROUTER.reset(router_token)

        async def _error_handler(node: RouteNode, exc: BaseException, _vars: dict[str, Any]) -> Any:
            return await self._run_on_error(replace(base_ctx, node=node), exc, default_target="node")

        gen = render_lazy(
            self.tree,
            node_id,
            raw_url,
            extra or None,
            nav_seq=nav_seq,
            path_prefix=self._path_prefix(),
            denied_nodes=denied_nodes or None,
            error_handler=_error_handler if self._on_error_hooks else None,
        )
        try:
            while True:
                href_token = _CURRENT_HREF.set(raw_url)
                router_token = _CURRENT_ROUTER.set(self)
                try:
                    item = await anext(gen, _LAZY_DONE)
                except NavigationAbort as abort:
                    result = self._emit_lazy_outcome(abort.outcome)
                    yield result
                    break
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


def _augment_patches_for_nodes(
    root: MatchedNode,
    patches: list[PatchOp],
    target_node_ids: set[str],
) -> list[PatchOp]:
    """Ensure any node in `target_node_ids` present in `root` is covered by at least one patch."""
    covered = {n.node_id for p in patches if p.subtree is not None for n in p.subtree.walk()}
    missing = target_node_ids - covered
    if not missing:
        return patches

    placements: dict[str, tuple[PatchTarget, MatchedNode]] = {}

    def record(node: MatchedNode, target: PatchTarget) -> None:
        placements[node.node_id] = (target, node)
        if node.child is not None:
            record(node.child, PatchTarget.child(node.node_id))
        for slot_name, slot in node.slots.items():
            record(slot, PatchTarget.slot(node.node_id, slot_name))

    record(root, PatchTarget.root())
    extra_patches = [PatchOp(*placements[nid]) for nid in missing if nid in placements]
    return [*patches, *extra_patches] if extra_patches else patches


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
