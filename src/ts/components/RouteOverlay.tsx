import { DashBaseProps } from 'props/dash';
import React, { useEffect, useLayoutEffect, useMemo, useRef } from 'react';
import { OverlayContext, OverlayController } from '../utils/contexts';
import { HistoryMode, pushUrl, queueClear, queueSet, subscribeUrl } from '../utils/urlState';
import { useChildProp, useDirectUpdate } from '../utils/useChildProp';

const COMMITTED_STORE_ID = 'dash-router-committed-store';

function getAtPath(keys: (string | number)[], obj: any): any {
    let cur = obj;
    for (let i = 0; i < keys.length; i++) {
        if (cur == null) return undefined;
        cur = cur[keys[i]];
    }
    return cur;
}

function isHrefOpen(
    href: string,
    base: string | undefined,
    param: string | undefined
): boolean {
    const url = new URL(href, window.location.origin);
    if (param !== undefined) {
        const raw = url.searchParams.get(param);
        return raw !== null && raw.trim() !== '';
    }
    if (base === undefined) return false;
    const pathname = url.pathname.replace(/\/+$/, '') || '/';
    if (base === '') return pathname !== '/';
    return (
        pathname.startsWith(base + '/') &&
        pathname.slice(base.length + 1).replace(/\/+$/, '') !== ''
    );
}

interface Props extends DashBaseProps {
    /** A single overlay component, e.g. `dmc.Modal`, `dmc.Drawer` or `dmc.FloatingWindow` */
    children: React.ReactNode;
    /** Path mode: browser path of the parent, without trailing slash, e.g. "/orders" ("" for the root). Open while a segment is beneath it */
    base?: string;
    /** Query-param mode: query parameter that opens the overlay while it is present and non-blank, e.g. "assessment" */
    param?: string;
    /** Boolean prop of the child that controls the open state. Default "opened" */
    prop?: string;
    /** Additional query parameters removed when the overlay closes. Default [] */
    clear?: string[];
    /** "push" adds a browser history entry, "replace" does not. Default "push" */
    history?: HistoryMode;
    /** Path mode: keep the query string when closing back to `base`. Default true */
    keepQuery?: boolean;
    /** Milliseconds the outgoing route content stays rendered while the overlay closes. Default 250 */
    closeDuration?: number;
}

/** Opens a modal, drawer or floating window while the URL points beneath `base` (or while `param` is set) */
const RouteOverlay = ({
    children,
    base,
    param,
    prop = 'opened',
    clear = [],
    history = 'push',
    keepQuery = true,
    closeDuration = 250,
}: Props) => {
    const api = (window as any).dash_component_api;
    const ctx = api.useDashContext();

    const child = useChildProp(children, prop);
    const { value, pathKey, hasChild, readProp, setChildProps, readUpdateEntry } = child;
    const isDirectUpdate = useDirectUpdate(readUpdateEntry);

    // Follow the router's committed URL when DashRouter's store is mounted so the overlay
    // opens together with the navigation response (content or `loading.py` skeleton), never
    // empty ahead of it. Fall back to `window.location` when used without `RootContainer`.
    const committedHref: string | null | undefined = ctx.useSelector((state: any) => {
        const storePath = state.paths?.strs?.[COMMITTED_STORE_ID];
        if (!storePath) return undefined;
        const href = getAtPath([...storePath, 'props', 'data', 'href'], state.layout);
        return typeof href === 'string' ? href : null;
    });

    const isWindowOpen = (): boolean =>
        isHrefOpen(window.location.pathname + window.location.search, base, param);

    const hasCommittedStore = committedHref !== undefined;
    const committedOpen =
        committedHref !== null && committedHref !== undefined
            ? isHrefOpen(committedHref, base, param)
            : !hasCommittedStore
              ? isWindowOpen()
              : false;

    const closingRef = useRef<boolean>(!committedOpen);
    const prevCommittedHref = useRef<string | null | undefined>(committedHref);
    if (prevCommittedHref.current !== committedHref) {
        prevCommittedHref.current = committedHref;
        // Set synchronously during render, before child RouteContainers' getSnapshotBeforeUpdate
        // runs for this commit, so clearing containers hold their outgoing DOM during close.
        closingRef.current = !committedOpen;
    }

    const overlayController = useMemo<OverlayController>(
        () => ({
            isClosing: () => closingRef.current,
            getCloseDuration: () => closeDuration,
        }),
        [closeDuration]
    );

    // --- URL -> child: sync with committed navigation (or window.location without RootContainer) ---
    useLayoutEffect(() => {
        if (hasCommittedStore) {
            if (committedHref === null) return undefined;
            const open = isHrefOpen(committedHref, base, param);
            closingRef.current = !open;
            if (readProp(prop) !== open) {
                setChildProps({ [prop]: open });
            }
            // If the user closed via X/backdrop and reopened to the exact still-committed URL
            // before `_navigate` returned, `_navigate` raises PreventUpdate and committedHref
            // does not change, so reopen once `window.location` matches `committedHref` again.
            return subscribeUrl(() => {
                const currentHref = window.location.pathname + window.location.search;
                if (currentHref === committedHref && open && readProp(prop) !== true) {
                    closingRef.current = false;
                    setChildProps({ [prop]: true });
                }
            });
        }

        const sync = () => {
            const open = isWindowOpen();
            closingRef.current = !open;
            if (readProp(prop) !== open) {
                setChildProps({ [prop]: open });
            }
        };
        sync();
        return subscribeUrl(sync);
    }, [pathKey, base, param, prop, committedHref, hasCommittedStore]);

    // --- child -> URL: the user closed the overlay (X, backdrop, Escape) ----------
    useEffect(() => {
        if (!isDirectUpdate(prop) || !hasChild) return;
        if (value === true) {
            closingRef.current = false;
            return;
        }
        if (value !== false) return;

        closingRef.current = true;
        // already closed in the URL, e.g. by `subscribeUrl` or `UrlCommit`
        if (!isWindowOpen()) return;

        if (param !== undefined) {
            queueSet(param, null, history);
            if (clear.length) queueClear(clear, history);
            return;
        }

        const params = new URLSearchParams(keepQuery ? window.location.search : '');
        clear.forEach((name) => params.delete(name));
        const search = params.toString();
        pushUrl((base || '/') + (search ? '?' + search : '') + window.location.hash, history);
    }, [value]);

    return <OverlayContext.Provider value={overlayController}>{children}</OverlayContext.Provider>;
};

export default RouteOverlay;
