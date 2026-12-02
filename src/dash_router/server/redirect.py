from __future__ import annotations

import functools
import inspect
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

from dash import ALL, Output, State, callback, callback_context, get_app, no_update
from dash._callback import NoUpdate
from dash.dependencies import handle_callback_args

from ..components import CONTAINER_TYPE, RootContainer
from .navigation import _CURRENT_HREF, _CURRENT_ROUTER, Url


@dataclass(frozen=True)
class Redirect:
    """Return from `@redirect_callback` or a router hook/guard to redirect.

    - `external=False` (default): in-app SPA redirect.
    - `external=True`: full browser redirect (`window.location.replace` / `window.location.assign`).
    """

    url: str | Url
    history: Literal["push", "replace"] = "push"
    external: bool = False


def _parse_redirect(value: Any) -> tuple[str, Literal["push", "replace"], bool] | None:
    if value is None or isinstance(value, NoUpdate):
        return None
    if isinstance(value, Redirect):
        return str(value.url), value.history, value.external
    if isinstance(value, str | Url):
        return str(value), "push", False
    raise TypeError(
        f"Expected redirect target (str | Url | Redirect | None | no_update), got {type(value).__name__}."
    )


def _container_specs() -> list[dict[str, Any]]:
    # The router appends `[ALL containers, committed_store]` as the final two outputs.
    raw = callback_context.outputs_grouping[-2]
    return [raw] if isinstance(raw, dict) else list(raw or [])


def _routing_extra_states() -> list[tuple[str, State]]:
    try:
        app = get_app()
    except Exception:
        return []
    routing_inputs = getattr(app, "routing_callback_inputs", None)
    if not isinstance(routing_inputs, dict):
        return []
    return [(key, State(dep.component_id, dep.component_property)) for key, dep in routing_inputs.items()]


def _current_router() -> Any:
    try:
        return getattr(get_app(), "router", None)
    except Exception:
        return None


def _split_user_result(result: Any, user_out_count: int) -> tuple[list[Any], Any]:
    if user_out_count == 0:
        return [], result
    if not isinstance(result, tuple) or len(result) != user_out_count + 1:
        raise ValueError(
            f"redirect_callback with {user_out_count} Output(s) must return a tuple of "
            f"{user_out_count + 1} items: (*user_outputs, redirect_url)."
        )
    *user_vals, target = result
    return list(user_vals), target


async def _resolve_frame(
    result: Any,
    *,
    user_out_count: int,
    committed: dict[str, Any] | None,
    extra: dict[str, Any],
) -> tuple[tuple[Any, ...], dict[str, Any] | None]:
    user_vals, raw_target = _split_user_result(result, user_out_count)
    specs = _container_specs()
    parsed = _parse_redirect(raw_target)

    if parsed is None:
        return (*user_vals, [no_update] * len(specs), no_update), committed

    target_href, history, external = parsed
    if external:
        seq = int((committed or {}).get("seq") or 0) + 1
        committed_data: dict[str, Any] = {
            "external_href": target_href,
            "history": history,
            "seq": seq,
        }
        return (*user_vals, [no_update] * len(specs), committed_data), committed_data

    parts = urlsplit(target_href)
    if parts.scheme or parts.netloc:
        raise ValueError(
            f"redirect_callback only supports app-relative URLs unless Redirect(..., external=True), got {target_href!r}."
        )

    router = _current_router()
    if router is None:
        raise RuntimeError("No DashRouter is bound to the current Dash app.")

    nav_result = await router._execute_navigation(
        pathname_=parts.path or "/",
        search_=f"?{parts.query}" if parts.query else "",
        committed_=committed,
        container_specs=specs,
        extra=extra,
        history=history,
        hash_=f"#{parts.fragment}" if parts.fragment else None,
        source="redirect",
    )
    if nav_result is None:
        return (*user_vals, [no_update] * len(specs), no_update), committed

    containers_out, committed_data = nav_result
    return (*user_vals, containers_out, committed_data), committed_data


