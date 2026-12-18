import './liveblog-ui-refresh/boot';
import 'lb-bootstrap.scss';

// Vendor CSS imported after lb-bootstrap so they appear later in the DOM.
// css-loader 6.x injects @import dependencies before the main content,
// so these must be separate imports to preserve the correct cascade order.
import 'jquery-jcrop/css/jquery.Jcrop.css';
import 'jquery-ui/themes/smoothness/jquery-ui.css';
import 'superdesk-ui-framework/dist/superdesk-ui.bundle.css';
import 'sir-trevor/sir-trevor.css';

import 'jquery-ui/jquery-ui';
import 'jquery-jcrop';
import 'jquery-gridster';
import 'bootstrap';
import 'angular';
import 'angular-moment';
import 'angular-resource';
import 'angular-route';
import 'angular-gettext';
import 'angular-mocks';
import 'angular-animate';
import 'angular-contenteditable';
import 'angular-vs-repeat';
import 'ng-file-upload';
import 'raven-js';
import 'rangy';
import 'rangy-saverestore';
import 'ment.io';
import 'angular-embed/dist/angular-embed';
import 'angular-contenteditable';
import 'angular-messages';
import 'lr-infinite-scroll';
import 'superdesk-ui-framework';

import React from 'react';
import ReactDOM from 'react-dom';
import _ from 'lodash';
import moment from 'moment-timezone';

_.sortByOrder = require('lodash.sortbyorder');

import 'superdesk-core/scripts/core/activity';
import 'superdesk-core/scripts/core/analytics';
import 'superdesk-core/scripts/core/api';
import 'superdesk-core/scripts/core/auth';
import 'superdesk-core/scripts/core/beta';
import 'superdesk-core/scripts/core/datetime';
import 'superdesk-core/scripts/core/error';
import 'superdesk-core/scripts/core/elastic';
import 'superdesk-core/scripts/core/filters';
import 'superdesk-core/scripts/core/services';
import 'superdesk-core/scripts/core/directives';
import 'superdesk-core/scripts/core/spellcheck';
import 'superdesk-core/scripts/core/features';
import 'superdesk-core/scripts/core/list';
import 'superdesk-core/scripts/core/keyboard';
import 'superdesk-core/scripts/core/privileges';
import 'superdesk-core/scripts/core/notification';
import 'superdesk-core/scripts/core/itemList';
import 'superdesk-core/scripts/core/menu';
import 'superdesk-core/scripts/core/ui';
import 'superdesk-core/scripts/core/upload';
import 'superdesk-core/scripts/core/lang';
import 'superdesk-core/scripts/core/config';
import 'superdesk-core/scripts/core/loading';

import 'superdesk-core/scripts/apps/workspace';
import 'superdesk-core/scripts/apps/dashboard';
import 'superdesk-core/scripts/apps/users';
import 'superdesk-core/scripts/apps/publish';
import 'superdesk-core/scripts/apps/templates';
import 'superdesk-core/scripts/apps/profiling';
import 'superdesk-core/scripts/apps/desks';
import 'superdesk-core/scripts/apps/authoring';
import 'superdesk-core/scripts/apps/search';
import 'superdesk-core/scripts/apps/legal-archive';
import 'superdesk-core/scripts/apps/stream';
import 'superdesk-core/scripts/apps/packaging';
import 'superdesk-core/scripts/apps/highlights';
import 'superdesk-core/scripts/apps/translations';
import 'superdesk-core/scripts/apps/content-filters';
import 'superdesk-core/scripts/apps/dictionaries';
import 'superdesk-core/scripts/apps/vocabularies';
import 'superdesk-core/scripts/apps/archive';
import 'superdesk-core/scripts/apps/monitoring';
import 'superdesk-core/scripts/apps/settings';
import 'superdesk-core/scripts/apps/ingest';
import 'superdesk-core/scripts/apps/search-providers';

import 'liveblog-bloglist';
import 'liveblog-edit';
import 'liveblog-freetypes';
import 'liveblog-marketplace';
import 'liveblog-settings';
import 'liveblog-syndication';
import 'liveblog-themes';
import 'liveblog-analytics';
import 'liveblog-advertising';

import 'liveblog-security.service';
import 'liveblog-common/notify';

import {EventNames} from './liveblog-common/constants';
import {getApiUrl} from './liveblog-common/api-url';
import {getToken} from './liveblog-common/session';
import 'liveblog-features.service';

