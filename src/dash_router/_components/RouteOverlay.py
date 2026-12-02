# AUTO GENERATED FILE - DO NOT EDIT

import typing  # noqa: F401
from typing_extensions import TypedDict, NotRequired, Literal # noqa: F401
from dash.development.base_component import Component, _explicitize_args
try:
    from dash.types import NumberType  # noqa: F401
except ImportError:
    # Backwards compatibility for dash<=4.1.0
    if typing.TYPE_CHECKING:
        raise
    NumberType = typing.Union[  # noqa: F401
        typing.SupportsFloat, typing.SupportsInt, typing.SupportsComplex
    ]

ComponentSingleType = typing.Union[str, int, float, Component, None]
ComponentType = typing.Union[
    ComponentSingleType,
    typing.Sequence[ComponentSingleType],
]


class RouteOverlay(Component):
    """A RouteOverlay component.
Opens a modal, drawer or floating window while the URL points beneath `base` (or while `param` is set)

Keyword arguments:

- children (a list of or a singular dash component, string or number; required):
    A single overlay component, e.g. `dmc.Modal`, `dmc.Drawer` or
    `dmc.FloatingWindow`.

- id (string; optional):
    Unique ID to identify this component in Dash callbacks.

- aria-* (string; optional):
    Wild card aria attributes.

- base (string; optional):
    Path mode: browser path of the parent, without trailing slash,
    e.g. \"/orders\" (\"\" for the root). Open while a segment is
    beneath it.

- clear (list of strings; optional):
    Additional query parameters removed when the overlay closes.
    Default [].

- closeDuration (number; default 250):
    Milliseconds the outgoing route content stays rendered while the
    overlay closes. Default 250.

- data-* (string; optional):
    Wild card data attributes.

- history (a value equal to: 'push', 'replace'; default 'push'):
    \"push\" adds a browser history entry, \"replace\" does not.
    Default \"push\".

- keepQuery (boolean; default True):
    Path mode: keep the query string when closing back to `base`.
    Default True.

- loading_state (dict; optional):
    Object that holds the loading state object coming from
    dash-renderer. For use with dash<3.

    `loading_state` is a dict with keys:

    - is_loading (boolean; required):
        Determines if the component is loading or not.

    - prop_name (string; required):
        Holds which property is loading.

    - component_name (string; required):
        Holds the name of the component that is loading.

- param (string; optional):
    Query-param mode: query parameter that opens the overlay while it
    is present and non-blank, e.g. \"assessment\".

- prop (string; default 'opened'):
    Boolean prop of the child that controls the open state. Default
    \"opened\".

- tabIndex (number; optional):
    tab-index."""
    _children_props: typing.List[str] = []
    _base_nodes = ['children']
    _namespace = 'dash_router'
    _type = 'RouteOverlay'
    LoadingState = TypedDict(
        "LoadingState",
            {
            "is_loading": bool,
            "prop_name": str,
            "component_name": str
        }
    )


    def __init__(
        self,
        children: typing.Optional[ComponentType] = None,
        base: typing.Optional[str] = None,
        param: typing.Optional[str] = None,
        prop: typing.Optional[str] = None,
        clear: typing.Optional[typing.Sequence[str]] = None,
        history: typing.Optional[Literal["push", "replace"]] = None,
        keepQuery: typing.Optional[bool] = None,
        closeDuration: typing.Optional[NumberType] = None,
        id: typing.Optional[typing.Union[str, dict]] = None,
        tabIndex: typing.Optional[NumberType] = None,
        loading_state: typing.Optional["LoadingState"] = None,
        **kwargs
    ):
        self._prop_names = ['children', 'id', 'aria-*', 'base', 'clear', 'closeDuration', 'data-*', 'history', 'keepQuery', 'loading_state', 'param', 'prop', 'tabIndex']
        self._valid_wildcard_attributes =            ['data-', 'aria-']
        self.available_properties = ['children', 'id', 'aria-*', 'base', 'clear', 'closeDuration', 'data-*', 'history', 'keepQuery', 'loading_state', 'param', 'prop', 'tabIndex']
        self.available_wildcard_properties =            ['data-', 'aria-']
        _explicit_args = kwargs.pop('_explicit_args')
        _locals = locals()
        _locals.update(kwargs)  # For wildcard attrs and excess named props
        args = {k: _locals[k] for k in _explicit_args if k != 'children'}

        if 'children' not in _explicit_args:
            raise TypeError('Required argument children was not specified.')

        super(RouteOverlay, self).__init__(children=children, **args)

setattr(RouteOverlay, "__init__", _explicitize_args(RouteOverlay.__init__))
