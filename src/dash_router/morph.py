"""Python helper for ``dash-router`` shared-element morphs (``data-morph*`` attributes)."""

from __future__ import annotations

import inspect
import itertools
from collections.abc import Sequence
from typing import Any

_auto_counter = itertools.count(1)


class MorphGroup:
    """Shared-element morph key builder scoped to one prefix.

    Create once on a shared component or module with ``morph.group()`` (prefix derived automatically
    from the caller's module and line number) or ``morph.group("name")`` (explicit prefix for separate
    modules).
    """

    def __init__(self, prefix: str) -> None:
        self.prefix = prefix

    def key(self, *parts: Any) -> str:
        return ":".join((self.prefix, *(str(p) for p in parts)))

    def alias_key(self, *parts: Any) -> str:
        return ":".join((f"{self.prefix}@alias", *(str(p) for p in parts)))

    def __call__(
        self,
        *parts: Any,
        child: str | None = None,
        alias: Any | Sequence[Any] | None = None,
    ) -> dict[str, Any]:
        """Return ``data-morph*`` props to unpack onto a Dash/Mantine component."""
        props: dict[str, Any] = {"data-morph": self.key(*parts)}
        if child is not None:
            props["data-morph-child"] = child
        if alias is not None:
            alias_parts = alias if isinstance(alias, tuple | list) else (alias,)
            props["data-morph-alias"] = self.alias_key(*alias_parts)
        return props

    def alias(self, *parts: Any, child: str | None = None) -> dict[str, Any]:
        """Return ``data-morph`` props for a ``loading.py`` skeleton matching ``alias=...``."""
        props: dict[str, Any] = {"data-morph": self.alias_key(*parts)}
        if child is not None:
            props["data-morph-child"] = child
        return props


class _MorphNamespace:
    def __call__(
        self,
        *parts: Any,
        child: str | None = None,
        alias: Any | Sequence[Any] | None = None,
    ) -> dict[str, Any]:
        """Return ``data-morph*`` props for a one-off shared element key."""
        if not parts:
            raise ValueError("morph() requires at least one key part.")
        prefix, *rest = parts
        return MorphGroup(str(prefix))(*rest, child=child, alias=alias)

    @staticmethod
    def group(prefix: str | None = None) -> MorphGroup:
        """Create a scoped :class:`MorphGroup`. Omit ``prefix`` to derive one automatically."""
        if prefix is None:
            frame = inspect.currentframe()
            caller = frame.f_back if frame is not None else None
            if caller is not None:
                mod = caller.f_globals.get("__name__", "morph")
                prefix = f"{mod}:{caller.f_lineno}"
            else:
                prefix = f"morph-{next(_auto_counter)}"
        return MorphGroup(prefix)


morph = _MorphNamespace()
