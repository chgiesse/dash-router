# Hooks, guards, and introspection

`dash_router` is intentionally **auth-agnostic**: it knows nothing about OIDC, sessions, cookies, users, or roles. Instead, it provides four lifecycle hooks, per-route guards, typed outcomes (`Deny` and `Redirect`), and `RouteTree` metadata introspection so any authentication, authorization, feature-flag, or audit layer can plug in cleanly.

## Lifecycle hooks

Register hooks on a `DashRouter` instance either as decorators (`@router.before_navigate`) or direct calls (`router.before_navigate(fn)`). Both sync and `async def` callables are supported.

| Hook | Signature | When it runs |
| --- | --- | --- |
| `router.before_navigate` | `(ctx: NavigationContext) -> HookOutcome` | Once per `_navigate`, `@redirect_callback`, or `_load_lazy` (`ctx.source` is `"navigate" \| "redirect" \| "lazy"`), **after `match_url` and before any `api.py` runs**. |
| `router.before_node` | `(ctx: NavigationContext) -> HookOutcome` | Top-down along the full `RouteTree` ancestor chain and matched subtree (parent before children and slots), **before `fetch_endpoints`**. |
| `router.on_error` | `(ctx: NavigationContext, exc: BaseException) -> HookOutcome` | Whenever `api.py`, `page.py`, `loading.py`, `default.py`, or a guard raises an exception (other than `PreventUpdate`). |
| `router.after_navigate` | `(ctx: NavigationContext) -> None` | After a navigation or SPA redirect completes (ideal for audit logging or telemetry). Does not run when denied or aborted with `PreventUpdate`. |

### Execution order

1. `match_url` resolves the URL (including `default_child` expansion and `is_root=True` hoisting).
2. `before_navigate` hooks run in registration order. The first non-`None` outcome short-circuits the navigation before any endpoint runs.
3. Top-down node evaluation runs for every active node (including `RouteTree` ancestors skipped by `is_root=True`, parent before children and slots):
   - Global `before_node` hooks run in registration order.
   - Per-route `RouteConfig(guard=...)` callables run in declaration order.
   - A `Redirect` or `Deny(..., target="root" | "shell")` short-circuits the entire transition before any `api.py` runs.
   - A `Deny(..., target="node")` prunes that node's entire subtree from `fetch_endpoints` and layout rendering (neither its `api.py` nor any child `api.py` / `page.py` executes), rendering the fallback directly in that node's container while parents and sibling slots render normally.
4. `fetch_endpoints` and layout rendering execute for all remaining non-pruned nodes.
5. `after_navigate` hooks run once rendering completes.

### Lazy-load (`_load_lazy`) enforcement

When a `LazyContainer` streams in via its `MATCH` callback, the router runs:

1. `before_navigate` with `ctx.source == "lazy"`.
2. `before_node` and per-route `guard`s for the **entire `RouteTree` ancestor chain** of `node_id` (crossing `is_root=True`) and the lazy node's matched subtree, **before `fetch_endpoints` runs**.

If a hook or guard returns `Redirect` inside `_load_lazy`, the router triggers navigation via `set_props` (`RootContainer.ids.location` for SPA redirects, or `RootContainer.ids.committed_store` for `external=True`). If it returns `Deny(target="root" | "shell")`, the router updates the target container via `set_props`; `Deny(target="node")` renders directly inside the `LazyContainer`.

## Outcomes

Hooks and per-route guards may return any of the following (or `None` to allow):

### `Deny`

```python
from dash_router import Deny

Deny(content, target="node", title=None)
```

- `target="root"`: replaces `RootContainer` and commits the URL/title.
- `target="shell"`: keeps the root shell (`tree.root_shell_id`) mounted and renders `content` inside its `ChildContainer` (falls back to `"root"` when no root shell exists).
- `target="node"`: replaces only the denied node's own container (`ChildContainer`, `SlotContainer`, or `LazyContainer`; falls back to `"shell"` / `"root"` at top level).

### `Redirect`

```python
from dash_router import Redirect

# In-app SPA redirect (re-runs navigation with a 5-hop cycle guard)
Redirect("/login", history="replace")

# Full browser redirect (calls window.location.replace / window.location.assign)
Redirect("https://idp.example.com/authorize", history="replace", external=True)
```

`Redirect(..., external=True)` also works from `@redirect_callback`.

### Shorthand & silent abort

- Returning a bare Dash `Component` (or `list[Component]`) is normalized to `Deny(comp, target="shell")` in `before_navigate` (falling back to `"root"` without a root shell) and `Deny(comp, target="node")` in `before_node` / per-route `guard` / `on_error`.
- Raising `dash.exceptions.PreventUpdate` aborts the navigation silently without updating `committed_store`.

## `NavigationContext` and metadata inheritance

Every hook receives a frozen `NavigationContext`:

- `url`: `Url` (`.pathname`, `.search`, `.params`, `.route_id`)
- `matched`: `MatchedTree | None`
- `nodes`: `tuple[RouteNode, ...]` — full `RouteTree` ancestor chain from root → leaf (walking `parent_id`, crossing `is_root=True`)
- `active_nodes`: `tuple[RouteNode, ...]` — main chain plus active non-empty slot nodes
- `node`: current `RouteNode` inside `before_node` / per-route `guard` / `on_error` (`None` in `before_navigate` / `after_navigate`)
- `source`: `"navigate" | "redirect" | "lazy"`
- `extra`: `Mapping[str, Any]` (extra `routing_callback_inputs`)
- `committed_url`: `str | None`

