import React, { useState } from 'react';
import {
    IImpersonationUser,
    getImpersonationInfo,
    isImpersonating,
    stopImpersonation,
} from './impersonation';
import { t } from '../liveblog-common/i18n';
import { useLanguage } from '../liveblog-common/i18n/react';

export const ImpersonationBanner: React.FunctionComponent = () => {
    useLanguage();
    const [stopping, setStopping] = useState(false);

    if (!isImpersonating()) {
        return null;
    }

    const info = getImpersonationInfo();
    const user: Partial<IImpersonationUser> = (info && info.user) || {};
    const tenant = (info && info.tenant) || null;
    const details = [tenant && tenant.name, user.role || user.user_type]
        .filter((x) => Boolean(x))
        .join(', ');
    const text = t('Impersonating {{name}}', { name: user.display_name || t('unknown user') })
        + (details ? ' (' + details + ')' : '');

    return (
        <div className="impersonation-banner" data-testid="impersonation-banner">
            <span className="impersonation-banner__text">{text}</span>
            <button
                type="button"
                className="impersonation-banner__stop"
                data-testid="impersonation-stop"
                disabled={stopping}
                onClick={() => {
                    setStopping(true);
                    stopImpersonation();
                }}
            >
                {t('Stop impersonating')}
            </button>
        </div>
    );
};
