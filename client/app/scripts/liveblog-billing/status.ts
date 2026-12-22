import _ from 'lodash';
import { apiGet } from '../liveblog-common/api';
import { getToken } from '../liveblog-common/session';
import { lastCallAt } from './notice-memory';

export interface IBillingStatus {
    billingRequired: boolean;
    accessAllowed: boolean;
    redirect: string | null;
    status: string | null;
    tenantId?: string;
    pricingUrl?: string;
    planExpiresAt?: string | null;
    expiresSoon?: boolean;
    expiresSoonAt?: string | null;
    newEvent?: boolean;
    checkoutPriceId?: string;
    canChoosePlan?: boolean;
    canResubscribe?: boolean;
    planPaidDays?: number;
    planScheduledStart?: string | null;
    planAutoStartAt?: string;
    wouldExpireAt?: string;
}

type IListener = (status: IBillingStatus | null) => void;

const MINUTE_MS = 60_000;
const HOUR_MS = 60 * MINUTE_MS;
const STALE_AFTER_MS = 5 * MINUTE_MS;

let status: IBillingStatus | null = null;
let request: Promise<IBillingStatus | null> | null = null;
let latestRequest = 0;
let loadedAt = 0;
let timer: number | undefined;
const listeners = new Set<IListener>();

const time = (date: string): number => new Date(date).getTime();

/** When a Go plan that has not started yet will start by itself. */
export const coverageStartsAt = (current: IBillingStatus): Date =>
    new Date(Math.min(...[current.planScheduledStart, current.planAutoStartAt]
        .filter(Boolean)
        .map((date) => time(date as string))));

// Time until the notices can change by themselves, null when they cannot.
const nextCheckIn = (current: IBillingStatus | null): number | null => {
    const now = Date.now();
    const changes: number[] = [];

    if (current?.status === 'scheduled') {
        changes.push(coverageStartsAt(current).getTime());
    } else if (current?.accessAllowed && current.planExpiresAt) {
        const lastCall = lastCallAt(new Date(current.planExpiresAt));

        if (!current.expiresSoon && current.expiresSoonAt) {
            changes.push(time(current.expiresSoonAt));
        }
        if (lastCall > now) {
            changes.push(lastCall);
        }
        changes.push(time(current.planExpiresAt));
    } else {
        return null;
    }

    const next = Math.min(...changes);
    // In the past when the request failed or the browser clock is ahead of the server.
    const delay = next > now ? next - now + 1000 : STALE_AFTER_MS;

    // Hourly, so "ends in 18 hours" stays right. Browsers fire a timer over 24 days at once.
    return Math.min(delay, current.expiresSoon ? HOUR_MS : 12 * HOUR_MS);
};

const publish = (next: IBillingStatus | null): void => {
    const delay = nextCheckIn(next);

    status = next;
    window.clearTimeout(timer);
    if (delay !== null) {
        timer = window.setTimeout(() => reloadBillingStatus(), delay);
    }
    listeners.forEach((listener) => listener(status));
};

/** Always asks the server. Rejects when the request fails. */
export const fetchBillingStatus = (): Promise<IBillingStatus | null> => {
    const id = ++latestRequest;

    if (!getToken()) {
        request = null;
        loadedAt = 0;
        publish(null);
        return Promise.resolve(null);
    }

    request = apiGet('/billing/status').then(
        (data) => {
            const loaded = data && _.mapKeys(data, (_value, name) => _.camelCase(name)) as any;

            if (id === latestRequest) {
                request = null;
                loadedAt = Date.now();
                publish(loaded);
            }
            return loaded;
        },
        (error) => {
            if (id === latestRequest) {
                request = null;
                publish(status);
            }
            throw error;
        }
    );
    return request;
};

/** Like `fetchBillingStatus`, but shares a request that is already on its way. */
export const loadBillingStatus = (): Promise<IBillingStatus | null> => request || fetchBillingStatus();

/** Call after anything that changes the plan. */
export const reloadBillingStatus = (): void => {
    fetchBillingStatus().catch(() => undefined);
};

/** Calls `listener` now and on every change. Returns a function that stops it. */
export const subscribeBillingStatus = (listener: IListener): (() => void) => {
    listeners.add(listener);
    listener(status);
    if (!status) {
        loadBillingStatus().catch(() => undefined);
    }
    return () => {
        listeners.delete(listener);
    };
};

export const watchBillingStatus = ($rootScope: any, SESSION_EVENTS: any): void => {
    $rootScope.$on(SESSION_EVENTS.LOGIN, reloadBillingStatus);
    $rootScope.$on(SESSION_EVENTS.LOGOUT, reloadBillingStatus);

    // The plan can change in another tab, and timers stop while the computer sleeps.
    document.addEventListener('visibilitychange', () => {
        const canChange = !status || !status.accessAllowed || nextCheckIn(status) !== null;
        const isStale = Date.now() - loadedAt > STALE_AFTER_MS;

        if (document.visibilityState === 'visible' && getToken() && canChange && isStale) {
            loadBillingStatus().catch(() => undefined);
        }
    });
};
