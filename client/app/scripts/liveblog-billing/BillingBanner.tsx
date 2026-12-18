import React from 'react';
import moment from 'moment';
import { apiGet, apiPost } from '../liveblog-common/api';
import { getToken } from '../liveblog-common/session';
import { t, tn, onLanguageChange } from '../liveblog-common/i18n';
import { startCheckout, startResubscribe, onPageRestore } from './checkout';
import { openPlanPicker } from './PlanPicker';
import { coverageStartNotice, formatInBrowserZone, startCoverageNow } from './coverage';
import { expiryMilestone, isRemembered, lastCallAt, remember } from './notice-memory';

interface IProps {
    onError?: (message: string) => void;
    onNotice?: (message: string) => void;
    // Changing this reloads the billing status (login, logout, a blocked write).
    refreshKey?: number;
    hideAllowedNotices?: boolean;
    compact?: boolean;
    // Whether the user may start the paid days of a plan (billing privilege).
    canStartCoverage?: () => boolean;
}

const SUPPORT_URL = 'https://sourcefabricberlin.zendesk.com/hc/en-us/requests/new';

interface IBillingStatus {
    billingRequired: boolean;
    tenantId: string | null;
    accessAllowed: boolean;
    redirect: string | null;
    pricingUrl: string | null;
    status: string | null;
    planExpiresAt: string | null;
    checkoutPriceId: string | null;
    expiresSoon: boolean;
    // Expired long enough ago that a purchase opens a new preparation period.
    newEvent: boolean;
    canChoosePlan: boolean;
    canResubscribe: boolean;
    planPaidDays: number | null;
    planScheduledStart: string | null;
    planAutoStartAt: string | null;
}

interface IState {
    billingStatus: IBillingStatus | null;
    extendPending: boolean;
    resubscribePending: boolean;
    startPending: boolean;
}

