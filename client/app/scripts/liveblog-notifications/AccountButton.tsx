import React from 'react';
import { t } from '../liveblog-common/i18n';
import { Avatar } from './Avatar';
import { IIdentity, nameOf } from './notifications';
import styles from './AccountButton.module.scss';

interface IButtonProps {
    user: IIdentity;
    expanded: boolean;
    controls: string;
    // Hides the focus ring while the user works with a pointer (`usePointerModality`).
    pointer: boolean;
    onToggle: () => void;
}

// `current-user` is the hook the e2e page objects use to open the account menu.
export const AccountButton = React.forwardRef<HTMLButtonElement, IButtonProps>(
    ({ user, expanded, controls, pointer, onToggle }, ref) => (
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
        </button>
    )
);

AccountButton.displayName = 'AccountButton';
