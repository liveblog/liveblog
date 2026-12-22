import {getApiUrl} from '../liveblog-common/api-url';
import {t} from '../liveblog-common/i18n';
import {isRemembered, remember} from './notice-memory';
import {openPlanPicker} from './PlanPicker';
import {loadBillingStatus, subscribeBillingStatus} from './status';

export const sdManageSubscription = ['$http', 'config', function($http, config) {
    return {
        restrict: 'A',
        link: function(scope, element) {
            const apiUrl = getApiUrl(config.server.url);

            loadBillingStatus().then((status) => {
                if (!status || !status.billingRequired) {
                    element.remove();
                    return;
                }
                element.on('click', () => {
                    $http.post(apiUrl + '/billing/portal', {
                        return_url: window.location.origin,
                    }).then((portalResp) => {
                        window.location.href = portalResp.data.url;
                    });
                });
            })
                .catch(() => {
                    element.remove();
                });
        },
    };
}];

export const lbBillingMenuDot = ['superdeskFlags', function(superdeskFlags) {
    return {
        restrict: 'E',
        template: '<span class="billing-menu-dot" ng-if="unseen" aria-hidden="true"></span>',
        link: function(scope) {
            let seenKey = null;
            const markSeen = () => {
                if (seenKey) {
                    remember(seenKey);
                    scope.unseen = false;
                }
            };
            const update = (status) => {
                const scheduled = status && status.billingRequired && status.status === 'scheduled';

                seenKey = scheduled
                    ? [status.tenantId, 'menu-seen', status.status, status.planAutoStartAt]
                    : null;
                scope.unseen = Boolean(seenKey) && !isRemembered(seenKey);
                if (superdeskFlags.flags.notifications) {
                    markSeen();
                }
            };

            scope.$watch(() => superdeskFlags.flags.notifications, (open) => {
                if (open) {
                    markSeen();
                }
            });
            scope.$on('$destroy', subscribeBillingStatus((status) => scope.$applyAsync(() => update(status))));
        },
    };
}];

// Hidden by default in the template, so subscribers never see it flash.
export const sdChoosePlan = () => ({
    restrict: 'A',
    link: function(scope, element) {
        loadBillingStatus()
            .then((status) => {
                if (!status || !status.billingRequired || !status.canChoosePlan) {
                    return;
                }

                const hasGoPlan = status.planExpiresAt || status.status === 'scheduled';

                element.text(hasGoPlan ? t('Upgrade plan') : t('Choose a plan'));
                element.on('click', () => openPlanPicker());
                element.removeClass('ng-hide');
            })
            .catch(() => undefined);
    },
});
