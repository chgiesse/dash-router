import asyncio
from typing import Any

import pytest
from dash import html

import dash_router
import dash_router.server.core.execution as execution
from dash_router import ChildContainer, RouteOverlay, SlotContainer
from dash_router.url_state import RouteOverlay as UrlStateRouteOverlay

SLOT_SPEC: dict[str, Any] = {
    "workspace": {
        "settings": {},
        "billing": {},
        "projects": {"_project_id_": {}},
        "inspector_": {"default": True, "settings": {}, "projects": {"_project_id_": {}}},
        "hint_": {},
    },
}


def _modal(**props: Any) -> html.Div:
    modal = html.Div(id="modal")
    for name, value in props.items():
        setattr(modal, name, value)
    return modal


def _props(component: Any) -> dict[str, Any]:
    return component.to_plotly_json()["props"]


@pytest.fixture
def rendered_slots(monkeypatch: pytest.MonkeyPatch):
    """Render transitions and return the `SlotContainer` props keyed by slot name."""
    created: list[SlotContainer] = []

    class RecordingSlotContainer(SlotContainer):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            created.append(self)

    monkeypatch.setattr(execution, "SlotContainer", RecordingSlotContainer)

    def render(tester: Any, old: str | None, new: str) -> dict[str, Any]:
        created.clear()
        asyncio.run(tester.transition(old, new).render())
        return {getattr(container, "id")["index"].split("-slot-")[-1]: container.props for container in created}

    return render


# --- path mode with ChildContainer ----------------------------------------------------


def test_base_and_open_state_come_from_child_container():
    modal = _modal()
    overlay = RouteOverlay(modal, ChildContainer(active="refund", base="/orders/1003"))

    assert getattr(overlay, "base") == "/orders/1003"
    assert getattr(modal, "opened") is True


def test_closed_when_child_container_is_inactive():
    modal = _modal()
    RouteOverlay(modal, ChildContainer(base="/orders/1003"))

    assert getattr(modal, "opened") is False


def test_explicit_base_overrides_container():
    overlay = RouteOverlay(_modal(), ChildContainer(base="/orders/1003"), base="/orders/9")

    assert getattr(overlay, "base") == "/orders/9"


def test_root_base_is_empty_string():
    overlay = RouteOverlay(_modal(), ChildContainer(base=""))

    assert getattr(overlay, "base") == ""


def test_base_only_without_container():
    modal = _modal()
    overlay = RouteOverlay(modal, base="/orders/1003")

    assert getattr(overlay, "base") == "/orders/1003"
    assert getattr(modal, "opened", None) is None


def test_missing_base_raises():
    with pytest.raises(ValueError, match="RouteOverlay needs"):
        RouteOverlay(_modal(), ChildContainer())


def test_missing_base_without_container_raises():
    with pytest.raises(ValueError, match="RouteOverlay needs"):
        RouteOverlay(_modal())


def test_active_overrides_existing_closed_value():
    modal = _modal(opened=False)
    RouteOverlay(modal, ChildContainer(active="refund", base="/orders/1003"))

    assert getattr(modal, "opened") is True


def test_inactive_keeps_existing_open_value():
    modal = _modal(opened=True)
    RouteOverlay(modal, ChildContainer(base="/orders/1003"))

    assert getattr(modal, "opened") is True


def test_custom_prop_drives_initial_state():
    modal = _modal()
    RouteOverlay(modal, ChildContainer(active="refund", base="/orders/1003"), prop="isOpen")

    assert getattr(modal, "isOpen") is True
    assert getattr(modal, "opened", None) is None


# --- path mode with SlotContainer -----------------------------------------------------


def test_slot_container_props_are_set_on_construction():
    slot = SlotContainer(None, "workspace", "inspector", active="settings", base="/workspace")

    assert slot.props.active == "settings"
    assert slot.props.base == "/workspace"


def test_slot_container_props_default_to_none():
    slot = SlotContainer(None, "workspace", "inspector")

    assert slot.props.active is None
    assert slot.props.base is None


def test_overlay_in_slot_container_derives_base_and_open_state():
    modal = _modal()
    overlay = RouteOverlay(modal, SlotContainer(None, "workspace", "panel", active="notes", base="/workspace"))

    assert getattr(overlay, "base") == "/workspace"
    assert getattr(modal, "opened") is True


def test_route_branching_slot_props_come_from_execution(rendered_slots):
    tester = dash_router.RouteTester.from_spec(SLOT_SPEC)

    props = rendered_slots(tester, None, "/workspace/projects/alpha")

    assert props["inspector"].active == "projects"
    assert props["inspector"].base == "/workspace"


