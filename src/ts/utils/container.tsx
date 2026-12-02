import React, { useContext } from 'react';
import {
    LazyTransitionContext,
    MorphCommitToken,
    MorphContext,
    MorphController,
    OverlayContext,
    OverlayController,
    TransitionContext,
    TransitionController,
} from './contexts';
import {
    cloneContentElement,
    extractPassThroughProps,
    hasPendingLazyChild,
    hasVisibleContent,
    isIncomingLazyChild,
    LAZY_READY_EVENT,
    prefersReducedMotion,
    stringifyDashId,
} from './dom';
import { flushPendingMorph } from './morph';
import { TransitionHandle, TransitionSnapshot } from './transition';

export const HOLD_DIM_DELAY_MS = 400;
export const HOLD_DIM_OPACITY = '0.55';
export const HOLD_SAFETY_MS = 15000;

export interface RouteContainerProps {
    id?: string | Record<string, any>;
    children?: React.ReactNode;
    className?: string;
    style?: Record<string, string | number>;
    keepMounted?: boolean;
    [key: string]: any;
}

interface InternalRouteContainerProps extends RouteContainerProps {
    _morphCtx: MorphController | null;
    _transitionCtx: TransitionController | null;
    _overlayCtx: OverlayController | null;
}

interface RouteContainerSnapshot {
    keepExistingHold?: boolean;
    holdClone?: HTMLElement;
    closeClone?: HTMLElement;
    closeDuration?: number;
    prevHeight?: number;
    transitionSnapshot?: TransitionSnapshot | null;
    morphToken?: MorphCommitToken | null;
}

function isEmptyChildren(children: React.ReactNode): boolean {
    return (
        children === null ||
        children === undefined ||
        children === false ||
        (Array.isArray(children) && children.length === 0)
    );
}

/**
 * Base container for `ChildContainer` and `SlotContainer`.
 *
 * - Pure route container by default (zero DOM cloning or measurement).
 * - When `keepMounted={true}`, holds previous rendered DOM on screen while an incoming
 *   `LazyContainer` loads underneath, dimming it after `400ms`, and reveals the new
 *   content when `dash-router:lazy-ready` fires.
 * - Participates in enclosing `<Morph>` and `<Transition>` contexts, and resets those
 *   contexts to `null` for deeper child routes (passing `LazyTransitionContext` one hop
 *   to its direct `LazyContainer`).
 */
class RouteContainerBase extends React.Component<InternalRouteContainerProps> {
    private rootRef = React.createRef<HTMLDivElement>();
    private contentRef = React.createRef<HTMLDivElement>();

    private overlay: HTMLElement | null = null;
    private holding = false;
    private pendingMorphToken: MorphCommitToken | null = null;
    private savedPosition: string | null = null;
    private savedHeight: string | null = null;
    private savedOverflow: string | null = null;
    private dimTimer: ReturnType<typeof setTimeout> | null = null;
    private safetyTimer: ReturnType<typeof setTimeout> | null = null;
    private activeTransition: TransitionHandle | null = null;
    private holdTimeoutMs = HOLD_SAFETY_MS;
    private holdOnTimeout: 'reveal' | 'cleanup' = 'reveal';

    componentDidMount(): void {
        this.rootRef.current?.addEventListener(LAZY_READY_EVENT, this.onLazyReady as EventListener);
    }

    componentWillUnmount(): void {
        this.rootRef.current?.removeEventListener(LAZY_READY_EVENT, this.onLazyReady as EventListener);
        this.cancelTransition();
        this.cleanupHold();
    }

