// What the user has already seen or dismissed of the billing notices, per
// browser. Keys start with the tenant id (from /billing/status), so another
// account in the same browser starts fresh. Superdesk clears localStorage on
// logout, so all of it is forgotten then too.
const PREFIX = 'lb:billing:';

const key = (parts: Array<string | null | undefined>): string =>
    PREFIX + parts.map((part) => part || '').join(':');

export const isRemembered = (parts: Array<string | null | undefined>): boolean => {
    try {
        return localStorage.getItem(key(parts)) !== null;
    } catch (error) {
        return false;
    }
};

export const remember = (parts: Array<string | null | undefined>): void => {
    try {
        localStorage.setItem(key(parts), new Date().toISOString());
    } catch (error) {
        // Storage full or disabled: the notice shows again on the next page load.
    }
};

const HOUR_MS = 3_600_000;

// Hours left at which a dismissed "plan ends soon" notice shows again.
export const LAST_CALL_HOURS = 2;

export const expiryMilestone = (expiresAt: Date, now = Date.now()): string =>
    expiresAt.getTime() - now <= LAST_CALL_HOURS * HOUR_MS ? `${LAST_CALL_HOURS}h` : '24h';

export const lastCallAt = (expiresAt: Date): number => expiresAt.getTime() - LAST_CALL_HOURS * HOUR_MS;
