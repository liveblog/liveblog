import React from 'react';
import { PlanEndsMenuItem } from '../../liveblog-billing/PlanEndsMenuItem';
import { openPlanPicker } from '../../liveblog-billing/PlanPicker';
import { apiPost } from '../../liveblog-common/api';
import { t } from '../../liveblog-common/i18n';
import { Avatar } from '../shared/Avatar';
import { planLinkLabel, useBillingStatus } from './billingStatus';
import { Icon } from '../shared/icons';
import { IIdentity, nameOf } from '../shared/identity';
import styles from './AccountMenu.module.scss';
import card from '../shared/MenuCard.module.scss';

interface IMenuProps {
    id: string;
    user: IIdentity;
    onClose: () => void;
    onSignOut: () => void;
    onError: (message: string) => void;
}

const planEndsClassNames = {
    root: styles.planEnds,
    text: styles.planEndsText,
    action: styles.planEndsAction,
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

export const AccountMenu: React.FunctionComponent<IMenuProps> = (props) => {
    const { id, user, onClose, onSignOut, onError } = props;
    const billing = useBillingStatus(true);
    const planLabel = planLinkLabel(billing);

    return (
        <div id={id} className={card.menu} role="group" aria-label={t('Account menu')} data-testid="account-menu">
            <div className={styles.header}>
                <div className={styles.who}>
                    <Avatar className={styles.whoAvatar} name={nameOf(user)} pictureUrl={user.picture_url} />
                    <div className={styles.whoText}>
                        <p className={styles.name}>{user.display_name}</p>
                        <p className={styles.username} data-testid="account-username">{user.username}</p>
                    </div>
                </div>
                <PlanEndsMenuItem classNames={planEndsClassNames} onError={onError} />
            </div>
            <a className={card.item} href="#/profile/" onClick={onClose}>
                <span className={card.icon}><Icon name="user" /></span>
                {t('Profile')}
            </a>
            {billing && billing.billingRequired && (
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
            {planLabel && (
                <button
                    className={card.item}
                    type="button"
                    data-testid="account-choose-plan"
                    onClick={() => {
                        onClose();
                        openPlanPicker();
                    }}
                >
                    <span className={card.icon}><Icon name="upgrade" /></span>
                    {planLabel}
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
