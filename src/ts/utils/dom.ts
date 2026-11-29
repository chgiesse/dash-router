export const LAZY_READY_EVENT = 'dash-router:lazy-ready';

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
    // A held/fading copy of the old view must never be taken for a live morph target,
    // but we preserve its key under `data-morph-clone-key` so an active Morph can hide
    // only the elements that are actually flying out of a cross-fading Transition overlay.
    const rootMorph = root.getAttribute('data-morph');
    if (rootMorph) {
        root.setAttribute('data-morph-clone-key', rootMorph);
        root.removeAttribute('data-morph');
    }
    const morphs = root.querySelectorAll('[data-morph]');
    for (let i = 0; i < morphs.length; i++) {
        const key = morphs[i].getAttribute('data-morph');
        if (key) morphs[i].setAttribute('data-morph-clone-key', key);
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
    return el.hasAttribute('data-route') && el.getAttribute('data-lazy-resolved') !== 'true';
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

export function cloneContentElement(root: HTMLElement, content: HTMLElement): HTMLElement {
    const clone = content.cloneNode(true) as HTMLElement;
    stripIds(clone);
    const rootStyle = getComputedStyle(root);
    if (rootStyle.display === 'flex' || rootStyle.display === 'inline-flex') {
        clone.style.display = 'flex';
        clone.style.flexDirection = rootStyle.flexDirection;
        clone.style.height = '100%';
    } else {
        clone.style.display = 'block';
    }
    clone.style.width = '100%';
    return clone;
}
