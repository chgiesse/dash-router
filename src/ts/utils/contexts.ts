import React from 'react';
import type { MorphSnapshot } from './morph';
import type { TransitionConfig, TransitionHandle, TransitionSnapshot } from './transition';

export interface MorphCommitToken {
    snapshot: MorphSnapshot;
}

export interface MorphController {
    /** Capture shared elements before DOM mutates (`getSnapshotBeforeUpdate`). */
    beforeSwap(): MorphCommitToken | null;
    /** Run or defer shared-element flights after DOM mutates (`componentDidUpdate`). */
    afterSwap(token: MorphCommitToken, scope: HTMLElement, holding: boolean): void;
    /** Run deferred shared-element flights after a `keepMounted` container reveals its content. */
    afterReveal(token: MorphCommitToken, scope: HTMLElement): void;
}

export interface TransitionController {
    getConfig(): TransitionConfig;
    /** Mark that a nested route container is handling this commit so the outer wrapper does not double-animate. */
    notifyNestedSwap(): void;
    /** Capture outgoing DOM (if needed by the transition mode) before DOM mutates. */
    beforeSwap(root: HTMLElement, content: HTMLElement): TransitionSnapshot | null;
    /** Animate incoming (and optionally outgoing) DOM after DOM mutates. */
    afterSwap(
        root: HTMLElement,
        content: HTMLElement,
        snapshot: TransitionSnapshot | null
    ): TransitionHandle | null;
    /** Animate directly from a `keepMounted` held overlay to the revealed real content. */
    afterReveal(
        root: HTMLElement,
        content: HTMLElement,
        heldOverlay: HTMLElement
    ): TransitionHandle | null;
}

/** Provided by `<Morph>` to the route containers directly wrapped by it. */
export const MorphContext = React.createContext<MorphController | null>(null);

/** Provided by `<Transition>` to the route containers directly wrapped by it. */
export const TransitionContext = React.createContext<TransitionController | null>(null);

/** Passed one hop from a transitioned route container to its direct `LazyContainer` child. */
export const LazyTransitionContext = React.createContext<TransitionController | null>(null);

export interface OverlayController {
    /** True when the enclosing RouteOverlay is closing/closed so clearing containers keep their DOM until close finishes. */
    isClosing(): boolean;
    /** Duration in ms to hold outgoing DOM while the overlay finishes closing. */
    getCloseDuration(): number;
}

/** Provided by `<RouteOverlay>` to route containers inside it (propagates across React portals). */
export const OverlayContext = React.createContext<OverlayController | null>(null);
