import React from 'react';
import { t } from '../liveblog-common/i18n';
import { onPageRestore, startExtend } from './checkout';
import { formatInBrowserZone } from './coverage';
import { IBillingStatus, coverageStartsAt, loadBillingStatus, subscribeBillingStatus } from './status';

interface IClassNames {
    root: string;
    text: string;
    action: string;
}

interface IProps {
    onError?: (message: string) => void;
    classNames?: IClassNames;
}

interface IState {
    planExpiresAt: Date | null;
    coverageStartsBy: Date | null;
    busy: boolean;
}

const CLASSIC_CLASS_NAMES: IClassNames = {
    root: 'plan-ends',
    text: 'plan-ends__text',
    action: 'plan-ends__action',
};

// Non-breaking spaces keep the date on one line.
const formatEnd = (date: Date): string => formatInBrowserZone(date, 'short').replace(/\s/g, '\u00a0');

export class PlanEndsMenuItem extends React.Component<IProps, IState> {
    state: IState = { planExpiresAt: null, coverageStartsBy: null, busy: false };
    private unmounted = false;
    private unsubscribe: () => void;
    private stopListeningForRestore: () => void;

    componentDidMount() {
        this.unsubscribe = subscribeBillingStatus(this.showStatus);
        this.stopListeningForRestore = onPageRestore(() => this.setState({ busy: false }));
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
        this.stopListeningForRestore();
    }

    private handleExtend = () => {
        this.setState({ busy: true });
        startExtend(t('Unable to extend your plan. Please try again or contact support.'))
            .catch((error: Error) => {
                if (!this.unmounted) {
                    this.setState({ busy: false });
                }
                if (this.props.onError) {
                    this.props.onError(error.message);
                }
            });
    }

    render() {
        const { planExpiresAt, coverageStartsBy, busy } = this.state;
        const { classNames = CLASSIC_CLASS_NAMES } = this.props;

        if (coverageStartsBy) {
            return (
                <div className={classNames.root} data-testid="plan-ends">
                    <span className={classNames.text}>
                        {
                            // eslint-disable-next-line spaced-comment
                            /// User menu, a paid plan not started yet. {{date}} is a date and time with its time zone.
                            t('Coverage not started. It starts automatically on {{date}}', {
                                date: formatEnd(coverageStartsBy),
                            })
                        }
                    </span>
                </div>
            );
        }

        if (!planExpiresAt) {
            return null;
        }

        return (
            <div className={classNames.root} data-testid="plan-ends">
                <span className={classNames.text}>
                    {
                        // eslint-disable-next-line spaced-comment
                        /// User menu. {{date}} is a date and time with its time zone, e.g. "21 Dec 2026, 14:00 CET".
                        t('Plan ends {{date}}', { date: formatEnd(planExpiresAt) })
                    }
                </span>
                <button
                    className={classNames.action}
                    data-testid="plan-ends-extend"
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