import {BillingBanner} from './liveblog-billing/BillingBanner';
import {PlanEndsMenuItem} from './liveblog-billing/PlanEndsMenuItem';
import {trackCheckoutReturn} from './liveblog-billing/conversions';
import {openPlanPicker} from './liveblog-billing/PlanPicker';
import {isRemembered, remember} from './liveblog-billing/notice-memory';
import {
    confirmCoverageStart,
    forgetBillingStatus,
    notifyBillingChanged,
    setBillingChangedHandler,
} from './liveblog-billing/coverage';
import {ImpersonationBanner} from './liveblog-impersonation/ImpersonationBanner';
import {isImpersonating, restoreSupportSession} from './liveblog-impersonation/impersonation';
import {UiRefreshBanner} from './liveblog-ui-refresh/UiRefreshBanner';
import {i18nRunBlock, i18nParamFilter} from './liveblog-common/i18n/angular';
import {isUiRefreshEnabled, onUiRefreshChange, setUiRefreshEnabled} from './liveblog-ui-refresh/ui-refresh';
import {t, tn} from 'liveblog-common/i18n';

// The blog editor shows the notices that leave access allowed in its timeline
// header (lbBillingNotice), not at the top of the page.
const BLOG_EDITOR = /^\/liveblog\/edit\//;

const billingBannerDirective = (getProps) => [
    'notify', 'privileges', '$location', 'SESSION_EVENTS', 'superdeskFlags',
    function(notify, privileges, $location, SESSION_EVENTS, superdeskFlags) {
        return {
            restrict: 'E',
            link: function(scope, element) {
                const mountPoint = $(element).get(0);
                let refreshKey = 0;
                const render = () => {
                    const props = Object.assign({
                        onError: (message) => notify.error(message, 10000),
                        onNotice: (message) => notify.success(message),
                        refreshKey: refreshKey,
                        canStartCoverage: () => privileges.userHasPrivileges({billing: 1}),
                    }, getProps($location));

                    ReactDOM.render(React.createElement(BillingBanner, props), mountPoint);
                };
                const refresh = () => {
                    refreshKey += 1;
                    render();
                };

                // The user can log in after this has mounted.
                scope.$on(SESSION_EVENTS.LOGIN, refresh);
                scope.$on(SESSION_EVENTS.LOGOUT, refresh);
                scope.$on(EventNames.BillingStatusChanged, refresh);
                scope.$on('$routeChangeSuccess', render);
                // Privileges load after the banner's first render.
                scope.$watch(() => privileges.privileges.billing, render);
                // The open main menu moves the page right; the notice at the top follows it.
                scope.$watch(() => superdeskFlags.flags.menu, (open) => {
                    $(element).toggleClass('main-menu-open', Boolean(open));
                });
                render();

                scope.$on('$destroy', () => {
                    ReactDOM.unmountComponentAtNode(mountPoint);
                });
            },
        };
    },
];

// eslint-disable-next-line
const config = __SUPERDESK_CONFIG__;

if (typeof window.superdeskConfig !== 'undefined') {
    angular.extend(config, window.superdeskConfig);
}

// Commented angular modules are not required to run liveblog
// But they are shown here to give a perspective of
// what is required to run liveblog
const sdCore = angular.module('superdesk.core', [
    'ngRoute',
    'ngResource',
    'ngFileUpload',

    'superdesk-ui',

    'superdesk.core.activity',
    'superdesk.core.analytics',
    'superdesk.core.api',
    'superdesk.core.auth',
    'superdesk.core.datetime',
    'superdesk.core.elastic',
    'superdesk.core.error',
    'superdesk.core.ui',
    'superdesk.core.upload',
    'superdesk.core.menu',
    'superdesk.core.filters',
    'superdesk.core.preferences',
    'superdesk.core.translate',
    'superdesk.core.workflow',
    'superdesk.core.loading',
    'superdesk.core.editor3',
    'superdesk.core.services',
    'superdesk.core.directives',
]);

angular.module('superdesk.apps', [
    'superdesk.apps.settings',
    'superdesk.apps.dashboard',
    'superdesk.apps.users',
    'superdesk.apps.users.import',
    'superdesk.apps.users.profile',
    'superdesk.apps.users.activity',
    'superdesk.apps.archive',
    'superdesk.apps.ingest',
    'superdesk.apps.desks',
    'superdesk.apps.authoring',
    'superdesk.apps.packaging',
    'superdesk.apps.spellcheck',
    'superdesk.apps.notification',
    'superdesk.apps.highlights',
    'superdesk.apps.translations',
    'superdesk.apps.content_filters', // Can't remove
    'superdesk.apps.dictionaries',
    'superdesk.apps.vocabularies',
    'superdesk.apps.stream',
    'superdesk.apps.publish', // Can't remove
    'superdesk.apps.templates',
    'superdesk.apps.monitoring',
    'superdesk.apps.profiling',
]);

angular.module('superdesk.config').constant('config', config);

const liveblogModules = [
    'liveblog.analytics',
    'liveblog.bloglist',
    'liveblog.edit',
    'liveblog.posts',
    'liveblog.blog',
    'liveblog.themes',
    'liveblog.freetypes',
    'liveblog.settings',
    'liveblog.advertising',
    'ngMessages',
];

