/**
 * Shared-element morph between two route renders, without the View Transitions API.
 *
 * Elements marked `data-morph="<key>"` (optionally `data-morph-child="<selector>"` to measure an inner element)
 * are measured before a container swaps its children. After the swap, every key that exists exactly once in the
 * new DOM gets a fixed-position ghost that flies from the old box to the new one while the real element stays
 * hidden, so scroll containers and `overflow: hidden` cells never clip it. Colours blend from the old look to
 * the new one.
 *
 * Lazy content: a loading skeleton cannot know the keys of the rows it stands in for. Real elements can carry
 * `data-morph-alias="<key>"` (e.g. a row-based key) and the skeleton uses that alias as its `data-morph`. The
 * alias and the real element's look are remembered when the real element is captured, so a later morph back
 * lands on the skeleton right away, takes the remembered look, and stays parked there until the real element
 * streams in underneath; then the ghost fades out.
 *
 * Only `transform` and `opacity` are animated (a moving shell with the old and the new look cross-fading inside
 * it), so the browser runs the flight on the compositor and React work on the main thread cannot make it stutter.
 */

const prefersReducedMotion = () =>
    typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/** Flight duration grows with the distance travelled, within these bounds. */
const MIN_DURATION_MS = 220;
const MAX_DURATION_MS = 340;
const STAGGER_MS = 10;
const PENDING_MS = 2500;
const PARK_MAX_MS = 10000;
const HANDOFF_MS = 120;
/** Standard easing: calm in and out, no overshoot-like long tail. */
const EASING = 'cubic-bezier(0.4, 0, 0.2, 1)';
/** Arc motion: the path bows sideways by this share of the distance travelled (capped), just enough to not look mechanical. */
const ARC_BEND = 0.08;
const ARC_MAX_PX = 32;
const ARC_SAMPLES = 12;
const ROOT_ATTR = 'data-morphing';

/**
 * Keyframes along a quadratic Bézier from the old box (offset dx/dy, scale sx/sy) to the new one.
 * Offsets are uniform in t, so the animation's `easing` still controls the pace along the curve.
 */
function arcKeyframes(dx: number, dy: number, sx: number, sy: number): Keyframe[] {
    const distance = Math.hypot(dx, dy);
    const bend = Math.min(distance * ARC_BEND, ARC_MAX_PX);
    if (bend < 4) return [{ transform: `translate(${dx}px, ${dy}px) scale(${sx}, ${sy})` }, { transform: 'none' }];
    // The bow side flips with the direction of travel, so a return trip retraces the same arc on screen.
    const sign = Math.abs(dx) >= 8 ? -Math.sign(dx) : Math.sign(dy) || 1;
    const cx = dx / 2 + (sign * dy * bend) / distance;
    const cy = dy / 2 - (sign * dx * bend) / distance;
    const frames: Keyframe[] = [];
    for (let i = 0; i <= ARC_SAMPLES; i++) {
        const t = i / ARC_SAMPLES;
        const a = (1 - t) * (1 - t);
        const b = 2 * (1 - t) * t;
        const x = a * dx + b * cx;
        const y = a * dy + b * cy;
        const scaleX = sx + (1 - sx) * t;
        const scaleY = sy + (1 - sy) * t;
        frames.push({ offset: t, transform: `translate(${x}px, ${y}px) scale(${scaleX}, ${scaleY})` });
    }
    return frames;
}

interface MorphLook {
    background: string;
    border: string;
    color: string;
    borderStyle: string;
    borderWidth: string;
    borderRadius: string;
    fontSize: string;
    fontWeight: string;
}

interface MorphRecord {
    rect: DOMRect;
    look: MorphLook;
    /** Element (or clean clone once detached/cached), cloned lazily by `makeLayer` only when a pair matches. */
    node: HTMLElement;
    /** Optional `data-morph-alias` recorded on capture; materialized into `aliasLook` only if this key matches. */
    alias?: string;
}

export interface MorphSnapshot {
    records: Map<string, MorphRecord>;
}

/** key -> alias, and alias -> look of the real element, bounded so long sessions never retain stale DOM. */
const MAX_ALIAS_CACHE = 100;

