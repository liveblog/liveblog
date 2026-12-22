import React, { useEffect, useState } from 'react';
import { isRemembered, remember } from '../../liveblog-billing/notice-memory';
import { t } from '../../liveblog-common/i18n';
import { Avatar } from '../shared/Avatar';
import { menuDotKey, useBillingStatus } from './billingStatus';
import { IIdentity, nameOf } from '../shared/identity';
import styles from './AccountButton.module.scss';

interface IButtonProps {
    user: IIdentity;
    expanded: boolean;
    controls: string;
    pointer: boolean;
    onToggle: () => void;
}

/** True while a plan is scheduled and the menu has not been open since. */
const useBillingDot = (menuOpen: boolean): boolean => {
    const key = menuDotKey(useBillingStatus());
    const keyId = key && key.join(':');
    // Hides the dot also when localStorage is not available.
    const [seenId, setSeenId] = useState<string | null>(null);

    useEffect(() => {
        if (menuOpen && key) {
            remember(key);
            setSeenId(keyId);
        }
    }, [menuOpen, keyId]);

    return key !== null && !menuOpen && keyId !== seenId && !isRemembered(key);
};

// `current-user` is the hook the e2e page objects use to open the account menu.
export const AccountButton = React.forwardRef<HTMLButtonElement, IButtonProps>(
    ({ user, expanded, controls, pointer, onToggle }, ref) => {
        const dotVisible = useBillingDot(expanded);

        return (
            <button
                ref={ref}
                className={`current-user ${styles.account}`}
                type="button"
                aria-label={t('Account menu')}
                aria-expanded={expanded}
                aria-controls={expanded ? controls : undefined}
                data-pointer={pointer ? '' : undefined}
                onClick={onToggle}
            >
                <Avatar className={styles.avatar} name={nameOf(user)} pictureUrl={user.picture_url} />
                {dotVisible && (
                    <span className={styles.billingDot} aria-hidden="true" data-testid="account-billing-dot" />
                )}
            </button>
        );
    }
);

AccountButton.displayName = 'AccountButton';
