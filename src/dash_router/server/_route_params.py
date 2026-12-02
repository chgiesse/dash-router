from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

# Populated by DashRouter when a route tree is built/reloaded so `RouteParams` returns `None`
# for known path parameters that are inactive on the current route while raising `AttributeError`
# for genuine typos.
_KNOWN_PATH_PARAMS: frozenset[str] = frozenset()


def register_known_path_params(names: set[str] | frozenset[str]) -> None:
    """Record the set of path parameter names declared across the active route tree."""
    global _KNOWN_PATH_PARAMS
    _KNOWN_PATH_PARAMS = frozenset(names)


class RouteParams(Mapping[str, Any]):
    """Matched path parameters of a `Url`, supporting both mapping and attribute access."""

    __slots__ = ("_data",)

    def __init__(self, data: Mapping[str, Any] | None = None) -> None:
        self._data: dict[str, Any] = dict(data) if data is not None else {}

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        if name in self._data:
            return self._data[name]
        if name in _KNOWN_PATH_PARAMS:
            return None
        raise AttributeError(f"Unknown route parameter {name!r}")

    def __eq__(self, other: object) -> bool:
        if isinstance(other, RouteParams):
            return self._data == other._data
        if isinstance(other, Mapping):
            return self._data == dict(other)
        return NotImplemented

    def __repr__(self) -> str:
        return f"RouteParams({self._data!r})"
