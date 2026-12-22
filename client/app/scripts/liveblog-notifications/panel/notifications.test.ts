import { describe, expect, it } from 'vitest';
import {
    actorName,
    appendPage,
    buildCountQuery,
    buildQuery,
    buildUnreadQuery,
    countText,
    hasMore,
    formatActivityMessage,
    INotification,
    initialsOf,
    isForUser,
    isUnread,
    kindOf,
    linkOf,
    mergeFirstPage,
    messageFor,
    nextPage,
    PAGE_SIZE,
    readRecipients,
    runLimited,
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
        page: params.get('page'),
        sort: params.get('sort') && JSON.parse(params.get('sort')),
        embedded: params.get('embedded') && JSON.parse(params.get('embedded')),
    };
};

describe('buildQuery', () => {
    it('asks for one page of the notifications of the user, newest first, with the actor embedded', () => {
        const query = queryParams(buildQuery({ _id: ME, user_type: 'administrator' }, 3));

        expect(query.path).toBe('/activity');
        expect(query.where).toEqual({ 'recipients.user_id': ME });
        expect(query.maxResults).toBe('10');
        expect(query.page).toBe('3');
        expect(query.sort).toEqual([['_created', -1], ['_id', -1]]);
        expect(query.embedded).toEqual({ user: 1 });
    });

    it('starts at the first page', () => {
        expect(queryParams(buildQuery({ _id: ME })).page).toBe('1');
    });

    it('leaves out system messages for non-admin users, as core does', () => {
        const query = queryParams(buildQuery({ _id: ME, user_type: 'user' }));

        expect(query.where).toEqual({ 'recipients.user_id': ME, user: { $exists: true } });
    });
});

describe('buildCountQuery and buildUnreadQuery', () => {
    const unreadWhere = {
        'recipients.user_id': ME,
        user: { $exists: true },
        recipients: { $elemMatch: { user_id: ME, read: { $ne: true } } },
    };

    it('counts the unread notifications with the list filter and one row', () => {
        const query = queryParams(buildCountQuery({ _id: ME, user_type: 'user' }));

        expect(query.path).toBe('/activity');
        expect(query.where).toEqual(unreadWhere);
        expect(query.maxResults).toBe('1');
        expect(query.embedded).toBeNull();
    });

    it('pages through the unread notifications in a stable order', () => {
        const query = queryParams(buildUnreadQuery({ _id: ME, user_type: 'user' }, 2));

        expect(query.where).toEqual(unreadWhere);
        expect(query.maxResults).toBe('50');
        expect(query.page).toBe('2');
        expect(query.sort).toEqual([['_created', -1], ['_id', -1]]);
    });
});

describe('paging', () => {
    const rows = (...ids: string[]) => ids.map((id) => notification({ _id: id }));
    const idList = (items: INotification[]) => items.map((item) => item._id);
    const page = (from: number) => rows(...Array.from({ length: PAGE_SIZE }, (_, i) => 'n' + (from + i)));

    it('loads the page after the rows it has, overlapping a partly loaded page', () => {
        expect(nextPage(0)).toBe(1);
        expect(nextPage(10)).toBe(2);
        expect(nextPage(13)).toBe(2);
        expect(nextPage(20)).toBe(3);
    });

    it('has more while fewer rows are loaded than the server has', () => {
        expect(hasMore(10, 12)).toBe(true);
        expect(hasMore(12, 12)).toBe(false);
        expect(hasMore(0, 0)).toBe(false);
    });

    it('appends a page by `_id`: known rows are replaced in place, new ones go to the end', () => {
        const fresh = notification({ _id: 'b', _etag: 'new' });
        const merged = appendPage(rows('a', 'b', 'c'), [fresh, ...rows('d')]);

        expect(idList(merged)).toEqual(['a', 'b', 'c', 'd']);
        expect(merged[1]._etag).toBe('new');
    });

    it('puts a fresh first page on top and keeps the pages already loaded', () => {
        const loaded = [...page(0), ...page(10)];
        const merged = mergeFirstPage(loaded, [...rows('new1', 'new2'), ...page(0).slice(0, 8)]);

        expect(merged).toHaveLength(22);
        expect(idList(merged).slice(0, 3)).toEqual(['new1', 'new2', 'n0']);
        expect(idList(merged).slice(-1)).toEqual(['n19']);
    });

    it('starts over when a full first page shares no row with the loaded ones', () => {
        expect(idList(mergeFirstPage(page(0), page(100)))).toEqual(idList(page(100)));
    });

    it('keeps the loaded rows when a short first page is all new', () => {
        expect(idList(mergeFirstPage(rows('a'), rows('b')))).toEqual(['b', 'a']);
    });
});

describe('countText', () => {
    it('shows the number up to 99 and "99+" above', () => {
        expect(countText(1)).toBe('1');
        expect(countText(99)).toBe('99');
        expect(countText(100)).toBe('99+');
        expect(countText(1234)).toBe('99+');
    });
});

describe('runLimited', () => {
    const deferred = () => {
        let resolve: () => void;
        let reject: (error: Error) => void;
        const promise = new Promise<void>((res, rej) => {
            resolve = res;
            reject = rej;
        });

        return { promise: promise, resolve: () => resolve(), reject: (error: Error) => reject(error) };
    };
    const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

    it('runs every item with at most `limit` in flight', async() => {
        const pending: { [item: number]: ReturnType<typeof deferred> } = {};
        let inFlight = 0;
        let most = 0;
        const done: number[] = [];
        const run = runLimited([1, 2, 3, 4, 5, 6, 7], 4, (item) => {
            pending[item] = deferred();
            inFlight += 1;
            most = Math.max(most, inFlight);
            return pending[item].promise.then(() => {
                inFlight -= 1;
                done.push(item);
            });
        });

        for (let item = 1; item <= 7; item++) {
            await flush();
            pending[item].resolve();
        }
        await run;

        expect(most).toBe(4);
        expect(done.sort()).toEqual([1, 2, 3, 4, 5, 6, 7]);
    });

    it('rejects on a failure and starts nothing new after it', async() => {
        const started: number[] = [];
        const run = runLimited([1, 2, 3, 4], 1, (item) => {
            started.push(item);
            return item === 2 ? Promise.reject(new Error('412')) : Promise.resolve();
        });

        await expect(run).rejects.toThrow('412');
        expect(started).toEqual([1, 2]);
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
