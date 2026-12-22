// Keys include the tenant id, so accounts in the same browser do not share them.
// Superdesk clears localStorage on logout.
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
        // Without storage, the notice just shows again on the next page load.
    }
};

const HOUR_MS = 3_600_000;

// A closed "plan ends soon" notice shows again when this many hours are left.
export const LAST_CALL_HOURS = 2;

export const expiryMilestone = (expiresAt: Date, now = Date.now()): string =>
    expiresAt.getTime() - now <= LAST_CALL_HOURS * HOUR_MS ? `${LAST_CALL_HOURS}h` : '24h';

export const lastCallAt = (expiresAt: Date): number => expiresAt.getTime() - LAST_CALL_HOURS * HOUR_MS;
