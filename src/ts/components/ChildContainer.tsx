import { DashContainerProps } from 'props/dash';
import React from 'react';
import { TransitionContainerBase } from '../utils/transition';

interface Props extends DashContainerProps {
    /** Active child route content */
    children?: React.ReactNode;
    /** CSS class name */
    className?: string;
    /** Inline CSS style */
    style?: Record<string, string | number>;
    /** Run shared-element morphs (`data-morph`) when the child route changes. Off by default. */
    morph?: boolean;
}

/** Child route container that holds previous content during lazy reloads and optionally morphs shared elements */
const ChildContainer = ({ morph = false, ...props }: Props) => {
    return <TransitionContainerBase {...props} morph={morph} />;
};

export default ChildContainer;
