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
    inject: ['notify'],
    getProps: ({ notify }) => ({ onError: (message: string) => notify.error(message, 10000) }),
    refreshOn: () => [EventNames.BillingStatusChanged],
});
