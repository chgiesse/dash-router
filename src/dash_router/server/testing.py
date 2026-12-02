from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..components import ChildContainer, RootContainer
from .core.execution import NavigationAbort, PatchUpdate, execute_plan
from .core.matcher import TransitionPlan, plan_transition
from .core.tree import RouteNode, RouteTree
from .hooks import Deny, NavigationContext, build_navigation_context
from .redirect import Redirect
from .router import _MAX_REDIRECT_HOPS, DashRouter
from .types import ComponentTree, NavigationSource, RenderMode


@dataclass(frozen=True)
class NavigationResult:
    """Result of `await RouteTester.navigate(old, new)` with lifecycle hooks & guards evaluated."""

    url: str
    plan: TransitionPlan
    context: NavigationContext
    outcome: Deny | Redirect | None = None
    denied_nodes: dict[str, ComponentTree] = field(default_factory=dict)
    updates: list[PatchUpdate] = field(default_factory=list)


@dataclass(frozen=True)
class TransitionResult:
    """Inspection & assertion handle returned by `RouteTester.transition(old, new)`."""

    tree: RouteTree
    plan: TransitionPlan
    router: DashRouter | None = None

    @property
    def matched(self) -> bool:
        return self.plan.matched

    @property
    def segments(self) -> list[str]:
        """Node ids rendered by the transition."""
        return self.plan.segments

    @property
    def targets(self) -> list[str | dict[str, str]]:
        """Container ids patched by the transition."""
        return self.plan.targets

    @property
    def modes(self) -> dict[str, RenderMode]:
        """Render mode (`page`, `default` or `empty`) of every touched node."""
        return self.plan.modes

    @property
    def vars(self) -> dict[str, dict[str, Any]]:
        """Variables (`{**query_params, **path_vars}`) passed to each rendered node."""
        return self.plan.node_vars

    def vars_for(self, node_id: str) -> dict[str, Any]:
        return self.vars[node_id]

    async def render(self, *, run_hooks: bool = False) -> list[PatchUpdate]:
        if not run_hooks:
            return await execute_plan(self.tree, self.plan)
        tester = RouteTester(self.router if self.router is not None else self.tree)
        nav = await tester.navigate(self.plan.old_url, self.plan.new_url)
        return nav.updates


