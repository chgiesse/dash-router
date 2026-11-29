# Transitions and streaming

This page explains what happens between a URL change and the updated page. You do not need it to use the router, but it explains why a part of the page re-renders or keeps its content.

## Planning: diffing two matched trees

For every navigation the router matches **both** the old and the new URL, then walks the two matched trees from the top:

- Two nodes are the same when they have the same node id, the same render mode (`page`, `default`, or `empty`), the same path variables and the same subscribed query values. The router keeps the node and compares its `children` and slots next.
- When they differ, the container that holds the node gets the new node and **everything inside it**. The router does not look further down.
- A slot that no longer matches the URL is patched too. It shows its `default.py`, or nothing (`empty`). Nothing keeps its old content.

The result is a list of container patches. Some examples from the showcase:

| Transition | Patched container | Rendered nodes |
| --- | --- | --- |
| `/overview` -> `/orders` | `children` of `/` | `orders`, `orders/[order_id]`, `orders/(listing)` |
| `/overview` -> `/overview?range=7d` | slot `revenue` of `overview` | `overview/(revenue)` |
| `/orders` -> `/orders/1003` | `children` of `orders` | `orders/[order_id]` (header + tabs, at once), `orders/[order_id]/summary` (behind `summary/loading.py`) |
| `/orders/1003` -> `/orders/1003/timeline` | `children` of `orders/[order_id]` | `orders/[order_id]/timeline` |
| `/orders?status=delayed` -> `/orders/1003?status=delayed` | `children` of `orders` | `orders/[order_id]`, `orders/[order_id]/summary` |
| `/orders/1003` -> `/orders/1003?status=open` | slot `listing` of `orders` | `orders/(listing)` |
| `/customers/accounts/3` -> `/customers/insights` | `children` and slot `inspector` of `customers`, slot `pinned` of `customers` | `customers/insights`, `customers/(inspector)` (`default`); `customers/(pinned)` is `empty` |
| `/overview` -> `/status` (static) | the whole page | `status` |
| fresh page load | the whole page | every matched node |

`router.plan(old_url, new_url)` returns this plan. `RouteTester` shows it in tests ([Testing routes](testing.md)).

## Two responses per navigation

A navigation has two parts:

1. **The navigation response.** One plain callback plans the transition, runs every endpoint outside a lazy boundary, and returns the patched containers together with the committed URL store (`url`, `seq`, `extra` and the page `title`). Dash applies them together.
2. **Lazy boundaries.** A `loading.py` boundary and a generator layout (a layout that uses `yield` or is an `async def` generator) are not rendered in the response. The response contains a `LazyContainer` in their place, holding the `loading.py` skeleton (or nothing, when there is no `loading.py`). Each `LazyContainer` then runs its own streaming callback. That callback runs the boundary's endpoint, its layout and everything below it down to the next boundary, and sends the result when it is ready.

