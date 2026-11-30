// The `user_management` plan feature. The plan is switched on the admin's
// tenant in Mongo before login (needs MONGO_URI, see api/tenants-db.ts). The
// test profile stores no instance settings, so the plans are posted here.
import { Page } from '@playwright/test';
import { test, expect } from '../../fixtures';
import { LoginPage } from '../../pages/login.page';
import { ApiClient, PERSONAS } from '../../api/client';
import { closeTenantsDb, findTenantByUser, setSubscriptionLevel } from '../../api/tenants-db';

const USERS_LINK = '#main-menu a[href="#/users/"]';
const BLOGS_LINK = '#main-menu a[href="#/liveblog"]';
const UNAVAILABLE = '[data-testid="user-management-unavailable"]';
const USER_LIST = 'section.main-section.users';
const CREATE_USER = '.subnav .sd-create-btn';

test.afterAll(closeTenantsDb);

async function seedPlans(api: ApiClient): Promise<void> {
    const response = await api.post('/instance_settings', {
        settings: {
            solo: { features: { user_management: true }, limits: {} },
            'airtime-onair': { features: { user_management: false }, limits: {} },
        },
    }, { as: 'support' });

    expect(response.status).toBe(201);
}

async function openUserManagement(page: Page, api: ApiClient, level: string): Promise<void> {
    await seedPlans(api);
    const tenant = await findTenantByUser(PERSONAS.admin.username);

    await setSubscriptionLevel(tenant._id, level);
    await new LoginPage(page).signIn(PERSONAS.admin.username, PERSONAS.admin.password);
    // Core closes the menu on a route change, so wait for the post-login one.
    await expect(page).toHaveURL(/#\/liveblog/);
    await page.locator('[ng-click="toggleMenu()"]').click();
    await expect(page.locator(BLOGS_LINK)).toBeVisible();
    // The entry stays on every plan; the page itself tells what is missing.
    await expect(page.locator(USERS_LINK)).toBeVisible();
    await page.goto('/#/users/');
}

test('a solo account sees the user list', async ({ page, api }) => {
    await openUserManagement(page, api, 'solo');

    await expect(page.locator(USER_LIST)).toBeVisible();
    await expect(page.locator(CREATE_USER)).toBeVisible();
    await expect(page.locator(UNAVAILABLE)).toHaveCount(0);
});

test('an Airtime account is told user management is not on its plan', async ({ page, api }) => {
    await openUserManagement(page, api, 'airtime-onair');

    const expectUnavailable = async() => {
        await expect(page.locator(UNAVAILABLE)).toContainText('User management is not available on your plan.');
        await expect(page.locator(USER_LIST)).toBeHidden();
        await expect(page.locator(CREATE_USER)).toHaveCount(0);
    };

    await expectUnavailable();
    // Also when the page loads straight on the list.
    await page.reload();
    await expectUnavailable();

    const response = await api.post(
        '/liveblog_users',
        { username: 'colleague', email: 'colleague@example.com' },
        { as: 'admin' },
    );

    expect(response.status).toBe(403);
});
