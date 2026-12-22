import { EventNames } from '../liveblog-common/constants';
import { simpleReactDirective } from '../liveblog-edit/directives/react-directives-factory';
import { BillingBanner } from './BillingBanner';
import { PlanEndsMenuItem } from './PlanEndsMenuItem';

const BLOG_EDITOR = /^\/liveblog\/edit\//;

// React handlers run outside Angular, so without this the message may not show.
const showError = ({ $rootScope, notify }) => (message: string) =>
    $rootScope.$applyAsync(() => notify.error(message, 10000));

const bannerOptions = (placementProps: (services: any) => object) => ({
    inject: ['$rootScope', 'notify', 'privileges', '$location', 'SESSION_EVENTS', 'superdeskFlags'],
    getProps: (services) => ({
        onError: showError(services),
        onNotice: (message: string) => services.$rootScope.$applyAsync(() => services.notify.success(message)),
        canStartCoverage: () => services.privileges.userHasPrivileges({ billing: 1 }),
        ...placementProps(services),
    }),
    // The user can log in after this has mounted.
    refreshOn: ({ SESSION_EVENTS }) => [
        SESSION_EVENTS.LOGIN, SESSION_EVENTS.LOGOUT, EventNames.BillingStatusChanged,
    ],
    onLink: (scope, element, render, { privileges, superdeskFlags }) => {
        scope.$on('$routeChangeSuccess', render);
        // Privileges load after the first render.
        scope.$watch(() => privileges.privileges.billing, render);
        // The notice moves with the page when the main menu opens.
        scope.$watch(() => superdeskFlags.flags.menu, (open) => {
            $(element).toggleClass('main-menu-open', Boolean(open));
        });
    },
});

// In the blog editor these notices show in the timeline header, away from the Publish button.
export const sdBillingBanner = simpleReactDirective(BillingBanner, [], 'E', bannerOptions(({ $location }) => ({
    hideAllowedNotices: BLOG_EDITOR.test($location.path()),
})));

export const lbBillingNotice = simpleReactDirective(BillingBanner, [], 'E', bannerOptions(() => ({ compact: true })));

export const lbPlanEnds = simpleReactDirective(PlanEndsMenuItem, [], 'E', {
    inject: ['$rootScope', 'notify'],
    getProps: (services) => ({ onError: showError(services) }),
    refreshOn: () => [EventNames.BillingStatusChanged],
});
