import React from 'react';
import { apiGet, apiPost, ApiError } from '../liveblog-common/api';
import { getToken } from '../liveblog-common/session';
import { t, getLanguage, toLocale } from '../liveblog-common/i18n';

interface IProps {
    onError?: (message: string) => void;
}

interface IState {
    planExpiresAt: Date | null;
    busy: boolean;
}

// Non-breaking spaces: when the line is too long it wraps before the date,
// not inside it.
const formatEnd = (date: Date): string => {
    const formatted = new Intl.DateTimeFormat(toLocale(getLanguage()), {
        day: 'numeric',
        month: 'short',
        year: 'numeric',
        hour: 'numeric',
        minute: '2-digit',
        timeZoneName: 'short',
    }).format(date);

    return formatted.replace(/\s/g, '\u00a0');
};

/**
 * The end of a time-limited plan (Go) and an Extend action, for the user menu.
 * Renders nothing for subscriptions and for plans that have already ended.
 */
export class PlanEndsMenuItem extends React.Component<IProps, IState> {
    state: IState = { planExpiresAt: null, busy: false };
    private unmounted = false;

    componentDidMount() {
        if (!getToken()) {
            return;
        }

        apiGet('/billing/status')
            .then((data) => {
                if (this.unmounted || !data || !data.billing_required || !data.access_allowed) {
                    return;
                }
                // The API sends dates as RFC 1123 strings.
                const expiresAt = data.plan_expires_at ? new Date(data.plan_expires_at) : null;

                if (expiresAt && expiresAt.getTime() > Date.now()) {
                    this.setState({ planExpiresAt: expiresAt });
                }
            })
            .catch(() => undefined);
    }

    componentWillUnmount() {
        this.unmounted = true;
    }

    private handleExtend = () => {
        const { onError } = this.props;
        const fallbackMessage = t('Unable to extend your plan. Please try again or contact support.');
        const fail = (message: string) => {
            if (!this.unmounted) {
                this.setState({ busy: false });
            }
            if (onError) {
                onError(message);
            }
        };

        this.setState({ busy: true });
        apiPost('/billing/extend', { return_url: window.location.origin })
            .then((data) => {
                if (data && data.url) {
                    window.location.href = data.url;
                    return;
                }
                fail(fallbackMessage);
            })
            .catch((error) => fail(error instanceof ApiError ? error.message : fallbackMessage));
    }

    render() {
        const { planExpiresAt, busy } = this.state;

        if (!planExpiresAt) {
            return null;
        }

        return (
            <div className="plan-ends">
                <span className="plan-ends__text">
                    {
                        // eslint-disable-next-line spaced-comment
                        /// User menu. {{date}} is a date and time with its time zone, e.g. "21 Dec 2026, 14:00 CET".
                        t('Plan ends {{date}}', { date: formatEnd(planExpiresAt) })
                    }
                </span>
                <button
                    className="plan-ends__action"
                    onClick={this.handleExtend}
                    disabled={busy}
                    type="button"
                >
                    {t('Extend')}
                </button>
            </div>
        );
    }
}
