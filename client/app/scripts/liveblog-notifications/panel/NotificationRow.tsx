import React from 'react';
import moment from 'moment';
import { t } from '../../liveblog-common/i18n';
import { renderTags } from '../../liveblog-common/i18n/react';
import { Avatar } from '../account/Avatar';
import { Icon } from '../shared/icons';
import {
    actorName,
    formatActivityMessage,
    INotification,
    kindOf,
    linkOf,
    messageFor,
    subjectTitle,
    userOf,
} from './notifications';
import styles from './NotificationRow.module.scss';

interface IProps {
    notification: INotification;
    unread: boolean;
    // `followedLink` is true when the click was on a link, which navigates by itself.
    onActivate: (notification: INotification, followedLink: boolean) => void;
}

export const NotificationRow: React.FunctionComponent<IProps> = ({ notification, unread, onActivate }) => {
    const kind = kindOf(notification);
    const link = linkOf(notification);
    const name = actorName(notification);
    const user = userOf(notification);
    const title = subjectTitle(notification);
    const comment = (kind === 'notify' || kind === 'mention') && notification.data
        ? notification.data.comment : null;

    // The subject renders as a link, or a button where the row acts without a URL (mentions).
    const subject = () => (link
        ? <a className={styles.subject} href={link} title={title}>{title}</a>
        : (
            <button className={styles.subject} type="button" title={title}>
                {title}
            </button>
        ));

    const text = kind === 'activity'
        ? (
            <button className={styles.plain} type="button">
                {renderTags(
                    // eslint-disable-next-line spaced-comment
                    /// Keep the <user> tags and the {{ }} names unchanged.
                    t('<user>{{name}}</user>: {{message}}', { message: formatActivityMessage(notification) }),
                    {
                        user: () => <strong>{name || t('System')}</strong>,
                    }
                )}
            </button>
        )
        : renderTags(messageFor(notification), {
            user: () => <strong>{name}</strong>,
            subject: subject,
        });

    return (
        <li
            className={styles.item}
            data-testid="notification-row"
            data-unread={unread ? 'true' : 'false'}
            onClick={(event) => onActivate(notification, Boolean((event.target as Element).closest('a')))}
        >
            {user ? (
                <Avatar
                    className={styles.icon}
                    name={user.display_name || user.username || name}
                    pictureUrl={user.picture_url}
                />
            ) : (
                <span className={`${styles.icon} ${styles.iconSystem}`} aria-hidden="true">
                    <Icon name="bell" size={18} />
                </span>
            )}
            <div className={styles.body}>
                <p className={styles.text}>{text}</p>
                {comment && <p className={styles.sub}>{comment}</p>}
                <p className={styles.time}>
                    <time dateTime={notification._created}>{moment(notification._created).fromNow()}</time>
                </p>
                {kind === 'request' && link && (
                    <div className={styles.actions}>
                        <a className={styles.action} href={link}>{t('Review request')}</a>
                    </div>
                )}
            </div>
            {/* Hidden, not removed, when read, so the text does not move. */}
            <span className={styles.dot} style={{ visibility: unread ? 'visible' : 'hidden' }}>
                {unread && <span className={styles.sr}>{t('Unread')}</span>}
            </span>
        </li>
    );
};
