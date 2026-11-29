import { DashContainerProps } from 'props/dash';
import React from 'react';
import { MorphCommitToken, MorphContext, MorphController } from '../utils/contexts';
import { extractPassThroughProps, stringifyDashId } from '../utils/dom';
import { captureMorphs, MorphFlight, MorphOptions } from '../utils/morph';

interface Props extends DashContainerProps {
    /** Wrapped container(s) or subtree whose `[data-morph]` elements should morph across updates */
    children?: React.ReactNode;
    /** Disable shared-element morphs without unwrapping children. Default false. */
    disabled?: boolean;
    /** Fixed flight duration in milliseconds. When omitted, duration scales with distance (220-340ms). */
    duration?: number;
    /** CSS easing function for the flight. Default "cubic-bezier(0.4, 0, 0.2, 1)". */
    easing?: string;
    /** Delay in milliseconds between staggered elements. Default 10. */
    stagger?: number;
    /** CSS class name */
    className?: string;
    /** Inline CSS style */
    style?: Record<string, string | number>;
}

class MorphBase extends React.Component<Props> {
    private rootRef = React.createRef<HTMLDivElement>();
    private flight = new MorphFlight();
    private commitToken: MorphCommitToken | null = null;
    private inFlight = 0;
    private nestedSwaps = 0;
    private hadNonHolding = false;

    componentWillUnmount(): void {
        this.flight.dispose();
    }

    private getOptions(): MorphOptions {
        return {
            duration: this.props.duration,
            easing: this.props.easing,
            stagger: this.props.stagger,
        };
    }

    private beginSwap(isNested: boolean): MorphCommitToken | null {
        if (this.props.disabled) return null;
        if (!this.commitToken) {
            const snapshot = captureMorphs(this.rootRef.current);
            if (!snapshot) return null;
            const token: MorphCommitToken = { snapshot };
            this.commitToken = token;
            this.hadNonHolding = false;
            this.nestedSwaps = 0;
            // Defensive cleanup in case a commit aborts before componentDidUpdate.
            Promise.resolve().then(() => {
                if (this.commitToken === token && this.inFlight > 0) {
                    this.commitToken = null;
                    this.inFlight = 0;
                    this.nestedSwaps = 0;
                    this.hadNonHolding = false;
                }
            });
        }
        this.inFlight += 1;
        if (isNested) this.nestedSwaps += 1;
        return this.commitToken;
    }

    private controller: MorphController = {
        beforeSwap: (): MorphCommitToken | null => this.beginSwap(true),
        afterSwap: (token: MorphCommitToken, scope: HTMLElement, holding: boolean): void => {
            if (this.props.disabled) {
                if (token === this.commitToken) {
                    this.commitToken = null;
                    this.inFlight = 0;
                    this.nestedSwaps = 0;
                    this.hadNonHolding = false;
                }
                return;
            }
            if (token === this.commitToken) {
                this.inFlight = Math.max(0, this.inFlight - 1);
                if (!holding) this.hadNonHolding = true;
                if (this.inFlight === 0) {
                    const shouldRun = this.hadNonHolding;
                    const snap = this.commitToken.snapshot;
                    this.commitToken = null;
                    this.nestedSwaps = 0;
                    this.hadNonHolding = false;
                    if (shouldRun) {
                        this.flight.start(snap, this.rootRef.current ?? scope, this.getOptions());
                    }
                }
                return;
            }
            if (!holding) {
                this.flight.start(token.snapshot, this.rootRef.current ?? scope, this.getOptions());
            }
        },
        afterReveal: (token: MorphCommitToken, scope: HTMLElement): void => {
            if (this.props.disabled) return;
            this.flight.start(token.snapshot, this.rootRef.current ?? scope, this.getOptions());
        },
    };

    getSnapshotBeforeUpdate(prevProps: Props): MorphCommitToken | null {
        if (this.props.disabled || prevProps.children === this.props.children) return null;
        return this.beginSwap(false);
    }

    componentDidUpdate(
        prevProps: Props,
        _prevState: unknown,
        token: MorphCommitToken | null
    ): void {
        if (prevProps.children === this.props.children || !token) return;
        const root = this.rootRef.current;
        if (!root) return;
        this.controller.afterSwap(token, root, this.nestedSwaps > 0);
    }

    render(): React.ReactNode {
        const { id, children, className, style } = this.props;
        const passThrough = extractPassThroughProps(this.props);
        const mergedStyle =
            className || (style && style.display !== undefined)
                ? style
                : { display: 'contents', ...style };
        return (
            <MorphContext.Provider value={this.controller}>
                <div
                    ref={this.rootRef}
                    id={stringifyDashId(id)}
                    className={className}
                    style={mergedStyle}
                    {...passThrough}
                >
                    {children}
                </div>
            </MorphContext.Provider>
        );
    }
}

/** Shared-element morph wrapper that animates matching `[data-morph]` elements across route or child swaps */
const Morph = ({ disabled = false, ...props }: Props) => {
    return <MorphBase {...props} disabled={disabled} />;
};

export default Morph;
