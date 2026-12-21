import React from 'react';
import { t, tn } from '../liveblog-common/i18n';
import { Icon } from './icons';
import styles from './NotificationBell.module.scss';

interface IProps {
    unread: number;
    expanded: boolean;
    controls: string;
    onToggle: () => void;
}

export const NotificationBell = React.forwardRef<HTMLButtonElement, IProps>(
    ({ unread, expanded, controls, onToggle }, ref) => (
        <button
            ref={ref}
            className={styles.bell}
            type="button"
            aria-label={unread > 0
                ? tn('Notifications, {{$count}} unread', 'Notifications, {{$count}} unread', unread)
                : t('Notifications')}
            aria-expanded={expanded}
            aria-controls={expanded ? controls : undefined}
            data-testid="notification-bell"
            onClick={onToggle}
        >
            <span className={styles.disc}>
                <Icon name="bell" size={20} />
            </span>
            {unread > 0 && (
                <span className={styles.count} aria-hidden="true" data-testid="notification-count">
                    {unread}
                </span>
            )}
        </button>
    )
);

NotificationBell.displayName = 'NotificationBell';
