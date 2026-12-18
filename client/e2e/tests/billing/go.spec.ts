import { Page } from '@playwright/test';
import { test, expect } from '../../fixtures/billing';
import {
    ApiErrorBody,
    E2EUser,
    createCheckoutSession,
    getBillingStatus,
    registerE2EUser,
    trackRegisteredCustomer,
    writeProbe,
} from '../../api/billing';
import { ApiClient } from '../../api/client';
import { e2eEmail, stripe } from '../../api/stripe';
import { clearTermsAcceptance, expireGoPlan, findTenantByUser, getTenant, setGoPlan } from '../../api/tenants-db';
import { BillingBannerPage } from '../../pages/billing-banner.page';
import { BlogPage } from '../../pages/blog.page';
import { EditorPage } from '../../pages/editor.page';
import { CoverageConfirmPage } from '../../pages/coverage-confirm.page';
import { LoginPage } from '../../pages/login.page';
import { RegisterPage } from '../../pages/register.page';
import { StripeCheckoutPage } from '../../pages/stripe-checkout.page';

// LiveBlog Go: a one-time payment that grants `plan_duration_days` (3 for
// the e2e product) of access, then expires and offers an extend Checkout.

const GO_PRODUCT_NAME = 'E2E LiveBlog Go';
const GO_DAYS = 3;
const DAY_MS = 86_400_000;
// Hosted Checkout plus the webhook round trip.
const CHECKOUT_TEST_TIMEOUT = 240_000;
const WEBHOOK_TIMEOUT = 60_000;

const PASSWORD = 'E2e-password-123!';

/** The webhook (not /billing/status) is the only writer of a Go purchase, so the tenant in Mongo proves it ran. */
async function waitForGoPlanWebhook(tenantId: string, priceId: string) {
    await expect.poll(async () => {
        const tenant = await getTenant(tenantId);
        return {
            subscription_level: tenant.subscription_level,
            plan_price_id: tenant.plan_price_id,
            active: !!tenant.plan_expires_at && tenant.plan_expires_at.getTime() > Date.now(),
        };
    }, { timeout: WEBHOOK_TIMEOUT, message: 'Go purchase webhook did not update the tenant' })
        .toEqual({ subscription_level: 'liveblog-go', plan_price_id: priceId, active: true });
    return getTenant(tenantId);
}

/** The first Go purchase pays for GO_DAYS without starting them. */
async function waitForGoPurchaseNotStarted(tenantId: string, priceId: string) {
    await expect.poll(async () => {
        const tenant = await getTenant(tenantId);
        return {
            subscription_level: tenant.subscription_level,
            plan_price_id: tenant.plan_price_id,
            plan_paid_days: tenant.plan_paid_days,
            paid: tenant.plan_paid_at instanceof Date,
            plan_started_at: tenant.plan_started_at ?? null,
            plan_expires_at: tenant.plan_expires_at ?? null,
        };
    }, { timeout: WEBHOOK_TIMEOUT, message: 'Go purchase webhook did not record the paid days' })
        .toEqual({
            subscription_level: 'liveblog-go',
            plan_price_id: priceId,
            plan_paid_days: GO_DAYS,
            paid: true,
            plan_started_at: null,
            plan_expires_at: null,
        });
    return getTenant(tenantId);
}

/** Asserts `expiresAt` is GO_DAYS after some instant in [from, to], with a minute of slack. */
function expectGoExpiry(expiresAt: Date | null | undefined, from: number, to: number) {
    expect(expiresAt).toBeInstanceOf(Date);
    const expires = (expiresAt as Date).getTime();
    expect(expires).toBeGreaterThanOrEqual(from + GO_DAYS * DAY_MS - 60_000);
    expect(expires).toBeLessThanOrEqual(to + GO_DAYS * DAY_MS + 60_000);
}

async function registerExpiredGoUser(api: ApiClient, tag: string, priceId: string): Promise<E2EUser> {
    const user = await registerE2EUser(api, tag);
    await setGoPlan(user.tenantId, { priceId, expiresAt: new Date(Date.now() + GO_DAYS * DAY_MS) });
    await expireGoPlan(user.tenantId);
    return user;
}

async function logIn(page: Page, user: E2EUser) {
    await new LoginPage(page).signIn(user.username, user.password);
}

async function waitForApp(page: Page) {
    await new LoginPage(page).waitForSession();
}

