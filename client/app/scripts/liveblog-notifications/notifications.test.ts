import { describe, expect, it } from 'vitest';
import {
    actorName,
    buildQuery,
    countUnread,
    formatActivityMessage,
    INotification,
    initialsOf,
    isForUser,
    isUnread,
    kindOf,
    linkOf,
    messageFor,
    readRecipients,
    subjectTitle,
} from './notifications';

const ME = 'me';
const OTHER = 'other';

const notification = (overrides: Partial<INotification> = {}): INotification => ({
    _id: 'n1',
    _created: '2026-12-18T10:00:00+0000',
    name: 'liveblog:add',
    recipients: [{ user_id: ME, read: false }, { user_id: OTHER, read: true }],
    ...overrides,
});

const queryParams = (url: string) => {
    const [path, query] = url.split('?');
    const params = new URLSearchParams(query);

    return {
        path: path,
        where: JSON.parse(params.get('where')),
        maxResults: params.get('max_results'),
        embedded: JSON.parse(params.get('embedded')),
    };
};

describe('buildQuery', () => {
    it('asks for the latest notifications of the user with the actor embedded', () => {
        const query = queryParams(buildQuery({ _id: ME, user_type: 'administrator' }));

        expect(query.path).toBe('/activity');
        expect(query.where).toEqual({ 'recipients.user_id': ME });
        expect(query.maxResults).toBe('8');
        expect(query.embedded).toEqual({ user: 1 });
    });

    it('leaves out system messages for non-admin users, as core does', () => {
        const query = queryParams(buildQuery({ _id: ME, user_type: 'user' }));

        expect(query.where).toEqual({ 'recipients.user_id': ME, user: { $exists: true } });
    });
});

describe('read state', () => {
    it('is per recipient', () => {
        const item = notification();

        expect(isUnread(item, ME)).toBe(true);
        expect(isUnread(item, OTHER)).toBe(false);
    });

    it('treats a missing recipient record as unread', () => {
        expect(isUnread(notification({ recipients: [] }), ME)).toBe(true);
        expect(isUnread(notification({ recipients: undefined }), ME)).toBe(true);
    });

    it('counts only what the user has not read', () => {
        const items = [
            notification({ _id: 'a' }),
            notification({ _id: 'b', recipients: [{ user_id: ME, read: true }] }),
            notification({ _id: 'c', recipients: [{ user_id: OTHER, read: false }, { user_id: ME }] }),
        ];

        expect(countUnread(items, ME)).toBe(2);
        expect(countUnread(items, OTHER)).toBe(2);
        expect(countUnread([], ME)).toBe(0);
    });

    it('marks only the user read and keeps the other recipients as they are', () => {
        const item = notification();
        const recipients = readRecipients(item, ME);

        expect(recipients).toEqual([{ user_id: ME, read: true }, { user_id: OTHER, read: true }]);
        expect(item.recipients[0].read).toBe(false);
    });

    it('has nothing to save when the user already read it or is no recipient', () => {
        expect(readRecipients(notification(), OTHER)).toBeNull();
        expect(readRecipients(notification(), 'stranger')).toBeNull();
    });
});

describe('isForUser', () => {
    it('matches the recipients of a websocket event', () => {
        expect(isForUser({ _dest: [{ user_id: ME }] }, ME)).toBe(true);
        expect(isForUser({ _dest: [{ user_id: OTHER }] }, ME)).toBe(false);
        expect(isForUser({}, ME)).toBe(false);
        expect(isForUser(undefined, ME)).toBe(false);
    });
});

describe('text per kind', () => {
    it('maps the activity names the pane renders', () => {
        expect(kindOf(notification({ name: 'notify' }))).toBe('notify');
        expect(kindOf(notification({ name: 'user:mention' }))).toBe('mention');
        expect(kindOf(notification({ name: 'liveblog:request' }))).toBe('request');
        expect(kindOf(notification({ name: 'liveblog:add' }))).toBe('add');
        expect(kindOf(notification({ name: 'upload' }))).toBe('activity');
    });

    it('gives each kind the wording of the classic pane', () => {
        expect(messageFor(notification({ name: 'notify' })))
            .toBe('<user>{{name}}</user> commented on <subject>{{title}}</subject>:');
        expect(messageFor(notification({ name: 'user:mention' })))
            .toBe('<user>{{name}}</user> mentioned you in <subject>{{title}}</subject>:');
        expect(messageFor(notification({ name: 'liveblog:request' })))
            .toBe('<user>{{name}}</user> requested access to <subject>{{title}}</subject>');
        expect(messageFor(notification({ name: 'liveblog:add' })))
            .toBe('<user>{{name}}</user> added you as a member of <subject>{{title}}</subject>');
        expect(messageFor(notification({ name: 'upload' }))).toBe('');
    });

    it('links each kind where the classic pane links it', () => {
        expect(linkOf(notification({ name: 'liveblog:request', item: 'b1' })))
            .toBe('#/liveblog/settings/b1?tab=team');
        expect(linkOf(notification({ name: 'liveblog:add', item: 'b1' })))
            .toBe('#/liveblog/edit/b1?panel=editor');
        expect(linkOf(notification({ name: 'notify', item: 'i1', data: { comment_id: 'c1' } })))
            .toBe('#/authoring/i1?_id=i1&comments=c1');
        expect(linkOf(notification({ name: 'user:mention' }))).toBeNull();
        expect(linkOf(notification({ name: 'upload' }))).toBeNull();
    });

    it('reads the blog title from data for blog kinds and from the item otherwise', () => {
        expect(subjectTitle(notification({ name: 'liveblog:request', data: { item_slugline: 'Election' } })))
            .toBe('Election');
        expect(subjectTitle(notification({ name: 'notify', item_slugline: 'Budget' }))).toBe('Budget');
    });

    it('names the actor from user_name, then the embedded user', () => {
        expect(actorName(notification({ user_name: 'maya' }))).toBe('maya');
        expect(actorName(notification({ user: { _id: 'u', display_name: 'Maya Okafor' } }))).toBe('Maya Okafor');
        expect(actorName(notification({ user: 'u' }))).toBe('');
    });

    it('fills the generic activity message from its data, like sdActivityMessage', () => {
        const item = notification({
            name: 'upload',
            message: 'uploaded media {{ name }} to {{blog}}',
            data: { name: 'photo.jpg', blog: 'Storm watch' },
        });

        expect(formatActivityMessage(item)).toBe('uploaded media photo.jpg to Storm watch');
    });
});

describe('initialsOf', () => {
    it('takes one letter per word, like sdUserAvatar', () => {
        expect(initialsOf('Sam Rivera')).toBe('SR');
        expect(initialsOf('admin')).toBe('A');
        expect(initialsOf('')).toBe('');
    });
});
