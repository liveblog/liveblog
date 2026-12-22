import { Page } from '@playwright/test';
import { test, expect } from '../../fixtures';
import { BillingBannerPage } from '../../pages/billing-banner.page';
import { LoginPage } from '../../pages/login.page';
import { PlanPickerPage } from '../../pages/plan-picker.page';

const DAY_MS = 86_400_000;
const PRICE_ID = 'price_mocked_solo';

const mockGet = (page: Page, path: string, json: object) =>
    page.route(`**/api${path}`, (route) => route.fulfill({ json }));

// A paid Go plan that has not started, as `billing_status` in server/liveblog/billing/endpoints.py returns it.
async function mockScheduledPlan(page: Page): Promise<void> {
    const autoStart = Date.now() + 30 * DAY_MS;

    await mockGet(page, '/billing/status', {
        billing_required: true,
        tenant_id: 'mocked-tenant',
        access_allowed: true,
        redirect: null,
        status: 'scheduled',
        pricing_url: '',
        plan_expires_at: null,
        plan_paid_days: 3,
        plan_scheduled_start: null,
        plan_auto_start_at: new Date(autoStart).toISOString(),
        would_start_at: new Date().toISOString(),
        would_expire_at: new Date(Date.now() + 3 * DAY_MS).toISOString(),
        expires_soon_at: null,
        expires_soon: false,
        can_choose_plan: true,
        can_resubscribe: false,
    });
}

test.describe('billing in the account menu', () => {
    test.skip(({ uiRefresh }) => !uiRefresh, 'the account menu exists in the refreshed UI only');

    // `authenticatedPage` can return before the session is stored, and a reload would then show the login form.
    test.beforeEach(async ({ authenticatedPage }) => {
        await new LoginPage(authenticatedPage).waitForSession();
    });

    test('a scheduled plan shows a dot until the menu opens, and a link to the plan picker', async ({
        authenticatedPage: page,
    }) => {
        await mockScheduledPlan(page);
        await mockGet(page, '/billing/plans', {
            plans: [{
                price_id: PRICE_ID,
                product_name: 'Solo',
                interval: 'month',
                unit_amount: 900,
                currency: 'eur',
            }],
        });

        const billing = new BillingBannerPage(page);

        await billing.load();
        await expect(billing.menuDot).toBeVisible();

        await billing.openUserMenu();
        await expect(billing.menuUpgradeLink).toHaveText('Upgrade plan');
        await expect(billing.menuDot).toHaveCount(0);

        await page.keyboard.press('Escape');
        await expect(page.getByTestId('account-menu')).toBeHidden();
        await expect(billing.menuDot).toHaveCount(0);

        await billing.load();
        // Gives the dot time to render, so its absence means something.
        await page.waitForLoadState('networkidle');
        await expect(page.locator('button.current-user')).toBeVisible();
        await expect(billing.menuDot).toHaveCount(0);

        const picker = await PlanPickerPage.openFromUserMenu(page);

        await expect(page.getByTestId('account-menu')).toBeHidden();
        await expect(picker.product('Solo')).toBeVisible();
        await expect(picker.price(PRICE_ID)).toBeVisible();
    });

    test('without billing there is no dot and no plan link', async ({ authenticatedPage: page }) => {
        const billing = new BillingBannerPage(page);

        expect(await billing.load()).toMatchObject({ billing_required: false });

        const refreshed = page.waitForResponse((response) => response.url().includes('/billing/status'));

        await billing.openUserMenu();
        await refreshed;
        await page.waitForLoadState('networkidle');
        await expect(page.getByTestId('account-menu')).toBeVisible();
        await expect(billing.menuUpgradeLink).toHaveCount(0);
        await expect(page.getByTestId('account-subscription')).toHaveCount(0);

        await page.keyboard.press('Escape');
        await expect(billing.menuDot).toHaveCount(0);
    });
});