export class BillingBanner extends React.Component<IProps, IState> {
    state: IState = {
        billingStatus: null,
        extendPending: false,
        resubscribePending: false,
        startPending: false,
    };
    private latestRequest = 0;
    private floatingBanner = React.createRef<HTMLDivElement>();
    private topNotice = React.createRef<HTMLDivElement>();
    private watchedBanner: HTMLDivElement | null = null;
    private resizeObserver: ResizeObserver | null = null;
    // Re-renders when a dismissed "plan ends soon" notice is due again.
    private lastCallTimer: number | null = null;
    private lastCallFor: number | null = null;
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
        this.watchBanner(null);
        this.stopListeningForRestore();
        this.scheduleLastCall(null);
    }

    componentDidUpdate(prevProps: IProps) {
        if (prevProps.refreshKey !== this.props.refreshKey) {
            this.loadStatus();
        }
        this.syncPageRoom();
        this.scheduleLastCall(this.isExpiringSoon() ? this.expiresAt() : null);
    }

    private expiresAt(): Date {
        // The API sends dates as RFC 1123 strings.
        return new Date(this.state.billingStatus?.planExpiresAt as string);
    }

    private scheduleLastCall(expiresAt: Date | null) {
        const at = expiresAt ? lastCallAt(expiresAt) : null;

        if (at === this.lastCallFor) {
            return;
        }
        if (this.lastCallTimer !== null) {
            window.clearTimeout(this.lastCallTimer);
            this.lastCallTimer = null;
        }
        this.lastCallFor = at;
        if (at !== null && at > Date.now()) {
            this.lastCallTimer = window.setTimeout(() => this.forceUpdate(), at - Date.now() + 1000);
        }
    }

    private dismissalKey(expiresAt: Date) {
        const { billingStatus } = this.state;

        return [billingStatus?.tenantId, 'notice-dismissed', billingStatus?.planExpiresAt, expiryMilestone(expiresAt)];
    }

    private handleDismiss = () => {
        remember(this.dismissalKey(this.expiresAt()));
        this.forceUpdate();
    }

    // The page makes room for what this renders through classes and variables
    // on the body. The notice at the top (access still allowed) sets
    // `has-billing-notice` and `--billing-notice-room`, its height, and the
    // main container moves down by that much. The floating banner (access
    // blocked) covers the bottom of the page and sets `has-billing-banner` and
    // `--billing-banner-room`, the height it covers, so scrollable areas add
    // that much room below their content.
    private syncPageRoom() {
        if (!this.props.compact) {
            this.watchBanner(this.topNotice.current || this.floatingBanner.current);
        }
    }

    private watchBanner(banner: HTMLDivElement | null) {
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
        const atTop = banner !== null && banner === this.topNotice.current;
        const floating = banner !== null && !atTop;
        const body = document.body;

        body.classList.toggle('has-billing-notice', atTop);
        body.classList.toggle('has-billing-banner', floating);

        if (atTop) {
            const room = Math.ceil(banner.getBoundingClientRect().height);

            body.style.setProperty('--billing-notice-room', `${room}px`);
        } else {
            body.style.removeProperty('--billing-notice-room');
        }

        if (floating) {
            const room = Math.max(0, Math.ceil(window.innerHeight - banner.getBoundingClientRect().top));

            body.style.setProperty('--billing-banner-room', `${room}px`);
        } else {
            body.style.removeProperty('--billing-banner-room');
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
                            tenantId: data.tenant_id || null,
                            accessAllowed: data.access_allowed,
                            redirect: data.redirect,
                            pricingUrl: data.pricing_url,
                            status: data.status,
                            planExpiresAt: data.plan_expires_at || null,
                            checkoutPriceId: data.checkout_price_id || null,
                            expiresSoon: Boolean(data.expires_soon),
                            newEvent: Boolean(data.new_event),
                            canChoosePlan: Boolean(data.can_choose_plan),
                            canResubscribe: Boolean(data.can_resubscribe),
                            planPaidDays: data.plan_paid_days || null,
                            planScheduledStart: data.plan_scheduled_start || null,
                            planAutoStartAt: data.plan_auto_start_at || null,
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

    private isScheduled() {
        const { billingStatus } = this.state;

        return Boolean(
            billingStatus
            && billingStatus.billingRequired
            && billingStatus.status === 'scheduled'
            && billingStatus.planPaidDays
            && billingStatus.planAutoStartAt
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

    private handleStartCoverage = () => {
        if (!getToken() || this.state.startPending) {
            return;
        }

        this.setState({ startPending: true });
        startCoverageNow()
            .then((result) => {
                const notice = coverageStartNotice(result);

                this.setState({ startPending: false });
                if (notice && this.props.onNotice) {
                    this.props.onNotice(notice);
                }
            })
            .catch((error: Error) => {
                this.setState({ startPending: false });
                this.reportError(error);
            });
    }

    // Only the editor header shows that a paid plan has not started; elsewhere
    // the user menu says so and a dot on the avatar points at it.
    private renderScheduled(billingStatus: IBillingStatus) {
        const { canStartCoverage } = this.props;
        const autoStartAt = new Date(billingStatus.planAutoStartAt as string);
        const scheduledStart = billingStatus.planScheduledStart
            ? new Date(billingStatus.planScheduledStart)
            : null;
        const notStarted = tn(
            'Your {{$count}} day of coverage hasn\'t started yet.',
            'Your {{$count}} days of coverage haven\'t started yet.',
            billingStatus.planPaidDays as number
        );
        const startsOn = scheduledStart && scheduledStart < autoStartAt
            ? t('They start on {{date}} (from your coverage start date).', {
                date: formatInBrowserZone(scheduledStart),
            })
            : t('They start automatically on {{date}} unless you start earlier.', {
                date: formatInBrowserZone(autoStartAt),
            });
        const startAction = !canStartCoverage || canStartCoverage() ? (
            <button
                className="billing-notice__action"
                onClick={this.handleStartCoverage}
                disabled={this.state.startPending}
                type="button"
            >
                {t('Start coverage')}
            </button>
        ) : null;

        return (
            <div className="billing-notice billing-notice--info" role="status" title={`${notStarted} ${startsOn}`}>
                <strong className="billing-notice__text">
                    {t('Coverage not started')}
                </strong>
                {startAction}
            </div>
        );
    }

    render() {
        const { billingStatus, extendPending, resubscribePending } = this.state;
        const { compact, hideAllowedNotices } = this.props;
        // eslint-disable-next-line spaced-comment
        /// Button label: extend (renew) the subscription plan that has expired or is about to. Not "continue".
        const extendLabel = t('Extend');
        const contactSupport = (
            <a
                className="billing-banner__action"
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

        if (this.isScheduled() && billingStatus) {
            return compact ? this.renderScheduled(billingStatus) : null;
        }

        if (this.isExpiringSoon() && billingStatus) {
            if (hideAllowedNotices) {
                return null;
            }

            // moment cannot parse the API date format, Date can.
            const expiresAt = moment(new Date(billingStatus.planExpiresAt as string));
            const action = billingStatus.checkoutPriceId ? (
                <button
                    className="billing-notice__action"
                    onClick={this.handleExtend}
                    disabled={extendPending}
                    type="button"
                >
                    {extendLabel}
                </button>
            ) : (
                <a
                    className="billing-notice__action"
                    href={SUPPORT_URL}
                    target="_blank"
                    rel="noopener noreferrer"
                >
                    {t('Contact Support')}
                </a>
            );

            if (compact) {
                // eslint-disable-next-line spaced-comment
                /// {{relativeTime}} is a relative time such as "in 18 hours".
                const endsIn = t('Your plan ends {{relativeTime}}.', { relativeTime: expiresAt.fromNow() });
                const endsOn = billingStatus.checkoutPriceId
                    ? t('It ends on {{date}}. Extending now adds the time to your current plan.', {
                        date: expiresAt.format('LLL'),
                    })
                    : t('It ends on {{date}}. Contact support to extend it.', { date: expiresAt.format('LLL') });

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

            if (isRemembered(this.dismissalKey(expiresAt.toDate()))) {
                return null;
            }

            // eslint-disable-next-line spaced-comment
            /// {{relativeTime}} is a relative time such as "in 18 hours", {{date}} a date and time with its time zone.
            const endsAt = t('Your plan ends {{relativeTime}} ({{date}}).', {
                relativeTime: expiresAt.fromNow(),
                date: formatInBrowserZone(expiresAt.toDate()),
            });

            return (
                <div ref={this.topNotice} className="billing-top-notice">
                    <div className="billing-banner billing-banner--top" role="status">
                        <span className="billing-banner__line" title={endsAt}>
                            {endsAt}
                        </span>
                        {action}
                        <button
                            className="billing-banner__dismiss"
                            onClick={this.handleDismiss}
                            aria-label={t('Dismiss')}
                            title={t('Dismiss')}
                            type="button"
                        >
                            <i className="icon-close-small" aria-hidden="true" />
                        </button>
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
                                {billingStatus.newEvent
                                    ? t('Buy a new plan for your next event.')
                                    : t('Extend your plan to continue.')}
                            </span>
                        </div>
                        <button
                            className="billing-banner__action"
                            onClick={this.handleExtend}
                            disabled={extendPending}
                            type="button"
                        >
                            {billingStatus.newEvent ? t('Buy plan') : extendLabel}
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
