# Navigation

Every navigation, whatever triggered it, goes through the router's `dcc.Location` (`RootContainer.ids.location`). The router compares the new URL with the previous one and renders only the difference ([Transitions](transitions.md)). Back and forward buttons work the same way.

## Links

Standard Dash and Dash Mantine links change the URL without reloading the page:

```python
from dash import dcc
import dash_mantine_components as dmc

dcc.Link("Orders", href="/orders")
dmc.Anchor("Order 1003", href="/orders/1003")
dmc.NavLink(label="Customers", href="/customers", active="partial")
```

`dmc.NavLink(active="partial" | "exact" | "exact-with-search")` follows the router's location by itself, so a sidebar of NavLinks in a persistent shell needs no callback to highlight the current page.

A plain `html.A(href=...)` reloads the whole page. It still works, but you lose the persistent shell and the partial update.

## Tabs in the URL: `UrlSegment`

`UrlSegment` binds one prop of a component (`value` of `dmc.Tabs` by default) to the URL segment after a base path. It needs no callback:

```python
from dash_router import ChildContainer, RouteConfig, UrlSegment

config = RouteConfig(default_child="summary")


def page(children: ChildContainer, order_id: int, **_):
    tabs = UrlSegment(order_tabs(), children, default="summary")
    return dmc.Card([tabs, dmc.Box(children)])
```

- `children` is the `ChildContainer` of the page. Its `props.base` is the browser path of the parent (`/orders/1003`), and `props.active` is the segment of the active child (`"summary"`, `"timeline"`, ...).
- Choosing a tab pushes `{base}/{value}`, keeping the query string. The `default` tab writes the bare `base`, so `/orders/1003` stands for `summary` (together with `default_child="summary"`).
- Back, forward and links update the tab, because the segment is read from the URL on every change.
- `base=` replaces the container's base, for example in a `loading.py` that is not given the container. `prop=` syncs another prop, `history="replace"` writes without a history entry, `keep_query=False` drops the query string.

The tabs and the content are two different things: the tab bar lives in the parent (`page.py`), and the content box is the child route (`summary/`, `timeline/`, `notes/`). The showcase's order detail (`pages/orders/[order_id]/page.py`) does this, and `pages/edge-cases/tabs-segment/` is a minimal case.

## Modals in the URL: `RouteOverlay`

`RouteOverlay` opens a modal, drawer, or floating window while the URL points beneath a route. The overlay's content is a child route, so a refresh or a shared link reopens it:

```python
from dash_router import ChildContainer, RouteOverlay


def page(children: ChildContainer, order_id: int, **_):
    modal = dmc.Modal(dmc.Box(children), title="Refund", size="lg")
    return dmc.Card([order_summary(), RouteOverlay(modal, children)])
```

- Path mode: `container` is the `ChildContainer` (or `SlotContainer`) of the overlay's child route. Its `props.base` is the parent path, and the overlay is open while the URL has a segment beneath it (`/orders/1003/refund`). `base=` replaces the container's base.
- Closing the overlay (X, backdrop, Escape) navigates to `base`, keeping the query string. `keep_query=False` drops it. `clear=["tab"]` removes other query params on close.
- Query-param mode: set `config = RouteConfig(param="assessment")` on a slot's `page.py` so the slot only matches (and runs its `api.py`, `loading.py`, and `page.py`) while `?assessment=...` is present and non-blank. Pass the `SlotContainer` to `RouteOverlay(modal, assessment)` and it infers `param` automatically (or pass `param="assessment"` explicitly when used without a `SlotContainer`). Closing removes the param (and `clear`). `param=` and `base=` cannot be combined.
- Overlay shell in `RouteConfig`: set `overlay=lambda c: dmc.Drawer(c, ...)` (or a component class like `overlay=ReviewPanel`) on a slot's `RouteConfig` to wrap its `SlotContainer` for the parent, or on a parent route's `RouteConfig` to wrap its `ChildContainer` (`children`). DashRouter wraps the result in `RouteOverlay(shell, container)` automatically (return a `RouteOverlay` directly when you want custom options like `close_duration`, `clear`, or `history`). When `container` is provided and the shell has no `id`, `RouteOverlay` automatically assigns a deterministic `id` (`dash-router-overlay:<container_index>`) so Dash mounts it in its own wrapper and toggling `opened` does not re-render the parent container.
- The overlay opens together with the router's committed navigation response (just like every other route): without `loading.py` it waits until the content is ready; with `loading.py` it opens with the skeleton and streams the content in.
- The initial state comes from the container: the overlay is open when its child route is active. `prop=` names the boolean prop that opens the component (default `"opened"`), and `history="replace"` closes without a history entry.
- `close_duration` (default `250` ms) keeps the outgoing child content on screen while the overlay animates closed, so a modal does not empty out before it fades. The DOM hold reuses the same mechanism as `keep_mounted`. Set `close_duration=0` to swap the content at once.

