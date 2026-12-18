import React from 'react';
import { apiGet, apiPost, ApiError } from '../liveblog-common/api';
import { getToken } from '../liveblog-common/session';
import { t, getLanguage, toLocale } from '../liveblog-common/i18n';

interface IProps {
    onError?: (message: string) => void;
    // Changing this reloads the billing status (a plan started or extended).
    refreshKey?: number;
}

interface IState {
    planExpiresAt: Date | null;
    // A paid plan whose days have not started: when they start at the latest.
    coverageStartsBy: Date | null;
    busy: boolean;
}

// Non-breaking spaces keep the date on one line.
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
 * The end of a time-limited plan (Go) and an Extend action, for the user menu,
 * or when a paid plan has not started, when it will. Renders nothing for
 * subscriptions and for plans that have already ended.
 */
export class PlanEndsMenuItem extends React.Component<IProps, IState> {
    state: IState = { planExpiresAt: null, coverageStartsBy: null, busy: false };
    private unmounted = false;
    private latestRequest = 0;

    componentDidMount() {
        this.loadStatus();
    }

    componentDidUpdate(prevProps: IProps) {
        if (prevProps.refreshKey !== this.props.refreshKey) {
            this.loadStatus();
        }
    }

    private loadStatus() {
        const requestId = ++this.latestRequest;
        const isCurrent = () => !this.unmounted && requestId === this.latestRequest;

        if (!getToken()) {
            this.setState({ planExpiresAt: null, coverageStartsBy: null });
            return;
        }

        apiGet('/billing/status')
            .then((data) => {
                if (!isCurrent()) {
                    return;
                }
                if (!data || !data.billing_required || !data.access_allowed) {
                    this.setState({ planExpiresAt: null, coverageStartsBy: null });
                    return;
                }
                const expiresAt = data.plan_expires_at ? new Date(data.plan_expires_at) : null;
                const startDates = data.status === 'scheduled'
                    ? [data.plan_scheduled_start, data.plan_auto_start_at].filter(Boolean).map((d) => new Date(d))
                    : [];

                this.setState({
                    planExpiresAt: expiresAt && expiresAt.getTime() > Date.now() ? expiresAt : null,
                    coverageStartsBy: startDates.length
                        ? new Date(Math.min(...startDates.map((d) => d.getTime())))
                        : null,
                });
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
        const { planExpiresAt, coverageStartsBy, busy } = this.state;

        if (coverageStartsBy) {
            return (
                <div className="plan-ends">
                    <span className="plan-ends__text">
                        {
                            // eslint-disable-next-line spaced-comment
                            /// User menu, a paid plan not started yet. {{date}} is a date and time with its time zone.
                            t('Coverage not started, starts by {{date}}', { date: formatEnd(coverageStartsBy) })
                        }
                    </span>
                </div>
            );
        }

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