    getSnapshotBeforeUpdate(prevProps: InternalRouteContainerProps): RouteContainerSnapshot | null {
        if (prevProps.children === this.props.children) return null;

        this.props._transitionCtx?.notifyNestedSwap();
        this.cancelTransition();

        if (this.holding && this.overlay) {
            return { keepExistingHold: true };
        }

        const root = this.rootRef.current;
        const content = this.contentRef.current;
        if (!root || !content) return null;

        const visible = hasVisibleContent(content);

        const overlayCtx = this.props._overlayCtx;
        const closeDuration = overlayCtx?.getCloseDuration() ?? 0;
        if (
            overlayCtx &&
            overlayCtx.isClosing() &&
            visible &&
            isEmptyChildren(this.props.children) &&
            closeDuration > 0 &&
            !hasPendingLazyChild(content)
        ) {
            const prevHeight = root.getBoundingClientRect().height;
            const closeClone = cloneContentElement(root, content);
            return { closeClone, prevHeight, closeDuration };
        }

        const morphToken = visible && this.props._morphCtx ? this.props._morphCtx.beforeSwap() : null;

        // If the previous child itself never finished resolving its initial skeleton,
        // let the next skeleton show directly rather than holding a stale skeleton.
        if (hasPendingLazyChild(content)) {
            return morphToken ? { morphToken } : null;
        }

        const shouldHold =
            Boolean(this.props.keepMounted) && visible && isIncomingLazyChild(this.props.children);
        if (shouldHold) {
            const prevHeight = root.getBoundingClientRect().height;
            const holdClone = cloneContentElement(root, content);
            return { holdClone, prevHeight, morphToken };
        }

        const transitionSnapshot = this.props._transitionCtx
            ? this.props._transitionCtx.beforeSwap(root, content)
            : null;

        if (!morphToken && !transitionSnapshot) return null;
        return { transitionSnapshot, morphToken };
    }

    componentDidUpdate(
        prevProps: InternalRouteContainerProps,
        _prevState: unknown,
        snapshot: RouteContainerSnapshot | null
    ): void {
        if (prevProps.children === this.props.children) return;

        const root = this.rootRef.current;
        const content = this.contentRef.current;
        if (!root || !content) return;

        const incomingLazy = hasPendingLazyChild(content);

        if (snapshot?.keepExistingHold) {
            if (this.holdOnTimeout === 'cleanup') {
                if (!this.isClosingEmpty()) {
                    this.cleanupHold();
                }
            } else if (incomingLazy) {
                this.resetSafetyTimer();
            } else if (!this.isClosingEmpty()) {
                this.revealHeldContent();
            }
            return;
        }

        if (snapshot?.closeClone) {
            this.startHold(root, content, snapshot.closeClone, snapshot.prevHeight || 0, {
                dim: false,
                timeoutMs: snapshot.closeDuration,
                onTimeout: 'cleanup',
            });
            return;
        }

        if (snapshot?.holdClone && incomingLazy) {
            this.startHold(root, content, snapshot.holdClone, snapshot.prevHeight || 0);
            this.pendingMorphToken = snapshot.morphToken ?? null;
            if (snapshot.morphToken && this.props._morphCtx) {
                this.props._morphCtx.afterSwap(snapshot.morphToken, content, true);
            }
            return;
        }

        if (snapshot?.holdClone && snapshot.holdClone.parentNode) {
            snapshot.holdClone.parentNode.removeChild(snapshot.holdClone);
        }

        this.cleanupHold();

        // Run Morph before Transition so Morph measures final layout rects before any CSS/WAAPI transform.
        if (snapshot?.morphToken && this.props._morphCtx) {
            this.props._morphCtx.afterSwap(snapshot.morphToken, content, false);
        }

        if (snapshot?.transitionSnapshot && this.props._transitionCtx) {
            this.activeTransition = this.props._transitionCtx.afterSwap(
                root,
                content,
                snapshot.transitionSnapshot
            );
        }
    }

    private onLazyReady = (e: CustomEvent<{ handled?: boolean }>): void => {
        // Only the nearest holding container handles a nested lazy slot; others let it bubble on.
        if (!this.holding) return;
        e.stopPropagation();
        if (e.detail) e.detail.handled = true;
        this.revealHeldContent();
    };

    /** True while an enclosing `RouteOverlay` is closing and the new children are empty. */
    private isClosingEmpty(): boolean {
        return Boolean(this.props._overlayCtx?.isClosing()) && isEmptyChildren(this.props.children);
    }

