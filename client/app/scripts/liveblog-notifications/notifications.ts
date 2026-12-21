import { t, t as translateAtRuntime } from '../liveblog-common/i18n';

// Same page size as core's userNotifications, so both UIs count the same items.
export const PAGE_SIZE = 8;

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

export const buildQuery = (identity: IIdentity): string => {
    const where: { [key: string]: any } = { 'recipients.user_id': identity._id };

    // core hides system messages from non-admin users
    if (identity.user_type === 'user') {
        where.user = { $exists: true };
    }

    const params = [
        'where=' + encodeURIComponent(JSON.stringify(where)),
        'max_results=' + PAGE_SIZE,
        'embedded=' + encodeURIComponent(JSON.stringify({ user: 1 })),
    ];

    return '/activity?' + params.join('&');
};

const findRecipient = (notification: INotification, userId: string): IRecipient | undefined =>
    (notification.recipients || []).find((recipient) => recipient.user_id === userId);

export const isUnread = (notification: INotification, userId: string): boolean => {
    const recipient = findRecipient(notification, userId);

    return !(recipient && recipient.read);
};

export const countUnread = (notifications: INotification[], userId: string): number =>
    notifications.filter((notification) => isUnread(notification, userId)).length;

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
