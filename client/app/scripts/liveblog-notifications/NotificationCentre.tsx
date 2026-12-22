import React, { useCallback, useEffect, useRef, useState } from 'react';
import { apiGet, apiPatch } from '../liveblog-common/api';
import { t } from '../liveblog-common/i18n';
import { useLanguage } from '../liveblog-common/i18n/react';
import { AccountButton } from './account/AccountButton';
import { AccountMenu } from './account/AccountMenu';
import { HelpButton } from './help/HelpButton';
import { HelpMenu } from './help/HelpMenu';
import { NotificationBell } from './panel/NotificationBell';
import { NotificationPanel } from './panel/NotificationPanel';
import {
    appendPage,
    buildCountQuery,
    buildQuery,
    buildUnreadQuery,
    hasMore,
    INotification,
    IRecipient,
    kindOf,
    linkOf,
    MARK_ALL_CONCURRENCY,
    mergeFirstPage,
    nextPage,
    readRecipients,
    runLimited,
} from './panel/notifications';
import { IIdentity } from './shared/identity';
import { usePointerModality } from './shared/pointerModality';
import contactStyles from './shared/ContactSupport.module.scss';
import styles from './NotificationCentre.module.scss';

export interface INotificationCentreProps {
    user: IIdentity | null;
    // Bumped on an `activity` or `user:mention` event for this user; reloads the count and the first page.
    reloadKey: number;
    onSignOut: () => void;
    // Handles a row without a link as the classic pane does (opens a mention, or `notification:click`).
    onNotificationClick: (notification: INotification) => void;
    onAbout: () => void;
    onError: (message: string) => void;
}

type Open = 'help' | 'panel' | 'menu' | null;

const PANEL_ID = 'lb-notification-panel';
const MENU_ID = 'lb-account-menu';
const HELP_ID = 'lb-help-menu';
const CONTACT_SUPPORT_URL = 'https://sourcefabricberlin.zendesk.com/hc/en-us/requests/new';

const collectUnread = (user: IIdentity, page: number = 1, found: INotification[] = []): Promise<INotification[]> =>
    apiGet(buildUnreadQuery(user, page)).then((response) => {
        const items: INotification[] = (response && response._items) || [];
        const all = found.concat(items);
        const total = (response && response._meta && response._meta.total) || 0;

        return items.length > 0 && all.length < total ? collectUnread(user, page + 1, all) : all;
    });

const saveRead = (notification: INotification, recipients: IRecipient[]): Promise<any> =>
    apiPatch(`/activity/${notification._id}`, { recipients }, {
        headers: notification._etag ? { 'If-Match': notification._etag } : {},
    });

const useNotifications = (user: IIdentity | null, reloadKey: number) => {
    const [items, setItems] = useState<INotification[] | null>(null);
    const [total, setTotal] = useState(0);
    const [unread, setUnread] = useState(0);
    const [loadingMore, setLoadingMore] = useState(false);
    // Set when a next page fails or brings no new row, so the panel does not ask again in a loop.
    // A reload or reopening the panel clears it.
    const [stalled, setStalled] = useState(false);
    const stalledRef = useRef(false);
    // Bumped on every full reload, so answers to older requests are dropped.
    const generation = useRef(0);
    const latestCount = useRef(0);
    const loadingMoreRef = useRef(false);
    const itemsRef = useRef(items);
    const totalRef = useRef(total);
    const userId = user && user._id;

    itemsRef.current = items;
    totalRef.current = total;

    const refreshCount = useCallback(() => {
        const request = ++latestCount.current;

        if (!user) {
            return;
        }

        apiGet(buildCountQuery(user))
            .then((response) => {
                if (request === latestCount.current && response && response._meta) {
                    setUnread(response._meta.total || 0);
                }
            })
            .catch(() => undefined);
    }, [userId]);

    const stall = useCallback((value: boolean) => {
        stalledRef.current = value;
        setStalled(value);
    }, []);

    // `reset` starts over from the first page; otherwise the first page is merged into the loaded rows.
    const load = useCallback((reset: boolean) => {
        if (reset) {
            generation.current += 1;
            loadingMoreRef.current = false;
            setLoadingMore(false);
        }

        const request = generation.current;

        stall(false);
        refreshCount();

        if (!user) {
            setItems(null);
            return;
        }

        apiGet(buildQuery(user))
            .then((response) => {
                if (request !== generation.current) {
                    return;
                }

                const page: INotification[] = (response && response._items) || [];

                setTotal((response && response._meta && response._meta.total) || 0);
                setItems((current) => (reset || !current ? page : mergeFirstPage(current, page)));
            })
            .catch(() => undefined);
    }, [userId, refreshCount, stall]);

    const lastLoad = useRef(load);

    useEffect(() => {
        const userChanged = lastLoad.current !== load;

        lastLoad.current = load;
        load(userChanged);
    }, [load, reloadKey]);

    const loadMore = useCallback(() => {
        const current = itemsRef.current;

        if (!user || !current || loadingMoreRef.current || stalledRef.current
            || !hasMore(current.length, totalRef.current)) {
            return;
        }

        const request = generation.current;
        const done = () => {
            if (request === generation.current) {
                loadingMoreRef.current = false;
                setLoadingMore(false);
            }
        };

        loadingMoreRef.current = true;
        setLoadingMore(true);

        apiGet(buildQuery(user, nextPage(current.length)))
            .then((response) => {
                if (request !== generation.current) {
                    return;
                }

                const page: INotification[] = (response && response._items) || [];

                if (appendPage(current, page).length === current.length) {
                    stall(true);
                }
                setTotal((response && response._meta && response._meta.total) || 0);
                setItems((latest) => (latest ? appendPage(latest, page) : page));
            })
            .catch(() => {
                if (request === generation.current) {
                    stall(true);
                }
            })
            .then(done);
    }, [userId, stall]);

    const updated = (notification: INotification, changes: Partial<INotification>) =>
        setItems((current) => current && current.map((entry) => (
            entry._id === notification._id ? { ...entry, ...changes } : entry
        )));

    // Saves like core's `markAsRead`: PATCH the whole `recipients` list with the item's etag.
    // Updates the list and count first. A failed save (412, another tab was faster) reloads both.
    const markRead = useCallback((notification: INotification) => {
        const recipients = user && readRecipients(notification, user._id);

        if (!recipients) {
            return;
        }

        updated(notification, { recipients });
        setUnread((count) => Math.max(0, count - 1));
        saveRead(notification, recipients)
            .then((response) => {
                if (response && response._etag) {
                    updated(notification, { _etag: response._etag });
                }
            })
            .catch(() => load(true));
    }, [userId, load]);

    // Covers unread rows that are not loaded. Collects them all before saving, because the unread query
    // shrinks with every save.
    const markAllRead = useCallback(() => {
        if (!user) {
            return;
        }

        const markLoaded = (current: INotification[] | null) => current && current.map((notification) => {
            const recipients = readRecipients(notification, user._id);

            return recipients ? { ...notification, recipients } : notification;
        });

        setItems(markLoaded);
        setUnread(0);
        collectUnread(user)
            .then((found) => runLimited(found, MARK_ALL_CONCURRENCY, (notification) => {
                const recipients = readRecipients(notification, user._id);

                return recipients ? saveRead(notification, recipients) : Promise.resolve();
            }))
            // Reloads the count so it includes notifications that arrived during the saves.
            .then(refreshCount, () => load(true));
    }, [userId, load, refreshCount]);

    return {
        items: items,
        unread: unread,
        hasMore: items !== null && !stalled && hasMore(items.length, total),
        loadingMore: loadingMore,
        loadMore: loadMore,
        resume: () => stall(false),
        markRead: markRead,
        markAllRead: markAllRead,
    };
};

