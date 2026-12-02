# API reference

Everything below is importable from `dash_router` (the list is `dash_router.__all__`). The router needs an async backend: Quart or FastAPI.

## `DashRouter`

```python
DashRouter(
    app: Dash | None = None,
    pages_folder: str | Path = "pages",
    *,
    tree: RouteTree | None = None,
    not_found_layout: ErrorLayout | ComponentTree | None = None,
    ignore_empty_folders: bool = False,
    generate_stubs: bool | None = None,
    stubs_dir: Path | None = None,
)
```

| Parameter | Meaning |
| --- | --- |
| `app` | The Dash app. The router registers its callbacks on it and sets `app.router`. Without an app you get a router for planning and tests only. |
| `pages_folder` | The pages folder. A relative path is tried as given, then from the app's `pages_folder` setting, then next to the app's module. |
| `tree` | Use a prebuilt `RouteTree` instead of scanning a folder. |
| `not_found_layout` | Component or function rendered for unknown URLs. |
| `ignore_empty_folders` | `True`: folders without `page.py` do not add a URL segment ([details](routing.md#static-prefixes-accountscustomer_id)). |
| `generate_stubs`, `stubs_dir` | Write typed `url_for` stubs under `typings/dash_router-stubs/`. Defaults to `True` for folder-loaded routers and `False` for `from_spec` ([details](navigation.md#typed-route-ids-and-inputs)). |

If the app defines `on_error`, it is used as the error layout of nodes without an `error.py`.

Each navigation is one plain callback. Its `loading.py` boundaries and generator layouts load through streaming callbacks of their own ([Transitions](transitions.md#two-responses-per-navigation)).

| Method or attribute | Meaning |
| --- | --- |
| `DashRouter.from_spec(spec, app=None, not_found_layout=None, *, generate_stubs=None, stubs_dir=None)` | Build from an inline spec ([details](testing.md#inline-route-specs)). |
| `reload()` | Re-scan `pages_folder` and refresh route metadata and `url_for` stubs. |
| `tree` | The `RouteTree`. `tree.nodes` maps node ids to `RouteNode`. |
| `match(url, extra_inputs=None)` | The `MatchedTree` for a URL, or `None` if not found. |
| `plan(old_url, new_url, extra_inputs=None, prev_extra_inputs=None)` | The `TransitionPlan` of a navigation. |
| `before_navigate(fn)` | Register a lifecycle hook (decorator or direct call) run once per navigation, redirect, or lazy load after `match_url` and before any `api.py` runs. Return `Deny(...)`, `Redirect(...)`, a bare component (`Deny(..., target="shell")`), or `None`. |
| `before_node(fn)` | Register a lifecycle hook evaluated top-down along the `RouteTree` ancestor chain and matched subtree before `fetch_endpoints`. |
| `on_error(fn)` | Register an error hook `(ctx, exc) -> Deny \| Redirect \| Component \| None` called when `api.py`, `page.py`, `loading.py`, `default.py`, or a guard raises (other than `PreventUpdate`). |
| `after_navigate(fn)` | Register a hook `(ctx) -> None` called after a navigation or redirect completes. |
| `callback_ids` | Read-only `frozenset[str]` of the router's bound server callback IDs (`_navigate`, `_load_lazy`). |
| `is_router_callback(callback_id)` | Return `True` if `callback_id` is one of the router's bound server callbacks. |
| `resolve_meta(url, key=None, *, inherit="nearest")` | Resolve `RouteConfig.meta` for `url` using `match(url)` + `tree.ancestors(...)` (expands `default_child` and crosses `is_root=True`). |

## `RouteConfig`

Define `config = RouteConfig(...)` in a `page.py`. Every field is stored on the node as `node.config.<field>`.

| Field | Type | Meaning |
| --- | --- | --- |
| `default_child` | `str \| None` | Child folder rendered when the URL stops at this node ([details](routing.md#when-the-url-stops-at-a-parent)). |
| `is_static` | `bool` | Render without the shell ([details](routing.md#standalone-pages-is_statictrue)). |
| `is_root` | `bool` | Break out of intermediate ancestor shells and render directly under the root shell (or root). |
| `keep_mounted` | `bool` | Hold previous rendered DOM on screen while a lazy `loading.py` child (or this slot, when set on a slot's `page.py`) reloads instead of flashing its skeleton ([details](transitions.md#initial-skeleton-vs-holding-previous-content-keep_mounted)). Default `False`. |
| `guard` | `RouteGuard \| Sequence[RouteGuard] \| None` | Per-route guard(s) evaluated top-down before `api.py` and `page.py` (including in `_load_lazy`). Accepts `ctx: NavigationContext` and typed path/query params (sync or async); `ctx` never leaks into `url_for` stubs. |
| `title` | `str \| Callable \| None` | Document title, a string or a function of the route variables ([details](navigation.md#page-titles)). |
| `default` | layout | Inline `default.py`. |
| `loading` | layout | Inline `loading.py`. |
| `error` | error layout | Inline `error.py`. |
| `description`, `name`, `order`, `image`, `image_url`, `redirect_from`, `meta` | | Stored on the node for your own use. The router does not act on them. |

## Naming

Each route file defines a function or component named after the file. `layout` is still accepted in every file as a fallback:

| File | Name | Fallback |
| --- | --- | --- |
| `page.py` | `page` | `layout` |
| `loading.py` | `loading` | `layout` |
| `error.py` | `error` (receives the exception as its first argument) | `layout` |
| `default.py` | `default` | `layout` |
| `api.py` | `endpoint` | — |

Defining both the role name and `layout` in the same file raises `RouteConfigConflictError`. `RouteTree.from_spec` keys (`layout`, `default`, `loading`, `error`, `endpoint`) are unchanged.

## Route files

| File | Must define | Called with |
| --- | --- | --- |
| `page.py` | `page` or `layout` (component or function), optional `config` | containers, `data`, path variables, query values |
| `api.py` | `endpoint` (function or async function) | path variables, query values |
| `loading.py` | `loading` or `layout` | path variables, query values |
| `error.py` | `error` or `layout` | the exception (first positional argument), path variables, query values |
| `default.py` | `default` or `layout` | path variables, query values |
| `callbacks.py`, `callback.py` | anything | imported at startup |

## Containers

`ChildContainer`, `SlotContainer`, and `LazyContainer` are Dash React components bundled in `dash_router` that stay mounted across navigations, optionally hold previous content during lazy reloads (`keep_mounted=True`), and coordinate with enclosing `Morph` and `Transition` wrappers.

| Class | Passed to layouts as | Notes |
| --- | --- | --- |
| `RootContainer(initial_children=None, *, keep_mounted=False)` | — | Put once in `app.layout`. Wrap with `Morph(...)` or `Transition(...)` to animate top-level and `is_root=True` route swaps. `RootContainer.ids` holds `location`, `container`, `wrapper`, `committed_store`, and `nav_store`. |
| `ChildContainer(layout=None, parent_id="/", active=None, base=None, *, keep_mounted=False)` | `children` | `.props.active` is the active child's URL segment. `.props.base` is the browser path of the parent, for example `/orders/1003`. `keep_mounted=True` (from `RouteConfig(keep_mounted=True)` on the parent) holds previous child DOM during lazy loads. Id: `ChildContainer.ids.container(parent_node_id)`. |
| `SlotContainer(layout=None, parent_id="/", slot_name="", active=None, base=None, *, keep_mounted=False)` | the slot's name | `.props.active` is the slot's active child segment (route-branching slots) or the slot name (passive slots), `None` when the slot is in default mode. `.props.base` is the browser path of the parent. `keep_mounted=True` (from `RouteConfig(keep_mounted=True)` on the slot's `page.py`) holds previous slot DOM while a lazy reload resolves. Id: `SlotContainer.ids.container(parent_node_id, slot_name)`. |
| `LazyContainer(layout=None, lazy_key="", *, route=None)` | — | Holds a deferred subtree (a `loading.py` boundary or a generator layout) during navigation, signals `dash-router:lazy-ready` when resolved, and flushes pending morphs. `layout` is its skeleton (or `None`). `route` is the `data-route` payload `{node_id, url, extra?}` that its stream loads. The router creates these. |

## Components

Dash components for navigation, URL state, transitions, and shared-element morphs. They run in the browser, without callbacks ([Navigation](navigation.md#links), [Query parameters](query-params.md#urlparam-and-urlcommit), [Transitions](transitions.md)).

| Component | Signature | Meaning |
| --- | --- | --- |
| `UrlSegment` | `UrlSegment(component, container=None, *, base=None, prop="value", default=None, history="push", keep_query=True)` | Syncs one prop of `component` (`value` of a tab bar) with the URL path segment after `base`. `container` is the layout's `ChildContainer`: its `props.base` and `props.active` are used unless `base=` is given. Choosing a value pushes `{base}/{value}`, the `default` value writes `base`. Back and forward update the prop ([details](navigation.md#tabs-in-the-url-urlsegment)). |
| `RouteOverlay` | `RouteOverlay(component, container=None, *, base=None, param=None, prop="opened", clear=None, history="push", keep_query=True, close_duration=250)` | Opens a modal, drawer, or floating window (`component`'s `prop`) while the URL has a segment beneath `base` (path mode, `container` supplies `base`), or while the query param `param` is set. Closing navigates back to `base` (keeping the query unless `keep_query=False`), or removes `param` and `clear`. The outgoing content stays on screen for `close_duration` ms ([details](navigation.md#modals-in-the-url-routeoverlay)). |
| `UrlParam` | `UrlParam(component, param, *, clear=None, prop="value", format="auto", default=..., history="push", debounce=0, two_way=False, group=None, commit_on=None, set_params=None)` | Syncs one prop of `component` with the query parameter `param`. |
| `UrlCommit` | `UrlCommit(component, group=None, *, prop="n_clicks", clear=None, set_params=None, history="push")` | Writes the values of a `group` of `UrlParam`s (or fixed `set_params`) when its child's `prop` changes. |
| `Transition` | `Transition(children, *, type="fade", duration=180, easing="ease-out", mode="cross-fade", disabled=False)` | Animates updates to wrapped `RootContainer`, `ChildContainer`, `SlotContainer`, or Dash subtrees (`fade`, `fade-up`, `fade-down`, `slide-left`, `slide-right`, `scale`, `none`; [details](transitions.md#view-transitions-transition)). |
| `Morph` | `Morph(children, *, disabled=False, duration=None, easing=None, stagger=None)` | Runs shared-element morphs (`data-morph`) across updates to wrapped `RootContainer`, `ChildContainer`, `SlotContainer`, or sibling containers ([details](transitions.md#shared-element-morphs-morph-and-morph)). |

## Shared-element morph helpers

| Name | Signature | Meaning |
| --- | --- | --- |
| `morph` | `morph(*parts, child=None, alias=None)` | Returns `data-morph*` props to unpack onto a component for a one-off shared-element morph ([details](transitions.md#shared-element-morphs-morph-and-morph)). |
| `morph.group` | `morph.group(prefix=None) -> MorphGroup` | Creates a scoped `MorphGroup` (derives a deterministic prefix automatically when `prefix` is omitted). |
| `MorphGroup` | `group(*parts, child=None, alias=None)` / `group.alias(*parts, child=None)` | Builds non-colliding `data-morph` / `data-morph-alias` props for real components and `loading.py` skeletons. |

## Navigation

| Name | Signature | Meaning |
| --- | --- | --- |
| `redirect_callback` | `@redirect_callback(*deps, **kwargs)` | Register a server callback whose returned URL (`str \| Url \| Redirect`) routes and updates the browser URL in a single request ([details](navigation.md#single-request-redirects-redirect_callback)). |
| `Redirect` | `Redirect(url: str \| Url, history: "push" \| "replace" = "push", external: bool = False)` | Return from `@redirect_callback` or a router hook/guard. `external=True` performs a full browser redirect (`window.location.replace` / `assign`). |
| `Deny` | `Deny(content: ComponentTree, *, target: "node" \| "shell" \| "root" = "node", title: str \| None = None)` | Return from a router hook or per-route guard to deny rendering. `"node"` prunes only the denied node's subtree; `"shell"` renders inside the root shell's `ChildContainer` (falling back to `"root"`); `"root"` replaces `RootContainer`. |
| `NavigationContext` | frozen dataclass | Passed to `before_navigate`, `before_node`, `on_error`, `after_navigate`, and per-route `guard`s. Exposes `url`, `matched`, `nodes`, `active_nodes`, `node`, `source` (`"navigate" \| "redirect" \| "lazy"`), `extra`, `committed_url`, and `meta(key, default=None, *, inherit="nearest" \| "all")`. |
| `navigate` | `navigate(url: str \| Url) -> None` | Navigate from any server callback via a second roundtrip ([details](navigation.md#imperative-navigateurl)). |
| `url_for` | `url_for(route_id, params_or_model=None, **params) -> str` | Build a path (and query string) from a node id, path params, and declared query params/models. |
| `get_current_url` | `get_current_url(strict=False) -> Url` | The URL of the page that sent the current callback request ([details](navigation.md#reading-the-current-url)). |
| `Url` | `Url(pathname="/", search={})` | Immutable URL with `.params` (`RouteParams`), `.route_id`, `Url.parse(href)`, `to(pathname)`, `set_param`, `remove_param`, `update_params`, `clear_query`, `to_href()`. |
| `RouteParams` | `Mapping[str, Any]` | Matched route path parameters on `Url.params` with both typed attribute access (`url.params.order_id`) and mapping access. |

## Testing

| Name | Meaning |
| --- | --- |
| `RouteTester(target)` | Test harness for a `DashRouter` or a `RouteTree`. `RouteTester.from_folder(path, ignore_empty_folders=False)`, `RouteTester.from_spec(spec)` ([details](testing.md)). |
| `tester.transition(old, new, *, extra_inputs=None, prev_extra_inputs=None)` | Returns a `TransitionResult`. |
| `await tester.navigate(old, new, *, extra_inputs=None, prev_extra_inputs=None, source="navigate")` | Evaluates hooks and per-route guards and returns a `NavigationResult`. |
| `tester.assert_routes(old, new, expected, *, ordered=False, extra_inputs=None, prev_extra_inputs=None, expected_modes=None, expected_vars=None)` | Asserts the rendered nodes and returns a `TransitionResult`. |
| `assert_transition(target, old, new, expected, **checks)` | `RouteTester(target).assert_routes(old, new, expected, **checks)`. `target` is a `DashRouter`, `RouteTree` or `RouteTester`. |
| `TransitionResult` | `tree`, `plan`, `matched`, `segments`, `targets`, `modes`, `vars`, `vars_for(node_id)`, `await render(run_hooks=False)`. |
| `NavigationResult` | `url`, `plan`, `context`, `outcome`, `denied_nodes`, `updates`. |

## Planning types

| Name | Meaning |
| --- | --- |
| `RouteTree` | The node tree. `RouteTree.from_folder(pages_folder, ignore_empty_folders=False)`, `RouteTree.from_spec(spec)`, `.nodes`, `.ancestors(node_id)`. |
| `RouteNode` | One node: `node_id`, `kind` (`"root"`, `"route"`, `"param"`, `"catch_all"`, `"slot"`), `config` (a `RouteConfig`), `layout`, `default_layout`, `loading_layout`, `error_layout`, `endpoint`, `children`, `slots`, and `query` (the query parameters it subscribes to). |
| `MatchedTree`, `MatchedNode` | A URL matched against the tree. `MatchedTree` has `pathname`, `query_params`, `root`, `is_static`. `MatchedNode` has `node_id`, `kind`, `mode` (`"page"`, `"default"` or `"empty"`; `"empty"` is an unmatched slot without `default.py`), `active_segment`, `path_vars`, `subscribed_query`, `all_query`, `child`, `slots`, `omitted`, and `variables`, `walk()`, `find_node(node_id)`. |
| `TransitionPlan` | `old_url`, `new_url`, `old_tree`, `new_tree`, `patches`, and `matched`, `targets`, `segments`, `modes`, `node_vars`. `segments` leaves out `empty` nodes. |
| `PatchOp`, `PatchTarget` | One container patch (`subtree` is `None` when the container is cleared) and its target (`container_id`). |

## Errors

All of them are raised when the router builds the tree, so a broken route fails at startup instead of at the first visit. They live in `dash_router.server.errors` and are also exported from `dash_router`.

| Exception | Raised when |
| --- | --- |
| `RouteModuleImportError` | A route file fails to import. The message names the file. |
| `RouteLayoutMissingError` | A route file (`page.py`, `loading.py`, `error.py`, `default.py`) defines neither its role name nor `layout`. |
| `RouteConfigConflictError` | A layout is defined both in `RouteConfig` and as a file, or a route file defines both its role name and `layout`. |
| `RouteTreeValidationError` | `default_child` names a missing child, a static route has children or slots, or a catch-all has child routes. |
