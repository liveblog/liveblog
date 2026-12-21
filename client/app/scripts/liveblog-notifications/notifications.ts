import { t, t as translateAtRuntime } from '../liveblog-common/i18n';

// Rows per request. The classic pane (core's userNotifications) loads only its newest 8 and counts the
// unread among those; this panel pages through all of them and asks the server for the unread count.
export const PAGE_SIZE = 10;
// Rows per request while collecting every unread notification for "Mark all as read".
export const MARK_ALL_PAGE_SIZE = 50;
export const MARK_ALL_CONCURRENCY = 4;

export interface IRecipient {
    user_id?: string; // eslint-disable-line camelcase
    desk_id?: string; // eslint-disable-line camelcase
    read?: boolean;
}

export interface INotificationUser {
    _id: string;
    display_name?: string; // eslint-disable-line camelcase
    username?: string;
    picture_url?: string; // eslint-disable-line camelcase
}

export interface INotification {
    _id: string;
    _etag?: string;
    _created: string;
    name: string;
    message?: string;
    data?: { [key: string]: any };
    item?: string;
    item_slugline?: string; // eslint-disable-line camelcase
    user?: INotificationUser | string;
    user_name?: string; // eslint-disable-line camelcase
    recipients?: IRecipient[];
}

export interface IIdentity {
    _id: string;
    user_type?: string; // eslint-disable-line camelcase
    display_name?: string; // eslint-disable-line camelcase
    username?: string;
    picture_url?: string; // eslint-disable-line camelcase
}

export type NotificationKind = 'notify' | 'mention' | 'request' | 'add' | 'activity';

// core's filter for the notifications of a user
const filterFor = (identity: IIdentity): { [key: string]: any } => {
    const where: { [key: string]: any } = { 'recipients.user_id': identity._id };

    // core hides system messages from non-admin users
    if (identity.user_type === 'user') {
        where.user = { $exists: true };
    }

    return where;
};

const unreadFilterFor = (identity: IIdentity): { [key: string]: any } => ({
    ...filterFor(identity),
    recipients: { $elemMatch: { user_id: identity._id, read: { $ne: true } } },
});

// Rows created in the same second keep one order across pages.
const SORT = encodeURIComponent(JSON.stringify([['_created', -1], ['_id', -1]]));

const activityUrl = (where: { [key: string]: any }, params: string[]): string =>
    '/activity?' + ['where=' + encodeURIComponent(JSON.stringify(where))].concat(params).join('&');

/** One page of the list, newest first, with the actor embedded. Pages start at 1. */
export const buildQuery = (identity: IIdentity, page: number = 1): string => activityUrl(filterFor(identity), [
    'max_results=' + PAGE_SIZE,
    'page=' + page,
    'sort=' + SORT,
    'embedded=' + encodeURIComponent(JSON.stringify({ user: 1 })),
]);

/** The cheapest request for the number of unread notifications: the answer is its `_meta.total`. */
export const buildCountQuery = (identity: IIdentity): string =>
    activityUrl(unreadFilterFor(identity), ['max_results=1']);

/** One page of the unread notifications, for marking all of them read. */
export const buildUnreadQuery = (identity: IIdentity, page: number): string =>
    activityUrl(unreadFilterFor(identity), [
        'max_results=' + MARK_ALL_PAGE_SIZE,
        'page=' + page,
        'sort=' + SORT,
    ]);

/**
 * The page to load after the given number of rows. Rows that arrived on top since shift the server's
 * offsets, so this can overlap rows already loaded; `appendPage` drops those.
 */
export const nextPage = (loaded: number): number => Math.floor(loaded / PAGE_SIZE) + 1;

export const hasMore = (loaded: number, total: number): boolean => loaded < total;

const idsOf = (notifications: INotification[]): { [id: string]: INotification } => {
    const ids: { [id: string]: INotification } = {};

    notifications.forEach((notification) => {
        ids[notification._id] = notification;
    });

    return ids;
};

/** `incoming` replaces the rows with the same `_id` in place; the new ones go to the end. */
export const appendPage = (current: INotification[], incoming: INotification[]): INotification[] => {
    const fresh = idsOf(incoming);
    const known = idsOf(current);

    return current
        .map((notification) => fresh[notification._id] || notification)
        .concat(incoming.filter((notification) => !known[notification._id]));
};

/**
 * A fresh first page on top of the rows already loaded. When a full first page shares no row with
 * them, more than a page arrived since and keeping them would leave a gap, so it replaces them.
 */
export const mergeFirstPage = (current: INotification[], firstPage: INotification[]): INotification[] => {
    const fresh = idsOf(firstPage);
    const rest = current.filter((notification) => !fresh[notification._id]);

    if (current.length > 0 && rest.length === current.length && firstPage.length >= PAGE_SIZE) {
        return firstPage;
    }

    return firstPage.concat(rest);
};

/** What the bell shows: the number, or "99+" above 99. */
export const countText = (count: number): string => (count > 99 ? '99+' : String(count));