def test_route_branching_slot_in_default_mode_has_no_active(rendered_slots):
    tester = dash_router.RouteTester.from_spec(SLOT_SPEC)

    props = rendered_slots(tester, None, "/workspace/billing")

    assert props["inspector"].active is None
    assert props["inspector"].base == "/workspace"


def test_passive_slot_active_is_slot_name(rendered_slots):
    tester = dash_router.RouteTester.from_spec(SLOT_SPEC)

    props = rendered_slots(tester, None, "/workspace/settings")

    assert props["hint"].active == "hint"
    assert props["hint"].base == "/workspace"


def test_route_branching_slot_active_follows_navigation(rendered_slots):
    tester = dash_router.RouteTester.from_spec(SLOT_SPEC)

    props = rendered_slots(tester, None, "/workspace/settings")

    assert props["inspector"].active == "settings"


def test_overlay_opens_from_route_branching_slot_active(rendered_slots):
    tester = dash_router.RouteTester.from_spec(SLOT_SPEC)
    props = rendered_slots(tester, None, "/workspace/settings")

    slot = props["inspector"]
    modal = _modal()
    RouteOverlay(modal, SlotContainer(None, "workspace", "inspector", active=slot.active, base=slot.base))

    assert getattr(modal, "opened") is True


# --- query-param mode -----------------------------------------------------------------


def test_param_mode_without_container():
    modal = _modal()
    overlay = RouteOverlay(modal, param="assessment")

    assert _props(overlay)["param"] == "assessment"
    assert "base" not in _props(overlay)
    assert getattr(modal, "opened", None) is None


def test_param_mode_with_container_sets_open_from_active():
    modal = _modal()
    overlay = RouteOverlay(modal, ChildContainer(active="refund", base="/orders/1003"), param="assessment")

    assert _props(overlay)["param"] == "assessment"
    assert "base" not in _props(overlay)
    assert getattr(modal, "opened") is True


def test_param_mode_clear_list():
    overlay = RouteOverlay(_modal(), param="assessment", clear=["page", "tab"])

    assert _props(overlay)["clear"] == ["page", "tab"]


def test_param_and_base_together_raise():
    with pytest.raises(ValueError, match="either `param` or `base`"):
        RouteOverlay(_modal(), param="assessment", base="/orders")


def test_param_and_container_together_raise():
    with pytest.raises(ValueError, match="either `param` or `base`"):
        RouteOverlay(_modal(), ChildContainer(base="/orders"), param="assessment", base="/orders/9")


# --- props serialization and exports -------------------------------------------------


def test_props_defaults_are_serialized():
    props = _props(RouteOverlay(_modal(), base="/orders/1003"))

    assert props["base"] == "/orders/1003"
    assert props["prop"] == "opened"
    assert props["clear"] == []
    assert props["history"] == "push"
    assert props["keepQuery"] is True
    assert props["closeDuration"] == 250
    assert "param" not in props


def test_custom_props_are_serialized():
    overlay = RouteOverlay(
        _modal(),
        base="/orders/1003",
        prop="isOpen",
        clear=["page"],
        history="replace",
        keep_query=False,
        close_duration=400,
    )
    props = _props(overlay)

    assert props["prop"] == "isOpen"
    assert props["clear"] == ["page"]
    assert props["history"] == "replace"
    assert props["keepQuery"] is False
    assert props["closeDuration"] == 400


def test_children_is_the_wrapped_component():
    modal = _modal()
    overlay = RouteOverlay(modal, base="/orders/1003")

    assert overlay.children is modal


def test_exported_from_package():
    assert dash_router.RouteOverlay is UrlStateRouteOverlay
    assert "RouteOverlay" in dash_router.__all__


def test_loading_returning_none_skips_lazy_container_for_inactive_overlay():
    from dash_router import DashRouter, LazyContainer
    from dash_router.server.core.execution import render_patches

    def panel_loading(review: bool = False):
        return html.Div("loading-skeleton") if review else None

    def panel_page(review: bool = False):
        return html.Div("panel-body") if review else None

    router = DashRouter.from_spec(
        {
            "report": {
                "layout": lambda review, **_: html.Div([review]),
                "review_": {"loading": panel_loading, "layout": panel_page},
            }
        }
    )

    closed_plan = router.plan(None, "/report")
    closed_updates = asyncio.run(render_patches(router.tree, closed_plan, closed_plan.patches, nav_seq=1))
    closed_root: Any = closed_updates[0].children
    closed_slot = closed_root.children[0]
    assert closed_slot.children is None
    assert closed_slot.props.active is None

    open_plan = router.plan("/report", "/report?review=1")
    open_updates = asyncio.run(render_patches(router.tree, open_plan, open_plan.patches, nav_seq=2))
    assert isinstance(open_updates[0].children, LazyContainer)
    lazy_body: Any = open_updates[0].children.children
    assert lazy_body.children == "loading-skeleton"


