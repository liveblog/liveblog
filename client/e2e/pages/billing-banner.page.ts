import { expect, Locator, Page, Request, Response } from '@playwright/test';
import { BillingStatus } from '../api/billing';

/**
 * The app-wide billing banner. It reads /billing/status asynchronously (on
 * boot, login, logout and blocked writes), so `load` waits for that request to
 * settle before specs assert the banner's presence or absence.
 */
export class BillingBannerPage {
    readonly banner: Locator;
    readonly extendButton: Locator;
    readonly updateBillingButton: Locator;
    readonly contactSupportLink: Locator;
    // The compact form in the blog editor's timeline header.
    readonly notice: Locator;
    readonly noticeExtendButton: Locator;
    // The end of a Go plan in the user menu, shown at any time while it lasts.
    readonly menuPlanEnds: Locator;
    readonly menuExtendButton: Locator;

    constructor(private page: Page) {
        this.banner = page.locator('.billing-banner');
        this.extendButton = this.banner.getByRole('button', { name: 'Extend' });
        this.updateBillingButton = this.banner.getByRole('button', { name: 'Update Billing' });
        this.contactSupportLink = this.banner.getByRole('link', { name: 'Contact Support' });
        this.notice = page.locator('.billing-notice');
        this.noticeExtendButton = this.notice.getByRole('button', { name: 'Extend' });
        this.menuPlanEnds = page.locator('.notification-pane.show .plan-ends');
        this.menuExtendButton = this.menuPlanEnds.getByRole('button', { name: 'Extend' });
    }

    async openUserMenu() {
        const pane = this.page.locator('.notification-pane.show');
        // A click right after a reload can land before the app binds the
        // button, so it is repeated until the menu opens.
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