function detachSnapshot(snapshot: MorphSnapshot): MorphSnapshot {
    const records = new Map<string, MorphRecord>();
    snapshot.records.forEach((record, key) => {
        records.set(key, {
            rect: record.rect,
            look: record.look,
            node: record.node.cloneNode(true) as HTMLElement,
            alias: record.alias,
        });
    });
    return { records };
}

function setBounded<K, V>(map: Map<K, V>, key: K, value: V): void {
    if (map.has(key)) map.delete(key);
    map.set(key, value);
    if (map.size > MAX_ALIAS_CACHE) {
        const oldest = map.keys().next().value;
        if (oldest !== undefined) map.delete(oldest);
    }
}

export interface MorphOptions {
    /** Fixed flight duration in ms. When omitted, duration scales with distance (220–340ms). */
    duration?: number;
    /** CSS easing function for the flight. Default `cubic-bezier(0.4, 0, 0.2, 1)`. */
    easing?: string;
    /** Delay in ms between staggered shared elements. Default `10`. */
    stagger?: number;
}

const flights = new Set<MorphFlight>();
let minAttrUntil = 0;
let attrTimer: ReturnType<typeof setTimeout> | null = null;

function hasAnyActiveFlight(): boolean {
    let found = false;
    flights.forEach((flight) => {
        if (flight.hasActive()) found = true;
    });
    return found;
}

function syncRootAttr(): void {
    const html = document.documentElement;
    if (hasAnyActiveFlight() || Date.now() < minAttrUntil) {
        html.setAttribute(ROOT_ATTR, 'true');
        return;
    }
    html.removeAttribute(ROOT_ATTR);
}

function flashRootAttr(ms: number): void {
    minAttrUntil = Math.max(minAttrUntil, Date.now() + ms);
    document.documentElement.setAttribute(ROOT_ATTR, 'true');
    if (attrTimer) clearTimeout(attrTimer);
    attrTimer = setTimeout(() => {
        attrTimer = null;
        syncRootAttr();
    }, ms);
}

function scopeContains(scope: ParentNode, target?: ParentNode): boolean {
    if (!target || scope === document || scope === target) return true;
    if (typeof Node !== 'undefined' && typeof (scope as Node).contains === 'function' && target instanceof Node) {
        return (scope as Node).contains(target);
    }
    return true;
}

interface MorphTarget {
    root: HTMLElement;
    el: HTMLElement;
}

/** Keys that occur exactly once outside held/cloned overlays. */
function collectTargets(scope: ParentNode): Map<string, MorphTarget> {
    const counts = new Map<string, number>();
    const targets = new Map<string, MorphTarget>();
    const roots = scope.querySelectorAll<HTMLElement>('[data-morph]');
    if (roots.length === 0) return targets;
    const hasHiddenOverlay = scope.querySelector('[aria-hidden="true"]') !== null;
    for (let i = 0; i < roots.length; i++) {
        const root = roots[i];
        if (hasHiddenOverlay && root.closest('[aria-hidden="true"]')) continue;
        const key = root.getAttribute('data-morph');
        if (!key) continue;
        const count = (counts.get(key) || 0) + 1;
        counts.set(key, count);
        if (count > 1) {
            targets.delete(key);
            continue;
        }
        const selector = root.getAttribute('data-morph-child');
        const el = (selector && root.querySelector<HTMLElement>(selector)) || root;
        targets.set(key, { root, el });
    }
    return targets;
}

function isInViewport(rect: DOMRect): boolean {
    return (
        rect.width > 0 &&
        rect.height > 0 &&
        rect.bottom > 0 &&
        rect.right > 0 &&
        rect.top < window.innerHeight &&
        rect.left < window.innerWidth
    );
}

function readLookFromStyle(cs: CSSStyleDeclaration): MorphLook {
    return {
        background: cs.backgroundColor,
        border: cs.borderTopColor,
        color: cs.color,
        borderStyle: cs.borderTopStyle,
        borderWidth: cs.borderTopWidth,
        borderRadius: cs.borderTopLeftRadius,
        fontSize: cs.fontSize,
        fontWeight: cs.fontWeight,
    };
}