# --- RouteConfig(param=...) slots -----------------------------------------------------


def test_param_slot_with_static_loading_stays_empty_when_inactive():
    from dash_router import DashRouter, LazyContainer
    from dash_router.server.core.execution import render_patches

    calls: list[str] = []

    def panel_endpoint():
        calls.append("endpoint")
        return "loaded"

    skeleton = html.Div("static-skeleton")
    router = DashRouter.from_spec(
        {
            "report": {
                "layout": lambda review, **_: html.Div([RouteOverlay(_modal(), review)]),
                "review_": {
                    "param": "review",
                    "loading": skeleton,
                    "endpoint": panel_endpoint,
                    "layout": lambda data: html.Div(data),
                },
            }
        }
    )

    # Inactive: empty mode, no LazyContainer, endpoint not called, overlay closed with inferred param.
    closed_plan = router.plan(None, "/report")
    assert "report/(review)" not in closed_plan.segments
    closed_updates = asyncio.run(render_patches(router.tree, closed_plan, closed_plan.patches, nav_seq=1))
    closed_root: Any = closed_updates[0].children
    overlay = closed_root.children[0]
    assert _props(overlay)["param"] == "review"
    assert "base" not in _props(overlay)
    assert getattr(overlay.children, "opened") is False
    assert calls == []

    # Blank param is also inactive.
    blank_plan = router.plan(None, "/report?review=+")
    assert "report/(review)" not in blank_plan.segments

    # Active: wraps static loading component in LazyContainer without calling endpoint yet.
    open_plan = router.plan("/report", "/report?review=1")
    assert open_plan.segments == ["report/(review)"]
    open_updates = asyncio.run(render_patches(router.tree, open_plan, open_plan.patches, nav_seq=2))
    assert isinstance(open_updates[0].children, LazyContainer)
    assert open_updates[0].children.children is skeleton
    assert calls == []

    # Initial load with param active opens the overlay immediately.
    initial_open = router.plan(None, "/report?review=1")
    initial_updates = asyncio.run(render_patches(router.tree, initial_open, initial_open.patches, nav_seq=3))
    initial_root: Any = initial_updates[0].children
    initial_overlay = initial_root.children[0]
    assert _props(initial_overlay)["param"] == "review"
    assert getattr(initial_overlay.children, "opened") is True

    # Closing clears the slot back to None.
    close_plan = router.plan("/report?review=1", "/report")
    close_updates = asyncio.run(render_patches(router.tree, close_plan, close_plan.patches, nav_seq=4))
    assert close_updates[0].children is None


def test_route_overlay_infers_param_from_slot_container():
    slot = SlotContainer(None, "report", "review", active="review", base="/report", param="review")
    modal = _modal()
    overlay = RouteOverlay(modal, slot)

    assert _props(overlay)["param"] == "review"
    assert "base" not in _props(overlay)
    assert getattr(modal, "opened") is True


def test_route_overlay_explicit_base_overrides_slot_param():
    slot = SlotContainer(None, "report", "review", base="/report", param="review")
    overlay = RouteOverlay(_modal(), slot, base="/custom")

    assert _props(overlay)["base"] == "/custom"
    assert "param" not in _props(overlay)


def test_param_config_rejected_on_non_slot_or_empty():
    from dash_router import DashRouter
    from dash_router.server.errors import RouteTreeValidationError

    with pytest.raises(RouteTreeValidationError, match="only supported on slots"):
        DashRouter.from_spec({"report": {"param": "review"}})

    with pytest.raises(RouteTreeValidationError, match="empty param"):
        DashRouter.from_spec({"report": {"review_": {"param": "  "}}})


