import React from 'react';
import { apiGet, apiPost, ApiError } from '../liveblog-common/api';
import { getToken } from '../liveblog-common/session';
import { t, onLanguageChange } from '../liveblog-common/i18n';

interface IProps {
    onError?: (message: string) => void;
    // Changing this reloads the billing status (login, logout, a blocked write).
    refreshKey?: number;
}

interface IBillingStatus {
    billingRequired: boolean;
    accessAllowed: boolean;
    redirect: string | null;
    pricingUrl: string | null;
    status: string | null;
    planExpiresAt: string | null;
    checkoutPriceId: string | null;
}

interface IState {
    billingStatus: IBillingStatus | null;
}

export class BillingBanner extends React.Component<IProps, IState> {
    state: IState = { billingStatus: null };
    private latestRequest = 0;
    private unsubscribeLanguage: () => void;

    componentDidMount() {
        this.unsubscribeLanguage = onLanguageChange(() => this.forceUpdate());
        this.loadStatus();
    }

    componentWillUnmount() {
        this.unsubscribeLanguage();
    }

    componentDidUpdate(prevProps: IProps) {
        if (prevProps.refreshKey !== this.props.refreshKey) {
            this.loadStatus();
        }
    }

    private loadStatus() {
        const request = ++this.latestRequest;

        if (!getToken()) {
            this.setState({ billingStatus: null });
            return;
        }

        apiGet('/billing/status')
            .then((data) => {
                if (data && request === this.latestRequest) {
                    this.setState({
                        billingStatus: {
                            billingRequired: data.billing_required,
                            accessAllowed: data.access_allowed,
                            redirect: data.redirect,
                            pricingUrl: data.pricing_url,
                            status: data.status,
                            planExpiresAt: data.plan_expires_at || null,
                            checkoutPriceId: data.checkout_price_id || null,
                        },
                    });
                }
            })
            .catch(() => undefined);
    }

    private isVisible() {
        const { billingStatus } = this.state;

        return Boolean(
            billingStatus
            && billingStatus.billingRequired
            && !billingStatus.accessAllowed
        );
    }

    private handleAction = () => {
        const { onError } = this.props;

        if (!getToken()) {
            return;
        }

        apiPost('/billing/portal', { return_url: window.location.origin })
            .then((data) => {
                if (data && data.url) {
                    window.location.href = data.url;
                    return;
                }

                if (onError) {
                    onError(t('Unable to open billing portal. Please try again.'));
                }
            })
            .catch(() => {
                if (onError) {
                    onError(t('Unable to open billing portal. Please try again.'));
                }
            });
    }

    private handleExtend = () => {
        const { onError } = this.props;
        const { billingStatus } = this.state;
        const fallbackMessage = t('Unable to extend your plan. Please try again or contact support.');

        if (!getToken() || !billingStatus?.checkoutPriceId) {
            return;
        }

        apiPost('/billing/checkout', {
            price_id: billingStatus.checkoutPriceId,
            return_url: window.location.origin,
        })
            .then((data) => {
                if (data && data.url) {
                    window.location.href = data.url;
                    return;
                }

                if (onError) {
                    onError(fallbackMessage);
                }
            })
            .catch((error) => {
                if (onError) {
                    onError(error instanceof ApiError ? error.message : fallbackMessage);
                }
            });
    }

    render() {
        const { billingStatus } = this.state;

        if (!this.isVisible() || !billingStatus) {
            return null;
        }

        if (billingStatus.redirect === 'extend') {
            // eslint-disable-next-line spaced-comment
            /// Button label: extend (renew) the subscription plan that has expired. Not "continue".
            const extendLabel = t('Extend');

            return (
                <div
                    className="billing-banner alert alert-warning"
                    role="alert"
                >
                    <div className="billing-banner__content">
                        <div className="billing-banner__copy">
                            <strong>
                                {t('Your plan has expired.')}
                            </strong>
                            <span>
                                {t('Extend your plan to continue.')}
                            </span>
                        </div>
                        <button
                            className="billing-banner__action"
                            onClick={this.handleExtend}
                            type="button"
                        >
                            {extendLabel}
                        </button>
                    </div>
                </div>
            );
        }

        if (billingStatus.redirect === 'portal') {
            return (
                <div
                    className="billing-banner alert alert-warning"
                    role="alert"
                >
                    <div className="billing-banner__content">
                        <div className="billing-banner__copy">
                            <strong>
                                {t('Your subscription needs attention.')}
                            </strong>
                            <span>
                                {t('LiveBlog is in read-only mode until billing is updated.')}
                            </span>
                        </div>
                        <button
                            className="billing-banner__action"
                            onClick={this.handleAction}
                            type="button"
                        >
                            {t('Update Billing')}
                        </button>
                    </div>
                </div>
            );
        }

        return (
            <div
                className="billing-banner alert alert-warning"
                role="alert"
            >
                <div className="billing-banner__content">
                    <div className="billing-banner__copy">
                        <strong>
                            {t('Your subscription is inactive.')}
                        </strong>
                        <span>
                            {t('Please contact support to activate your account.')}
                        </span>
                    </div>
                    <a
                        className="billing-banner__action"
                        href="https://sourcefabricberlin.zendesk.com/hc/en-us/requests/new"
                        target="_blank"
                        rel="noopener noreferrer"
                    >
                        {t('Contact Support')}
                    </a>
                </div>
            </div>
        );
    }
}