if (config.syndication) {
    liveblogModules.push('liveblog.syndication');
}

if (config.marketplace) {
    liveblogModules.push('liveblog.marketplace');
}

const liveblog = angular.module('liveblog', liveblogModules);

sdCore.constant('lodash', _);
sdCore.constant('moment', moment);

liveblog.constant('config', config);
liveblog.constant('lodash', _);
liveblog.constant('moment', moment);

liveblog.factory('billingInterceptor', ['$q', '$injector', function($q, $injector) {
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
}]);

const COVERAGE_START_HEADER = 'X-Start-Coverage';
const EDITS_REMAINING_HEADER = 'X-Go-Prep-Edits-Remaining';

const coverageStartLead = (reason) => (reason === 'second_post'
    ? t('Publishing a second post starts your coverage.')
    : t('This update starts your coverage: the welcome post has used its 5 free edits.'));

/**
 * Before a Go plan's paid days start, a write past the free allowance is
 * refused with 409 COVERAGE_START_REQUIRED. This asks the user and sends the
 * same request again with the confirm header, so the caller's promise gets
 * the answer of the retry and its save flow goes on. A declined start rejects
 * with `coverageStartDeclined` set, for callers to skip their generic error.
 */
liveblog.factory('coverageStartInterceptor', ['$q', '$injector', function($q, $injector) {
    let lastEditsRemaining = null;

    const replaceErrorWith = (show) => {
        // After the callers' own error handlers, like billingInterceptor.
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
                // One save sends several requests and repeats the same count.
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
                rejection.coverageStartDeclined = true;
                return $q.reject(rejection);
            }

            return $q.when(confirmCoverageStart({
                lead: coverageStartLead(issues.reason),
                paidDays: paidDays,
                endsAt: new Date(issues.would_expire_at),
            })).then((confirmed) => {
                if (!confirmed) {
                    replaceErrorWith((notify) => notify.info(t('Not saved. Your coverage has not started.')));
                    rejection.coverageStartDeclined = true;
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
}]);

liveblog.run(['$rootScope', 'SESSION_EVENTS', ($rootScope, SESSION_EVENTS) => {
    setBillingChangedHandler(() => $rootScope.$applyAsync(() => {
        $rootScope.$broadcast(EventNames.BillingStatusChanged);
    }));
    $rootScope.$on(EventNames.BillingStatusChanged, forgetBillingStatus);
    $rootScope.$on(SESSION_EVENTS.LOGIN, forgetBillingStatus);
    $rootScope.$on(SESSION_EVENTS.LOGOUT, forgetBillingStatus);
}]);

liveblog.config([
    '$routeProvider', '$locationProvider', '$httpProvider',
    ($routeProvider, $locationProvider, $httpProvider) => {
        $locationProvider.hashPrefix('');
        $routeProvider.when('/', {redirectTo: '/liveblog'});
        $routeProvider.when('/settings', {redirectTo: '/settings/general'});
        $httpProvider.interceptors.push('billingInterceptor');
        $httpProvider.interceptors.push('coverageStartInterceptor');
    },
]);

liveblog.run(i18nRunBlock);
liveblog.filter('i18nParam', i18nParamFilter);

liveblog.directive('sdBillingBanner', billingBannerDirective(($location) => ({
    hideAllowedNotices: BLOG_EDITOR.test($location.path()),
})));
liveblog.directive('lbBillingNotice', billingBannerDirective(() => ({compact: true})));

// body-level like sdBillingBanner, outside any privilege-gated UI, so an
// impersonated non-admin (and even the login modal after session expiry)
// still sees the banner and can stop impersonating
liveblog.directive('lbImpersonationBanner', [function() {
    return {
        restrict: 'E',
        link: function(scope, element) {
            const mountPoint = $(element).get(0);

            ReactDOM.render(React.createElement(ImpersonationBanner), mountPoint);

            scope.$on('$destroy', () => {
                ReactDOM.unmountComponentAtNode(mountPoint);
            });
        },
    };
}]);

liveblog.run(['$rootScope', 'SESSION_EVENTS', function($rootScope, SESSION_EVENTS) {
    const restoreIfSessionLost = () => {
        if (isImpersonating() && getToken() === null) {
            restoreSupportSession();
        }
    };

    // page (re)loaded while the impersonation session was already rejected
    restoreIfSessionLost();

    // mid-use expiry: a 401 makes the session service drop the token and
    // broadcast LOGOUT without a reload. The check is deferred so that an
    // explicit logout, which wipes the support:* backups via storage.clear()
    // right after broadcasting, does not trigger a restore.
    $rootScope.$on(SESSION_EVENTS.LOGOUT, () => {
        setTimeout(restoreIfSessionLost, 0);
    });
}]);

liveblog.directive('lbUiRefreshBanner', ['SESSION_EVENTS', function(SESSION_EVENTS) {
    return {
        restrict: 'E',
        link: function(scope, element) {
            const mountPoint = $(element).get(0);
            const render = () => {
                const banner = getToken() ? React.createElement(UiRefreshBanner) : null;

                ReactDOM.render(banner, mountPoint);
            };

            scope.$on(SESSION_EVENTS.LOGIN, render);
            scope.$on(SESSION_EVENTS.LOGOUT, render);
            render();

            scope.$on('$destroy', () => {
                ReactDOM.unmountComponentAtNode(mountPoint);
            });
        },
    };
}]);

// backs the Help menu switch
liveblog.run(['$rootScope', function($rootScope) {
    $rootScope.uiRefreshEnabled = isUiRefreshEnabled();
    $rootScope.toggleUiRefresh = () => setUiRefreshEnabled(!isUiRefreshEnabled());

    onUiRefreshChange(() => {
        $rootScope.$applyAsync(() => {
            $rootScope.uiRefreshEnabled = isUiRefreshEnabled();
        });
    });
}]);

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

liveblog.directive('sdManageSubscription', ['$http', 'config', function($http, config) {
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
}]);

liveblog.directive('lbPlanEnds', ['notify', function(notify) {
    return {
        restrict: 'E',
        link: function(scope, element) {
            const mountPoint = $(element).get(0);
            let refreshKey = 0;
            const render = () => {
                ReactDOM.render(React.createElement(PlanEndsMenuItem, {
                    onError: (message) => notify.error(message, 10000),
                    refreshKey: refreshKey,
                }), mountPoint);
            };

            scope.$on(EventNames.BillingStatusChanged, () => {
                refreshKey += 1;
                render();
            });
            render();

            scope.$on('$destroy', () => {
                ReactDOM.unmountComponentAtNode(mountPoint);
            });
        },
    };
}]);

// A dot on the avatar while a paid plan has not started, until the user opens
// the user menu, which says when it starts.
liveblog.directive('lbBillingMenuDot', [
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
]);

// The template renders the item hidden, so a subscriber never sees it flash.
// Subscribers change plans in the Stripe Customer Portal instead.
liveblog.directive('sdChoosePlan', ['$http', 'config', function($http, config) {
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

                    // A Go plan, started or not, upgrades; an ended subscription chooses again.
                    const hasGoPlan = status.plan_expires_at || status.status === 'scheduled';

                    element.text(hasGoPlan ? t('Upgrade plan') : t('Choose a plan'));
                    element.on('click', () => openPlanPicker());
                    element.removeClass('ng-hide');
                })
                .catch(() => undefined);
        },
    };
}]);

