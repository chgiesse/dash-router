import React from 'react';
import { captureMorphs, flushPendingMorph, MorphSnapshot, startMorph } from './morph';

export const LAZY_READY_EVENT = 'dash-router:lazy-ready';
export const ENABLE_FADE = false;
export const HOLD_DIM_DELAY_MS = 400;
export const HOLD_DIM_OPACITY = '0.55';
export const CROSS_FADE_MS = 180;
export const HOLD_SAFETY_MS = 15000;

export function stringifyDashId(id: unknown): string | undefined {
    if (id === undefined || id === null) return undefined;
    if (typeof id === 'string') return id;
    if (typeof id === 'object') {
        const obj = id as Record<string, unknown>;
        const sorted: Record<string, unknown> = {};
        Object.keys(obj)
            .sort()
            .forEach((k) => {
                sorted[k] = obj[k];
            });
        return JSON.stringify(sorted);
    }
    return String(id);
}

export function extractPassThroughProps(props: Record<string, any>): Record<string, any> {
    const out: Record<string, any> = {};
    for (const key of Object.keys(props)) {
        if (key.startsWith('data-') || key.startsWith('aria-') || key === 'tabIndex') {
            out[key] = props[key];
        }
    }
    return out;
}

export function stripIds(root: HTMLElement): void {
    root.removeAttribute('id');
    const withIds = root.querySelectorAll('[id]');
    for (let i = 0; i < withIds.length; i++) {
        withIds[i].removeAttribute('id');
    }
    // A held copy of the old page must never be taken for a morph target.
    root.removeAttribute('data-morph');
    const morphs = root.querySelectorAll('[data-morph]');
    for (let i = 0; i < morphs.length; i++) {
        morphs[i].removeAttribute('data-morph');
    }
}

export function prefersReducedMotion(): boolean {
    return (
        typeof window !== 'undefined' &&
        typeof window.matchMedia === 'function' &&
        window.matchMedia('(prefers-reduced-motion: reduce)').matches
    );
}

export function isPendingLazyNode(el: Element | null): boolean {
    if (!el) return false;
    return (
        el.hasAttribute('data-route') &&
        el.getAttribute('data-lazy-resolved') !== 'true'
    );
}

export function hasPendingLazyChild(contentEl: HTMLElement | null): boolean {
    if (!contentEl) return false;
    return isPendingLazyNode(contentEl.firstElementChild);
}

export function isIncomingLazyChild(children: React.ReactNode): boolean {
    const child = Array.isArray(children) ? children[0] : children;
    if (!child || typeof child !== 'object') return false;
    const props = (child as any).props;
    if (props?.['data-route']) return true;
    const path = props?.componentPath;
    const getLayout = (window as any)?.dash_component_api?.getLayout;
    if (Array.isArray(path) && typeof getLayout === 'function') {
        const layout = getLayout(path);
        return layout?.type === 'LazyContainer' && Boolean(layout?.props?.['data-route']);
    }
    const dash2Layout = props?._dashprivate_layout;
    if (dash2Layout) {
        return dash2Layout.type === 'LazyContainer' && Boolean(dash2Layout.props?.['data-route']);
    }
    return false;
}

export function hasVisibleContent(contentEl: HTMLElement | null): boolean {
    if (!contentEl) return false;
    for (let i = 0; i < contentEl.childNodes.length; i++) {
        const node = contentEl.childNodes[i];
        if (node.nodeType === 1) return true;
        if (node.nodeType === 3 && node.textContent && node.textContent.trim() !== '') {
            return true;
        }
    }
    return false;
}

export interface TransitionProps {
    id?: string | Record<string, any>;
    children?: React.ReactNode;
    className?: string;
    style?: Record<string, string | number>;
    morph?: boolean;
    [key: string]: any;
}

export interface CrossFadeSnapshot {
    clone?: HTMLElement;
    prevHeight?: number;
    keepExistingHold?: boolean;
    morphs?: MorphSnapshot;
}

/**
 * Shared class-component helper for SlotContainer and ChildContainer:
 * - Holds the previous rendered DOM while an incoming LazyContainer is still loading
 *   (no dim for the first 120ms, subtle 0.55 dim after 120ms, zero skeleton flash).
 * - Cross-fades smoothly between outgoing and incoming DOM over 180ms when ready.
 */
