import { useEffect, useState } from 'react';
import { IBillingStatus, loadBillingStatus, subscribeBillingStatus } from '../../liveblog-billing/status';
import { t } from '../../liveblog-common/i18n';

/** Text of the link that opens the plan picker, null when the user cannot choose a plan. */
export const planLinkLabel = (status: IBillingStatus | null): string | null => {
    if (!status || !status.billingRequired || !status.canChoosePlan) {
        return null;
    }

    return status.planExpiresAt || status.status === 'scheduled' ? t('Upgrade plan') : t('Choose a plan');
};

/** `notice-memory` key of the avatar dot, shared with `lbBillingMenuDot`. Null when there is nothing to show. */
export const menuDotKey = (status: IBillingStatus | null): Array<string | null | undefined> | null =>
    status && status.billingRequired && status.status === 'scheduled'
        ? [status.tenantId, 'menu-seen', status.status, status.planAutoStartAt]
        : null;

/** The shared billing status. With `refresh` it also asks the server on mount, and is null if that fails. */
export const useBillingStatus = (refresh: boolean = false): IBillingStatus | null => {
    const [status, setStatus] = useState<IBillingStatus | null>(null);

    useEffect(() => {
        let active = true;
        const unsubscribe = subscribeBillingStatus(setStatus);

        if (refresh) {
            loadBillingStatus().catch(() => {
                if (active) {
                    setStatus(null);
                }
            });
        }

        return () => {
            active = false;
            unsubscribe();
        };
    }, [refresh]);

    return status;
};
