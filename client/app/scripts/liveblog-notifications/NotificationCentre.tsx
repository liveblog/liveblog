import React, { useCallback, useEffect, useRef, useState } from 'react';
import { apiGet } from '../liveblog-common/api';
import { useLanguage } from '../liveblog-common/i18n/react';
import { AccountButton } from './AccountButton';
import { AccountMenu } from './AccountMenu';
import { NotificationBell } from './NotificationBell';
import { buildQuery, countUnread, IIdentity, INotification } from './notifications';
import styles from './NotificationCentre.module.scss';

export interface INotificationCentreProps {
    user: IIdentity | null;
    // Changing this reloads the list (an `activity` or `user:mention` event for this user).
    reloadKey: number;
    onSignOut: () => void;
}

type Open = 'panel' | 'menu' | null;

const PANEL_ID = 'lb-notification-panel';
const MENU_ID = 'lb-account-menu';

const useNotifications = (user: IIdentity | null, reloadKey: number) => {
    const [items, setItems] = useState<INotification[] | null>(null);
    const latest = useRef(0);

    const reload = useCallback(() => {
        const request = ++latest.current;

        if (!user) {
            setItems(null);
            return;
        }

        apiGet(buildQuery(user))
            .then((response) => {
                if (request === latest.current) {
                    setItems((response && response._items) || []);
                }
            })
            .catch(() => undefined);
    }, [user && user._id]);

    useEffect(reload, [reload, reloadKey]);

    return { items, setItems, reload };
};

export const NotificationCentre: React.FunctionComponent<INotificationCentreProps> = (props) => {
    const { user, reloadKey, onSignOut } = props;
    const [open, setOpen] = useState<Open>(null);
    const { items } = useNotifications(user, reloadKey);
    const rootRef = useRef<HTMLDivElement>(null);
    const bellRef = useRef<HTMLButtonElement>(null);
    const accountRef = useRef<HTMLButtonElement>(null);

    useLanguage();

    const openRef = useRef<Open>(open);

    openRef.current = open;

    const close = useCallback((restoreFocus: boolean) => {
        const trigger = openRef.current === 'panel' ? bellRef.current : accountRef.current;

        setOpen(null);
        if (restoreFocus && openRef.current && trigger) {
            trigger.focus();
        }
    }, []);

    useEffect(() => {
        if (!open) {
            return undefined;
        }

        const onKeyDown = (event: KeyboardEvent) => {
            if (event.key === 'Escape') {
                close(true);
            }
        };
        // The scrim takes clicks below the top bar; this catches the rest of the top bar.
        const onClick = (event: MouseEvent) => {
            if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
                close(false);
            }
        };

        document.addEventListener('keydown', onKeyDown);
        document.addEventListener('click', onClick, true);

        return () => {
            document.removeEventListener('keydown', onKeyDown);
            document.removeEventListener('click', onClick, true);
        };
    }, [open, close]);

    if (!user) {
        return null;
    }

    const toggle = (target: Open) => setOpen((current) => (current === target ? null : target));
    const unread = items ? countUnread(items, user._id) : 0;

    return (
        <div ref={rootRef} className={styles.bar}>
            <NotificationBell
                ref={bellRef}
                unread={unread}
                expanded={open === 'panel'}
                controls={PANEL_ID}
                onToggle={() => toggle('panel')}
            />
            <AccountButton
                ref={accountRef}
                user={user}
                expanded={open === 'menu'}
                controls={MENU_ID}
                onToggle={() => toggle('menu')}
            />
            {open && (
                <div
                    className={styles.scrim}
                    data-testid="notification-scrim"
                    onClick={() => close(true)}
                />
            )}
            {open === 'menu' && (
                <AccountMenu id={MENU_ID} user={user} onClose={() => close(false)} onSignOut={onSignOut} />
            )}
        </div>
    );
};
