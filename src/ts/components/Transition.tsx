import { DashContainerProps } from 'props/dash';
import React from 'react';
import { TransitionContext, TransitionController } from '../utils/contexts';
import { extractPassThroughProps, stringifyDashId } from '../utils/dom';
import {
    captureTransitionSnapshot,
    runOverlayTransition,
    runTransition,
    TransitionConfig,
    TransitionHandle,
    TransitionMode,
    TransitionSnapshot,
    TransitionType,
} from '../utils/transition';

interface Props extends DashContainerProps {
    /** Wrapped container(s) or content to animate on updates */
    children?: React.ReactNode;
    /** Animation preset. Default "fade". */
    type?: TransitionType;
    /** Animation duration in milliseconds. Default 180. */
    duration?: number;
    /** CSS easing function. Default "ease-out". */
    easing?: string;
    /** "cross-fade" clones outgoing DOM and animates both; "enter" animates only incoming DOM without cloning. Default "cross-fade". */
    mode?: TransitionMode;
    /** Disable transitions without unwrapping children. Default false. */
    disabled?: boolean;
    /** CSS class name */
    className?: string;
    /** Inline CSS style */
    style?: Record<string, string | number>;
}

class TransitionBase extends React.Component<Props> {
    private rootRef = React.createRef<HTMLDivElement>();
    private contentRef = React.createRef<HTMLDivElement>();
    private activeTransition: TransitionHandle | null = null;
    private nestedSwapped = false;

    private getConfig = (): TransitionConfig => ({
        type: this.props.type ?? 'fade',
        duration: this.props.duration ?? 180,
        easing: this.props.easing ?? 'ease-out',
        mode: this.props.mode ?? 'cross-fade',
        disabled: Boolean(this.props.disabled),
    });

    private markNestedSwap = (): void => {
        this.nestedSwapped = true;
        Promise.resolve().then(() => {
            this.nestedSwapped = false;
        });
    };

    private controller: TransitionController = {
        getConfig: this.getConfig,
        notifyNestedSwap: this.markNestedSwap,
        beforeSwap: (root: HTMLElement, content: HTMLElement): TransitionSnapshot | null => {
            this.markNestedSwap();
            return captureTransitionSnapshot(root, content, this.getConfig());
        },
        afterSwap: (
            root: HTMLElement,
            content: HTMLElement,
            snapshot: TransitionSnapshot | null
        ): TransitionHandle | null => runTransition(root, content, snapshot, this.getConfig()),
        afterReveal: (
            root: HTMLElement,
            content: HTMLElement,
            heldOverlay: HTMLElement
        ): TransitionHandle | null => runOverlayTransition(root, content, heldOverlay, this.getConfig()),
    };

    componentWillUnmount(): void {
        if (this.activeTransition) {
            this.activeTransition.cancel();
            this.activeTransition = null;
        }
    }

    getSnapshotBeforeUpdate(prevProps: Props): TransitionSnapshot | null {
        if (prevProps.children === this.props.children) return null;
        this.nestedSwapped = false;
        if (this.activeTransition) {
            this.activeTransition.cancel();
            this.activeTransition = null;
        }
        const root = this.rootRef.current;
        const content = this.contentRef.current;
        if (!root || !content) return null;
        return captureTransitionSnapshot(root, content, this.getConfig());
    }

    componentDidUpdate(
        prevProps: Props,
        _prevState: unknown,
        snapshot: TransitionSnapshot | null
    ): void {
        const delegated = this.nestedSwapped;
        this.nestedSwapped = false;
        if (prevProps.children === this.props.children || !snapshot) return;
        if (delegated) {
            if (snapshot.clone && snapshot.clone.parentNode) {
                snapshot.clone.parentNode.removeChild(snapshot.clone);
            }
            return;
        }
        const root = this.rootRef.current;
        const content = this.contentRef.current;
        if (!root || !content) return;
        this.activeTransition = runTransition(root, content, snapshot, this.getConfig());
    }

    render(): React.ReactNode {
        const { id, children, className, style } = this.props;
        const passThrough = extractPassThroughProps(this.props);
        const mergedStyle =
            className || (style && style.display !== undefined)
                ? style
                : { display: 'contents', ...style };
        return (
            <TransitionContext.Provider value={this.controller}>
                <div
                    ref={this.rootRef}
                    id={stringifyDashId(id)}
                    className={className}
                    style={mergedStyle}
                    {...passThrough}
                >
                    <div ref={this.contentRef} style={{ display: 'contents' }}>
                        {children}
                    </div>
                </div>
            </TransitionContext.Provider>
        );
    }
}

/** View transition wrapper that animates route container or child content swaps */
const Transition = ({
    type = 'fade',
    duration = 180,
    easing = 'ease-out',
    mode = 'cross-fade',
    disabled = false,
    ...props
}: Props) => {
    return (
        <TransitionBase
            {...props}
            type={type}
            duration={duration}
            easing={easing}
            mode={mode}
            disabled={disabled}
        />
    );
};

export default Transition;