function readVisibleLook(el: HTMLElement): MorphLook | null {
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden') return null;
    return readLookFromStyle(cs);
}

/** True if the element already shows something (an svg, an image or a masked icon). */
function hasRenderedContent(el: HTMLElement): boolean {
    return el.querySelector('svg, img, [style*="mask-image"]') !== null;
}

export function captureMorphs(scope: HTMLElement | null): MorphSnapshot | undefined {
    if (!scope || prefersReducedMotion()) return undefined;
    const targets = collectTargets(scope);
    if (targets.size === 0) return undefined;
    const records = new Map<string, MorphRecord>();
    targets.forEach(({ root, el }, key) => {
        // Check geometry before getComputedStyle so off-screen rows skip style resolution completely.
        const rect = el.getBoundingClientRect();
        if (!isInViewport(rect)) return;
        const look = readVisibleLook(el);
        if (!look) return;
        const alias = root.getAttribute('data-morph-alias') || undefined;
        // Defer cloneNode(true) until a morph pair actually matches (or enters pending for a lazy view).
        records.set(key, { rect, look, node: el, alias });
    });
    return records.size > 0 ? { records } : undefined;
}

/** A copy of `source` that fills its ghost shell and carries `look` explicitly (it is out of its parents). */
function makeLayer(source: HTMLElement, look: MorphLook): HTMLElement {
    const layer = source.cloneNode(true) as HTMLElement;
    layer.removeAttribute('id');
    layer.querySelectorAll('[id]').forEach((node) => node.removeAttribute('id'));
    // Enter transitions inside a freshly mounted element (e.g. Mantine's popping step check) may still be at
    // opacity 0; the ghost shows their final state instead.
    layer.querySelectorAll<HTMLElement>('[style]').forEach((node) => {
        node.style.transition = 'none';
        node.style.removeProperty('opacity');
        node.style.removeProperty('transform');
    });
    Object.assign(layer.style, {
        position: 'absolute',
        inset: '0',
        width: 'auto',
        height: 'auto',
        margin: '0',
        boxSizing: 'border-box',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        backgroundColor: look.background,
        borderColor: look.border,
        color: look.color,
        borderStyle: look.borderStyle === 'none' ? 'solid' : look.borderStyle,
        borderWidth: look.borderWidth,
        borderRadius: look.borderRadius,
        fontSize: look.fontSize,
        fontWeight: look.fontWeight,
        transform: 'none',
        transition: 'none',
        visibility: 'visible',
        opacity: '1',
    });
    // Out of .mantine-Stepper-root, Mantine's completed checkmark loses --stepper-icon-color; keep it explicit.
    layer.style.setProperty('--stepper-icon-color', look.color);
    return layer;
}

/** A fixed shell at the target box holding the old look (`from`) and the new look (`to`) stacked. */
function makeGhost(rect: DOMRect, from: HTMLElement, to: HTMLElement): HTMLElement {
    const ghost = document.createElement('div');
    ghost.setAttribute('aria-hidden', 'true');
    ghost.setAttribute('data-morph-ghost', '');
    Object.assign(ghost.style, {
        position: 'fixed',
        left: `${rect.left}px`,
        top: `${rect.top}px`,
        width: `${rect.width}px`,
        height: `${rect.height}px`,
        margin: '0',
        padding: '0',
        border: '0',
        background: 'none',
        boxShadow: 'none',
        pointerEvents: 'none',
        zIndex: '1000',
        transformOrigin: 'center center',
        willChange: 'transform',
        transition: 'none',
        visibility: 'visible',
        opacity: '1',
    });
    ghost.append(from, to);
    return ghost;
}

function parseCssTimeMs(value: string): number {
    const trimmed = value.trim();
    if (!trimmed) return 0;
    return trimmed.endsWith('ms') ? parseFloat(trimmed) || 0 : (parseFloat(trimmed) || 0) * 1000;
}

