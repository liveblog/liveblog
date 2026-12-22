import {getApiUrl} from '../liveblog-common/api-url';
import {EventNames} from '../liveblog-common/constants';
import {t} from '../liveblog-common/i18n';
import {getToken} from '../liveblog-common/session';
import {isRemembered, remember} from './notice-memory';
import {openPlanPicker} from './PlanPicker';

// Both billing menu items share one request.
let menuBillingStatus = null;
const getMenuBillingStatus = ($http, apiUrl) => {
    if (!menuBillingStatus) {
        menuBillingStatus = $http.get(apiUrl + '/billing/status')
            .finally(() => {
                menuBillingStatus = null;
            });
    }
    return menuBillingStatus;
};

export const sdManageSubscription = ['$http', 'config', function($http, config) {
    return {
        restrict: 'A',
        link: function(scope, element) {
            const apiUrl = getApiUrl(config.server.url);

            getMenuBillingStatus($http, apiUrl).then((resp) => {
                var status = resp.data;

                if (!status.billing_required) {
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

export const lbBillingMenuDot = [
    '$http', 'config', 'superdeskFlags', 'SESSION_EVENTS',
    function($http, config, superdeskFlags, SESSION_EVENTS) {
        return {
            restrict: 'E',
            template: '<span class="billing-menu-dot" ng-if="unseen" aria-hidden="true"></span>',
            link: function(scope) {
                const apiUrl = getApiUrl(config.server.url);
                let seenKey = null;
                const markSeen = () => {
                    if (seenKey) {
                        remember(seenKey);
                        scope.unseen = false;
                    }
                };
                const load = () => {
                    seenKey = null;
                    scope.unseen = false;
                    if (!getToken()) {
                        return;
                    }
                    getMenuBillingStatus($http, apiUrl)
                        .then((resp) => {
                            const status = resp.data;

                            if (status.billing_required && status.status === 'scheduled') {
                                seenKey = [status.tenant_id, 'menu-seen', status.status, status.plan_auto_start_at];
                                scope.unseen = !isRemembered(seenKey);
                                if (superdeskFlags.flags.notifications) {
                                    markSeen();
                                }
                            }
                        })
                        .catch(() => undefined);
                };

                scope.$watch(() => superdeskFlags.flags.notifications, (open) => {
                    if (open) {
                        markSeen();
                    }
                });
                scope.$on(SESSION_EVENTS.LOGIN, load);
                scope.$on(SESSION_EVENTS.LOGOUT, load);
                scope.$on(EventNames.BillingStatusChanged, load);
                load();
            },
        };
    },
];

// Hidden by default in the template, so subscribers never see it flash.
export const sdChoosePlan = ['$http', 'config', function($http, config) {
    return {
        restrict: 'A',
        link: function(scope, element) {
            const apiUrl = getApiUrl(config.server.url);

            getMenuBillingStatus($http, apiUrl)
                .then((resp) => {
                    const status = resp.data;

                    if (!status.billing_required || !status.can_choose_plan) {
                        return;
                    }

                    const hasGoPlan = status.plan_expires_at || status.status === 'scheduled';

                    element.text(hasGoPlan ? t('Upgrade plan') : t('Choose a plan'));
                    element.on('click', () => openPlanPicker());
                    element.removeClass('ng-hide');
                })
                .catch(() => undefined);
        },
    };
}];