def test_route_overlay_config_wraps_child_container_automatically():
    from dash_router import DashRouter, LazyContainer
    from dash_router.server.core.execution import render_patches

    skeleton = html.Div("refund-skeleton")
    router = DashRouter.from_spec(
        {
            "orders": {
                "_order_id_": {
                    "overlay": lambda children: _modal(children=children),
                    "layout": lambda children, **_: html.Div([children]),
                    "refund": {
                        "loading": skeleton,
                        "layout": lambda: html.Div("refund-form"),
                    },
                }
            }
        }
    )

    closed_plan = router.plan(None, "/orders/1003")
    closed = asyncio.run(render_patches(router.tree, closed_plan, closed_plan.patches, nav_seq=1))
    closed_root: Any = closed[0].children
    overlay = closed_root.children[1].children.children[0]
    assert isinstance(overlay, RouteOverlay)
    assert _props(overlay)["base"] == "/orders/1003"
    assert getattr(overlay.children, "opened") is False

    opened_plan = router.plan(None, "/orders/1003/refund")
    opened = asyncio.run(render_patches(router.tree, opened_plan, opened_plan.patches, nav_seq=2))
    opened_root: Any = opened[0].children
    open_overlay = opened_root.children[1].children.children[0]
    assert isinstance(open_overlay, RouteOverlay)
    assert _props(open_overlay)["base"] == "/orders/1003"
    assert getattr(open_overlay.children, "opened") is True
    open_modal: Any = open_overlay.children
    lazy = open_modal.children.children
    assert isinstance(lazy, LazyContainer)
    assert lazy.children is skeleton


def test_slot_overlay_config_wraps_slot_automatically():
    from dash_router import DashRouter, LazyContainer
    from dash_router.server.core.execution import render_patches

    skeleton = html.Div("drawer-skeleton")
    router = DashRouter.from_spec(
        {
            "report": {
                "layout": lambda review, **_: html.Div([review]),
                "review_": {
                    "param": "review",
                    "overlay": lambda slot: _modal(children=slot),
                    "loading": skeleton,
                    "layout": lambda: html.Div("drawer-body"),
                },
            }
        }
    )

    closed = asyncio.run(render_patches(router.tree, router.plan(None, "/report"), router.plan(None, "/report").patches))
    closed_root: Any = closed[0].children
    overlay = closed_root.children[0]
    assert isinstance(overlay, RouteOverlay)
    assert _props(overlay)["param"] == "review"
    assert getattr(overlay.children, "opened") is False
    closed_modal: Any = overlay.children
    assert getattr(closed_modal.children, "style") == {"height": "100%"}

    opened_plan = router.plan(None, "/report?review=1")
    opened = asyncio.run(render_patches(router.tree, opened_plan, opened_plan.patches, nav_seq=2))
    opened_root: Any = opened[0].children
    open_overlay = opened_root.children[0]
    assert isinstance(open_overlay, RouteOverlay)
    assert getattr(open_overlay.children, "opened") is True
    open_modal: Any = open_overlay.children
    lazy = open_modal.children.children
    assert isinstance(lazy, LazyContainer)
    assert lazy.children is skeleton
    assert getattr(lazy, "style") == {"height": "100%"}


def test_slot_overlay_config_does_not_double_wrap_route_overlay():
    from dash_router import DashRouter
    from dash_router.server.core.execution import render_patches

    router = DashRouter.from_spec(
        {
            "report": {
                "layout": lambda review, **_: html.Div([review]),
                "review_": {
                    "param": "review",
                    "overlay": lambda slot: RouteOverlay(_modal(children=slot), slot, close_duration=400),
                },
            }
        }
    )

    plan = router.plan(None, "/report")
    updates = asyncio.run(render_patches(router.tree, plan, plan.patches))
    root: Any = updates[0].children
    overlay = root.children[0]
    assert isinstance(overlay, RouteOverlay)
    assert not isinstance(overlay.children, RouteOverlay)
    assert _props(overlay)["closeDuration"] == 400


def test_route_overlay_assigns_id_when_component_has_none():
    modal = html.Div()
    slot = SlotContainer(None, "report", "assessment", base="/report", param="assessment")
    RouteOverlay(modal, slot)

    assert getattr(modal, "id", None) == "dash-router-overlay:report-slot-assessment"


def test_route_overlay_preserves_existing_component_id():
    modal = html.Div(id="custom-modal")
    slot = SlotContainer(None, "report", "assessment", base="/report", param="assessment")
    RouteOverlay(modal, slot)

    assert getattr(modal, "id", None) == "custom-modal"


def test_param_slot_query_param_included_in_url_for():
    from dash_router import DashRouter, url_for
    from dash_router.server.navigation import _collect_route_inputs

    router = DashRouter.from_spec(
        {
            "report": {
                "review_": {"param": "review"},
                "assessment_": {"param": "assessment", "endpoint": lambda assessment: assessment},
            }
        }
    )

    inputs = _collect_route_inputs(router.tree, "report")
    assert "review" in inputs.query_types
    assert "assessment" in inputs.query_types
    assert url_for("report", review="1", assessment="credit_risk") == "/report?review=1&assessment=credit_risk"