/** Runs `task` on every item, at most `limit` at a time, and starts no new one after a failure. */
export const runLimited = <T>(items: T[], limit: number, task: (item: T) => Promise<unknown>): Promise<void> => {
    let next = 0;
    let failed = false;

    const worker = (): Promise<void> => {
        if (failed || next >= items.length) {
            return Promise.resolve();
        }

        return task(items[next++]).then(worker, (error) => {
            failed = true;
            throw error;
        });
    };

    const workers: Array<Promise<void>> = [];

    for (let i = 0; i < Math.min(limit, items.length); i++) {
        workers.push(worker());
    }

    return Promise.all(workers).then(() => undefined);
};

const findRecipient = (notification: INotification, userId: string): IRecipient | undefined =>
    (notification.recipients || []).find((recipient) => recipient.user_id === userId);

export const isUnread = (notification: INotification, userId: string): boolean => {
    const recipient = findRecipient(notification, userId);

    return !(recipient && recipient.read);
};

/** The recipients list with the given user marked read, or null when nothing changes. */
export const readRecipients = (notification: INotification, userId: string): IRecipient[] | null => {
    const recipients = notification.recipients || [];
    const recipient = findRecipient(notification, userId);

    if (!recipient || recipient.read) {
        return null;
    }

    return recipients.map((entry) => (entry === recipient ? { ...entry, read: true } : entry));
};

/** Whether a websocket event is addressed to the user, as core's `isCurrentUser` checks it. */
export const isForUser = (extras: any, userId: string): boolean => {
    const dest: IRecipient[] = (extras && extras._dest) || [];

    return dest.some((recipient) => recipient.user_id === userId);
};

export const kindOf = (notification: INotification): NotificationKind => {
    switch (notification.name) {
    case 'notify':
        return 'notify';
    case 'user:mention':
        return 'mention';
    case 'liveblog:request':
        return 'request';
    case 'liveblog:add':
        return 'add';
    default:
        return 'activity';
    }
};

export const userOf = (notification: INotification): INotificationUser | null =>
    notification.user && typeof notification.user === 'object' ? notification.user : null;

export const actorName = (notification: INotification): string => {
    const user = userOf(notification);

    return notification.user_name || (user && (user.display_name || user.username)) || '';
};

/** Title of the blog or item the notification is about, from where each kind stores it. */
export const subjectTitle = (notification: INotification): string => {
    if (kindOf(notification) === 'request' || kindOf(notification) === 'add') {
        return (notification.data && notification.data.item_slugline) || '';
    }
    return notification.item_slugline || '';
};

/** Link of the row, as the classic pane builds it; null when the row has no link. */
export const linkOf = (notification: INotification): string | null => {
    switch (kindOf(notification)) {
    case 'notify':
        return `#/authoring/${notification.item}?_id=${notification.item}`
            + `&comments=${(notification.data && notification.data.comment_id) || ''}`;
    case 'request':
        return `#/liveblog/settings/${notification.item}?tab=team`;
    case 'add':
        return `#/liveblog/edit/${notification.item}?panel=editor`;
    default:
        return null;
    }
};

/**
 * Text of the kinds with their own wording, with `<user>` and `<subject>` tags for the actor and the
 * blog or item; empty for the generic activity kind.
 */
export const messageFor = (notification: INotification): string => {
    switch (kindOf(notification)) {
    case 'notify':
        // eslint-disable-next-line spaced-comment
        /// Keep the <user> and <subject> tags and the {{ }} names unchanged.
        return t('<user>{{name}}</user> commented on <subject>{{title}}</subject>:');
    case 'mention':
        // eslint-disable-next-line spaced-comment
        /// Keep the <user> and <subject> tags and the {{ }} names unchanged.
        return t('<user>{{name}}</user> mentioned you in <subject>{{title}}</subject>:');
    case 'request':
        // eslint-disable-next-line spaced-comment
        /// Keep the <user> and <subject> tags and the {{ }} names unchanged.
        return t('<user>{{name}}</user> requested access to <subject>{{title}}</subject>');
    case 'add':
        // eslint-disable-next-line spaced-comment
        /// Keep the <user> and <subject> tags and the {{ }} names unchanged.
        return t('<user>{{name}}</user> added you as a member of <subject>{{title}}</subject>');
    default:
        return '';
    }
};

/** Generic activity text, as core's `sdActivityMessage.format` builds it. */
export const formatActivityMessage = (notification: INotification): string => {
    // The message ids come from the server, so they cannot be string literals for `i18n:extract`.
    let message = translateAtRuntime(notification.message || '');
    const data = notification.data || {};

    Object.keys(data).forEach((tag) => {
        message = message.replace(new RegExp('{{\\s*' + tag + '\\s*}}', 'gi'), data[tag]);
    });

    return message;
};

export const nameOf = (user: IIdentity): string => user.display_name || user.username || '';

export const initialsOf = (name: string): string =>
    (name || '').replace(/\W*(\w)\w*/g, '$1').toUpperCase();
