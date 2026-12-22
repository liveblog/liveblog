import React from 'react';
import ReactDOM from 'react-dom';
import { apiGet, apiPost } from '../liveblog-common/api';
import { t, tn, getLanguage, toLocale } from '../liveblog-common/i18n';

const DAY_MS = 24 * 60 * 60 * 1000;

// `timeZoneName` does not work together with `dateStyle` and `timeStyle`.
export const formatInBrowserZone = (value: Date | string): string =>
    new Intl.DateTimeFormat(toLocale(getLanguage()), {
        year: 'numeric',
        month: 'long',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
        timeZoneName: 'short',
    }).format(new Date(value));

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

// Always asks the server: the plan may have started since the page loaded.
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

// Not `withModalContext`: it does not report when the user closes the modal, and the caller waits
// for an answer.
class CoverageConfirm extends React.Component<IDialogProps> {
    private notNowButton = React.createRef<HTMLButtonElement>();
    private previousFocus: Element | null = null;

    componentDidMount() {
        document.addEventListener('keydown', this.onKeyDown);
        this.previousFocus = document.activeElement;
        // Otherwise typing still goes to the editor behind the dialog.
        this.notNowButton.current?.focus();
    }

    componentWillUnmount() {
        document.removeEventListener('keydown', this.onKeyDown);
        if (this.previousFocus instanceof HTMLElement) {
            this.previousFocus.focus();
        }
    }

    private onKeyDown = (event: KeyboardEvent) => {
        if (event.key === 'Escape') {
            this.props.onAnswer(false);
        }
    }

    render() {
        const { lead, paidDays, startsAt, endsAt, onAnswer } = this.props;
        const dates = startsAt
            ? tn(
                'Your {{$count}} day of coverage will start on {{start}} and end on {{end}}.',
                'Your {{$count}} days of coverage will start on {{start}} and end on {{end}}.',
                paidDays,
                { start: formatInBrowserZone(startsAt), end: formatInBrowserZone(endsAt) }
            )
            : tn(
                'Your {{$count}} day of coverage will end on {{date}}.',
                'Your {{$count}} days of coverage will end on {{date}}.',
                paidDays,
                { date: formatInBrowserZone(endsAt) }
            );

        return (
            <>
                <div className="modal__backdrop" onClick={() => onAnswer(false)} />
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
                                {lead && <p>{lead}</p>}
                                <p>{dates}</p>
                                <p>{t('We\'ll remind you before it ends.')}</p>
                            </div>
                            <div className="modal__footer">
                                <button
                                    ref={this.notNowButton}
                                    className="btn"
                                    type="button"
                                    onClick={() => onAnswer(false)}
                                >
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

// If the dialog is already open, wait for its answer instead of asking twice.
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

// For 'already-started' and 'unavailable', the status on screen is out of date.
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