class RouteTester:
    """`(old_url, new_url) -> expected segments` test harness for a `DashRouter` or `RouteTree`."""

    def __init__(self, target: DashRouter | RouteTree) -> None:
        self.router: DashRouter | None = target if isinstance(target, DashRouter) else None
        self.tree: RouteTree = target.tree if isinstance(target, DashRouter) else target

    @classmethod
    def from_spec(cls, spec: Mapping[str, Any]) -> "RouteTester":
        return cls(RouteTree.from_spec(spec))

    @classmethod
    def from_folder(cls, pages_folder: str | Path, ignore_empty_folders: bool = False) -> "RouteTester":
        return cls(RouteTree.from_folder(pages_folder, ignore_empty_folders=ignore_empty_folders))

    def transition(
        self,
        old: str | None,
        new: str,
        *,
        extra_inputs: Mapping[str, Any] | None = None,
        prev_extra_inputs: Mapping[str, Any] | None = None,
    ) -> TransitionResult:
        return TransitionResult(
            self.tree,
            plan_transition(self.tree, old, new, extra_inputs, prev_extra_inputs),
            router=self.router,
        )

    async def navigate(
        self,
        old: str | None,
        new: str,
        *,
        extra_inputs: Mapping[str, Any] | None = None,
        prev_extra_inputs: Mapping[str, Any] | None = None,
        source: NavigationSource = "navigate",
        _redirect_depth: int = 0,
    ) -> NavigationResult:
        """Execute a transition including `before_navigate`, `before_node`, per-route guards, `on_error`, and `after_navigate`."""
        router = self.router if self.router is not None else DashRouter(tree=self.tree, generate_stubs=False)
        plan = plan_transition(self.tree, old, new, extra_inputs, prev_extra_inputs)
        ctx = build_navigation_context(
            self.tree,
            new,
            plan.new_tree,
            source=source,
            extra=extra_inputs,
            committed_url=old,
        )

        async def _finish_outcome(outcome: Deny | Redirect) -> NavigationResult:
            if isinstance(outcome, Redirect):
                if outcome.external:
                    return NavigationResult(url=new, plan=plan, context=ctx, outcome=outcome)
                if _redirect_depth >= _MAX_REDIRECT_HOPS:
                    raise RuntimeError(
                        f"Maximum redirect depth ({_MAX_REDIRECT_HOPS}) exceeded while redirecting to {str(outcome.url)!r}."
                    )
                target = str(outcome.url)
                parts = urlsplit(target)
                if parts.scheme or parts.netloc:
                    raise ValueError(
                        f"SPA Redirect only supports app-relative URLs (use external=True for full URLs), got {target!r}."
                    )
                return await self.navigate(
                    old,
                    target,
                    extra_inputs=extra_inputs,
                    prev_extra_inputs=prev_extra_inputs,
                    source="redirect",
                    _redirect_depth=_redirect_depth + 1,
                )
            target_kind = outcome.target
            if target_kind == "node":
                target_kind = "shell" if self.tree.root_shell_id is not None else "root"
            if target_kind == "shell" and self.tree.root_shell_id is not None:
                cid: Any = ChildContainer.ids.container(self.tree.root_shell_id)
            else:
                cid = RootContainer.ids.container
            return NavigationResult(
                url=new,
                plan=plan,
                context=ctx,
                outcome=outcome,
                updates=[PatchUpdate(cid, outcome.content)],
            )

        nav_outcome = await router._run_before_navigate(ctx)
        if nav_outcome is not None:
            return await _finish_outcome(nav_outcome)

        denied_nodes: dict[str, ComponentTree] = {}
        if plan.new_tree is not None:
            node_outcome, denied_nodes = await router._evaluate_matched_guards(ctx, plan.new_tree)
            if node_outcome is not None:
                return await _finish_outcome(node_outcome)

        async def _error_handler(node: RouteNode, exc: BaseException, _vars: dict[str, Any]) -> Any:
            return await router._run_on_error(replace(ctx, node=node), exc, default_target="node")

        try:
            updates = await execute_plan(
                self.tree,
                plan,
                not_found_layout=router.not_found_layout,
                denied_nodes=denied_nodes or None,
                error_handler=_error_handler if router._on_error_hooks else None,
            )
        except NavigationAbort as abort:
            return await _finish_outcome(abort.outcome)

        await router._run_after_navigate(ctx)
        return NavigationResult(
            url=new,
            plan=plan,
            context=ctx,
            outcome=None,
            denied_nodes=denied_nodes,
            updates=updates,
        )

    def assert_routes(
        self,
        old: str | None,
        new: str,
        expected: Iterable[str],
        *,
        ordered: bool = False,
        extra_inputs: Mapping[str, Any] | None = None,
        prev_extra_inputs: Mapping[str, Any] | None = None,
        expected_modes: Mapping[str, RenderMode] | None = None,
        expected_vars: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> TransitionResult:
        result = self.transition(old, new, extra_inputs=extra_inputs, prev_extra_inputs=prev_extra_inputs)
        label = f"Transition {old!r} -> {new!r}"
        _check_segments(result, list(expected), ordered, label)
        for node_id, mode in (expected_modes or {}).items():
            _check_equal(result.modes.get(node_id), mode, f"{label} mode of '{node_id}' (all: {result.modes})")
        for node_id, variables in (expected_vars or {}).items():
            if node_id not in result.vars:
                raise AssertionError(f"{label}: '{node_id}' was not rendered (rendered: {result.segments})")
            actual = result.vars[node_id]
            for key, value in variables.items():
                _check_equal(actual.get(key), value, f"{label} var '{node_id}[{key!r}]' (all: {actual})")
        return result


def assert_transition(
    target: DashRouter | RouteTree | RouteTester,
    old: str | None,
    new: str,
    expected: Iterable[str],
    **checks: Any,
) -> TransitionResult:
    """Shortcut for `RouteTester(target).assert_routes(old, new, expected, **checks)`."""
    tester = target if isinstance(target, RouteTester) else RouteTester(target)
    return tester.assert_routes(old, new, expected, **checks)


def _check_segments(result: TransitionResult, expected: list[str], ordered: bool, label: str) -> None:
    actual = result.segments
    if len(actual) != len(set(actual)):
        raise AssertionError(f"{label} rendered duplicate segments: {actual}")
    if ordered:
        _check_equal(actual, expected, f"{label} segment order (targets: {result.targets})")
    elif set(actual) != set(expected):
        raise AssertionError(
            f"{label} segments mismatch:\n"
            f"  missing:    {sorted(set(expected) - set(actual))}\n"
            f"  unexpected: {sorted(set(actual) - set(expected))}\n"
            f"  matched:    {result.matched}\n"
            f"  targets:    {result.targets}"
        )


def _check_equal(actual: Any, expected: Any, what: str) -> None:
    if actual != expected:
        raise AssertionError(f"{what}: expected {expected!r}, got {actual!r}")
