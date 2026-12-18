import React from 'react';
import ReactDOM from 'react-dom';
import { apiGet, apiPost } from '../liveblog-common/api';
import { t, tn, getLanguage, toLocale } from '../liveblog-common/i18n';

const DAY_MS = 24 * 60 * 60 * 1000;

// `timeZoneName` cannot be combined with `dateStyle`/`timeStyle`, hence the explicit fields.
export const formatInBrowserZone = (value: Date | string): string =>
    new Intl.DateTimeFormat(toLocale(getLanguage()), {
        year: 'numeric',
        month: 'long',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
        timeZoneName: 'short',
    }).format(new Date(value));

// eslint-disable-next-line spaced-comment
/// {{$count}} is the number of days of a paid plan, such as "3 days".
export const formatPaidDays = (days: number): string => tn('{{$count}} day', '{{$count}} days', days);

export const coverageEnd = (start: Date, paidDays: number): Date =>
    new Date(start.getTime() + paidDays * DAY_MS);

let statusRequest: Promise<any> | null = null;

export const getBillingStatus = (): Promise<any> => {
    if (!statusRequest) {
        statusRequest = apiGet('/billing/status').catch((error) => {
            statusRequest = null;
            throw error;
        });
    }
    return statusRequest;
};

export const forgetBillingStatus = (): void => {
    statusRequest = null;
};

// The plan can start without the app knowing (automatic start, another admin), so decisions
// about starting it use this, not the shared copy.
export const fetchBillingStatus = (): Promise<any> => {
    forgetBillingStatus();
    return getBillingStatus();
};

let statusChangedHandler: () => void = () => undefined;

export const setBillingChangedHandler = (handler: () => void): void => {
    statusChangedHandler = handler;
};

export const notifyBillingChanged = (): void => {
    forgetBillingStatus();
    statusChangedHandler();
};

interface IConfirmOptions {
    lead?: string;
    paidDays: number;
    startsAt?: Date;
    endsAt: Date;
}

interface IDialogProps extends IConfirmOptions {
    onAnswer: (confirmed: boolean) => void;
}

// Plain markup, not `withModalContext`: that opens Bootstrap 4's modal, whose `show` class
// the app's Bootstrap 3 styles leave at opacity 0.
class CoverageConfirm extends React.Component<IDialogProps> {
    componentDidMount() {
        document.addEventListener('keydown', this.onKeyDown);
    }

    componentWillUnmount() {
        document.removeEventListener('keydown', this.onKeyDown);
    }

    private onKeyDown = (event: KeyboardEvent) => {
        if (event.key === 'Escape') {
            this.props.onAnswer(false);
        }
    }

    render() {
        const { lead, paidDays, startsAt, endsAt, onAnswer } = this.props;
        const length = formatPaidDays(paidDays);
        const dates = startsAt
            ? t('Your {{length}} of coverage will start on {{start}} and end on {{end}}.', {
                length: length,
                start: formatInBrowserZone(startsAt),
                end: formatInBrowserZone(endsAt),
            })
            : t('Your {{length}} of coverage will end on {{date}}.', {
                length: length,
                date: formatInBrowserZone(endsAt),
            });

        return (
            <>
                <div className="modal__backdrop coverage-confirm-backdrop" onClick={() => onAnswer(false)} />
                <div
                    className="modal in coverage-confirm-modal"
                    role="dialog"
                    aria-modal="true"
                    aria-labelledby="coverage-confirm-title"
                >
                    <div className="modal__dialog v2" role="document">
                        <div className="modal__content">
                            <div className="modal__header">
                                <h3 className="modal-title" id="coverage-confirm-title">{t('Start coverage')}</h3>
                            </div>
                            <div className="modal__body">
                                {lead && <p className="coverage-confirm__lead">{lead}</p>}
                                <p>{dates}</p>
                                <p>{t('We\'ll remind you before it ends.')}</p>
                            </div>
                            <div className="modal__footer">
                                <button className="btn" type="button" onClick={() => onAnswer(false)}>
                                    {t('Not now')}
                                </button>
                                <button className="btn btn--primary" type="button" onClick={() => onAnswer(true)}>
                                    {t('Start coverage')}
                                </button>
                            </div>
                        </div>
                    </div>
                </div>
            </>
        );
    }
}

let pending: Promise<boolean> | null = null;

// A call while the dialog is open shares its answer, so requests refused together ask once.
export const confirmCoverageStart = (options: IConfirmOptions): Promise<boolean> => {
    if (pending) {
        return pending;
    }

    pending = new Promise<boolean>((resolve) => {
        const node = document.createElement('div');
        const onAnswer = (confirmed: boolean) => {
            ReactDOM.unmountComponentAtNode(node);
            node.remove();
            pending = null;
            resolve(confirmed);
        };

        document.body.appendChild(node);
        ReactDOM.render(<CoverageConfirm {...options} onAnswer={onAnswer} />, node);
    });

    return pending;
};

export type CoverageStartResult = 'started' | 'already-started' | 'unavailable' | 'not-now';

// 'already-started' and 'unavailable' mean the billing status on screen is out of date.
export const startCoverageNow = (): Promise<CoverageStartResult> =>
    fetchBillingStatus()
        .then((status) => {
            if (!status || status.status !== 'scheduled') {
                notifyBillingChanged();
                return status && status.status === 'active' ? 'already-started' : 'unavailable';
            }
            if (!status.plan_paid_days || !status.would_expire_at) {
                throw new Error(t('There is no paid plan to start.'));
            }
            return confirmCoverageStart({
                paidDays: status.plan_paid_days,
                endsAt: new Date(status.would_expire_at),
            }).then((confirmed): CoverageStartResult | Promise<CoverageStartResult> => {
                if (!confirmed) {
                    return 'not-now';
                }
                return apiPost('/billing/start-coverage').then((response) => {
                    notifyBillingChanged();
                    return response && response.started === false ? 'already-started' : 'started';
                });
            });
        })
        .catch((error) => {
            const fallback = t('Unable to start your coverage. Please try again or contact support.');

            throw new Error(error instanceof Error ? error.message : fallback);
        });

export const coverageStartNotice = (result: CoverageStartResult): string | null => {
    if (result === 'started') {
        return t('Coverage started');
    }
    if (result === 'already-started') {
        return t('Your coverage had already started');
    }
    return null;
};
