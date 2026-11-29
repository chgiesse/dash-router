import { DashContainerProps } from 'props/dash';
import React from 'react';
import { RouteContainer } from '../utils/container';

interface Props extends DashContainerProps {
    /** Content rendered inside the parallel slot */
    children?: React.ReactNode;
    /** CSS class name */
    className?: string;
    /** Inline CSS style */
    style?: Record<string, string | number>;
    /** Hold previous rendered DOM on screen while an incoming lazy slot (`loading.py`) reloads. Default false. */
    keepMounted?: boolean;
}

/** Parallel slot container patched in place on navigation */
const SlotContainer = ({ keepMounted = false, ...props }: Props) => {
    return <RouteContainer {...props} keepMounted={keepMounted} />;
};

export default SlotContainer;
