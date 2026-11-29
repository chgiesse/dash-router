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


class Morph(Component):
    """A Morph component.
Shared-element morph wrapper that animates matching `[data-morph]` elements across route or child swaps

Keyword arguments:

- children (a list of or a singular dash component, string or number; optional):
    Wrapped container(s) or subtree whose `[data-morph]` elements
    should morph across updates.

- id (string; optional):
    Unique ID (string or pattern-matching dict) to identify this
    container in Dash callbacks.

- aria-* (string; optional):
    Wild card aria attributes.

- className (string; optional):
    CSS class name.

- data-* (string; optional):
    Wild card data attributes.

- disabled (boolean; default False):
    Disable shared-element morphs without unwrapping children. Default
    False.

- duration (number; optional):
    Fixed flight duration in milliseconds. When omitted, duration
    scales with distance (220-340ms).

- easing (string; optional):
    CSS easing function for the flight. Default \"cubic-bezier(0.4, 0,
    0.2, 1)\".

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

- stagger (number; optional):
    Delay in milliseconds between staggered elements. Default 10.

- tabIndex (number; optional):
    tab-index."""
    _children_props: typing.List[str] = []
    _base_nodes = ['children']
    _namespace = 'dash_router'
    _type = 'Morph'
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
        disabled: typing.Optional[bool] = None,
        duration: typing.Optional[NumberType] = None,
        easing: typing.Optional[str] = None,
        stagger: typing.Optional[NumberType] = None,
        className: typing.Optional[str] = None,
        style: typing.Optional[typing.Any] = None,
        id: typing.Optional[typing.Union[str, dict]] = None,
        tabIndex: typing.Optional[NumberType] = None,
        loading_state: typing.Optional["LoadingState"] = None,
        **kwargs
    ):
        self._prop_names = ['children', 'id', 'aria-*', 'className', 'data-*', 'disabled', 'duration', 'easing', 'loading_state', 'stagger', 'style', 'tabIndex']
        self._valid_wildcard_attributes =            ['data-', 'aria-']
        self.available_properties = ['children', 'id', 'aria-*', 'className', 'data-*', 'disabled', 'duration', 'easing', 'loading_state', 'stagger', 'style', 'tabIndex']
        self.available_wildcard_properties =            ['data-', 'aria-']
        _explicit_args = kwargs.pop('_explicit_args')
        _locals = locals()
        _locals.update(kwargs)  # For wildcard attrs and excess named props
        args = {k: _locals[k] for k in _explicit_args if k != 'children'}

        super(Morph, self).__init__(children=children, **args)

setattr(Morph, "__init__", _explicitize_args(Morph.__init__))