A generator layout streams several frames: each `yield` sends an update, and a bare `yield` sends a flush without replacing what is already on screen. The browser runs the initial calls of newly mounted callbacks that have an `Output` (matching stock Dash; see [Layouts](layouts.md#callbacks-inside-routes)).

A navigation with two boundaries therefore looks like this:

- The click sends the navigation. The response arrives with the new page and the skeletons.
- Each boundary's stream starts when its `LazyContainer` mounts and replaces its skeleton when it finishes. The streams run independently, in the order they finish.

Streaming `LazyContainer`s require a patched `dash-renderer` with streamed `Output` initial-call execution and stream cancellation. Plain navigation, without boundaries, works on stock Dash.

## Loading states come from the server

The browser does not route. Every change of the router's location, including one that only touches a slot, goes to the server, and the server decides what renders. The browser has no copy of the route tree and no skeletons of its own.

A loading state therefore appears after one roundtrip: the skeleton of a lazy boundary is part of the navigation response. On the server, every `loading.py` boundary renders a `LazyContainer` with its skeleton first, even when its data is already cached. A node that has no `loading.py` and is not a generator shows nothing new until its endpoint is done, because it is part of the response ([Without `loading.py`](data-loading.md#loadingpy-skeletons-and-lazy-boundaries)).

The server also decides the rules that need the full route, such as typed query defaults, the `default.py` of an unmatched slot and skeletons that take arguments.

### Initial skeleton vs. holding previous content (`keep_mounted`)

By default (`keep_mounted=False`), a `ChildContainer` or `SlotContainer` shows the incoming `LazyContainer` (`loading.py`) skeleton immediately without cloning the previous DOM.

Set `keep_mounted=True` on a node's `RouteConfig` when reloading a slot or child should keep the previous rendered DOM on screen while the new data loads (for example paginating or filtering a table slot without flashing its skeleton):

```python
# pages/reports/(table)/page.py — configures this slot's SlotContainer
config = RouteConfig(keep_mounted=True)

# Or on a parent route's page.py — configures its ChildContainer
config = RouteConfig(default_child="summary", keep_mounted=True)

# Or on RootContainer for top-level / is_root routes
app.layout = html.Div([RootContainer(keep_mounted=True)])
```

When `keep_mounted=True` is set on a container:

- **Empty or newly mounted container (first load, or navigating back into a freshly mounted route):** there is nothing previous to hold, so the `loading.py` skeleton appears immediately until `LazyContainer` finishes loading the real content.
- **Container that already has content:** the container holds a snapshot of the previous DOM on top (dimming it to `0.55` after `400ms` if the load takes a while) and hides the incoming `LazyContainer` (`visibility: hidden`) underneath. When `LazyContainer` resolves, it emits `dash-router:lazy-ready`, the container removes the held snapshot and reveals the new content directly (handing off smoothly to any enclosing `Transition` or `Morph`).
- **Replacing a still-pending skeleton:** if the previous child was itself an unresolved `LazyContainer`, the container does not hold it and shows the next skeleton right away.

## Superseded navigations

If you navigate again while a page is still loading, the newer navigation wins:

- Only the newest navigation response is applied. An outdated response is discarded by Dash, and the committed store is written together with the containers, so a slow earlier navigation cannot overwrite a newer one.
- A `LazyContainer` that a newer navigation replaces or unmounts is dropped. Its stream results and frames are ignored, and the patched `dash-renderer` aborts its stream. That closes the generator on the server, on whichever worker or pod runs it, with no shared storage between pods.
- A `LazyContainer` that the newer navigation does not touch stays mounted and keeps streaming. Its boundary is not re-rendered, and a generator that is not patched is not restarted.

Example: on `/overview`, the Activity slot takes 3.5 s and the live feed streams for about 9 s. Switching to `/overview?range=7d` after 0.5 s re-renders only Revenue, because Activity and the live feed do not subscribe to `range`. Both keep loading in place. If the switch had changed their container or their subscriptions, they would be replaced and their streams aborted.

## Debugging

- Each card in the showcase shows a `rendered HH:MM:SS.mmm` badge. If the badge did not change after a navigation, that node was not re-rendered.
- `router.plan(old, new).segments` lists the nodes a transition renders, and `.targets` lists the patched containers. Nodes in `empty` mode are patched but not listed in `segments`.

## View transitions (`Transition`)

Wrap any `RootContainer`, `ChildContainer`, `SlotContainer`, or layout subtree in `Transition` to animate content swaps on the compositor (`transform` and `opacity` only):

```python
from dash_router import ChildContainer, SlotContainer, Transition

def page(children: ChildContainer, table: SlotContainer, summary: SlotContainer, **_):
    return dmc.Grid([
        Transition(table, type="fade", duration=180),
        Transition(summary, type="fade-up", duration=200),
        Transition(children, type="slide-left", mode="enter"),
    ])
```

- **Scoped to what you wrap:** `Transition` animates the route container(s) directly inside it (plus their direct `LazyContainer` resolution), without leaking into deeper nested sub-routes.
- **Presets (`type`):** `"fade"` (default), `"fade-up"`, `"fade-down"`, `"slide-left"`, `"slide-right"`, `"scale"`, or `"none"`.
- **Modes (`mode`):** `"cross-fade"` (default) clones the outgoing DOM into an overlay and animates outgoing and incoming together; `"enter"` skips cloning and only animates the incoming view (lightweight for large tables or pages).
- **Works with `keep_mounted=True`:** when a `keep_mounted=True` container finishes holding its previous DOM, it hands its held overlay straight to `Transition` for a single cross-fade into the resolved content.
- **Reduced motion:** transitions are skipped automatically when `prefers-reduced-motion: reduce` is enabled or `disabled=True`.

## Shared-element morphs (`Morph` and `morph`)

Wrap any `RootContainer`, `ChildContainer`, `SlotContainer`, or layout containing multiple parallel slots in `Morph` so matching elements (`data-morph`) fly smoothly from their old position and style to their new one — without the View Transitions API.

### Choosing what morphs

Morphs are **opt-in via `Morph`**. Containers outside a `Morph` wrapper never measure or clone anything, so they add no work and no memory. Wrap only the container (or group of sibling slots/children) whose swap should morph:

```python
from dash_router import ChildContainer, Morph, RootContainer, SlotContainer, Transition

# Top-level page container (also hosts `is_root=True` routes):
app.layout = html.Div([Morph(RootContainer())])

# Or wrap a route's children and/or parallel slots in page.py:
def page(children: ChildContainer, table: SlotContainer, summary: SlotContainer, **_):
    return Morph(dmc.Grid([table, summary, children]))

# Compose freely with `Transition` in either order:
app.layout = html.Div([Morph(Transition(RootContainer(), type="fade"))])
```

`Morph` is scoped to the container(s) directly inside it (so wrapping `RootContainer()` morphs top-level / `is_root=True` route changes without triggering on nested slot pagination). When multiple containers inside the same `Morph` update in one navigation (for example across parallel slots), `Morph` batches them into a single capture and flight.

`ChildContainer`, `SlotContainer`, and `LazyContainer` remain lightweight Dash React components:
- `ChildContainer` and `SlotContainer` patch in place on navigation, optionally holding previous DOM during lazy reloads when `RouteConfig(keep_mounted=True)` is set, and automatically integrate with any enclosing `Morph` or `Transition`.
- `LazyContainer` notifies its enclosing container when its `loading.py` skeleton resolves and flushes any pending morphs.

### Tagging elements in Python

Pass `**morph(...)` or a scoped `morph.group()` into any Dash or Mantine component:

```python
from dash_router import morph

# One-off shared element across two routes:
dmc.Badge("Report", **morph("report-mode", party_id))
```

When a component is shared across routes (for example a row item in a list and the header on its detail page), create a group once with `morph.group()`:

```python
from dash_router import morph

# Automatically prefixes keys using the caller's module and line number:
step_morph = morph.group()

# In the list row (with an alias for loading.py) and on the detail page (row=None):
dmc.StepperStep(
    ...,
    **step_morph(
        party_id,
        name,
        child=".mantine-Stepper-stepIcon",
        alias=(row, name) if row is not None else None,
    ),
)

# In loading.py, when the skeleton only knows the row index:
dmc.StepperStep(
    ...,
    **step_morph.alias(row, name, child=".mantine-Stepper-stepIcon"),
)
```

If two separate modules do not share the same `MorphGroup` instance, pass an explicit name: `morph.group("risk-step")`.

| Parameter / method | Meaning |
| --- | --- |
| `morph(*parts, child=None, alias=None)` | Returns `{"data-morph": ..., ...}` for a one-off shared element. |
| `morph.group(prefix=None)` | Returns a `MorphGroup`. Omit `prefix` to derive one automatically from the caller's module and line number. |
| `group(*parts, child=None, alias=None)` | Tags a real element (`data-morph`), optional inner selector (`data-morph-child`), and optional skeleton stand-in (`data-morph-alias`). |
| `group.alias(*parts, child=None)` | Tags a `loading.py` skeleton stand-in matching the `alias=` passed on the real element. |

### How `loading.py` stand-ins work

1. Leaving a list row remembers the element's `alias` key and visual style.
2. Navigating back renders `loading.py` immediately, so the flying ghost lands on the matching `group.alias(...)` skeleton element right away and stays parked there.
3. Once the real rows finish streaming in, the parked ghost cross-fades out (`120ms`) over the real element underneath.

### Motion path

The motion is deliberately quiet, so it suits data-heavy business apps: flights take `220–340ms` (longer trips slightly longer), use the standard easing `cubic-bezier(0.4, 0, 0.2, 1)`, and grouped elements are staggered by only `10ms`. Ghosts follow a slight arc (a quadratic Bézier bowing sideways by 8% of the distance, capped at `32px`) rather than a mechanical straight line. The bow flips with the direction of travel, so navigating back retraces the same arc, and very short moves stay straight.

### Coordinating surrounding CSS

While a morph is in flight, the router sets `data-morphing="true"` on `<html>` (and skips morphs automatically when `prefers-reduced-motion: reduce` is enabled). You can animate non-morphed elements alongside the flight:

```css
[data-morphing="true"] .detail-body {
  animation: detail-rise 220ms cubic-bezier(0.4, 0, 0.2, 1) both;
}
```

> **Rule of thumb:**
> - Each `data-morph` key must appear **once** in the visible view. Duplicate keys are ignored so an element never flies to the wrong copy.
> - **Tag small elements, not large layouts:** `morph` clones the measured element (`el.cloneNode(true)`) into a GPU-composited layer. Always target small leaf elements (icons, badges, avatars, titles) — use `child=` when the outer component is larger (such as `child=".mantine-Stepper-stepIcon"`). Avoid placing `data-morph` on entire tables, grids, or chart containers.
> - **Large `children` layouts:** `ChildContainer` and `SlotContainer` never clone outgoing DOM unless `RouteConfig(keep_mounted=True)` is set or they are wrapped in `Transition(mode="cross-fade")`. Containers outside `Morph` never capture morph elements. Alias caches are bounded (`100` entries) and offscreen elements are skipped.
> - **Measuring memory:** element handles held by automation tools (Playwright `locator(...)`, DevTools `$0`) keep detached DOM alive and look like a leak. Measure with DOM-only clicks (`page.evaluate(() => el.click())`) and a forced GC (`HeapProfiler.collectGarbage`) before reading `Memory.getDOMCounters`.
