import { DashContainerProps } from 'props/dash';
import React from 'react';
import { TransitionContainerBase } from '../utils/transition';

interface Props extends DashContainerProps {
    /** Content rendered inside the parallel slot */
    children?: React.ReactNode;
    /** CSS class name */
    className?: string;
    /** Inline CSS style */
    style?: Record<string, string | number>;
}

/** Parallel slot container that holds previous content during lazy reloads and cross-fades transitions */
const SlotContainer = (props: Props) => {
    return <TransitionContainerBase {...props} morph={false} />;
};

export default SlotContainer;