export class LazyContainerBase extends React.Component<TransitionProps> {
    private rootRef = React.createRef<HTMLDivElement>();
    private contentRef = React.createRef<HTMLDivElement>();
    private resolved = false;
    private overlay: HTMLElement | null = null;
    private savedPosition: string | null = null;
    private fadeTimer: ReturnType<typeof setTimeout> | null = null;

    componentWillUnmount(): void {
        this.cleanupFade();
    }

    getSnapshotBeforeUpdate(prevProps: TransitionProps): { clone: HTMLElement } | null {
        if (this.resolved || prevProps.children === this.props.children) return null;
        const content = this.contentRef.current;
        if (!content || !hasVisibleContent(content) || prefersReducedMotion()) return null;

        const clone = content.cloneNode(true) as HTMLElement;
        stripIds(clone);
        clone.style.display = 'block';
        clone.style.width = '100%';
        return { clone };
    }

    componentDidUpdate(
        prevProps: TransitionProps,
        _prevState: unknown,
        snapshot: { clone: HTMLElement } | null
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
        flushPendingMorph();

        // If an enclosing SlotContainer/ChildContainer already held the previous page
        // and cross-faded it, skip a second skeleton fade underneath.
        if (!ENABLE_FADE || evt.detail.handled || !snapshot?.clone || prefersReducedMotion()) {
            return;
        }

        this.runCrossFade(root, content, snapshot.clone);
    }

    private runCrossFade(root: HTMLElement, content: HTMLElement, clone: HTMLElement): void {
        this.cleanupFade();

        if (this.savedPosition === null) {
            this.savedPosition = root.style.position;
        }
        if (getComputedStyle(root).position === 'static') {
            root.style.position = 'relative';
        }
        root.style.overflow = 'hidden';

        clone.setAttribute('aria-hidden', 'true');
        clone.style.position = 'absolute';
        clone.style.top = '0';
        clone.style.left = '0';
        clone.style.right = '0';
        clone.style.pointerEvents = 'none';
        clone.style.zIndex = '1';
        clone.style.margin = '0';
        clone.style.opacity = '1';

        content.style.display = 'block';
        content.style.width = '100%';
        content.style.height = '100%';
        content.style.transition = 'none';
        content.style.opacity = '0';

        root.appendChild(clone);
        this.overlay = clone;

        void content.offsetHeight;

        requestAnimationFrame(() => {
            if (this.overlay !== clone) return;
            clone.style.transition = `opacity ${CROSS_FADE_MS}ms ease-out`;
            clone.style.opacity = '0';
            content.style.transition = `opacity ${CROSS_FADE_MS}ms ease-out`;
            content.style.opacity = '1';
        });

        this.fadeTimer = setTimeout(() => {
            this.fadeTimer = null;
            this.cleanupFade();
        }, CROSS_FADE_MS + 30);
    }

    private cleanupFade(): void {
        if (this.fadeTimer) {
            clearTimeout(this.fadeTimer);
            this.fadeTimer = null;
        }
        if (this.overlay && this.overlay.parentNode) {
            this.overlay.parentNode.removeChild(this.overlay);
        }
        this.overlay = null;
        if (this.contentRef.current) {
            this.contentRef.current.style.display = 'contents';
            this.contentRef.current.style.width = '';
            this.contentRef.current.style.height = '';
            this.contentRef.current.style.opacity = '';
            this.contentRef.current.style.transition = '';
        }
        if (this.rootRef.current) {
            if (this.savedPosition !== null) {
                this.rootRef.current.style.position = this.savedPosition;
                this.savedPosition = null;
            }
            this.rootRef.current.style.overflow = '';
        }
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
                    {children}
                </div>
            </div>
        );
    }
}

export class TransitionContainerBase extends React.Component<TransitionProps> {
    rootRef = React.createRef<HTMLDivElement>();
    contentRef = React.createRef<HTMLDivElement>();