def redirect_callback(*args: Any, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Register a server callback that can return a URL to route and update the browser URL in one request.

    - Without user `Output`s: return `str | Url | Redirect` to navigate, or `None` / `no_update` to stay put
      (any `set_props` calls are still delivered).
    - With user `Output`s: return `(*user_outputs, target)` where the last item is the redirect target.
    - Supports sync functions, `async def` coroutines, and `async def` streaming generators.
    """
    user_outputs, user_inputs, user_states, prevent_initial_call = handle_callback_args(args, kwargs)
    cb_kwargs = {k: v for k, v in kwargs.items() if k not in ("output", "inputs", "state", "prevent_initial_call")}
    if prevent_initial_call is None:
        prevent_initial_call = True

    user_out_list = [user_outputs] if isinstance(user_outputs, Output) else list(user_outputs)
    user_out_count = len(user_out_list)

    router_outputs = [
        Output({"type": CONTAINER_TYPE, "index": ALL}, "children", allow_duplicate=True),
        Output(RootContainer.ids.committed_store, "data", allow_duplicate=True),
    ]
    all_outputs = [*user_out_list, *router_outputs]

    extra_states = _routing_extra_states()
    extra_keys = [k for k, _ in extra_states]
    internal_states = [State(RootContainer.ids.committed_store, "data"), *(st for _, st in extra_states)]

    use_dict_args = isinstance(user_inputs, dict) or isinstance(user_states, dict)
    if use_dict_args:
        merged_inputs = dict(user_inputs) if isinstance(user_inputs, dict) else {}
        merged_states = dict(user_states) if isinstance(user_states, dict) else {}
        merged_states["__dash_router_committed__"] = internal_states[0]
        for key, st in extra_states:
            merged_states[f"__dash_router_extra__{key}"] = st
        reg_args: tuple[Any, ...] = ()
        reg_kwargs: dict[str, Any] = {
            "output": all_outputs,
            "inputs": merged_inputs,
            "state": merged_states,
            "prevent_initial_call": prevent_initial_call,
            **cb_kwargs,
        }
    else:
        reg_args = (all_outputs, list(user_inputs), [*list(user_states), *internal_states])
        reg_kwargs = {"prevent_initial_call": prevent_initial_call, **cb_kwargs}

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        def extract_internal(
            call_args: tuple[Any, ...], call_kwargs: dict[str, Any]
        ) -> tuple[tuple[Any, ...], dict[str, Any], dict[str, Any] | None, dict[str, Any]]:
            if use_dict_args:
                kw = dict(call_kwargs)
                committed = kw.pop("__dash_router_committed__", None)
                extra = {k: kw.pop(f"__dash_router_extra__{k}", None) for k in extra_keys}
                return call_args, kw, committed, extra
            n_internal = 1 + len(extra_keys)
            user_a = call_args[:-n_internal]
            committed = call_args[-n_internal]
            extra_vals = call_args[-len(extra_keys) :] if extra_keys else ()
            extra = dict(zip(extra_keys, extra_vals, strict=True))
            return user_a, call_kwargs, committed, extra

        if inspect.isasyncgenfunction(fn):
            _stream_done = object()

            @functools.wraps(fn)
            async def stream_wrapper(*call_args: Any, **call_kwargs: Any) -> AsyncGenerator[tuple[Any, ...], None]:
                user_a, user_kw, committed, extra = extract_internal(call_args, call_kwargs)
                if not extra and isinstance(committed, dict):
                    extra = dict(committed.get("extra") or {})
                current_href = committed.get("href") if isinstance(committed, dict) else None
                router = _current_router()
                gen = fn(*user_a, **user_kw)
                try:
                    while True:
                        # Dash pumps each stream step in a fresh context, so bind/reset around each `anext`, never across `yield`.
                        href_token = _CURRENT_HREF.set(current_href)
                        router_token = _CURRENT_ROUTER.set(router)
                        try:
                            item = await anext(gen, _stream_done)
                        finally:
                            _CURRENT_HREF.reset(href_token)
                            _CURRENT_ROUTER.reset(router_token)
                        if item is _stream_done:
                            break
                        frame, committed = await _resolve_frame(
                            item,
                            user_out_count=user_out_count,
                            committed=committed,
                            extra=extra,
                        )
                        if isinstance(committed, dict) and committed.get("href"):
                            current_href = committed["href"]
                        yield frame
                finally:
                    await gen.aclose()

            callback(*reg_args, **reg_kwargs)(stream_wrapper)
            return fn

        @functools.wraps(fn)
        async def wrapper(*call_args: Any, **call_kwargs: Any) -> tuple[Any, ...]:
            user_a, user_kw, committed, extra = extract_internal(call_args, call_kwargs)
            if not extra and isinstance(committed, dict):
                extra = dict(committed.get("extra") or {})
            href_token = _CURRENT_HREF.set(committed.get("href") if isinstance(committed, dict) else None)
            router_token = _CURRENT_ROUTER.set(_current_router())
            try:
                res = fn(*user_a, **user_kw)
                if inspect.isawaitable(res):
                    res = await res
                frame, _ = await _resolve_frame(
                    res,
                    user_out_count=user_out_count,
                    committed=committed,
                    extra=extra,
                )
                return frame
            finally:
                _CURRENT_HREF.reset(href_token)
                _CURRENT_ROUTER.reset(router_token)

        callback(*reg_args, **reg_kwargs)(wrapper)
        return fn

    return decorator