A `SlotContainer` works the same way: pass it as `container` for an overlay rendered from a parallel slot (`panel_/`).

## Navigate from a callback

### Single-request redirects: `@redirect_callback`

Use `@redirect_callback` when a server callback should compute a URL, render the target route, and update the browser URL in **one request** (no extra client→server roundtrip):

```python
from dash import Input
from dash_router import Redirect, get_current_url, redirect_callback, url_for


@redirect_callback(Input("stepper", "active"), prevent_initial_call=True)
def on_step_change(active: int | None) -> str | None:
    party_id = get_current_url().params.party_id
    if party_id is None or active is None:
        return None
    return url_for(STEP_ROUTES[active], party_id=party_id)
```

- **Without user `Output`s**: return a `str`, `Url`, or `Redirect(url, history="replace")` to navigate, or `None` / `no_update` to stay on the current page (any `set_props(...)` calls are still delivered).
- **With user `Output`s**: return a tuple `(*user_outputs, target)` where the final item is the redirect URL (or `None` / `no_update`):

```python
@redirect_callback(
    Output("profile-email", "error"),
    Input("profile-save", "n_clicks"),
    State("profile-name", "value"),
    State("profile-email", "value"),
    prevent_initial_call=True,
)
async def save_profile(n_clicks, name, email):
    if "@" not in (email or ""):
        return "Enter a valid email address", None
    await save(name, email)
    return None, url_for("settings/saved", name=name or "")
```

- **Streaming callbacks** (`async def` generators): yield `None` / `no_update` while pushing `set_props` progress frames, then yield the target URL to navigate in the final frame.
- `get_current_url()` is bound automatically from the router's committed URL inside `@redirect_callback` (including streaming callbacks), so you do not need `State(RootContainer.ids.location, "href")`.
- Browser history (`pushState` / `replaceState`), `dcc.Location`, `document.title`, `RouteOverlay`, and `LazyContainer` boundaries all update in the same response without firing a second `_navigate` request.

### Imperative `navigate(url)`

```python
from dash import Input, callback

from dash_router import navigate, url_for


@callback(Input("random-order", "n_clicks"), prevent_initial_call=True)
def open_random_order(n_clicks):
    navigate(url_for("orders/[order_id]", order_id=random.choice(order_ids)))
```

`navigate(url)` accepts a string or a `Url`. It works in any callback, with or without an `Output`. It sets the `href` of the router's location, taking a second roundtrip for the router to render the destination. Prefer `@redirect_callback` when you want routing and URL updates in a single request.

From a clientside callback, set the location yourself:

```javascript
window.dash_clientside.set_props("dash-router-location", { href: "/orders/1003/timeline" });
```

## `url_for`: build URLs from node ids

### Path parameters

```python
url_for("orders/[order_id]", order_id=1003)                               # "/orders/1003"
url_for("orders/[order_id]/timeline", order_id=1003)                      # "/orders/1003/timeline"
url_for("customers/(inspector)/accounts/[customer_id]", customer_id=3)    # "/customers/accounts/3"
url_for("docs/[__rest]", rest=["fulfilment", "shipping"])                  # "/docs/fulfilment/shipping"
url_for("orders/[order_id]", OrderRef(order_id=1003))                      # from a Pydantic path model
```