### `ctx.meta(key, default=None, *, inherit="nearest")`

Walks the `RouteTree` ancestor chain (`parent_id`, crossing `is_root=True`):

- `inherit="nearest"` (default): returns the closest explicitly defined value from leaf → root. A child overrides its parent (for example `meta={"roles": []}` explicitly opens a child route under a restricted parent).
- `inherit="all"`: returns all defined values from root → leaf as a `list` (for additive policies).

```python
from dash_router import DashRouter, Deny, NavigationContext

router = DashRouter(app, pages_folder="pages")


@router.before_navigate
async def enforce_roles(ctx: NavigationContext):
    required = ctx.meta("roles", inherit="nearest")
    if required and not current_user_has_any(required):
        return Deny(access_denied_view(), target="root")
    return None
```

## Per-route guards

Declare one or more guards directly on `RouteConfig(guard=...)` in a route's `page.py`:

```python
# pages/reports/_party_id_/page.py
from dash import html
from dash_router import Deny, NavigationContext, RouteConfig


async def require_party_access(ctx: NavigationContext, party_id: str):
    if not await can_view_party(party_id):
        return Deny(html.Div(f"No access to {party_id}"), target="node")
    return None


config = RouteConfig(guard=require_party_access, meta={"roles": ["Risk"]})
```

- Guards can be sync or `async def`, and accept any combination of `ctx: NavigationContext` and typed path/query parameters.
- `NavigationContext` (and parameter name `ctx` on guard functions) is treated as injected — it never leaks into `node.query.names` or generated `url_for` stubs.
- Pass a sequence (`RouteConfig(guard=[guard_a, guard_b])`) to run multiple guards in order.

## Error handling (`on_error`)

`on_error` hooks run before `error.py` / `default_error_layout`:

```python
@router.on_error
async def handle_permission_error(ctx: NavigationContext, exc: BaseException):
    if isinstance(exc, PermissionError):
        return Deny(access_denied_view(), target="root")
    return None  # fall through to the next on_error hook or error.py
```

Returning `None` falls through to the next registered `on_error` hook, and finally to `node.error_layout` / `default_error_layout`.

## Public introspection

External middleware (HTTP `before_request` guards, WebSocket hooks, telemetry) can query the router directly instead of duplicating route matching:

- `router.callback_ids -> frozenset[str]`: read-only set of the router's bound server callback IDs (`_navigate` and `_load_lazy`).
- `router.is_router_callback(callback_id: str) -> bool`: check whether an incoming `/_dash-update-component` request belongs to the router.
- `router.resolve_meta(url: str, key: str | None = None, *, inherit="nearest" | "all") -> Any`: resolves route metadata for any URL using `self.match(url)` + `tree.ancestors(...)` (single source of truth across HTTP, WebSocket, and router hooks).
- `router.tree.ancestors(node_id: str) -> tuple[RouteNode, ...]`: returns the full ancestor chain from root → `node_id` via `parent_id`, crossing `is_root=True`.

## Testing hooks and guards

Use `RouteTester(router).navigate(...)` (or `TransitionResult.render(run_hooks=True)`) to verify hooks and per-route guards without starting a server:

```python
tester = RouteTester(router)

result = await tester.navigate(None, "/admin/logs")
assert isinstance(result.outcome, Deny)
assert result.outcome.target == "root"

# Inspect node-level pruning on parallel slots
slot_result = await tester.navigate(None, "/dashboard")
assert "dashboard/(admin_panel)" in slot_result.denied_nodes
```

## Performance profile

Measured on a 38-node production route tree with `is_root=True`, `default_child`, 4 parallel slots, query params, and RBAC lifecycle hooks (zero-IO endpoints):

| Operation | Median (p50) | p95 |
| --- | ---: | ---: |
| `match_url` (static route) | 7.2 µs | 7.5 µs |
| `match_url` (deep `is_root` + 4 slots + query) | 31.1 µs | 33.2 µs |
| `resolve_meta` (deep `is_root`) | 33.6 µs | 36.0 µs |
| `tree.ancestors` (5-level chain) | 0.6 µs | 0.6 µs |
| `before_navigate` hook | 1.5 µs | 1.6 µs |
| `before_node` + guards (6 active nodes + skipped ancestors) | 62.4 µs | 66.5 µs |
| `_execute_navigation` total — warm leaf swap | 0.31 ms | 0.40 ms |
| `_execute_navigation` total — cold deep 6-node mount | 0.59 ms | 0.69 ms |
| `_execute_navigation` total — `before_navigate` `Deny` short-circuit | 0.11 ms | 0.12 ms |
| Full Quart + Dash HTTP `/_dash-update-component` (warm leaf swap) | 0.85 ms | 1.12 ms |
| Full Quart + Dash HTTP `/_dash-update-component` (cold deep mount) | 1.26 ms | 1.68 ms |
| Full Quart + Dash HTTP `/_dash-update-component` (`_load_lazy` stream) | 0.88 ms | 1.04 ms |