/** Per-`<Morph>` flight state so sibling `<Morph>` trees fly independently without cancelling each other. */
export class MorphFlight {
    private aliasOf = new Map<string, string>();
    private aliasLook = new Map<string, MorphRecord>();
    private pending: {
        snapshot: MorphSnapshot;
        scope: ParentNode;
        options?: MorphOptions;
        expiresAt: number;
        timer: ReturnType<typeof setTimeout>;
    } | null = null;
    private active: { animations: Animation[]; hidden: HTMLElement[]; keys: Set<string>; cleanup: () => void } | null =
        null;
    private parked: {
        ghosts: HTMLElement[];
        keys: string[];
        scope: ParentNode;
        landed: boolean;
        timer: ReturnType<typeof setTimeout>;
    } | null = null;

    hasActive(): boolean {
        return this.active !== null;
    }

    getActiveKeys(): ReadonlySet<string> | null {
        return this.active ? this.active.keys : null;
    }

    private prune(): void {
        if (!this.pending && !this.active && !this.parked) {
            flights.delete(this);
        }
    }

    private removeParked(): void {
        if (!this.parked) return;
        clearTimeout(this.parked.timer);
        this.parked.ghosts.forEach((g) => g.remove());
        this.parked = null;
        this.prune();
    }

    private cancelActive(): void {
        this.removeParked();
        if (!this.active) return;
        const { animations, cleanup } = this.active;
        this.active = null;
        for (let i = 0; i < animations.length; i++) {
            try {
                animations[i].cancel();
            } catch {
                // already finished
            }
        }
        cleanup();
    }

    /** Fade parked ghosts out once the real elements they stand in for are rendered underneath them. */
    private tryResolveParked(flash = true): void {
        if (!this.parked || !this.parked.landed) return;
        const targets = collectTargets(this.parked.scope);
        if (!this.parked.keys.some((key) => targets.has(key))) return;
        const { ghosts, keys, timer } = this.parked;
        this.parked = null;
        clearTimeout(timer);
        this.prune();
        if (flash) flashRootAttr(320);

        // If the target row (or tbody) is fading into view, wait until it is partway visible before fading the ghost out.
        let fadeDelay = 0;
        for (let i = 0; i < keys.length; i++) {
            const el = targets.get(keys[i])?.el;
            const container = el?.closest('tr, tbody');
            const host =
                container && getComputedStyle(container).animationName !== 'none'
                    ? container
                    : container?.parentElement && getComputedStyle(container.parentElement).animationName !== 'none'
                      ? container.parentElement
                      : null;
            if (host) {
                const cs = getComputedStyle(host);
                const delayMs = parseCssTimeMs(cs.animationDelay);
                const durMs = parseCssTimeMs(cs.animationDuration);
                const anim = host.getAnimations?.()[0];
                const elapsed = anim && typeof anim.currentTime === 'number' ? anim.currentTime : 0;
                fadeDelay = Math.max(0, Math.round(delayMs + durMs * 0.5 - elapsed));
                break;
            }
        }

        ghosts.forEach((ghost) => {
            const fade = ghost.animate([{ opacity: 1 }, { opacity: 0 }], {
                duration: HANDOFF_MS,
                delay: fadeDelay,
                easing: 'ease-out',
                fill: 'forwards',
            });
            fade.finished.then(
                () => ghost.remove(),
                () => ghost.remove()
            );
        });
    }

    /** If the real targets arrive while ghosts are still flying to a stand-in, keep them hidden until landing. */
    private hideRealTargetsDuringFlight(): void {
        if (!this.active || !this.parked || this.parked.landed) return;
        flashRootAttr(320);
        const targets = collectTargets(this.parked.scope);
        this.parked.keys.forEach((key) => {
            const target = targets.get(key);
            if (target && target.el.style.visibility !== 'hidden') {
                target.el.style.visibility = 'hidden';
                this.active!.hidden.push(target.el);
            }
        });
    }

    private clearPending(): void {
        if (!this.pending) return;
        clearTimeout(this.pending.timer);
        this.pending = null;
        this.prune();
    }

