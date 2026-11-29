import { DashContainerProps } from 'props/dash';
import React from 'react';
import { LazyContainerBoundary } from '../utils/container';

interface Props extends DashContainerProps {
    /** Loading skeleton initially, replaced by resolved route content */
    children?: React.ReactNode;
    /** CSS class name */
    className?: string;
    /** Inline CSS style */
    style?: Record<string, string | number>;
}

/** Deferred route boundary that signals when its skeleton resolves to real content */
const LazyContainer = (props: Props) => {
    return <LazyContainerBoundary {...props} />;
};

export default LazyContainer;
