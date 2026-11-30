import { apiPost } from '../liveblog-common/api';
import { setSession } from '../liveblog-common/session';

/**
 * Login through an Airtime login link, `#/airtime-login?token=...`.
 *
 * Runs instead of the Angular bootstrap: the token is exchanged for a
 * session, which replaces any stored one like a regular login, and the page
 * reloads on the blog's editor, so the app boots from storage as usual. On
 * failure the stored session is left as is and the page shows a plain
 * message; these accounts have no password, so the login form would be a
 * dead end.
 */

const ROUTE = '#/airtime-login';

const FAILURE_MESSAGE = 'This login link is invalid or has expired. '
    + 'Please open the blog again from Airtime.';

// null when the page is not an Airtime login; '' when the token is missing
export const getAirtimeLoginToken = (hash: string = window.location.hash): string | null => {
    if (hash !== ROUTE && hash.indexOf(ROUTE + '?') !== 0) {
        return null;
    }

    return new URLSearchParams(hash.slice(ROUTE.length + 1)).get('token') || '';
};

const showFailure = (): void => {
    const message = document.createElement('p');

    message.textContent = FAILURE_MESSAGE;
    message.style.cssText = 'max-width: 480px; margin: 20vh auto; padding: 0 16px; '
        + 'font: 16px/1.5 "Helvetica Neue", Helvetica, Arial, sans-serif; text-align: center;';

    // The body holds the Angular app's markup, hidden by `ng-cloak` until a
    // bootstrap that does not happen on this page.
    document.body.innerHTML = '';
    document.body.className = '';
    document.body.appendChild(message);
};

export const completeAirtimeLogin = async(token: string): Promise<void> => {
    let data;

    try {
        if (!token) {
            throw new Error('Missing login token');
        }
        // anonymous: a session already open in this browser stays untouched
        // unless the exchange succeeds
        data = await apiPost('/airtime_login', { token: token }, { anonymous: true });
    } catch (error) {
        showFailure();
        return;
    }

    // Same as a logout: core's session.clear() wipes all of localStorage,
    // which also drops a support user's impersonation stash.
    localStorage.clear();
    setSession({
        token: data.session.token,
        id: data.session._id,
        identity: data.identity,
        href: data.session._links && data.session._links.self && data.session._links.self.href,
    });

    // Only the hash changes, which does not load the page by itself.
    window.history.replaceState(null, '', window.location.pathname + '#/liveblog/edit/' + data.blog_id);
    window.location.reload();
};
