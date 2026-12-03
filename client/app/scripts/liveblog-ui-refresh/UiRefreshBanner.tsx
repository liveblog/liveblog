import React, { useEffect, useReducer } from 'react';
import { t } from 'liveblog-common/i18n';
import { useLanguage } from 'liveblog-common/i18n/react';
import {
    dismissUiRefreshBanner,
    isUiRefreshBannerDismissed,
    isUiRefreshEnabled,
    onUiRefreshChange,
    setUiRefreshEnabled,
} from './ui-refresh';

import './ui-refresh-banner.scss';

export const UiRefreshBanner: React.FunctionComponent = () => {
    const [, rerender] = useReducer((x: number) => x + 1, 0);

    useLanguage();

    useEffect(() => onUiRefreshChange(rerender), []);

    if (isUiRefreshEnabled() || isUiRefreshBannerDismissed()) {
        return null;
    }

    return (
        <div className="ui-refresh-banner" role="region" data-testid="ui-refresh-banner">
            <div className="ui-refresh-banner__copy">
                <strong>{t('Liveblog has a new look')}</strong>
                <span>{t('Try the refreshed interface. You can switch back any time from the Help menu.')}</span>
            </div>
            <div className="ui-refresh-banner__actions">
                <button
                    type="button"
                    className="btn btn--primary"
                    data-testid="ui-refresh-try"
                    onClick={() => setUiRefreshEnabled(true)}
                >
                    {t('Try it')}
                </button>
                <button
                    type="button"
                    className="btn btn--hollow"
                    data-testid="ui-refresh-dismiss"
                    onClick={dismissUiRefreshBanner}
                >
                    {t('Not now')}
                </button>
            </div>
        </div>
    );
};