### Query strings (with or without path parameters)

Any query parameter declared on the route (including active `(slot)`s and `default_child`) can be passed as a keyword argument or as a Pydantic query model:

```python
# Scalar, Enum, bool, and collection query parameters
url_for("overview", range=Range.D7)
# "/overview?range=7d"

url_for("orders", status=OrderStatus.OPEN, page=2)
# "/orders?status=open&page=2"

url_for("reports", tags=["eu", "us"], include_archived=True)
# "/reports?tags=eu,us&include_archived=true"

# `None` and empty collections are omitted
url_for("orders", status=OrderStatus.OPEN, q=None, tags=[])
# "/orders?status=open"

# Pydantic query model: fields equal to their defaults are omitted
filters = OrderFilters(status=OrderStatus.DELAYED, page=2)
url_for("orders", filters)
# "/orders?status=delayed&page=2"

# Path parameter + query arguments together
url_for("orders/[order_id]", order_id=1003, status=OrderStatus.OPEN, page=2)
# "/orders/1003?status=open&page=2"

# Path parameter + Pydantic query model + keyword overrides (None clears a field)
url_for("orders/[order_id]", filters, order_id=1003)
# "/orders/1003?status=delayed&page=2"

url_for("orders/[order_id]", filters, order_id=1003, page=1)
# "/orders/1003?status=delayed&page=1"

url_for("orders/[order_id]", filters, order_id=1003, page=None)
# "/orders/1003?status=delayed"

# Use directly in dcc.Link, dmc.Anchor, or navigate()
dcc.Link("Order #1003", href=url_for("orders/[order_id]", filters, order_id=1003))
navigate(url_for("orders", status=OrderStatus.DELAYED, q="berg"))
```

If you also need arbitrary/undeclared query parameters (such as UTM tracking tags), wrap the result with `Url.parse(...)`:

```python
Url.parse(url_for("orders/[order_id]", order_id=1003, status=OrderStatus.OPEN)).set_param("utm_source", "email").to_href()
# "/orders/1003?status=open&utm_source=email"
```

- The first argument is a node id as it appears in `router.tree.nodes` (its folder path under `pages/`).
- Slot segments such as `(inspector)` are skipped, because slots never appear in URLs.
- A missing required path parameter raises `ValueError`. Catch-alls take `rest=` (a list or a single string) and may be empty.
- Query parameters use the same encoding as `UrlParam` (`Enum` -> `.value`, `bool` -> `"true"` / `"false"`, collections -> comma-separated).

### Typed route ids and inputs

When `DashRouter(app, pages_folder=...)` scans a pages folder, it automatically generates PEP 561 partial type stubs at `<project_root>/typings/dash_router-stubs/` (override with `stubs_dir=` or disable with `generate_stubs=False`). `url_for` is overloaded for every route id (`RouteId`) with the route's annotated path parameter types, optional query parameters, and Pydantic models:

```python
url_for("orders/[order_id]", order_id=1003, status=OrderStatus.OPEN)  # OK
url_for("orders/[order_id]", filters, order_id=1003)                  # OK

url_for("nonexistent")                                                # Type error: unknown route id
url_for("orders/[order_id]", order_id="1003")                         # Type error: expected int
url_for("orders/[order_id]", filters)                                 # Type error: missing order_id
url_for("orders", status="open")                                      # Type error: expected OrderStatus
url_for("orders", unknown_param="x")                                  # Type error: undeclared query param
```

Because Pyright, Basedpyright, and Pylance automatically discover `typings/` by default, these mistakes are caught with no extra configuration. Stubs are only rewritten when routes or parameter signatures change, so dev servers with `--reload` update stubs automatically on reload without triggering reload loops (call `router.reload()` for in-process reloads).

## `Url`: read & edit the current URL

