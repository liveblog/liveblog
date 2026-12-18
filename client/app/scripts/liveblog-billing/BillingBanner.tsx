import React from 'react';
import moment from 'moment';
import { apiGet, apiPost } from '../liveblog-common/api';
import { getToken } from '../liveblog-common/session';
import { t, onLanguageChange } from '../liveblog-common/i18n';
import { startCheckout, startResubscribe, onPageRestore } from './checkout';
import { openPlanPicker } from './PlanPicker';

interface IProps {
    onError?: (message: string) => void;
    // Changing this reloads the billing status (login, logout, a blocked write).
    refreshKey?: number;
    hideAllowedNotices?: boolean;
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
    canChoosePlan: boolean;
    canResubscribe: boolean;
}

interface IState {
    billingStatus: IBillingStatus | null;
    extendPending: boolean;
    resubscribePending: boolean;
}

export class BillingBanner extends React.Component<IProps, IState> {
    state: IState = { billingStatus: null, extendPending: false, resubscribePending: false };
    private latestRequest = 0;
    private floatingBanner = React.createRef<HTMLDivElement>();
    private watchedBanner: HTMLDivElement | null = null;
    private resizeObserver: ResizeObserver | null = null;
    private unsubscribeLanguage: () => void;
    private stopListeningForRestore: () => void;

    componentDidMount() {
        this.unsubscribeLanguage = onLanguageChange(() => this.forceUpdate());
        this.stopListeningForRestore = onPageRestore(() => {
            this.setState({ extendPending: false, resubscribePending: false });
        });
        this.loadStatus();
        this.syncPageRoom();
    }

    componentWillUnmount() {
        this.unsubscribeLanguage();
        this.watchFloatingBanner(null);
        this.stopListeningForRestore();
    }

    componentDidUpdate(prevProps: IProps) {
        if (prevProps.refreshKey !== this.props.refreshKey) {
            this.loadStatus();
        }
        this.syncPageRoom();
    }

    // liveblog.scss uses this class and height to keep the page content clear of the banner.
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
                            canChoosePlan: Boolean(data.can_choose_plan),
                            canResubscribe: Boolean(data.can_resubscribe),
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

    private reportError = (error: Error) => {
        if (this.props.onError) {
            this.props.onError(error.message);
        }
    }

    private handleExtend = () => {
        const priceId = this.state.billingStatus?.checkoutPriceId;

        if (!getToken() || !priceId || this.state.extendPending) {
            return;
        }

        this.setState({ extendPending: true });
        startCheckout(priceId, t('Unable to extend your plan. Please try again or contact support.'))
            .catch((error: Error) => {
                this.setState({ extendPending: false });
                this.reportError(error);
            });
    }

    private handleResubscribe = () => {
        if (!getToken() || this.state.resubscribePending) {
            return;
        }

        this.setState({ resubscribePending: true });
        startResubscribe(t('Unable to start checkout. Please try again or contact support.'))
            .catch((error: Error) => {
                this.setState({ resubscribePending: false });
                this.reportError(error);
            });
    }

    private handleChoosePlan = () => {
        openPlanPicker();
    }

    render() {
        const { billingStatus, extendPending, resubscribePending } = this.state;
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
        const upgradeAction = billingStatus?.canChoosePlan ? (
            <button
                className="billing-banner__secondary"
                onClick={this.handleChoosePlan}
                type="button"
            >
                {t('Upgrade to Solo or Team')}
            </button>
        ) : null;

        if (this.isExpiringSoon() && billingStatus) {
            if (hideAllowedNotices) {
                return null;
            }

            // moment cannot parse the API date format, Date can.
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
                    disabled={extendPending}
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
                        {upgradeAction}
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
                            disabled={extendPending}
                            type="button"
                        >
                            {extendLabel}
                        </button>
                        {upgradeAction}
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

        if (billingStatus.canChoosePlan) {
            const { canResubscribe } = billingStatus;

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
                                {canResubscribe
                                    ? t('Resubscribe or choose a plan to continue.')
                                    : t('Choose a plan to continue.')}
                            </span>
                        </div>
                        {canResubscribe ? (
                            <button
                                className="billing-banner__action"
                                onClick={this.handleResubscribe}
                                disabled={resubscribePending}
                                type="button"
                            >
                                {t('Resubscribe')}
                            </button>
                        ) : null}
                        <button
                            className={canResubscribe ? 'billing-banner__secondary' : 'billing-banner__action'}
                            onClick={this.handleChoosePlan}
                            type="button"
                        >
                            {t('Choose a plan')}
                        </button>
                        <a
                            className="billing-banner__secondary"
                            href={SUPPORT_URL}
                            target="_blank"
                            rel="noopener noreferrer"
                        >
                            {t('Contact Support')}
                        </a>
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
