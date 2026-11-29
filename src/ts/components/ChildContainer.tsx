import { DashContainerProps } from 'props/dash';
import React from 'react';
import { RouteContainer } from '../utils/container';

interface Props extends DashContainerProps {
    /** Active child route content */
    children?: React.ReactNode;
    /** CSS class name */
    className?: string;
    /** Inline CSS style */
    style?: Record<string, string | number>;
    /** Hold previous rendered DOM on screen while an incoming lazy child (`loading.py`) loads. Default false. */
    keepMounted?: boolean;
}

/** Child route container patched in place on navigation */
const ChildContainer = ({ keepMounted = false, ...props }: Props) => {
    return <RouteContainer {...props} keepMounted={keepMounted} />;
};

export default ChildContainer;
