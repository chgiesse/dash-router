import { cloneContentElement, hasVisibleContent, prefersReducedMotion } from './dom';
import { getActiveMorphKeys } from './morph';

export type TransitionType =
    | 'fade'
    | 'fade-up'
    | 'fade-down'
    | 'slide-left'
    | 'slide-right'
    | 'scale'
    | 'none';

export type TransitionMode = 'cross-fade' | 'enter';

export interface TransitionConfig {
    type: TransitionType;
    duration: number;
    easing: string;
    mode: TransitionMode;
    disabled: boolean;
}

export interface TransitionSnapshot {
    clone?: HTMLElement;
}

export interface TransitionHandle {
    cancel(): void;
}

interface SavedRootStyles {
    position: string;
    overflow: string;
    display: string;
}

function getKeyframes(type: TransitionType, startExitOpacity = 1): { enter: Keyframe[]; exit: Keyframe[] } {
    switch (type) {
        case 'fade-up':
            return {
                enter: [
                    { opacity: 0, transform: 'translateY(8px)' },
                    { opacity: 1, transform: 'translateY(0)' },
                ],
                exit: [
                    { opacity: startExitOpacity, transform: 'translateY(0)' },
                    { opacity: 0, transform: 'translateY(-4px)' },
                ],
            };
        case 'fade-down':
            return {
                enter: [
                    { opacity: 0, transform: 'translateY(-8px)' },
                    { opacity: 1, transform: 'translateY(0)' },
                ],
                exit: [
                    { opacity: startExitOpacity, transform: 'translateY(0)' },
                    { opacity: 0, transform: 'translateY(4px)' },
                ],
            };
        case 'slide-left':
            return {
                enter: [
                    { opacity: 0, transform: 'translateX(16px)' },
                    { opacity: 1, transform: 'translateX(0)' },
                ],
                exit: [
                    { opacity: startExitOpacity, transform: 'translateX(0)' },
                    { opacity: 0, transform: 'translateX(-16px)' },
                ],
            };
        case 'slide-right':
            return {
                enter: [
                    { opacity: 0, transform: 'translateX(-16px)' },
                    { opacity: 1, transform: 'translateX(0)' },
                ],
                exit: [
                    { opacity: startExitOpacity, transform: 'translateX(0)' },
                    { opacity: 0, transform: 'translateX(16px)' },
                ],
            };
        case 'scale':
            return {
                enter: [
                    { opacity: 0, transform: 'scale(0.98)' },
                    { opacity: 1, transform: 'scale(1)' },
                ],
                exit: [
                    { opacity: startExitOpacity, transform: 'scale(1)' },
                    { opacity: 0, transform: 'scale(0.98)' },
                ],
            };
        case 'fade':
        default:
            return {
                enter: [{ opacity: 0 }, { opacity: 1 }],
                exit: [{ opacity: startExitOpacity }, { opacity: 0 }],
            };
    }
}

function isEnabled(config: TransitionConfig): boolean {
    return !config.disabled && config.type !== 'none' && config.duration > 0 && !prefersReducedMotion();
}

export function captureTransitionSnapshot(
    root: HTMLElement,
    content: HTMLElement,
    config: TransitionConfig
): TransitionSnapshot | null {
    if (!isEnabled(config)) return null;
    if (config.mode === 'enter' || !hasVisibleContent(content)) {
        return {};
    }
    return { clone: cloneContentElement(root, content) };
}

function prepareRootForOverlay(root: HTMLElement): SavedRootStyles {
    const saved: SavedRootStyles = {
        position: root.style.position,
        overflow: root.style.overflow,
        display: root.style.display,
    };
    const cs = getComputedStyle(root);
    if (cs.display === 'contents') {
        root.style.display = 'block';
    }
    if (getComputedStyle(root).position === 'static') {
        root.style.position = 'relative';
    }
    root.style.overflow = 'hidden';
    return saved;
}

function restoreRootStyles(root: HTMLElement, saved: SavedRootStyles | null): void {
    if (!saved) return;
    root.style.position = saved.position;
    root.style.overflow = saved.overflow;
    root.style.display = saved.display;
}

function prepareContentForAnimation(root: HTMLElement, content: HTMLElement): void {
    const cs = getComputedStyle(root);
    if (cs.display === 'flex' || cs.display === 'inline-flex') {
        content.style.display = 'flex';
        content.style.flexDirection = cs.flexDirection;
        content.style.flex = '1';
        content.style.minHeight = '0';
        content.style.minWidth = '0';
    } else {
        content.style.display = 'block';
    }
    content.style.width = '100%';
    content.style.height = '100%';
    content.style.visibility = 'visible';
    content.style.pointerEvents = '';
}