export const NotificationCentre: React.FunctionComponent<INotificationCentreProps> = (props) => {
    const { user, reloadKey, onSignOut, onNotificationClick, onAbout, onError } = props;
    const [open, setOpen] = useState<Open>(null);
    const notifications = useNotifications(user, reloadKey);
    const { items, unread, markRead } = notifications;
    const rootRef = useRef<HTMLDivElement>(null);
    const helpRef = useRef<HTMLButtonElement>(null);
    const bellRef = useRef<HTMLButtonElement>(null);
    const accountRef = useRef<HTMLButtonElement>(null);
    const pointer = usePointerModality();

    useLanguage();

    const openRef = useRef<Open>(open);

    openRef.current = open;

    const close = useCallback((restoreFocus: boolean) => {
        // Read before `setOpen`: outside a React event handler the re-render runs at once and resets the ref.
        const wasOpen = openRef.current;
        const trigger = wasOpen && { help: helpRef, panel: bellRef, menu: accountRef }[wasOpen].current;

        setOpen(null);
        if (restoreFocus && trigger) {
            trigger.focus();
        }
    }, []);

    // Registered once: an effect that depends on `open` attaches after the next paint and misses an Escape
    // pressed right after opening.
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

    const activate = (notification: INotification, followedLink: boolean) => {
        const link = linkOf(notification);

        markRead(notification);

        if (link) {
            if (!followedLink) {
                window.location.href = link;
            }
            close(false);
        } else {
            onNotificationClick(notification);
            // A mention opens the item (as in the classic pane), so the panel closes.
            if (kindOf(notification) === 'mention') {
                close(false);
            }
        }
    };

    return (
        <div ref={rootRef} className={styles.bar}>
            <a
                className={contactStyles.contact}
                href={CONTACT_SUPPORT_URL}
                target="_blank"
                rel="noopener noreferrer"
                data-testid="contact-support"
            >
                {t('Contact Support')}
            </a>
            <HelpButton
                ref={helpRef}
                expanded={open === 'help'}
                controls={HELP_ID}
                pointer={pointer}
                onToggle={() => toggle('help')}
            />
            <NotificationBell
                ref={bellRef}
                unread={unread}
                expanded={open === 'panel'}
                controls={PANEL_ID}
                pointer={pointer}
                onToggle={() => {
                    notifications.resume();
                    toggle('panel');
                }}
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
                    hasMore={notifications.hasMore}
                    loadingMore={notifications.loadingMore}
                    onLoadMore={notifications.loadMore}
                    onActivate={activate}
                    onMarkAllRead={notifications.markAllRead}
                    onClose={() => close(true)}
                />
            )}
            {open === 'help' && <HelpMenu id={HELP_ID} onClose={() => close(false)} onAbout={onAbout} />}
            {open === 'menu' && (
                <AccountMenu
                    id={MENU_ID}
                    user={user}
                    onClose={() => close(false)}
                    onSignOut={onSignOut}
                    onError={onError}
                />
            )}
        </div>
    );
};
