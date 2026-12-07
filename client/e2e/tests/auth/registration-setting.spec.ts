// REGISTRATION_ENABLED (LBSD-2996): dedicated instances turn self-service
// sign-up off. The e2e backend runs with it on and cannot be switched per
// spec, so the off state is driven by stubbing the `registration_enabled`
// flag of GET /api/billing/config, which the login screen and the register
// page both read. The server side (404 on POST /api/register) is covered by
// the backend tests.
import { Page, Route } from '@playwright/test';
import { test, expect } from '../../fixtures';
import { LoginPage } from '../../pages/login.page';
import { RegisterPage } from '../../pages/register.page';

const BILLING_CONFIG = '**/api/billing/config';

async function fulfillConfig(route: Route, registrationEnabled: boolean) {
    const response = await route.fetch();
    const json = await response.json();

    await route.fulfill({ response, json: { ...json, registration_enabled: registrationEnabled } });
}

async function stubRegistration(page: Page, registrationEnabled: boolean) {
    await page.route(BILLING_CONFIG, (route) => fulfillConfig(route, registrationEnabled));
}

async function openLoginScreen(page: Page) {
    const configServed = page.waitForEvent('requestfinished', (request) => request.url().endsWith('/api/billing/config'));

    await page.goto('/');
    await expect(page.locator('#login-username')).toBeVisible();
    await configServed;
}

test.describe('with registration on', () => {
    test('the login screen links to the register page', async ({ page }) => {
        const login = new LoginPage(page);
        await page.goto('/');

        await expect(login.signUpLink).toBeVisible();
        await expect(login.signUpLink).toHaveAttribute('href', '/register.html');
    });

    test('the sign-up link stays hidden until the server confirms registration is on', async ({ page }) => {
        let configRequested: () => void = () => undefined;
        let releaseConfig: () => void = () => undefined;
        const requested = new Promise<void>((resolve) => {
            configRequested = resolve;
        });
        const released = new Promise<void>((resolve) => {
            releaseConfig = resolve;
        });

        await page.route(BILLING_CONFIG, async(route) => {
            configRequested();
            await released;
            await fulfillConfig(route, true);
        });
        const login = new LoginPage(page);

        await page.goto('/');
        await requested;
        await expect(page.locator('#login-username')).toBeVisible();
        await expect(login.signUpLink).toBeHidden();

        releaseConfig();
        await expect(login.signUpLink).toBeVisible();
    });
});

test.describe('with registration off', () => {
    test('the login screen has no sign-up link', async ({ page }) => {
        await stubRegistration(page, false);
        await openLoginScreen(page);

        await expect(new LoginPage(page).signUpLink).toBeHidden();
    });

    test('the register page says registration is not available instead of showing the form', async ({ page }) => {
        await stubRegistration(page, false);
        const register = new RegisterPage(page);
        await page.goto('/register.html');

        await expect(register.notice).toHaveText('Registration is not available on this instance.');
        await expect(page.getByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/');
        await expect(page.locator('#firstName')).toHaveCount(0);
        await expect(register.submitButton).toHaveCount(0);
    });
});

test.describe('when the config request fails', () => {
    test('the login screen has no sign-up link', async ({ page }) => {
        await page.route(BILLING_CONFIG, (route) => route.abort());
        const configFailed = page.waitForEvent('requestfailed', (request) => request.url().endsWith('/api/billing/config'));

        await page.goto('/');
        await configFailed;
        await expect(page.locator('#login-username')).toBeVisible();
        await expect(new LoginPage(page).signUpLink).toBeHidden();
    });

    test('the register page shows no form', async ({ page }) => {
        await page.route(BILLING_CONFIG, (route) => route.abort());
        const register = new RegisterPage(page);
        await page.goto('/register.html');

        await expect(register.notice).toHaveText('Cannot reach the server. Please try again later.');
        await expect(page.locator('#firstName')).toHaveCount(0);
    });
});
