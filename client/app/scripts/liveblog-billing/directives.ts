import { EventNames } from '../liveblog-common/constants';
import { simpleReactDirective } from '../liveblog-edit/directives/react-directives-factory';
import { BillingBanner } from './BillingBanner';
import { PlanEndsMenuItem } from './PlanEndsMenuItem';

const BLOG_EDITOR = /^\/liveblog\/edit\//;

const bannerOptions = (placementProps: (services: any) => object) => ({
    inject: ['notify', 'privileges', '$location', 'SESSION_EVENTS', 'superdeskFlags'],
    getProps: (services) => ({
        onError: (message: string) => services.notify.error(message, 10000),
        onNotice: (message: string) => services.notify.success(message),
        canStartCoverage: () => services.privileges.userHasPrivileges({ billing: 1 }),
        ...placementProps(services),
    }),
    // The directive mounts before login and logging in does not reload the page.
    refreshOn: ({ SESSION_EVENTS }) => [
        SESSION_EVENTS.LOGIN, SESSION_EVENTS.LOGOUT, EventNames.BillingStatusChanged,
    ],
    onLink: (scope, element, render, { privileges, superdeskFlags }) => {
        scope.$on('$routeChangeSuccess', render);
        // Privileges load after the banner's first render.
        scope.$watch(() => privileges.privileges.billing, render);
        // The open main menu moves the page right and the notice follows it.
        scope.$watch(() => superdeskFlags.flags.menu, (open) => {
            $(element).toggleClass('main-menu-open', Boolean(open));
        });
    },
});

// In the blog editor the notices that leave access allowed show in the timeline header instead.
export const sdBillingBanner = simpleReactDirective(BillingBanner, [], 'E', bannerOptions(({ $location }) => ({
    hideAllowedNotices: BLOG_EDITOR.test($location.path()),
})));

export const lbBillingNotice = simpleReactDirective(BillingBanner, [], 'E', bannerOptions(() => ({ compact: true })));

export const lbPlanEnds = simpleReactDirective(PlanEndsMenuItem, [], 'E', {
    inject: ['notify'],
    getProps: ({ notify }) => ({ onError: (message: string) => notify.error(message, 10000) }),
    refreshOn: () => [EventNames.BillingStatusChanged],
});
