from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from dash._callback import NoUpdate

from .core.matcher import MatchedTree
from .core.tree import RouteNode, RouteTree
from .navigation import Url
from .redirect import Redirect
from .types import ComponentTree, DenyTarget, NavigationSource, RouteGuard

__all__ = [
    "AfterNavigateHook",
    "BeforeNavigateHook",
    "BeforeNodeHook",
    "Deny",
    "DenyTarget",
    "HookOutcome",
    "NavigationContext",
    "NavigationSource",
    "OnErrorHook",
    "RouteGuard",
]


@dataclass(frozen=True)
class Deny:
    """Returned by a lifecycle hook or per-route guard to deny navigation and render fallback content."""

    content: ComponentTree
    target: DenyTarget = "node"
    title: str | None = None


type HookOutcome = Deny | Redirect | ComponentTree | None
type BeforeNavigateHook = Callable[[NavigationContext], Awaitable[HookOutcome] | HookOutcome]
type BeforeNodeHook = Callable[[NavigationContext], Awaitable[HookOutcome] | HookOutcome]
type AfterNavigateHook = Callable[[NavigationContext], Awaitable[None] | None]
type OnErrorHook = Callable[[NavigationContext, BaseException], Awaitable[HookOutcome] | HookOutcome]


def resolve_meta_from_chain(
    chain: Sequence[RouteNode],
    key: str | None = None,
    default: Any = None,
    *,
    inherit: Literal["nearest", "all"] = "nearest",
) -> Any:
    """Resolve route metadata along an ordered root -> leaf `RouteNode` chain."""
    if inherit not in ("nearest", "all"):
        raise ValueError(f"Unsupported inherit mode: {inherit!r}. Expected 'nearest' or 'all'.")

    if key is None:
        if inherit == "all":
            return [dict(node.config.meta) for node in chain if node.config.meta]
        merged: dict[str, Any] = {}
        for node in chain:
            merged.update(node.config.meta)
        return merged

    if inherit == "all":
        return [node.config.meta[key] for node in chain if key in node.config.meta]
    for node in reversed(chain):
        if key in node.config.meta:
            return node.config.meta[key]
    return default


@dataclass(frozen=True)
class NavigationContext:
    """Immutable context passed to `DashRouter` lifecycle hooks and per-route guards."""

    url: Url
    matched: MatchedTree | None
    nodes: tuple[RouteNode, ...]
    active_nodes: tuple[RouteNode, ...]
    node: RouteNode | None = None
    source: NavigationSource = "navigate"
    extra: Mapping[str, Any] = field(default_factory=dict)
    committed_url: str | None = None
    _tree: RouteTree | None = field(default=None, repr=False, compare=False)

    def meta(
        self,
        key: str,
        default: Any = None,
        *,
        inherit: Literal["nearest", "all"] = "nearest",
    ) -> Any:
        """Resolve `config.meta[key]` along the `RouteTree` ancestor chain (crossing `is_root=True`)."""
        if self.node is not None:
            if self._tree is not None and self.node.node_id in self._tree.nodes:
                chain: Sequence[RouteNode] = self._tree.ancestors(self.node.node_id)
            else:
                chain = (self.node,)
        else:
            chain = self.nodes
        return resolve_meta_from_chain(chain, key, default, inherit=inherit)


def build_navigation_context(
    tree: RouteTree,
    url: str | Url,
    matched: MatchedTree | None,
    *,
    source: NavigationSource = "navigate",
    extra: Mapping[str, Any] | None = None,
    committed_url: str | None = None,
    node: RouteNode | None = None,
) -> NavigationContext:
    parsed_url = url if isinstance(url, Url) else Url.parse(url)
    if matched is None:
        nodes: tuple[RouteNode, ...] = ()
        active_nodes: tuple[RouteNode, ...] = ()
    else:
        leaf = matched.root
        while leaf.child is not None:
            leaf = leaf.child
        nodes = tree.ancestors(leaf.node_id)
        seen = {n.node_id for n in nodes}
        extras: list[RouteNode] = []
        for mnode in matched.root.walk():
            if mnode.mode == "empty":
                continue
            if mnode.node_id not in seen:
                seen.add(mnode.node_id)
                extras.append(tree.nodes[mnode.node_id])
        active_nodes = (*nodes, *extras)

    return NavigationContext(
        url=parsed_url,
        matched=matched,
        nodes=nodes,
        active_nodes=active_nodes,
        node=node,
        source=source,
        extra=dict(extra) if extra else {},
        committed_url=committed_url,
        _tree=tree,
    )


def normalize_hook_outcome(value: Any, *, default_target: DenyTarget) -> Deny | Redirect | None:
    if value is None or isinstance(value, NoUpdate):
        return None
    if isinstance(value, Deny | Redirect):
        return value
    return Deny(value, target=default_target)