    private startHold(
        root: HTMLElement,
        content: HTMLElement,
        clone: HTMLElement,
        prevHeight: number,
        opts: { dim?: boolean; timeoutMs?: number; onTimeout?: 'reveal' | 'cleanup' } = {}
    ): void {
        const { dim = true, timeoutMs = HOLD_SAFETY_MS, onTimeout = 'reveal' } = opts;
        this.cleanupHold();
        this.holding = true;
        this.holdTimeoutMs = timeoutMs;
        this.holdOnTimeout = onTimeout;
        this.ensurePositioned(root);
        if (prevHeight > 0) {
            root.style.height = `${prevHeight}px`;
            root.style.overflow = 'hidden';
        }

        content.style.display = 'block';
        content.style.width = '100%';
        content.style.visibility = 'hidden';
        content.style.opacity = '0';
        content.style.pointerEvents = 'none';

        clone.setAttribute('aria-hidden', 'true');
        clone.style.position = 'absolute';
        clone.style.top = '0';
        clone.style.left = '0';
        clone.style.right = '0';
        clone.style.pointerEvents = 'none';
        clone.style.zIndex = '1';
        clone.style.margin = '0';
        clone.style.opacity = '1';
        clone.style.transition = prefersReducedMotion() ? 'none' : 'opacity 150ms ease';

        root.appendChild(clone);
        this.overlay = clone;

        if (dim && !prefersReducedMotion()) {
            this.dimTimer = setTimeout(() => {
                this.dimTimer = null;
                if (this.overlay) {
                    this.overlay.style.opacity = HOLD_DIM_OPACITY;
                }
            }, HOLD_DIM_DELAY_MS);
        } else if (dim) {
            clone.style.opacity = HOLD_DIM_OPACITY;
        }

        this.resetSafetyTimer();
    }

    private revealHeldContent(): void {
        const root = this.rootRef.current;
        const content = this.contentRef.current;
        const overlay = this.overlay;
        const morphToken = this.pendingMorphToken;

        this.clearHoldTimers();
        this.holding = false;
        this.overlay = null;
        this.pendingMorphToken = null;

        if (!root || !content) {
            if (overlay && overlay.parentNode) overlay.parentNode.removeChild(overlay);
            return;
        }

        // Detach held overlay & restore hold root styles cleanly before running Morph / Transition.
        if (overlay && overlay.parentNode) {
            overlay.parentNode.removeChild(overlay);
        }
        this.resetContentStyles(content);
        this.restorePosition(root);

        if (morphToken && this.props._morphCtx) {
            this.props._morphCtx.afterReveal(morphToken, content);
        }

        if (overlay && this.props._transitionCtx) {
            this.activeTransition = this.props._transitionCtx.afterReveal(root, content, overlay);
        }
    }

    private ensurePositioned(root: HTMLElement): void {
        if (this.savedPosition === null) {
            this.savedPosition = root.style.position;
            this.savedHeight = root.style.height;
            this.savedOverflow = root.style.overflow;
        }
        if (getComputedStyle(root).position === 'static') {
            root.style.position = 'relative';
        }
    }

    private restorePosition(root: HTMLElement): void {
        if (this.savedPosition !== null) {
            root.style.position = this.savedPosition;
            this.savedPosition = null;
        }
        if (this.savedOverflow !== null) {
            root.style.overflow = this.savedOverflow;
            this.savedOverflow = null;
        }
        if (this.savedHeight !== null) {
            root.style.height = this.savedHeight;
            this.savedHeight = null;
        }
    }

    private resetContentStyles(content: HTMLElement): void {
        content.style.display = 'contents';
        content.style.width = '';
        content.style.height = '';
        content.style.visibility = '';
        content.style.opacity = '';
        content.style.transition = '';
        content.style.pointerEvents = '';
    }

    private clearHoldTimers(): void {
        if (this.dimTimer) {
            clearTimeout(this.dimTimer);
            this.dimTimer = null;
        }
        if (this.safetyTimer) {
            clearTimeout(this.safetyTimer);
            this.safetyTimer = null;
        }
    }

    private resetSafetyTimer(): void {
        if (this.safetyTimer) clearTimeout(this.safetyTimer);
        this.safetyTimer = setTimeout(() => {
            this.safetyTimer = null;
            if (!this.holding) return;
            if (this.holdOnTimeout === 'cleanup') {
                this.cleanupHold();
            } else {
                this.revealHeldContent();
            }
        }, this.holdTimeoutMs);
    }

    private cancelTransition(): void {
        if (this.activeTransition) {
            this.activeTransition.cancel();
            this.activeTransition = null;
        }
    }