function resetContentStyles(content: HTMLElement): void {
    content.style.display = 'contents';
    content.style.flexDirection = '';
    content.style.flex = '';
    content.style.minHeight = '';
    content.style.minWidth = '';
    content.style.width = '';
    content.style.height = '';
    content.style.visibility = '';
    content.style.opacity = '';
    content.style.transition = '';
    content.style.pointerEvents = '';
}

function styleOverlay(overlay: HTMLElement, startOpacity: number): void {
    overlay.setAttribute('aria-hidden', 'true');
    overlay.style.position = 'absolute';
    overlay.style.top = '0';
    overlay.style.left = '0';
    overlay.style.right = '0';
    overlay.style.pointerEvents = 'none';
    overlay.style.zIndex = '1';
    overlay.style.margin = '0';
    overlay.style.transition = 'none';
    overlay.style.opacity = String(startOpacity);
}

function animateElement(
    el: HTMLElement,
    keyframes: Keyframe[],
    duration: number,
    easing: string
): Animation | null {
    if (typeof el.animate === 'function') {
        return el.animate(keyframes, { duration, easing, fill: 'both' });
    }
    return null;
}

export function runTransition(
    root: HTMLElement,
    content: HTMLElement,
    snapshot: TransitionSnapshot | null,
    config: TransitionConfig
): TransitionHandle | null {
    const clone = snapshot?.clone ?? null;
    if (!snapshot || !isEnabled(config)) {
        if (clone && clone.parentNode) clone.parentNode.removeChild(clone);
        return null;
    }

    const incomingVisible = hasVisibleContent(content);
    if (!incomingVisible && !clone) return null;

    return startTransitionAnimation(root, content, clone, incomingVisible, 1, config);
}

export function runOverlayTransition(
    root: HTMLElement,
    content: HTMLElement,
    overlay: HTMLElement,
    config: TransitionConfig
): TransitionHandle | null {
    if (!isEnabled(config)) {
        if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
        resetContentStyles(content);
        return null;
    }

    const parsed = parseFloat(overlay.style.opacity || getComputedStyle(overlay).opacity);
    const startOpacity = Number.isFinite(parsed) ? parsed : 1;
    const incomingVisible = hasVisibleContent(content);
    return startTransitionAnimation(root, content, overlay, incomingVisible, startOpacity, config);
}

function startTransitionAnimation(
    root: HTMLElement,
    content: HTMLElement,
    overlay: HTMLElement | null,
    incomingVisible: boolean,
    startExitOpacity: number,
    config: TransitionConfig
): TransitionHandle {
    const duration = !incomingVisible ? Math.min(config.duration, 160) : config.duration;
    const { enter, exit } = getKeyframes(config.type, startExitOpacity);

    const savedRoot = overlay ? prepareRootForOverlay(root) : null;
    const animations: Animation[] = [];
    let cleaned = false;
    let timer: ReturnType<typeof setTimeout> | null = null;

    if (overlay) {
        const activeMorphKeys = getActiveMorphKeys();
        if (activeMorphKeys && activeMorphKeys.size > 0) {
            const clonedMorphs = overlay.querySelectorAll<HTMLElement>('[data-morph-clone-key]');
            for (let i = 0; i < clonedMorphs.length; i++) {
                const key = clonedMorphs[i].getAttribute('data-morph-clone-key');
                if (key && activeMorphKeys.has(key)) {
                    clonedMorphs[i].style.visibility = 'hidden';
                }
            }
        }
        styleOverlay(overlay, startExitOpacity);
        if (overlay.parentNode !== root) {
            root.appendChild(overlay);
        }
        const exitAnim = animateElement(overlay, exit, duration, config.easing);
        if (exitAnim) animations.push(exitAnim);
    }

    if (incomingVisible) {
        prepareContentForAnimation(root, content);
        const enterAnim = animateElement(content, enter, duration, config.easing);
        if (enterAnim) animations.push(enterAnim);
    } else {
        resetContentStyles(content);
    }

    const cleanup = () => {
        if (cleaned) return;
        cleaned = true;
        if (timer) {
            clearTimeout(timer);
            timer = null;
        }
        for (let i = 0; i < animations.length; i++) {
            try {
                animations[i].cancel();
            } catch {
                // already finished
            }
        }
        if (overlay && overlay.parentNode) {
            overlay.parentNode.removeChild(overlay);
        }
        resetContentStyles(content);
        restoreRootStyles(root, savedRoot);
    };

    if (animations.length > 0) {
        timer = setTimeout(cleanup, duration + 60);
        Promise.all(animations.map((a) => a.finished.catch(() => undefined))).then(cleanup);
    } else {
        // Fallback for environments without Web Animations API (e.g. jsdom)
        timer = setTimeout(cleanup, duration + 30);
    }

    return { cancel: cleanup };
}
