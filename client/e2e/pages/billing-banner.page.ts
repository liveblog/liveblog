import { expect, Locator, Page, Request, Response } from '@playwright/test';
import { BillingStatus } from '../api/billing';

/**
 * The app-wide billing banner. It reads /billing/status asynchronously (on
 * boot, login, logout and blocked writes), so `load` waits for that request to
 * settle before specs assert the banner's presence or absence. `banner`
 * matches both forms: the notice at the top of the page while access is
 * allowed, and the floating banner at the bottom once it is blocked.
 */
export class BillingBannerPage {
    readonly banner: Locator;
    // The strip under the top bar while a plan ends soon (outside the blog editor).
    readonly topNotice: Locator;
    readonly dismissButton: Locator;
    // On the avatar while a paid plan has not started, until the user menu is opened.
    readonly menuDot: Locator;
    readonly extendButton: Locator;
    readonly buyPlanButton: Locator;
    readonly updateBillingButton: Locator;
    readonly contactSupportLink: Locator;
    readonly notice: Locator;
    readonly noticeExtendButton: Locator;
    readonly menuPlanEnds: Locator;
    readonly menuExtendButton: Locator;
    readonly menuUpgradeLink: Locator;
    readonly upgradeButton: Locator;
    readonly resubscribeButton: Locator;
    readonly choosePlanButton: Locator;
    readonly noticeStartCoverageButton: Locator;

    constructor(private page: Page) {
        this.banner = page.locator('.billing-banner');
        this.topNotice = page.locator('.billing-banner--top');
        this.dismissButton = this.topNotice.getByRole('button', { name: 'Dismiss' });
        this.menuDot = page.locator('button.current-user .billing-menu-dot');
        this.extendButton = this.banner.getByRole('button', { name: 'Extend' });
        this.buyPlanButton = this.banner.getByRole('button', { name: 'Buy plan' });
        this.updateBillingButton = this.banner.getByRole('button', { name: 'Update Billing' });
        this.contactSupportLink = this.banner.getByRole('link', { name: 'Contact Support' });
        this.notice = page.locator('.billing-notice');
        this.noticeExtendButton = this.notice.getByRole('button', { name: 'Extend' });
        this.menuPlanEnds = page.locator('.notification-pane.show .plan-ends');
        this.menuExtendButton = this.menuPlanEnds.getByRole('button', { name: 'Extend' });
        this.menuUpgradeLink = page.locator('.notification-pane.show [sd-choose-plan]');
        this.upgradeButton = this.banner.getByRole('button', { name: 'Upgrade to Solo or Team' });
        this.resubscribeButton = this.banner.getByRole('button', { name: 'Resubscribe' });
        this.choosePlanButton = this.banner.getByRole('button', { name: 'Choose a plan' });
        this.noticeStartCoverageButton = this.notice.getByRole('button', { name: 'Start coverage' });
    }

    async openUserMenu() {
        const pane = this.page.locator('.notification-pane.show');
        // A click right after a reload can come before the button works, so retry.
        await expect(async () => {
            if (!await pane.count()) {
                await this.page.locator('button.current-user').click();
            }
            await expect(pane).toBeVisible({ timeout: 2_000 });
        }).toPass({ timeout: 30_000 });
    }

    /** Navigates to `path` (default: reloads) and returns the status the banner rendered from. */
    async load(path?: string): Promise<BillingStatus> {
        // The banner also refreshes on login, so a request from before the
        // navigation can still be in flight, and its body is gone once the
        // navigation commits. Only requests made from here on count, and one
        // whose body cannot be read is skipped.
        const requests = new Set<Request>();
        const responses: Response[] = [];
        const onRequest = (request: Request) => {
            if (request.url().includes('/billing/status') && request.method() === 'GET') {
                requests.add(request);
            }
        };
        const onResponse = (response: Response) => {
            if (requests.has(response.request())) {
                responses.push(response);
            }
        };
        this.page.on('request', onRequest);
        this.page.on('response', onResponse);
        try {
            if (path === undefined) {
                await this.page.reload();
            } else {
                await this.page.goto(path);
            }
            for (let next = 0; ; next++) {
                await expect.poll(() => responses.length, {
                    timeout: 60_000,
                    message: 'the banner never got a readable /billing/status response',
                }).toBeGreaterThan(next);
                try {
                    return await responses[next].json() as BillingStatus;
                } catch {
                    // Answered while the navigation was committing.
                }
            }
        } finally {
            this.page.off('request', onRequest);
            this.page.off('response', onResponse);
        }
    }
}