`Url` is an immutable URL with helpers that return a new `Url`, plus typed access to the matched route's path parameters (`url.params`) and route id (`url.route_id`):

```python
from dash_router import Url, get_current_url

url = get_current_url()                       # in a callback: the page's URL
url.params.order_id                           # typed path param (e.g. int | None)
url.params["order_id"]                        # mapping access
url.route_id                                  # deepest matched route id, e.g. "orders/[order_id]"
url.set_param("status", "delayed")            # add or replace a parameter (None removes it)
url.update_params(status="open", page=None)   # several at once, None removes
url.remove_param("q")
url.clear_query()
url.to("/orders/1003")                        # same query, other path (re-matches `params` / `route_id`)
Url.parse("/orders?status=open").to_href()    # "/orders?status=open"
str(url)                                      # same as to_href()
```

`url.params` (`RouteParams`) matches `url.pathname` against the active `DashRouter` tree and converts each parameter using the route's declared type annotations (`int`, `Enum`, `list[str]` for catch-all `rest`, etc.). Startup stub generation also writes `typings/dash_router-stubs/server/_route_params.pyi`, giving full autocomplete and type checking for `url.params.<param>`. Known path parameters that are not part of the current route evaluate to `None`, while unknown attribute names raise `AttributeError`.

Lists are written comma separated: `Url(pathname="/orders", search={"status": ["open", "closed"]}).to_href()` is `/orders?status=open,closed`.

### Reading the current URL

`get_current_url()` resolves the current page URL from:
1. The active `DashRouter` / `@redirect_callback` context (works in normal and streaming callbacks alike).
2. The callback request's `Referer` header.
3. The `X-Dash-Pathname` header as a fallback.

Without any page URL it returns `/`, or raises `RuntimeError` with `get_current_url(strict=True)`. In non-redirect streaming callbacks whose SharedWorker fetch sends the worker script as `Referer`, take `State(RootContainer.ids.location, "href")` as an input if you also need the query string.

## Page titles

```python
config = RouteConfig(title="Orders · Northwind Ops")
```

`title` is a string, or a function whose parameters are the route's variables: path variables and query values, converted to their annotated types.

```python
def title(order_id: int) -> str:
    return f"Order #{order_id} · Northwind Ops"


config = RouteConfig(title=title)
```

The title comes with the response of each navigation. The browser sets `document.title` to the title of the deepest node on the main branch (following `children`, not slots) that has one. Nodes without a title inherit their parent's. A function that raises is skipped in the same way. If no node of the new URL has a title, the browser keeps the current one. Pass `update_title=None` to `Dash(...)` to stop Dash from showing "Updating..." during navigations.

## The navigation flow

1. The URL changes: a link, `navigate`, back or forward, typing in the address bar, or a `UrlParam` / `UrlCommit` write.
2. The browser sends one navigation callback with the old and new URL. The server plans the transition, runs the endpoints outside lazy boundaries and returns the patched containers.
3. The response carries the title and every container the transition patches. Lazy boundaries show their `loading.py` skeleton in this response ([Transitions](transitions.md#loading-states-come-from-the-server)). Each boundary then streams its content in on its own.
4. The URL is committed together with the response. A newer navigation replaces the older one, and the older one's streams are dropped ([Superseded navigations](transitions.md#superseded-navigations)).

## History while a navigation is in flight

The browser's history gets the new URL in step 1, before the router has answered. If a second navigation overtakes the first, the first URL would stay in the history as an entry that never rendered.

The history guard prevents that. While a navigation is in flight, that is, while the committed `href` (the URL the router last rendered) differs from the browser's `pathname + search`, every `history.pushState` becomes a `replaceState`. Only URLs the router has committed keep an entry of their own. Links, `UrlSegment` tabs and `UrlParam` writes all go through it, and it needs no configuration.

Clicking Slow, then Fast before Slow lands, therefore leaves `/slow` out of the history: the history ends with the page you came from and Fast. The showcase's `/edge-cases/history-superseded` checks this in the browser with `Page.getNavigationHistory`.