    /** Fly ghosts from the recorded boxes to the matching elements in `scope`. Returns false if nothing matched. */
    run(snapshot: MorphSnapshot, scope: ParentNode = document, options?: MorphOptions): boolean {
        if (prefersReducedMotion()) return false;
        const targets = collectTargets(scope);

        interface Pair {
            key: string;
            record: MorphRecord;
            el: HTMLElement;
            /** Landing on a stand-in (skeleton) instead of the real element. */
            standIn: MorphRecord | null;
        }
        const pairs: Pair[] = [];
        snapshot.records.forEach((record, key) => {
            const real = targets.get(key);
            if (real) {
                pairs.push({ key, record, el: real.el, standIn: null });
                return;
            }
            const alias = this.aliasOf.get(key);
            const standIn = alias ? targets.get(alias) : undefined;
            const look = alias ? this.aliasLook.get(alias) : undefined;
            if (standIn && look) pairs.push({ key, record, el: standIn.el, standIn: look });
        });
        if (pairs.length === 0) return false;

        this.cancelActive();

        const animations: Animation[] = [];
        const flyingGhosts: HTMLElement[] = [];
        const parkedGhosts: HTMLElement[] = [];
        const parkedKeys: string[] = [];
        const hidden: HTMLElement[] = [];

        interface Flight {
            pair: Pair;
            rect: DOMRect;
            endLook: MorphLook;
            dx: number;
            dy: number;
            sx: number;
            sy: number;
        }
        const matchedFlights: Flight[] = [];
        pairs.forEach((pair) => {
            const rect = pair.el.getBoundingClientRect();
            if (!isInViewport(rect) || typeof pair.el.animate !== 'function') return;
            const targetLook = readVisibleLook(pair.el);
            if (!targetLook) return;
            const from = pair.record.rect;
            const dx = from.left + from.width / 2 - (rect.left + rect.width / 2);
            const dy = from.top + from.height / 2 - (rect.top + rect.height / 2);
            const sx = from.width / rect.width;
            const sy = from.height / rect.height;
            if (Math.abs(dx) < 1 && Math.abs(dy) < 1 && Math.abs(sx - 1) < 0.01) return;
            // Materialize alias cache only for matched pairs so non-matched rows never clone or retain DOM.
            if (pair.record.alias) {
                setBounded(this.aliasOf, pair.key, pair.record.alias);
                setBounded(this.aliasLook, pair.record.alias, {
                    rect: pair.record.rect,
                    look: pair.record.look,
                    node: pair.record.node.cloneNode(true) as HTMLElement,
                });
            }
            matchedFlights.push({ pair, rect, endLook: pair.standIn ? pair.standIn.look : targetLook, dx, dy, sx, sy });
        });

        // One duration for the whole group, so the shared elements move as one; longer trips take a little longer.
        const distance = matchedFlights.reduce((max, f) => Math.max(max, Math.hypot(f.dx, f.dy)), 0);
        const duration =
            typeof options?.duration === 'number' && Number.isFinite(options.duration) && options.duration > 0
                ? Math.round(options.duration)
                : Math.round(Math.min(MAX_DURATION_MS, Math.max(MIN_DURATION_MS, 200 + distance * 0.2)));
        const easing = options?.easing || EASING;
        const stagger =
            typeof options?.stagger === 'number' && Number.isFinite(options.stagger) && options.stagger >= 0
                ? options.stagger
                : STAGGER_MS;

        const flyingKeys = new Set<string>();
        matchedFlights.forEach(({ pair: { key, record, el, standIn }, rect, endLook, dx, dy, sx, sy }, index) => {
            // On a stand-in the ghost ends in the remembered look of the real element (and shows its content).
            const endNode = standIn ? standIn.node : el;
            const source = hasRenderedContent(endNode) || !hasRenderedContent(record.node) ? endNode : record.node;
            const fromLayer = makeLayer(record.node, record.look);
            const toLayer = makeLayer(source, endLook);
            const ghost = makeGhost(rect, fromLayer, toLayer);
            document.body.appendChild(ghost);
            el.style.visibility = 'hidden';
            hidden.push(el);
            flyingKeys.add(key);
            if (standIn) {
                parkedGhosts.push(ghost);
                parkedKeys.push(key);
            } else {
                flyingGhosts.push(ghost);
            }

            // Transform and opacity only: the compositor runs these even while the main thread is busy rendering.
            const timing: KeyframeAnimationOptions = { duration, delay: index * stagger, easing, fill: 'both' };
            const blend: KeyframeAnimationOptions = { ...timing, duration: Math.round(duration * 0.6) };
            animations.push(
                ghost.animate(arcKeyframes(dx, dy, sx, sy), timing),
                fromLayer.animate([{ opacity: 1 }, { opacity: 0 }], blend),
                toLayer.animate([{ opacity: 0 }, { opacity: 1 }], blend)
            );
        });

        if (animations.length === 0) {
            hidden.forEach((el) => (el.style.visibility = ''));
            return false;
        }

        if (parkedGhosts.length > 0) {
            this.parked = {
                ghosts: parkedGhosts,
                keys: parkedKeys,
                scope,
                landed: false,
                timer: setTimeout(() => this.removeParked(), PARK_MAX_MS),
            };
        }

        const cleanup = () => {
            clearTimeout(safety);
            flyingGhosts.forEach((g) => g.remove());
            hidden.forEach((el) => (el.style.visibility = ''));
            this.prune();
            syncRootAttr();
        };
        const current = { animations, hidden, keys: flyingKeys, cleanup };
        this.active = current;
        flights.add(this);
        syncRootAttr();
        const finish = () => {
            if (this.active !== current) return;
            this.active = null;
            cleanup();
            if (this.parked) {
                this.parked.landed = true;
                this.tryResolveParked(false);
            }
        };
        // Animations don't advance in a hidden tab; never hold state longer than the flight should take.
        const safety = setTimeout(finish, duration + matchedFlights.length * stagger + 1000);
        Promise.all(animations.map((a) => a.finished.catch(() => undefined))).then(finish);
        return true;
    }