    private overlay: HTMLElement | null = null;
    private holding = false;
    private pendingMorphs: MorphSnapshot | null = null;
    private savedPosition: string | null = null;
    private dimTimer: ReturnType<typeof setTimeout> | null = null;
    private fadeTimer: ReturnType<typeof setTimeout> | null = null;
    private safetyTimer: ReturnType<typeof setTimeout> | null = null;

    componentDidMount(): void {
        this.rootRef.current?.addEventListener(LAZY_READY_EVENT, this.onLazyReady as EventListener);
    }

    componentWillUnmount(): void {
        this.rootRef.current?.removeEventListener(LAZY_READY_EVENT, this.onLazyReady as EventListener);
        this.cleanupAll();
    }

    getSnapshotBeforeUpdate(prevProps: TransitionProps): CrossFadeSnapshot | null {
        if (prevProps.children === this.props.children) return null;

        if (this.holding && this.overlay) {
            return { keepExistingHold: true };
        }

        const root = this.rootRef.current;
        const content = this.contentRef.current;
        if (!root || !content || !hasVisibleContent(content)) return null;

        const morphs = this.props.morph === true ? captureMorphs(content) : undefined;

        // If the previous child itself never finished resolving its initial skeleton,
        // let the next skeleton show directly rather than holding a stale skeleton.
        if (hasPendingLazyChild(content)) return morphs ? { morphs } : null;

        // Avoid cloning potentially huge page DOM unless we actually need an overlay (holding a lazy child or fading).
        if (!ENABLE_FADE && !isIncomingLazyChild(this.props.children)) {
            return morphs ? { morphs } : null;
        }

        const prevHeight = root.getBoundingClientRect().height;
        const clone = content.cloneNode(true) as HTMLElement;
        stripIds(clone);
        clone.style.display = 'block';
        clone.style.width = '100%';
        return { clone, prevHeight, morphs };
    }

    componentDidUpdate(
        prevProps: TransitionProps,
        _prevState: unknown,
        snapshot: CrossFadeSnapshot | null
    ): void {
        if (prevProps.children === this.props.children) return;

        const root = this.rootRef.current;
        const content = this.contentRef.current;
        if (!root || !content) return;

        const incomingLazy = hasPendingLazyChild(content);

        if (snapshot?.keepExistingHold) {
            if (incomingLazy) {
                this.resetSafetyTimer();
            } else {
                this.revealHeldContent();
            }
            return;
        }

        if (!snapshot?.clone) {
            this.cleanupAll();
            if (snapshot?.morphs) startMorph(snapshot.morphs, content);
            return;
        }

        if (incomingLazy) {
            // While holding the previous DOM on screen, `content` holds the hidden skeleton; wait until
            // `revealHeldContent` reveals the real content before running any morph.
            this.startHold(root, content, snapshot.clone, snapshot.prevHeight || 0);
            this.pendingMorphs = snapshot.morphs ?? null;
            return;
        }

        if (snapshot.morphs) startMorph(snapshot.morphs, content);

        if (!hasVisibleContent(content)) {
            this.fadeOutCloneOnly(root, snapshot.clone, 140);
            return;
        }

        this.runCrossFade(root, content, snapshot.clone, CROSS_FADE_MS);
    }

    private onLazyReady = (e: CustomEvent<{ handled?: boolean }>): void => {
        // Only the nearest holding container handles a nested lazy slot; others let it bubble on.
        if (!this.holding) return;
        e.stopPropagation();
        if (e.detail) e.detail.handled = true;
        this.revealHeldContent();
    };

    private startHold(
        root: HTMLElement,
        content: HTMLElement,
        clone: HTMLElement,
        prevHeight: number
    ): void {
        this.cleanupAll();
        this.holding = true;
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

        if (!prefersReducedMotion()) {
            this.dimTimer = setTimeout(() => {
                this.dimTimer = null;
                if (this.overlay) {
                    this.overlay.style.opacity = HOLD_DIM_OPACITY;
                }
            }, HOLD_DIM_DELAY_MS);
        } else {
            clone.style.opacity = HOLD_DIM_OPACITY;
        }

        this.resetSafetyTimer();
    }