test.describe('LiveBlog Go', () => {
    test('buying Go at signup activates the plan through the webhook', async ({ page, api, catalog, shot, baseURL }) => {
        test.setTimeout(CHECKOUT_TEST_TIMEOUT);
        const email = e2eEmail('go-signup');
        const username = `e2e${email.slice('e2e+'.length, email.indexOf('@')).replace(/[^a-z0-9]/gi, '')}`;

        const register = new RegisterPage(page);
        await register.open(catalog.go.priceId);
        await expect(page.getByText(GO_PRODUCT_NAME).first()).toBeVisible();
        await shot('register with Go plan');

        await register.register({ firstName: 'E2E', lastName: 'Go signup', email, username, password: PASSWORD });

        const checkout = new StripeCheckoutPage(page);
        try {
            await checkout.waitForLoaded(GO_PRODUCT_NAME);
        } finally {
            // Registration creates the Stripe customer even if the redirect fails.
            await trackRegisteredCustomer(email).catch(() => undefined);
        }
        await shot('stripe checkout go landing');

        // The account that reached Checkout carries a record from this registration.
        const { terms_acceptance: acceptance } = await findTenantByUser(email);
        expect(acceptance).toMatchObject({ source: 'registration', version: expect.stringMatching(/\S/) });
        expect(acceptance?.accepted_at).toBeInstanceOf(Date);
        expect(Date.now() - (acceptance?.accepted_at as Date).getTime()).toBeLessThan(CHECKOUT_TEST_TIMEOUT);

        await checkout.selectCard();
        await checkout.fillCard();
        await expect(checkout.saveInfoCheckbox).not.toBeChecked();
        await shot('stripe checkout go card filled');

        const paidFrom = Date.now();
        await checkout.submit();
        await checkout.waitForReturn(baseURL as string);
        await waitForApp(page);
        await shot('back in app after paying');

        // A first purchase is paid, not started: the days wait for the coverage.
        const tenantId = (await findTenantByUser(email))._id;
        const paid = await waitForGoPurchaseNotStarted(tenantId, catalog.go.priceId);
        expect(paid.plan_paid_at!.getTime()).toBeGreaterThanOrEqual(paidFrom - 60_000);

        const banner = new BillingBannerPage(page);
        const status = await banner.load();
        expect(status).toMatchObject({
            access_allowed: true,
            status: 'scheduled',
            plan_expires_at: null,
            plan_paid_days: GO_DAYS,
            can_choose_plan: true,
        });
        // Not started is no warning: only a dot on the avatar until the user menu is opened.
        await expect(banner.menuDot).toBeVisible();
        await expect(banner.topNotice).toHaveCount(0);
        await shot('app with go plan not started');

        await banner.openUserMenu();
        await expect(page.locator('.notification-pane.show .plan-ends')).toContainText('Coverage not started');
        await expect(banner.menuDot).toHaveCount(0);
        await banner.load();
        await expect(banner.topNotice).toHaveCount(0);

        const blog = await api.post<{ _id: string }>('/blogs', { title: 'Go signup coverage' }, {
            as: { username, password: PASSWORD },
        });
        expect(blog.status).toBe(201);
        await new BlogPage(page).openById(blog.body._id);
        await expect(banner.notice).toContainText('Coverage not started');
        await banner.noticeStartCoverageButton.click();
        const confirm = new CoverageConfirmPage(page);
        await expect(confirm.dialog).toBeVisible();
        await expect(confirm.dialog).toContainText(`Your ${GO_DAYS} days of coverage will end on`);
        await expect(confirm.dialog).toContainText("We'll remind you before it ends.");
        await shot('start coverage confirm');

        const startedFrom = Date.now();
        const started = page.waitForResponse(
            (r) => r.url().includes('/billing/start-coverage') && r.request().method() === 'POST',
        );
        await confirm.startButton.click();
        expect((await started).status()).toBe(200);

        const tenant = await getTenant(tenantId);
        expect(tenant.plan_started_at).toBeInstanceOf(Date);
        expectGoExpiry(tenant.plan_expires_at, startedFrom, Date.now());
        await expect(confirm.dialog).toBeHidden();
        await expect(banner.notice).toHaveCount(0);
        await expect(banner.banner).toHaveCount(0);
        await shot('app with active go plan');
    });

    test('an expired Go plan blocks writes until it is extended with the same price', async ({ page, api, catalog, shot, baseURL }) => {
        test.setTimeout(CHECKOUT_TEST_TIMEOUT);
        const user = await registerExpiredGoUser(api, 'go-extend', catalog.go.priceId);

        const blocked = await writeProbe(api, user);
        expect(blocked.status).toBe(403);
        expect(blocked.body).toMatchObject({ _issues: { billing_error: 'SUBSCRIPTION_REQUIRED', redirect: 'extend' } });

        await logIn(page, user);
        const banner = new BillingBannerPage(page);
        const status = await banner.load();
        expect(status).toMatchObject({ redirect: 'extend', checkout_price_id: catalog.go.priceId, can_choose_plan: true });
        await expect(banner.banner).toContainText('Your plan has expired.');
        await expect(banner.topNotice).toHaveCount(0);
        await expect(banner.extendButton).toBeVisible();
        await expect(banner.upgradeButton).toBeVisible();
        await shot('expired go banner with extend');

        await banner.extendButton.click();
        const checkout = new StripeCheckoutPage(page);
        await checkout.waitForLoaded(GO_PRODUCT_NAME);
        await shot('stripe checkout go extend landing');

        await checkout.selectCard();
        await checkout.fillCard();
        await shot('stripe checkout go extend card filled');

        const paidFrom = Date.now();
        await checkout.submit();
        await checkout.waitForReturn(baseURL as string);
        await waitForApp(page);

        const tenant = await waitForGoPlanWebhook(user.tenantId, catalog.go.priceId);
        expectGoExpiry(tenant.plan_expires_at, paidFrom, Date.now());

        expect(await banner.load()).toMatchObject({ access_allowed: true, status: 'active' });
        await expect(banner.banner).toHaveCount(0);
        await shot('app after extending go');

        expect((await writeProbe(api, user)).status).toBe(201);
    });

    test('extending a Go plan bought with an archived price checks out the current default price', async ({ page, api, catalog, shot, baseURL }) => {
        test.setTimeout(CHECKOUT_TEST_TIMEOUT);
        const user = await registerExpiredGoUser(api, 'go-legacy', catalog.go.legacyPriceId);

        expect(await getBillingStatus(api, user)).toMatchObject({
            access_allowed: false,
            redirect: 'extend',
            checkout_price_id: catalog.go.priceId,
        });

        await logIn(page, user);
        const banner = new BillingBannerPage(page);
        await banner.load();
        await expect(banner.extendButton).toBeVisible();
        await shot('expired legacy go banner with extend');

        await banner.extendButton.click();
        const checkout = new StripeCheckoutPage(page);
        await checkout.waitForLoaded(GO_PRODUCT_NAME);
        // The archived legacy price is EUR 2.00, the default EUR 3.00.
        await expect.poll(() => checkout.amountCount('€3.00')).toBeGreaterThan(0);
        expect(await checkout.amountCount('€2.00')).toBe(0);
        await shot('stripe checkout go default price landing');

        const paidFrom = Date.now();
        await checkout.payWithCard();
        await checkout.waitForReturn(baseURL as string);

        const tenant = await waitForGoPlanWebhook(user.tenantId, catalog.go.priceId);
        expectGoExpiry(tenant.plan_expires_at, paidFrom, Date.now());

        await waitForApp(page);
        expect(await banner.load()).toMatchObject({ access_allowed: true });
        await expect(banner.banner).toHaveCount(0);
        await shot('app after extending legacy go');
    });

    test('an expired Go plan with no purchasable price offers the plan picker and support', async ({ page, api, catalog, shot }) => {
        test.setTimeout(90_000);
        const user = await registerExpiredGoUser(api, 'go-discontinued', catalog.goDiscontinued.priceId);

        const status = await getBillingStatus(api, user);
        expect(status).toMatchObject({ access_allowed: false, redirect: 'pricing', status: 'expired', can_choose_plan: true, can_resubscribe: false });
        expect(status.checkout_price_id).toBeUndefined();

        await logIn(page, user);
        const banner = new BillingBannerPage(page);
        await banner.load();
        await expect(banner.banner).toContainText('Your subscription is inactive.');
        await expect(banner.contactSupportLink).toBeVisible();
        await expect(banner.choosePlanButton).toBeVisible();
        await expect(banner.extendButton).toHaveCount(0);
        await shot('discontinued go banner with contact support');
    });

    test('extending a Go plan before it ends adds the days to the current expiry', async ({ page, api, catalog, shot, baseURL }) => {
        test.setTimeout(CHECKOUT_TEST_TIMEOUT);
        const user = await registerE2EUser(api, 'go-active');
        // Less than 24 hours left, so the warning shows.
        await setGoPlan(user.tenantId, { priceId: catalog.go.priceId, expiresAt: new Date(Date.now() + 12 * 3_600_000) });
        const currentExpiry = (await getTenant(user.tenantId)).plan_expires_at as Date;

        await logIn(page, user);
        const banner = new BillingBannerPage(page);
        const status = await banner.load();
        expect(status).toMatchObject({
            access_allowed: true,
            status: 'active',
            expires_soon: true,
            checkout_price_id: catalog.go.priceId,
            can_choose_plan: true,
        });
        await expect(banner.topNotice).toContainText('Your plan ends in');
        await expect(banner.extendButton).toBeVisible();
        await expect(banner.upgradeButton).toHaveCount(0);
        await shot('go plan ending soon banner with extend');

        await banner.extendButton.click();
        const checkout = new StripeCheckoutPage(page);
        await checkout.waitForLoaded(GO_PRODUCT_NAME);
        await checkout.payWithCard();
        await checkout.waitForReturn(baseURL as string);
        await waitForApp(page);

        // The plan was already active, so only a new end date shows that the webhook ran.
        await expect.poll(async () => (await getTenant(user.tenantId)).plan_expires_at?.getTime(), {
            timeout: WEBHOOK_TIMEOUT,
            message: 'Go extend webhook did not move the expiry',
        }).toBe(currentExpiry.getTime() + GO_DAYS * DAY_MS);

        expect(await banner.load()).toMatchObject({ access_allowed: true, status: 'active', expires_soon: false });
        await expect(banner.banner).toHaveCount(0);
        await shot('app after extending go before it ends');
    });

    test('a Go plan ending soon can be dismissed until its last two hours', async ({ page, api, catalog, shot }) => {
        const user = await registerE2EUser(api, 'go-ends-soon-dismiss');
        await setGoPlan(user.tenantId, { priceId: catalog.go.priceId, expiresAt: new Date(Date.now() + 3 * 3_600_000) });
        // The browser clock runs on, and can be moved forward to the last two hours.
        await page.clock.install();

        await logIn(page, user);
        const banner = new BillingBannerPage(page);
        expect(await banner.load()).toMatchObject({ access_allowed: true, expires_soon: true });
        await expect(banner.topNotice).toContainText('Your plan ends in 3 hours');
        await expect(banner.upgradeButton).toHaveCount(0);

        await banner.dismissButton.click();
        await expect(banner.topNotice).toHaveCount(0);
        await banner.load();
        await expect(banner.topNotice).toHaveCount(0);
        await banner.openUserMenu();
        await expect(banner.menuExtendButton).toBeVisible();
        await expect(banner.menuUpgradeLink).toHaveText('Upgrade plan');
        await shot('go plan ending soon notice dismissed');

        await page.clock.fastForward('01:01:00');
        await expect(banner.topNotice).toContainText('Your plan ends in 2 hours');
        await shot('go plan ending soon notice back for the last two hours');
    });

    test('a Go plan ending soon shows its notice in the editor header and Publish stays usable', async ({ page, api, catalog, shot }) => {
        const user = await registerE2EUser(api, 'go-ends-soon-editor');
        await setGoPlan(user.tenantId, { priceId: catalog.go.priceId, expiresAt: new Date(Date.now() + 12 * 3_600_000) });
        const blog = await api.post('/blogs', { title: 'Go ends soon' }, { as: user });
        expect(blog.status).toBe(201);

        await logIn(page, user);
        await new BlogPage(page).open(0);
        const banner = new BillingBannerPage(page);
        await expect(banner.notice).toContainText('Plan ends in');
        await expect(banner.noticeExtendButton).toBeVisible();
        await expect(banner.banner).toHaveCount(0);
        await shot('go plan ending soon notice in the editor');

        // The click fails if the banner covers the button.
        const editor = new EditorPage(page);
        await editor.typeText('Posted while the plan ends soon');
        await editor.publish();
        await expect(page.locator('.column--timeline').getByText('Posted while the plan ends soon')).toBeVisible();
    });

    test('the user menu shows when an active Go plan ends and opens Checkout to extend it', async ({ page, api, catalog, shot }) => {
        test.setTimeout(CHECKOUT_TEST_TIMEOUT);
        const user = await registerE2EUser(api, 'go-menu-extend');
        // More than 24 hours left, so no warning.
        await setGoPlan(user.tenantId, { priceId: catalog.go.priceId, expiresAt: new Date(Date.now() + GO_DAYS * DAY_MS) });

        await logIn(page, user);
        const banner = new BillingBannerPage(page);
        const status = await banner.load();
        expect(status).toMatchObject({ access_allowed: true, status: 'active', expires_soon: false });
        expect(status.checkout_price_id).toBeUndefined();
        await expect(banner.banner).toHaveCount(0);

        await banner.openUserMenu();
        await expect(banner.menuPlanEnds).toContainText('Plan ends');
        await shot('user menu with the go plan end and extend');

        await banner.menuExtendButton.click();
        await new StripeCheckoutPage(page).waitForLoaded(GO_PRODUCT_NAME);
    });

    test('checkout is refused for an account without a terms acceptance record', async ({ api, catalog }) => {
        const user = await registerE2EUser(api, 'go-no-terms');
        await clearTermsAcceptance(user.tenantId);

        const response = await createCheckoutSession(api, user, catalog.go.priceId);
        expect(response.status).toBe(403);
        expect((response.body as ApiErrorBody)._error).toContain('Terms of Use');

        // Without a customer the "no session" check below would prove nothing.
        expect(user.customerId).toBeTruthy();
        const sessions = await stripe().checkout.sessions.list({ customer: user.customerId as string, limit: 1 });
        expect(sessions.data).toHaveLength(0);
    });
});
