import React, { useCallback, useEffect, useRef, useState } from 'react';
import { apiGet, apiPatch } from '../liveblog-common/api';
import { useLanguage } from '../liveblog-common/i18n/react';
import { AccountButton } from './AccountButton';
import { AccountMenu } from './AccountMenu';
import { NotificationBell } from './NotificationBell';
import { NotificationPanel } from './NotificationPanel';
import {
    buildQuery,
    countUnread,
    IIdentity,
    INotification,
    kindOf,
    linkOf,
    readRecipients,
} from './notifications';
import { usePointerModality } from './pointerModality';
import styles from './NotificationCentre.module.scss';

export interface INotificationCentreProps {
    user: IIdentity | null;
    // Changing this reloads the list (an `activity` or `user:mention` event for this user).
    reloadKey: number;
    onSignOut: () => void;
    // What a row without its own link does in the classic pane (opening a mention, `notification:click`).
    onNotificationClick: (notification: INotification) => void;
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

    // Saved like core's `markAsRead`: a PATCH of the whole `recipients` list against the item's etag.
    // The list is updated first; a failed save (another tab got there first, 412) reloads it.
    const markRead = useCallback((notifications: INotification[]) => {
        if (!user) {
            return;
        }

        const updates = notifications
            .map((notification) => ({ notification: notification, recipients: readRecipients(notification, user._id) }))
            .filter((update) => update.recipients !== null);

        if (updates.length === 0) {
            return;
        }

        const updated = (notification: INotification, changes: Partial<INotification>) =>
            setItems((current) => current && current.map((entry) => (
                entry._id === notification._id ? { ...entry, ...changes } : entry
            )));

        updates.forEach(({ notification, recipients }) => {
            updated(notification, { recipients });
            apiPatch(`/activity/${notification._id}`, { recipients }, {
                headers: notification._etag ? { 'If-Match': notification._etag } : {},
            })
                .then((response) => {
                    if (response && response._etag) {
                        updated(notification, { _etag: response._etag });
                    }
                })
                .catch(reload);
        });
    }, [user && user._id, reload]);

    return { items, markRead };
};

export const NotificationCentre: React.FunctionComponent<INotificationCentreProps> = (props) => {
    const { user, reloadKey, onSignOut, onNotificationClick } = props;
    const [open, setOpen] = useState<Open>(null);
    const { items, markRead } = useNotifications(user, reloadKey);
    const rootRef = useRef<HTMLDivElement>(null);
    const bellRef = useRef<HTMLButtonElement>(null);
    const accountRef = useRef<HTMLButtonElement>(null);
    const pointer = usePointerModality();

    useLanguage();

    const openRef = useRef<Open>(open);

    openRef.current = open;

    const close = useCallback((restoreFocus: boolean) => {
        // Read before `setOpen`: outside a React event handler the re-render is synchronous and resets the ref.
        const wasOpen = openRef.current;
        const trigger = wasOpen === 'panel' ? bellRef.current : accountRef.current;

        setOpen(null);
        if (restoreFocus && wasOpen && trigger) {
            trigger.focus();
        }
    }, []);

    // The listeners stay registered while everything is closed. An effect that depends on `open`
    // attaches them only after the next paint, so an Escape pressed right after opening is lost.
    useEffect(() => {
        const onKeyDown = (event: KeyboardEvent) => {
            if (event.key === 'Escape' && openRef.current) {
                close(true);
            }
        };
        // Closes the menu on any outside click, and the panel on clicks in the top bar (the scrim covers the rest).
        const onClick = (event: MouseEvent) => {
            if (openRef.current && rootRef.current && !rootRef.current.contains(event.target as Node)) {
                close(false);
            }
        };

        document.addEventListener('keydown', onKeyDown);
        document.addEventListener('click', onClick, true);

        return () => {
            document.removeEventListener('keydown', onKeyDown);
            document.removeEventListener('click', onClick, true);
        };
    }, [close]);

    if (!user) {
        return null;
    }

    const toggle = (target: Open) => setOpen((current) => (current === target ? null : target));
    const unread = items ? countUnread(items, user._id) : 0;

    const activate = (notification: INotification, followedLink: boolean) => {
        const link = linkOf(notification);

        markRead([notification]);

        if (link) {
            if (!followedLink) {
                window.location.href = link;
            }
            close(false);
        } else {
            onNotificationClick(notification);
            // a mention opens the item, as the classic pane does
            if (kindOf(notification) === 'mention') {
                close(false);
            }
        }
    };

    return (
        <div ref={rootRef} className={styles.bar}>
            <NotificationBell
                ref={bellRef}
                unread={unread}
                expanded={open === 'panel'}
                controls={PANEL_ID}
                pointer={pointer}
                onToggle={() => toggle('panel')}
            />
            <AccountButton
                ref={accountRef}
                user={user}
                expanded={open === 'menu'}
                controls={MENU_ID}
                pointer={pointer}
                onToggle={() => toggle('menu')}
            />
            {open === 'panel' && (
                <div className={styles.scrim} data-testid="notification-scrim" onClick={() => close(true)} />
            )}
            {open === 'panel' && (
                <NotificationPanel
                    id={PANEL_ID}
                    userId={user._id}
                    items={items}
                    unread={unread}
                    onActivate={activate}
                    onMarkAllRead={() => markRead(items || [])}
                    onClose={() => close(true)}
                />
            )}
            {open === 'menu' && (
                <AccountMenu id={MENU_ID} user={user} onClose={() => close(false)} onSignOut={onSignOut} />
            )}
        </div>
    );
};
