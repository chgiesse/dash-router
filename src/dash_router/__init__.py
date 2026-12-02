from importlib.metadata import version as _version

from .components import ChildContainer, LazyContainer, Morph, RootContainer, SlotContainer, Transition
from .morph import MorphGroup, morph
from .server.core.matcher import MatchedNode, MatchedTree, PatchOp, PatchTarget, TransitionPlan
from .server.core.tree import RouteConfig, RouteNode, RouteTree
from .server.errors import (
    RouteConfigConflictError,
    RouteLayoutMissingError,
    RouteModuleImportError,
    RouteTreeValidationError,
)
from .server.hooks import (
    AfterNavigateHook,
    BeforeNavigateHook,
    BeforeNodeHook,
    Deny,
    DenyTarget,
    HookOutcome,
    NavigationContext,
    NavigationSource,
    OnErrorHook,
    RouteGuard,
)
from .server.navigation import RouteId, RouteParams, Url, get_current_url, navigate, url_for
from .server.redirect import Redirect, redirect_callback
from .server.router import DashRouter
from .server.testing import NavigationResult, RouteTester, TransitionResult, assert_transition
from .url_state import RouteOverlay, UrlCommit, UrlParam, UrlSegment

__version__ = _version("dash-router")

# Bundle with the router container, transition/morph, and URL-state React components, served by Dash.
_js_dist = [{"relative_package_path": "dash_router.min.js", "namespace": "dash_router"}]

__all__ = [
    "AfterNavigateHook",
    "BeforeNavigateHook",
    "BeforeNodeHook",
    "ChildContainer",
    "DashRouter",
    "Deny",
    "DenyTarget",
    "HookOutcome",
    "LazyContainer",
    "MatchedNode",
    "MatchedTree",
    "Morph",
    "MorphGroup",
    "NavigationContext",
    "NavigationResult",
    "NavigationSource",
    "OnErrorHook",
    "PatchOp",
    "PatchTarget",
    "Redirect",
    "RootContainer",
    "RouteConfig",
    "RouteConfigConflictError",
    "RouteGuard",
    "RouteId",
    "RouteLayoutMissingError",
    "RouteModuleImportError",
    "RouteNode",
    "RouteOverlay",
    "RouteParams",
    "RouteTester",
    "RouteTree",
    "RouteTreeValidationError",
    "SlotContainer",
    "Transition",
    "TransitionPlan",
    "TransitionResult",
    "Url",
    "UrlCommit",
    "UrlParam",
    "UrlSegment",
    "assert_transition",
    "get_current_url",
    "morph",
    "navigate",
    "redirect_callback",
    "url_for",
]
