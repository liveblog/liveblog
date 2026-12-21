import React, { useEffect, useRef } from 'react';
import { t } from '../liveblog-common/i18n';
import { Icon } from './icons';
import { INotification, isUnread } from './notifications';
import { NotificationRow } from './NotificationRow';
import { scrollbarWidth } from './scrollbar';
import styles from './NotificationPanel.module.scss';

interface IProps {
    id: string;
    userId: string;
    items: INotification[] | null;
    // The unread count on the server, loaded or not.
    unread: number;
    hasMore: boolean;
    loadingMore: boolean;
    onLoadMore: () => void;
    onActivate: (notification: INotification, followedLink: boolean) => void;
    onMarkAllRead: () => void;
    onClose: () => void;
}

const TITLE_ID = 'lb-notification-panel-title';

export const NotificationPanel: React.FunctionComponent<IProps> = (props) => {
    const { id, userId, items, unread, hasMore, loadingMore, onLoadMore, onActivate, onMarkAllRead, onClose } = props;
    const panelRef = useRef<HTMLElement>(null);
    const scrollRef = useRef<HTMLDivElement>(null);
    const endRef = useRef<HTMLLIElement>(null);
    const loaded = items ? items.length : 0;

    useEffect(() => {
        if (panelRef.current) {
            panelRef.current.focus();
        }
    }, []);

    // Loads the next page when the end of the list comes near, and right away when the list is too short
    // to scroll. The observer is made again after every page: one that keeps seeing the end does not fire again.
    useEffect(() => {
        const root = scrollRef.current;
        const end = endRef.current;

        if (!root || !end || !hasMore || loadingMore || typeof IntersectionObserver === 'undefined') {
            return undefined;
        }

        const observer = new IntersectionObserver((entries) => {
            if (entries.some((entry) => entry.isIntersecting)) {
                onLoadMore();
            }
        }, { root: root, rootMargin: '0px 0px 200px 0px' });

        observer.observe(end);

        return () => observer.disconnect();
    }, [loaded, hasMore, loadingMore, onLoadMore]);

    // A scrollbar that takes room sits in the list's right margin instead of pushing the content in.
    const style = { '--sb': `${scrollbarWidth()}px` } as React.CSSProperties;

    let content: React.ReactNode;

    if (items === null) {
        content = <p className={styles.loading}>{t('Loading...')}</p>;
    } else if (items.length === 0) {
        content = (
            <div className={styles.empty} data-testid="notification-empty">
                <span className={styles.emptyIcon} aria-hidden="true"><Icon name="bell" size={24} /></span>
                <p className={styles.emptyTitle}>{t('All good so far.')}</p>
                <p className={styles.emptyText}>{t('Activity on your blogs will show up here.')}</p>
            </div>
        );
    } else {
        content = (
            <ul className={styles.items}>
                {items.map((notification) => (
                    <NotificationRow
                        key={notification._id}
                        notification={notification}
                        unread={isUnread(notification, userId)}
                        onActivate={onActivate}
                    />
                ))}
                {loadingMore && (
                    <li className={styles.more} data-testid="notification-loading-more">
                        <span className={styles.moreIcon} aria-hidden="true" />
                        {t('Loading...')}
                    </li>
                )}
                <li ref={endRef} className={styles.end} aria-hidden="true" />
            </ul>
        );
    }

    return (
        <aside
            ref={panelRef}
            id={id}
            className={styles.panel}
            style={style}
            role="dialog"
            aria-labelledby={TITLE_ID}
            tabIndex={-1}
            data-testid="notification-panel"
        >
            <div className={styles.head}>
                <div className={styles.titleRow}>
                    <h2 id={TITLE_ID} className={styles.title}>{t('Notifications')}</h2>
                    {unread > 0 && (
                        <button className={styles.textButton} type="button" onClick={onMarkAllRead}>
                            <Icon name="checks" />
                            {t('Mark all as read')}
                        </button>
                    )}
                    <button
                        className={styles.close}
                        type="button"
                        aria-label={t('Close notifications')}
                        onClick={onClose}
                    >
                        <Icon name="close" />
                    </button>
                </div>
            </div>
            <div ref={scrollRef} className={styles.scroll} data-testid="notification-scroll">
                {content}
            </div>
        </aside>
    );
};
