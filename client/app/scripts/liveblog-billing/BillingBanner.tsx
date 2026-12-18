import React from 'react';
import moment from 'moment';
import { apiGet, apiPost, ApiError } from '../liveblog-common/api';
import { getToken } from '../liveblog-common/session';
import { t, onLanguageChange } from '../liveblog-common/i18n';

interface IProps {
    onError?: (message: string) => void;
    // Changing this reloads the billing status (login, logout, a blocked write).
    refreshKey?: number;
    // Notices that leave access allowed are shown elsewhere (in the blog editor header).
    hideAllowedNotices?: boolean;
    // Renders only the notices that leave access allowed, small enough for a header.
    compact?: boolean;
}

const SUPPORT_URL = 'https://sourcefabricberlin.zendesk.com/hc/en-us/requests/new';

interface IBillingStatus {
    billingRequired: boolean;
    accessAllowed: boolean;
    redirect: string | null;
    pricingUrl: string | null;
    status: string | null;
    planExpiresAt: string | null;
    checkoutPriceId: string | null;
    expiresSoon: boolean;
}

interface IState {
    billingStatus: IBillingStatus | null;
}

export class BillingBanner extends React.Component<IProps, IState> {
    state: IState = { billingStatus: null };
    private latestRequest = 0;
    private floatingBanner = React.createRef<HTMLDivElement>();
    private watchedBanner: HTMLDivElement | null = null;
    private resizeObserver: ResizeObserver | null = null;
    private unsubscribeLanguage: () => void;

    componentDidMount() {
        this.unsubscribeLanguage = onLanguageChange(() => this.forceUpdate());
        this.loadStatus();
        this.syncPageRoom();
    }

    componentWillUnmount() {
        this.unsubscribeLanguage();
        this.watchFloatingBanner(null);
    }

    componentDidUpdate(prevProps: IProps) {
        if (prevProps.refreshKey !== this.props.refreshKey) {
            this.loadStatus();
        }
        this.syncPageRoom();
    }

    // The floating banner covers the bottom of the page, so while it shows,
    // `has-billing-banner` on the body and `--billing-banner-room` (the height
    // it covers) let scrollable areas add that much room below their content.
    private syncPageRoom() {
        if (!this.props.compact) {
            this.watchFloatingBanner(this.floatingBanner.current);
        }
    }

    private watchFloatingBanner(banner: HTMLDivElement | null) {
        if (banner === this.watchedBanner) {
            return;
        }
        this.watchedBanner = banner;
        this.resizeObserver?.disconnect();
        window.removeEventListener('resize', this.updatePageRoom);

        if (banner) {
            this.resizeObserver = new ResizeObserver(this.updatePageRoom);
            this.resizeObserver.observe(banner);
            window.addEventListener('resize', this.updatePageRoom);
        } else {
            this.resizeObserver = null;
        }
        this.updatePageRoom();
    }

    private updatePageRoom = () => {
        const banner = this.watchedBanner;
        const body = document.body;

        if (!banner) {
            body.classList.remove('has-billing-banner');
            body.style.removeProperty('--billing-banner-room');
            return;
        }

        const room = Math.max(0, Math.ceil(window.innerHeight - banner.getBoundingClientRect().top));

        body.classList.add('has-billing-banner');
        body.style.setProperty('--billing-banner-room', `${room}px`);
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
                            expiresSoon: Boolean(data.expires_soon),
                        },
                    });
                }
            })
            .catch(() => undefined);
    }

    private isExpiringSoon() {
        const { billingStatus } = this.state;

        return Boolean(
            billingStatus
            && billingStatus.billingRequired
            && billingStatus.accessAllowed
            && billingStatus.expiresSoon
            && billingStatus.planExpiresAt
        );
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
        const { compact, hideAllowedNotices } = this.props;
        // eslint-disable-next-line spaced-comment
        /// Button label: extend (renew) the subscription plan that has expired or is about to. Not "continue".
        const extendLabel = t('Extend');
        const actionClass = compact ? 'billing-notice__action' : 'billing-banner__action';
        const contactSupport = (
            <a
                className={actionClass}
                href={SUPPORT_URL}
                target="_blank"
                rel="noopener noreferrer"
            >
                {t('Contact Support')}
            </a>
        );

        if (this.isExpiringSoon() && billingStatus) {
            if (hideAllowedNotices) {
                return null;
            }

            // The API sends dates as RFC 1123 strings, which moment only parses through Date.
            const expiresAt = moment(new Date(billingStatus.planExpiresAt as string));
            // eslint-disable-next-line spaced-comment
            /// {{relativeTime}} is a relative time such as "in 18 hours".
            const endsIn = t('Your plan ends {{relativeTime}}.', { relativeTime: expiresAt.fromNow() });
            const date = expiresAt.format('LLL');
            const endsOn = billingStatus.checkoutPriceId
                ? t('It ends on {{date}}. Extending now adds the time to your current plan.', { date })
                : t('It ends on {{date}}. Contact support to extend it.', { date });
            const action = billingStatus.checkoutPriceId ? (
                <button
                    className={actionClass}
                    onClick={this.handleExtend}
                    type="button"
                >
                    {extendLabel}
                </button>
            ) : contactSupport;

            if (compact) {
                return (
                    <div className="billing-notice" role="status" title={`${endsIn} ${endsOn}`}>
                        <strong className="billing-notice__text">
                            {
                                // eslint-disable-next-line spaced-comment
                                /// Short form for a header. {{relativeTime}} is a relative time such as "in 18 hours".
                                t('Plan ends {{relativeTime}}', { relativeTime: expiresAt.fromNow() })
                            }
                        </strong>
                        {action}
                    </div>
                );
            }

            return (
                <div
                    ref={this.floatingBanner}
                    className="billing-banner alert alert-warning"
                    role="alert"
                >
                    <div className="billing-banner__content">
                        <div className="billing-banner__copy">
                            <strong>
                                {endsIn}
                            </strong>
                            <span>
                                {endsOn}
                            </span>
                        </div>
                        {action}
                    </div>
                </div>
            );
        }

        if (compact || !this.isVisible() || !billingStatus) {
            return null;
        }

        if (billingStatus.redirect === 'extend') {
            return (
                <div
                    ref={this.floatingBanner}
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
                    ref={this.floatingBanner}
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
                ref={this.floatingBanner}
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
                    {contactSupport}
                </div>
            </div>
        );
    }
}
