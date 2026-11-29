import { DashContainerProps } from 'props/dash';
import React from 'react';
import { LazyContainerBase } from '../utils/transition';

interface Props extends DashContainerProps {
    /** Loading skeleton initially, replaced by resolved route content */
    children?: React.ReactNode;
    /** CSS class name */
    className?: string;
    /** Inline CSS style */
    style?: Record<string, string | number>;
}

/** Deferred route boundary that cross-fades smoothly from its skeleton to resolved content */
const LazyContainer = (props: Props) => {
    return <LazyContainerBase {...props} />;
};

export default LazyContainer;