    /** Run now if the targets (or their stand-ins) are rendered, otherwise wait only if a lazy boundary is pending. */
    start(snapshot: MorphSnapshot, scope: ParentNode, options?: MorphOptions): void {
        this.clearPending();
        if (this.run(snapshot, scope, options)) return;
        // If nothing matched and there is no unresolved LazyContainer in scope, nothing can arrive later — drop immediately.
        if (scope.querySelector('[data-route]:not([data-lazy-resolved="true"])') === null) return;
        const detached = detachSnapshot(snapshot);
        const timer = setTimeout(() => {
            this.pending = null;
            this.prune();
        }, PENDING_MS);
        this.pending = { snapshot: detached, scope, options, expiresAt: Date.now() + PENDING_MS, timer };
        flights.add(this);
    }

    flush(target?: ParentNode): void {
        if (this.parked && scopeContains(this.parked.scope, target)) {
            this.hideRealTargetsDuringFlight();
            this.tryResolveParked();
        }
        if (!this.pending || !scopeContains(this.pending.scope, target)) return;
        const { snapshot, scope, options, expiresAt } = this.pending;
        if (Date.now() > expiresAt) {
            this.clearPending();
            return;
        }
        if (this.run(snapshot, scope, options)) this.clearPending();
    }

    dispose(): void {
        this.clearPending();
        this.cancelActive();
        flights.delete(this);
        syncRootAttr();
    }
}

const defaultFlight = new MorphFlight();

/** Keys currently flying across active morphs (used by Transition overlays to avoid duplicating flying elements). */
export function getActiveMorphKeys(): ReadonlySet<string> | null {
    let combined: Set<string> | null = null;
    flights.forEach((flight) => {
        const keys = flight.getActiveKeys();
        if (!keys || keys.size === 0) return;
        if (!combined) combined = new Set();
        keys.forEach((k) => combined!.add(k));
    });
    return combined;
}

/** Fly ghosts from the recorded boxes to the matching elements in `scope`. Returns false if nothing matched. */
export function runMorph(
    snapshot: MorphSnapshot,
    scope: ParentNode = document,
    options?: MorphOptions
): boolean {
    return defaultFlight.run(snapshot, scope, options);
}

/** Run now if the targets (or their stand-ins) are rendered, otherwise wait only if a lazy boundary is pending. */
export function startMorph(snapshot: MorphSnapshot, scope: ParentNode, options?: MorphOptions): void {
    defaultFlight.start(snapshot, scope, options);
}

/** Called whenever routed content lands (lazy boundary resolved). */
export function flushPendingMorph(target?: ParentNode): void {
    Array.from(flights).forEach((flight) => {
        flight.flush(target);
    });
}
