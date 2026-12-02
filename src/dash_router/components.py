import json
from dataclasses import dataclass
from typing import Any, Literal

from dash import dcc, html

from ._components.ChildContainer import ChildContainer as _GeneratedChildContainer
from ._components.LazyContainer import LazyContainer as _GeneratedLazyContainer
from ._components.Morph import Morph as _GeneratedMorph
from ._components.SlotContainer import SlotContainer as _GeneratedSlotContainer
from ._components.Transition import Transition as _GeneratedTransition

type ContainerId = str | dict[str, str]
type TransitionType = Literal["fade", "fade-up", "fade-down", "slide-left", "slide-right", "scale", "none"]
type TransitionMode = Literal["cross-fade", "enter"]

# Shared `type` key for all router container dictionary IDs.
CONTAINER_TYPE = "DASH-ROUTER-CONTAINER"
# Separate `type` key for deferred lazy boundaries so `Output(ALL)` never overlaps with `Output(MATCH)`.
LAZY_TYPE = "DASH-ROUTER-LAZY"


def container_key(container_id: ContainerId) -> str:
    """Stable string form of a container id, for sets and dict keys."""
    return json.dumps(container_id, sort_keys=True)


@dataclass
class ContainerProps:
    # URL segment of the child rendered inside (e.g. "timeline"), or `None`.
    active: str | None = None
    # Browser path of the parent node (e.g. "/orders/1003"); child URLs are `f"{base}/{segment}"`.
    base: str | None = None
    # Query parameter activating a slot (`RouteConfig(param=...)`), if any.
    param: str | None = None


class ChildContainer(_GeneratedChildContainer):
    _children_props = _GeneratedChildContainer._children_props

    class ids:
        @staticmethod
        def container(parent_id: str) -> dict[str, str]:
            return {"type": CONTAINER_TYPE, "index": f"{parent_id}-children"}

    props: ContainerProps

    def __init__(
        self,
        layout: Any = None,
        parent_id: str = "/",
        active: str | None = None,
        base: str | None = None,
        *,
        keep_mounted: bool = False,
        **kwargs: Any,
    ) -> None:
        self.props = ContainerProps(active=active, base=base)
        super().__init__(
            children=layout,
            id=self.ids.container(parent_id),
            keepMounted=keep_mounted,
            **kwargs,
        )


class SlotContainer(_GeneratedSlotContainer):
    _children_props = _GeneratedSlotContainer._children_props

    class ids:
        @staticmethod
        def container(parent_id: str, slot_name: str) -> dict[str, str]:
            return {"type": CONTAINER_TYPE, "index": f"{parent_id}-slot-{slot_name.strip('()')}"}

    props: ContainerProps

    def __init__(
        self,
        layout: Any = None,
        parent_id: str = "/",
        slot_name: str = "",
        active: str | None = None,
        base: str | None = None,
        *,
        param: str | None = None,
        keep_mounted: bool = False,
        style: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        self.props = ContainerProps(active=active, base=base, param=param)
        merged_style = {"height": "100%", **(style or {})}
        super().__init__(
            children=layout,
            id=self.ids.container(parent_id, slot_name),
            keepMounted=keep_mounted,
            style=merged_style,
            **kwargs,
        )


class LazyContainer(_GeneratedLazyContainer):
    _children_props = _GeneratedLazyContainer._children_props

    class ids:
        @staticmethod
        def container(lazy_key: str) -> dict[str, str]:
            return {"type": LAZY_TYPE, "index": lazy_key}

    def __init__(
        self,
        layout: Any = None,
        lazy_key: str = "",
        *,
        route: dict[str, Any] | None = None,
        style: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        extra_props: dict[str, Any] = (
            {"data-route": json.dumps(route, separators=(",", ":"), sort_keys=True)} if route is not None else {}
        )
        merged_style = {"height": "100%", **(style or {})}
        super().__init__(
            children=layout,
            id=self.ids.container(lazy_key),
            style=merged_style,
            **extra_props,
            **kwargs,
        )


class Morph(_GeneratedMorph):
    """Shared-element morph wrapper.

    Wrap ``RootContainer``, ``ChildContainer``, ``SlotContainer``, or a layout subtree containing
    them to fly matching ``data-morph`` elements smoothly across route or slot transitions.
    """

    _children_props = _GeneratedMorph._children_props

    def __init__(
        self,
        children: Any = None,
        *,
        disabled: bool = False,
        duration: int | None = None,
        easing: str | None = None,
        stagger: int | None = None,
        **kwargs: Any,
    ) -> None:
        if duration is not None:
            kwargs["duration"] = duration
        if easing is not None:
            kwargs["easing"] = easing
        if stagger is not None:
            kwargs["stagger"] = stagger
        super().__init__(children=children, disabled=disabled, **kwargs)


class Transition(_GeneratedTransition):
    """View transition wrapper for route containers and Dash subtrees.

    Wrap ``RootContainer``, ``ChildContainer``, ``SlotContainer``, or any layout subtree to animate
    updates with ``fade``, ``fade-up``, ``fade-down``, ``slide-left``, ``slide-right``, or ``scale``.
    Use ``mode="enter"`` to animate incoming content without cloning outgoing DOM.
    """

    _children_props = _GeneratedTransition._children_props

    def __init__(
        self,
        children: Any = None,
        *,
        type: TransitionType = "fade",
        duration: int = 180,
        easing: str = "ease-out",
        mode: TransitionMode = "cross-fade",
        disabled: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            children=children,
            type=type,
            duration=duration,
            easing=easing,
            mode=mode,
            disabled=disabled,
            **kwargs,
        )


class RootContainer(html.Div):
    class ids:
        wrapper = "dash-router-root"
        container = {"type": CONTAINER_TYPE, "index": "root"}
        location = "dash-router-location"
        committed_store = "dash-router-committed-store"
        nav_store = "dash-router-nav-store"

    def __init__(self, initial_children: Any = None, *, keep_mounted: bool = False, **kwargs: Any) -> None:
        """Top-level router mount point. Wrap with :class:`Morph` or :class:`Transition` to animate root swaps."""
        super().__init__(
            [
                dcc.Location(id=self.ids.location, refresh="callback-nav"),
                _GeneratedChildContainer(
                    children=initial_children,
                    id=self.ids.container,
                    keepMounted=keep_mounted,
                ),
                dcc.Store(id=self.ids.committed_store, data=None),
                dcc.Store(id=self.ids.nav_store, data=None),
            ],
            id=self.ids.wrapper,
            disable_n_clicks=True,
            **kwargs,
        )
