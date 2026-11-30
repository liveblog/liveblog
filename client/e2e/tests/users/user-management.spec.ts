// The `user_management` plan feature: plans that do not allow it (Airtime
// station accounts) get no User management section and cannot create users.
//
// The plan is switched on the admin's tenant in Mongo before login, since the
// client reads it once per session. Needs MONGO_URI pointing at the server's
// database (see api/tenants-db.ts).
//
// The prepopulate test profile cannot store instance settings (only support
// users may), so the two plans are posted as the support persona. Their
// limits stay empty, as with no settings at all, so other specs that run on a
// server worker with these settings cached see the same plans as before.
import { Page } from '@playwright/test';
import { test, expect } from '../../fixtures';
import { LoginPage } from '../../pages/login.page';
import { ApiClient, PERSONAS } from '../../api/client';
import { closeTenantsDb, findTenantByUser, setSubscriptionLevel } from '../../api/tenants-db';

const USERS_LINK = '#main-menu a[href="#/users/"]';
const BLOGS_LINK = '#main-menu a[href="#/liveblog"]';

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

async function signInOnPlan(page: Page, api: ApiClient, level: string): Promise<void> {
    await seedPlans(api);
    const tenant = await findTenantByUser(PERSONAS.admin.username);

    await setSubscriptionLevel(tenant._id, level);
    await new LoginPage(page).signIn(PERSONAS.admin.username, PERSONAS.admin.password);
    await page.locator('[ng-click="toggleMenu()"]').click();
    await expect(page.locator(BLOGS_LINK)).toBeVisible();
}

test('a solo account sees User management', async ({ page, api }) => {
    await signInOnPlan(page, api, 'solo');

    await expect(page.locator(USERS_LINK)).toBeVisible();
});

test('an Airtime account has no User management', async ({ page, api }) => {
    await signInOnPlan(page, api, 'airtime-onair');

    await expect(page.locator(USERS_LINK)).toHaveCount(0);

    await page.goto('/#/users/');
    await expect(page).toHaveURL(/#\/liveblog/);

    const response = await api.post(
        '/liveblog_users',
        { username: 'colleague', email: 'colleague@example.com' },
        { as: 'admin' },
    );

    expect(response.status).toBe(403);
});
