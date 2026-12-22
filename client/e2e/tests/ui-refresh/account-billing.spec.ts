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

// A running Go plan, as `billing_status` returns it.
async function mockActivePlan(page: Page): Promise<void> {
    const expiresAt = Date.now() + 5 * DAY_MS;

    await mockGet(page, '/billing/status', {
        billing_required: true,
        tenant_id: 'mocked-tenant',
        access_allowed: true,
        redirect: null,
        status: 'active',
        pricing_url: '',
        plan_expires_at: new Date(expiresAt).toISOString(),
        expires_soon_at: new Date(expiresAt - DAY_MS).toISOString(),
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
        await expect(billing.menuPlanEnds).toContainText('Coverage not started. It starts automatically on');
        await expect(billing.menuExtendButton).toHaveCount(0);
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

    test('a running plan shows its end, and a failed Extend shows the error', async ({ authenticatedPage: page }) => {
        const message = 'Mocked extend failure';
        let answer: () => void = () => undefined;
        const answered = new Promise<void>((resolve) => {
            answer = resolve;
        });

        await mockActivePlan(page);
        await page.route('**/api/billing/extend', async (route) => {
            await answered;
            await route.fulfill({ status: 502, json: { _status: 'ERR', _error: message } });
        });

        const billing = new BillingBannerPage(page);

        await billing.load();
        await billing.openUserMenu();
        await expect(billing.menuPlanEnds).toContainText('Plan ends');

        const request = page.waitForRequest('**/api/billing/extend');

        await billing.menuExtendButton.click();
        expect((await request).method()).toBe('POST');
        await expect(billing.menuExtendButton).toBeDisabled();
        await expect(page.getByTestId('account-menu')).toBeVisible();

        answer();
        await expect(page.getByText(message)).toBeVisible();
        await expect(billing.menuExtendButton).toBeEnabled();
    });

    test('without billing there is no dot, no plan link and no plan block', async ({ authenticatedPage: page }) => {
        const billing = new BillingBannerPage(page);

        expect(await billing.load()).toMatchObject({ billing_required: false });

        const refreshed = page.waitForResponse((response) => response.url().includes('/billing/status'));

        await billing.openUserMenu();
        await refreshed;
        await page.waitForLoadState('networkidle');
        await expect(page.getByTestId('account-menu')).toBeVisible();
        await expect(billing.menuUpgradeLink).toHaveCount(0);
        await expect(billing.menuPlanEnds).toHaveCount(0);
        await expect(page.getByTestId('account-subscription')).toHaveCount(0);

        await page.keyboard.press('Escape');
        await expect(billing.menuDot).toHaveCount(0);
    });
});
