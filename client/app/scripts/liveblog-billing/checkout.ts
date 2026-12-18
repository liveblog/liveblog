import { apiPost, ApiError } from '../liveblog-common/api';

const redirectToCheckout = (path: string, body: object, fallbackMessage: string): Promise<void> => {
    return apiPost(path, { ...body, return_url: window.location.origin })
        .catch((error) => {
            throw new Error(error instanceof ApiError ? error.message : fallbackMessage);
        })
        .then((data) => {
            if (!data || !data.url) {
                throw new Error(fallbackMessage);
            }
            window.location.href = data.url;
        });
};

/**
 * Opens Stripe Checkout for `priceId` and comes back to the app. Rejects with
 * the server's message when it refuses, otherwise with `fallbackMessage`.
 */
export const startCheckout = (priceId: string, fallbackMessage: string): Promise<void> =>
    redirectToCheckout('/billing/checkout', { price_id: priceId }, fallbackMessage);

/** Opens Stripe Checkout for the plan of the tenant's ended subscription. */
export const startResubscribe = (fallbackMessage: string): Promise<void> =>
    redirectToCheckout('/billing/resubscribe', {}, fallbackMessage);

/**
 * Calls `onRestore` when the browser shows the page again from its back/forward
 * cache, as after Back from Checkout, where state set before the redirect
 * would otherwise survive. Returns a function that stops listening.
 */
export const onPageRestore = (onRestore: () => void): (() => void) => {
    const listener = (event: PageTransitionEvent) => {
        if (event.persisted) {
            onRestore();
        }
    };

    window.addEventListener('pageshow', listener);
    return () => window.removeEventListener('pageshow', listener);
};
