import React from 'react';
import { apiPost, ApiError } from '../liveblog-common/api';
import { t, getLanguage, toLocale } from '../liveblog-common/i18n';
import { IBillingStatus, coverageStartsAt, loadBillingStatus, subscribeBillingStatus } from './status';

interface IProps {
    onError?: (message: string) => void;
}

interface IState {
    planExpiresAt: Date | null;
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

export class PlanEndsMenuItem extends React.Component<IProps, IState> {
    state: IState = { planExpiresAt: null, coverageStartsBy: null, busy: false };
    private unmounted = false;
    private unsubscribe: () => void;

    componentDidMount() {
        this.unsubscribe = subscribeBillingStatus(this.showStatus);
        // The menu mounts this each time it opens.
        loadBillingStatus().catch(() => undefined);
    }

    private showStatus = (status: IBillingStatus | null) => {
        const allowed = status && status.billingRequired && status.accessAllowed ? status : null;
        const expiresAt = allowed?.planExpiresAt ? new Date(allowed.planExpiresAt) : null;

        this.setState({
            planExpiresAt: expiresAt && expiresAt.getTime() > Date.now() ? expiresAt : null,
            coverageStartsBy: allowed?.status === 'scheduled' ? coverageStartsAt(allowed) : null,
        });
    }

    componentWillUnmount() {
        this.unmounted = true;
        this.unsubscribe();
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
