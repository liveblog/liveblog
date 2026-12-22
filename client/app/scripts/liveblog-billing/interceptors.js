import {EventNames} from '../liveblog-common/constants';
import {t, tn} from '../liveblog-common/i18n';
import {confirmCoverageStart, notifyBillingChanged} from './coverage';

export const billingInterceptor = ['$q', '$injector', function($q, $injector) {
    return {
        responseError: function(rejection) {
            if (rejection.status === 403
                && rejection.data
                && rejection.data._issues
                && rejection.data._issues.billing_error === 'SUBSCRIPTION_REQUIRED') {
                var notify = $injector.get('notify');
                var $timeout = $injector.get('$timeout');

                $injector.get('$rootScope').$broadcast(EventNames.BillingStatusChanged);

                // Clear any existing notifications first, then
                // show billing message after a short delay to
                // ensure other error handlers have run.
                $timeout(() => {
                    notify.messages.length = 0;
                    notify.error(
                        t('Active subscription required. Please subscribe to continue using LiveBlog.'),
                        10000
                    );
                }, 0);
            }

            return $q.reject(rejection);
        },
    };
}];

const COVERAGE_START_HEADER = 'X-Start-Coverage';
const EDITS_REMAINING_HEADER = 'X-Go-Prep-Edits-Remaining';

const coverageStartLead = ({reason, free_edits: freeEdits}) => (reason === 'second_post'
    ? t('Publishing another post starts your coverage.')
    : tn(
        'This update starts your coverage: the welcome post has used its {{$count}} free edit.',
        'This update starts your coverage: the welcome post has used its {{$count}} free edits.',
        freeEdits
    ));

// Asks the user, then sends the request again with the confirm header.
export const coverageStartInterceptor = ['$q', '$injector', function($q, $injector) {
    let lastEditsRemaining = null;

    const replaceErrorWith = (show) => {
        // Runs after the caller has shown its own error.
        $injector.get('$timeout')(() => {
            const notify = $injector.get('notify');

            notify.messages.length = 0;
            show(notify);
        }, 0);
    };

    return {
        response: function(response) {
            const remaining = response.headers && response.headers(EDITS_REMAINING_HEADER);

            if (remaining !== null && remaining !== undefined) {
                // One save sends several requests with the same count.
                if (remaining === '0' && lastEditsRemaining !== '0') {
                    $injector.get('notify').info(
                        // eslint-disable-next-line max-len
                        t('This was the last free edit of your welcome post. Your next update will start your coverage.'),
                        10000
                    );
                }
                lastEditsRemaining = remaining;
            }
            return response;
        },
        responseError: function(rejection) {
            const issues = rejection.status === 409 && rejection.data && rejection.data._issues;

            if (!issues || issues.billing_error !== 'COVERAGE_START_REQUIRED') {
                return $q.reject(rejection);
            }

            const paidDays = issues.plan_paid_days;

            if (!issues.can_start || rejection.config.headers[COVERAGE_START_HEADER]) {
                replaceErrorWith((notify) => notify.error(
                    tn(
                        'Publishing this starts your {{$count}} day of coverage. Ask an administrator to start it.',
                        'Publishing this starts your {{$count}} days of coverage. Ask an administrator to start it.',
                        paidDays
                    ),
                    10000
                ));
                return $q.reject(rejection);
            }

            return $q.when(confirmCoverageStart({
                lead: coverageStartLead(issues),
                paidDays: paidDays,
                endsAt: new Date(issues.would_expire_at),
            })).then((confirmed) => {
                if (!confirmed) {
                    replaceErrorWith((notify) => notify.info(t('Not saved. Your coverage has not started.')));
                    return $q.reject(rejection);
                }

                const headers = Object.assign({}, rejection.config.headers, {[COVERAGE_START_HEADER]: 'confirm'});

                return $injector.get('$http')(Object.assign({}, rejection.config, {headers})).then((response) => {
                    lastEditsRemaining = null;
                    notifyBillingChanged();
                    return response;
                });
            });
        },
    };
}];