    private revealHeldContent(): void {
        const root = this.rootRef.current;
        const content = this.contentRef.current;
        const overlay = this.overlay;
        const morphs = this.pendingMorphs;

        this.clearHoldTimers();
        this.holding = false;
        this.overlay = null;
        this.pendingMorphs = null;

        if (!root || !content) {
            if (overlay && overlay.parentNode) overlay.parentNode.removeChild(overlay);
            return;
        }

        root.style.height = '';

        if (!overlay || !ENABLE_FADE || prefersReducedMotion()) {
            if (overlay && overlay.parentNode) overlay.parentNode.removeChild(overlay);
            this.resetContentStyles(content);
            this.restorePosition(root);
            if (morphs) startMorph(morphs, content);
            return;
        }

        this.animateCrossFade(root, content, overlay, CROSS_FADE_MS);
        if (morphs) startMorph(morphs, content);
    }

    private runCrossFade(
        root: HTMLElement,
        content: HTMLElement,
        clone: HTMLElement,
        durationMs: number
    ): void {
        this.cleanupAll();
        if (!ENABLE_FADE || prefersReducedMotion()) return;

        this.ensurePositioned(root);
        clone.setAttribute('aria-hidden', 'true');
        clone.style.position = 'absolute';
        clone.style.top = '0';
        clone.style.left = '0';
        clone.style.right = '0';
        clone.style.pointerEvents = 'none';
        clone.style.zIndex = '1';
        clone.style.margin = '0';
        clone.style.opacity = '1';

        root.appendChild(clone);
        this.overlay = clone;
        this.animateCrossFade(root, content, clone, durationMs);
    }

    private fadeOutCloneOnly(root: HTMLElement, clone: HTMLElement, durationMs: number): void {
        this.cleanupAll();
        if (!ENABLE_FADE || prefersReducedMotion()) return;

        this.ensurePositioned(root);
        root.style.overflow = 'hidden';
        clone.setAttribute('aria-hidden', 'true');
        clone.style.position = 'absolute';
        clone.style.top = '0';
        clone.style.left = '0';
        clone.style.right = '0';
        clone.style.pointerEvents = 'none';
        clone.style.zIndex = '1';
        clone.style.margin = '0';
        clone.style.opacity = '1';
        clone.style.transition = `opacity ${durationMs}ms ease-out`;

        root.appendChild(clone);
        this.overlay = clone;

        void clone.offsetHeight;
        requestAnimationFrame(() => {
            if (this.overlay === clone) {
                clone.style.opacity = '0';
            }
        });

        this.fadeTimer = setTimeout(() => {
            this.fadeTimer = null;
            this.cleanupAll();
        }, durationMs + 30);
    }

    private animateCrossFade(
        root: HTMLElement,
        content: HTMLElement,
        overlay: HTMLElement,
        durationMs: number
    ): void {
        this.overlay = overlay;
        root.style.overflow = 'hidden';

        content.style.display = 'block';
        content.style.width = '100%';
        content.style.height = '100%';
        content.style.visibility = 'visible';
        content.style.pointerEvents = '';
        content.style.transition = 'none';
        content.style.opacity = '0';

        // Force layout before starting opacity transitions on both layers.
        void content.offsetHeight;

        requestAnimationFrame(() => {
            if (this.overlay !== overlay) return;
            overlay.style.transition = `opacity ${durationMs}ms ease-out`;
            overlay.style.opacity = '0';
            content.style.transition = `opacity ${durationMs}ms ease-out`;
            content.style.opacity = '1';
        });

        this.fadeTimer = setTimeout(() => {
            this.fadeTimer = null;
            this.cleanupAll();
        }, durationMs + 30);
    }

    private ensurePositioned(root: HTMLElement): void {
        if (this.savedPosition === null) {
            this.savedPosition = root.style.position;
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
        root.style.overflow = '';
        root.style.height = '';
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
            if (this.holding) this.revealHeldContent();
        }, HOLD_SAFETY_MS);
    }

    private cleanupAll(): void {
        this.clearHoldTimers();
        if (this.fadeTimer) {
            clearTimeout(this.fadeTimer);
            this.fadeTimer = null;
        }
        this.holding = false;
        this.pendingMorphs = null;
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
                    {children}
                </div>
            </div>
        );
    }
}
