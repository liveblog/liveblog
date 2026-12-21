import React, { useEffect, useState } from 'react';
import { apiGet, apiPost } from '../liveblog-common/api';
import { t } from '../liveblog-common/i18n';
import { Avatar } from './Avatar';
import { Icon } from './icons';
import { IIdentity, nameOf } from './notifications';
import styles from './AccountMenu.module.scss';
import card from './MenuCard.module.scss';

interface IMenuProps {
    id: string;
    user: IIdentity;
    onClose: () => void;
    onSignOut: () => void;
}

// Shown and handled as `sdManageSubscription` does it: hidden unless billing is required, or when the status fails.
const useSubscriptionVisible = (): boolean => {
    const [visible, setVisible] = useState(false);

    useEffect(() => {
        let active = true;

        apiGet('/billing/status')
            .then((status) => {
                if (active) {
                    setVisible(Boolean(status && status.billing_required));
                }
            })
            .catch(() => undefined);

        return () => {
            active = false;
        };
    }, []);

    return visible;
};

const openBillingPortal = () => {
    apiPost('/billing/portal', { return_url: window.location.origin })
        .then((portal) => {
            if (portal && portal.url) {
                window.location.href = portal.url;
            }
        })
        .catch(() => undefined);
};

export const AccountMenu: React.FunctionComponent<IMenuProps> = ({ id, user, onClose, onSignOut }) => {
    const subscriptionVisible = useSubscriptionVisible();

    return (
        <div id={id} className={card.menu} role="group" aria-label={t('Account menu')} data-testid="account-menu">
            <div className={styles.who}>
                <Avatar className={styles.whoAvatar} name={nameOf(user)} pictureUrl={user.picture_url} />
                <div className={styles.whoText}>
                    <p className={styles.name}>{user.display_name}</p>
                    <p className={styles.username} data-testid="account-username">{user.username}</p>
                </div>
            </div>
            <a className={card.item} href="#/profile/" onClick={onClose}>
                <span className={card.icon}><Icon name="user" /></span>
                {t('Profile')}
            </a>
            {subscriptionVisible && (
                <button
                    className={card.item}
                    type="button"
                    data-testid="account-subscription"
                    onClick={() => {
                        onClose();
                        openBillingPortal();
                    }}
                >
                    <span className={card.icon}><Icon name="card" /></span>
                    {t('Subscription')}
                </button>
            )}
            <div className={card.rule} />
            <button className={card.item} type="button" onClick={onSignOut}>
                <span className={card.icon}><Icon name="logout" /></span>
                {t('Sign out')}
            </button>
        </div>
    );
};
