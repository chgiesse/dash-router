from importlib.metadata import version as _version

from .components import ChildContainer, LazyContainer, Morph, RootContainer, SlotContainer, Transition
from .core.matcher import MatchedNode, MatchedTree, PatchOp, PatchTarget, TransitionPlan
from .core.tree import RouteConfig, RouteNode, RouteTree
from .errors import RouteConfigConflictError, RouteLayoutMissingError, RouteModuleImportError, RouteTreeValidationError
from .morph import MorphGroup, morph
from .navigation import RouteId, Url, get_current_url, navigate, url_for
from .router import DashRouter
from .testing import RouteTester, TransitionResult, assert_transition
from .url_state import UrlCommit, UrlParam, UrlSegment

__version__ = _version("dash-router")

# Bundle with the router container, transition/morph, and URL-state React components, served by Dash.
_js_dist = [{"relative_package_path": "dash_router.min.js", "namespace": "dash_router"}]

__all__ = [
    "ChildContainer",
    "DashRouter",
    "LazyContainer",
    "MatchedNode",
    "MatchedTree",
    "Morph",
    "MorphGroup",
    "PatchOp",
    "PatchTarget",
    "RootContainer",
    "RouteConfig",
    "RouteConfigConflictError",
    "RouteId",
    "RouteLayoutMissingError",
    "RouteModuleImportError",
    "RouteNode",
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
    "url_for",
]