    private cleanupHold(): void {
        this.clearHoldTimers();
        this.holding = false;
        this.pendingMorphToken = null;
        if (this.overlay && this.overlay.parentNode) {
            this.overlay.parentNode.removeChild(this.overlay);
        }
        this.overlay = null;
        if (this.contentRef.current) {
            this.resetContentStyles(this.contentRef.current);
        }
        if (this.rootRef.current) {
            this.restorePosition(this.rootRef.current);
        }
    }

    render(): React.ReactNode {
        const { id, children, className, style, _transitionCtx } = this.props;
        const passThrough = extractPassThroughProps(this.props);
        return (
            <div
                ref={this.rootRef}
                id={stringifyDashId(id)}
                className={className}
                style={style}
                {...passThrough}
            >
                <div ref={this.contentRef} style={{ display: 'contents' }}>
                    <OverlayContext.Provider value={null}>
                        <MorphContext.Provider value={null}>
                            <TransitionContext.Provider value={null}>
                                <LazyTransitionContext.Provider value={_transitionCtx}>
                                    {children}
                                </LazyTransitionContext.Provider>
                            </TransitionContext.Provider>
                        </MorphContext.Provider>
                    </OverlayContext.Provider>
                </div>
            </div>
        );
    }
}

export function RouteContainer(props: RouteContainerProps): React.ReactElement {
    const morphCtx = useContext(MorphContext);
    const transitionCtx = useContext(TransitionContext);
    const overlayCtx = useContext(OverlayContext);
    return (
        <RouteContainerBase
            {...props}
            _morphCtx={morphCtx}
            _transitionCtx={transitionCtx}
            _overlayCtx={overlayCtx}
        />
    );
}

interface InternalLazyContainerProps extends RouteContainerProps {
    _transitionCtx: TransitionController | null;
}

class LazyContainerBase extends React.Component<InternalLazyContainerProps> {
    private rootRef = React.createRef<HTMLDivElement>();
    private contentRef = React.createRef<HTMLDivElement>();
    private resolved = false;
    private activeTransition: TransitionHandle | null = null;

    componentWillUnmount(): void {
        if (this.activeTransition) {
            this.activeTransition.cancel();
            this.activeTransition = null;
        }
    }

    getSnapshotBeforeUpdate(prevProps: InternalLazyContainerProps): TransitionSnapshot | null {
        if (this.resolved || prevProps.children === this.props.children) return null;
        if (!this.props._transitionCtx) return null;
        const root = this.rootRef.current;
        const content = this.contentRef.current;
        if (!root || !content) return null;
        return this.props._transitionCtx.beforeSwap(root, content);
    }

    componentDidUpdate(
        prevProps: InternalLazyContainerProps,
        _prevState: unknown,
        snapshot: TransitionSnapshot | null
    ): void {
        if (this.resolved || prevProps.children === this.props.children) return;
        this.resolved = true;

        const root = this.rootRef.current;
        const content = this.contentRef.current;
        if (!root || !content) return;

        root.setAttribute('data-lazy-resolved', 'true');

        const evt = new CustomEvent(LAZY_READY_EVENT, {
            bubbles: true,
            detail: { handled: false },
        });
        root.dispatchEvent(evt);
        flushPendingMorph(root);

        // If an enclosing `keepMounted` container already held the previous view and handled the reveal,
        // skip a second skeleton transition underneath.
        if (evt.detail.handled || !this.props._transitionCtx || !snapshot) {
            if (snapshot?.clone && snapshot.clone.parentNode) {
                snapshot.clone.parentNode.removeChild(snapshot.clone);
            }
            return;
        }

        this.activeTransition = this.props._transitionCtx.afterSwap(root, content, snapshot);
    }

    render(): React.ReactNode {
        const { id, children, className, style } = this.props;
        const passThrough = extractPassThroughProps(this.props);
        return (
            <div
                ref={this.rootRef}
                id={stringifyDashId(id)}
                className={className}
                style={style}
                {...passThrough}
            >
                <div ref={this.contentRef} style={{ display: 'contents' }}>
                    <LazyTransitionContext.Provider value={null}>
                        {children}
                    </LazyTransitionContext.Provider>
                </div>
            </div>
        );
    }
}

export function LazyContainerBoundary(props: RouteContainerProps): React.ReactElement {
    const transitionCtx = useContext(LazyTransitionContext);
    return <LazyContainerBase {...props} _transitionCtx={transitionCtx} />;
}