liveblog.directive('sdRegisterLink', ['$http', 'config', function($http, config) {
    return {
        restrict: 'A',
        link: function(scope, element) {
            const apiUrl = getApiUrl(config.server.url);

            // The template renders the link hidden, so it never shows unless
            // the server confirms that self-service registration is on.
            $http.get(apiUrl + '/billing/config')
                .then((resp) => {
                    var cfg = resp.data;

                    if (cfg.registration_enabled !== true) {
                        return;
                    }

                    element.attr('href', cfg.billing_required && cfg.pricing_url
                        ? cfg.pricing_url : '/register.html');
                    element.removeClass('ng-hide');
                })
                .catch(() => undefined);
        },
    };
}]);

liveblog.run(['$rootScope', '$timeout', 'notify', 'session', '$http', 'config',
    function($rootScope, $timeout, notify, session, $http, config) {
        let alertTimeout;
        let notificationId;


        $rootScope.$on(EventNames.Disconnected, (event) => {
            $timeout.cancel(alertTimeout);
            if (session && session.sessionId) {
                alertTimeout = $timeout(() => {
                    notificationId = notify.error(
                        t('Disconnected from Notification Server, attempting to reconnect ...'), 20000);
                }, 100);
            }
        });

        $rootScope.$on(EventNames.Connected, (event) => {
            // only show the 'connected' message if there was a disconnect event
            if (alertTimeout) {
                $timeout.cancel(alertTimeout);
                alertTimeout = $timeout(() => {
                    notify.removeById(notificationId);
                    notify.success(t('Connected to Notification Server!'));
                }, 100);
            }
        });
    }]);

trackCheckoutReturn();

const body = angular.element('body');

body.ready(() => {
    /**
     * @ngdoc module
     * @name liveblog-client
     * @packageName liveblog-client
     * @description The root liveblog module.
     */
    angular.bootstrap(body, [
        'superdesk.config',
        'superdesk.core',
        'superdesk.apps',
        'liveblog',
    ], {strictDi: true});

    window.superdeskIsReady = true;
});
