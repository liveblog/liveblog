import React from 'react';
import { t, tn } from '../liveblog-common/i18n';
import { Icon } from './icons';
import { countText } from './notifications';
import buttonStyles from './DiscButton.module.scss';
import styles from './NotificationBell.module.scss';

interface IProps {
    unread: number;
    expanded: boolean;
    controls: string;
    // Hides the focus ring while the user works with a pointer (`usePointerModality`).
    pointer: boolean;
    onToggle: () => void;
}

export const NotificationBell = React.forwardRef<HTMLButtonElement, IProps>(
    ({ unread, expanded, controls, pointer, onToggle }, ref) => (
        <button
            ref={ref}
            className={buttonStyles.button}
            type="button"
            aria-label={unread > 0
                ? tn('Notifications, {{$count}} unread', 'Notifications, {{$count}} unread', unread)
                : t('Notifications')}
            aria-expanded={expanded}
            aria-controls={expanded ? controls : undefined}
            data-testid="notification-bell"
            data-pointer={pointer ? '' : undefined}
            onClick={onToggle}
        >
            <span className={buttonStyles.disc}>
                <Icon name="bell" size={20} />
            </span>
            {unread > 0 && (
                <span className={styles.count} aria-hidden="true" data-testid="notification-count">
                    {countText(unread)}
                </span>
            )}
        </button>
    )
);

NotificationBell.displayName = 'NotificationBell';
