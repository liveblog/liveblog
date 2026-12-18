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

export const startCheckout = (priceId: string, fallbackMessage: string): Promise<void> =>
    redirectToCheckout('/billing/checkout', { price_id: priceId }, fallbackMessage);

export const startResubscribe = (fallbackMessage: string): Promise<void> =>
    redirectToCheckout('/billing/resubscribe', {}, fallbackMessage);

// Back from Checkout can restore the page from bfcache with the state set before the redirect.
export const onPageRestore = (onRestore: () => void): (() => void) => {
    const listener = (event: PageTransitionEvent) => {
        if (event.persisted) {
            onRestore();
        }
    };

    window.addEventListener('pageshow', listener);
    return () => window.removeEventListener('pageshow', listener);
};
