import { BrowserContext, Page } from '@playwright/test';
import { test, expect } from '../../fixtures';
import { applyUiMode } from '../../fixtures/ui';
import { ApiClient } from '../../api/client';
import { SeedUser, createUser } from '../../api/seed';
import { LoginPage } from '../../pages/login.page';

// A user nobody has notified yet, so the test controls every notification they get.
const RECEIVER: SeedUser = {
    username: 'notified_nora',
    password: 'notifiednora1',
    email: 'nora@newsroom.test',
    first_name: 'Nora',
    last_name: 'the notified',
    user_type: 'administrator',
};

const REQUESTED_BLOG = 'Election night live';
const SHARED_BLOG = 'Transfer deadline day';

async function createBlog(api: ApiClient, title: string, as: SeedUser | 'admin', members: string[] = []) {
    const response = await api.post<{ _id: string }>(
        '/blogs',
        {
            title,
            blog_preferences: { theme: 'default', language: 'en' },
            members: members.map((user) => ({ user })),
        },
        { as },
    );
    expect(response.ok, JSON.stringify(response.body)).toBe(true);
    return response.body._id;
}

// The contributor asks to join a blog the receiver owns (`liveblog:request`), and the admin
// adds the receiver to a blog of theirs (`liveblog:add`).
async function notifyReceiver(api: ApiClient, receiverId: string): Promise<void> {
    const ownBlog = await createBlog(api, REQUESTED_BLOG, RECEIVER);
    const request = await api.post('/request_membership', { blog: ownBlog }, { as: 'contributor' });
    expect(request.ok, JSON.stringify(request.body)).toBe(true);

    await createBlog(api, SHARED_BLOG, 'admin', [receiverId]);
}

test.describe('notification panel', () => {
    test.skip(({ uiRefresh }) => !uiRefresh, 'the bell and the panel exist in the refreshed UI only');

    let context: BrowserContext;
    let page: Page;
    let receiverId: string;

    const bell = () => page.getByTestId('notification-bell');
    const count = () => page.getByTestId('notification-count');
    const panel = () => page.getByRole('dialog', { name: 'Notifications' });
    const rows = () => panel().getByTestId('notification-row');
    const markAll = () => panel().getByRole('button', { name: 'Mark all as read' });

    const reloadApp = async () => {
        await page.reload();
        await new LoginPage(page).waitForSession();
    };

    test.beforeEach(async ({ browser, api, baseURL }) => {
        receiverId = await createUser(api, RECEIVER);
        context = await browser.newContext();
        await applyUiMode(context, true, baseURL);
        page = await context.newPage();
        await new LoginPage(page).signIn(RECEIVER.username, RECEIVER.password);
    });

    test.afterEach(async () => {
        await context?.close();
    });

    test('shows the empty state and no count when nothing happened yet', async () => {
        await expect(bell()).toHaveAccessibleName('Notifications');
        await expect(count()).toBeHidden();

        await bell().click();
        await expect(panel()).toBeVisible();
        await expect(panel().getByText('All good so far.')).toBeVisible();
        await expect(panel().getByText('Activity on your blogs will show up here.')).toBeVisible();
        await expect(markAll()).toBeHidden();
    });

    test('counts unread notifications, opens and closes, and keeps them unread until clicked', async ({ api }) => {
        await notifyReceiver(api, receiverId);
        await reloadApp();

        await expect(count()).toHaveText('2');
        await expect(bell()).toHaveAccessibleName('Notifications, 2 unread');

        await bell().click();
        await expect(panel()).toBeVisible();
        await expect(rows()).toHaveCount(2);
        await expect(panel().getByText('requested access to')).toBeVisible();
        await expect(panel().getByRole('link', { name: 'Review request' })).toBeVisible();
        await expect(panel().getByText('added you as a member of')).toBeVisible();

        await panel().getByRole('button', { name: 'Close notifications' }).click();
        await expect(panel()).toBeHidden();
        await expect(bell()).toBeFocused();

        await bell().click();
        await page.keyboard.press('Escape');
        await expect(panel()).toBeHidden();
        await expect(bell()).toBeFocused();

        await bell().click();
        await page.mouse.click(100, 400);
        await expect(panel()).toBeHidden();

        // Opening the panel does not mark anything read by itself.
        await reloadApp();
        await expect(count()).toHaveText('2');

        await bell().click();
        const row = rows().filter({ hasText: SHARED_BLOG });
        const saved = page.waitForResponse((response) => (
            response.url().includes('/activity/') && response.request().method() === 'PATCH'
        ));
        await row.getByRole('link', { name: SHARED_BLOG }).click();
        expect((await saved).ok()).toBe(true);

        await expect(page).toHaveURL(/#\/liveblog\/edit\/[a-f0-9]{24}\?panel=editor/);
        await expect(panel()).toBeHidden();
        await expect(count()).toHaveText('1');

        await reloadApp();
        await expect(count()).toHaveText('1');
        await bell().click();
        await expect(rows().filter({ hasText: SHARED_BLOG })).toHaveAttribute('data-unread', 'false');
        await expect(rows().filter({ hasText: REQUESTED_BLOG })).toHaveAttribute('data-unread', 'true');
    });

    test('marks everything read', async ({ api }) => {
        await notifyReceiver(api, receiverId);
        await reloadApp();

        await bell().click();
        await expect(rows()).toHaveCount(2);

        // One save per notification; both must land before the reload below.
        const saved = new Set<string>();
        const saves = page.waitForResponse((response) => {
            if (response.url().includes('/activity/') && response.request().method() === 'PATCH' && response.ok()) {
                saved.add(response.url());
            }
            return saved.size === 2;
        });
        await markAll().click();
        await saves;

        await expect(count()).toBeHidden();
        await expect(markAll()).toBeHidden();
        await expect(rows().and(page.locator('[data-unread="true"]'))).toHaveCount(0);

        await reloadApp();
        await expect(count()).toBeHidden();
        await expect(bell()).toHaveAccessibleName('Notifications');
    });

    test('loads more as the list scrolls, counts every unread one and marks them all read', async ({ api }) => {
        const seeded = 13;

        for (let i = 1; i <= seeded; i++) {
            await createBlog(api, `Matchday ${i}`, 'admin', [receiverId]);
        }
        // Short enough that the first page fills the list and the next one waits for a scroll.
        await page.setViewportSize({ width: 1280, height: 360 });
        await reloadApp();

        await expect(count()).toHaveText(String(seeded));
        await expect(bell()).toHaveAccessibleName(`Notifications, ${seeded} unread`);

        await bell().click();
        await expect(rows()).toHaveCount(10);

        await panel().getByTestId('notification-scroll').evaluate((list) => {
            list.scrollTop = list.scrollHeight;
        });
        await expect(rows()).toHaveCount(seeded);
        await expect(panel().getByText('Matchday 1', { exact: true })).toBeVisible();
        await expect(panel().getByTestId('notification-loading-more')).toHaveCount(0);

        let saved = 0;
        const saves = page.waitForResponse((response) => {
            if (response.url().includes('/activity/') && response.request().method() === 'PATCH' && response.ok()) {
                saved += 1;
            }
            return saved === seeded;
        });
        await markAll().click();
        await saves;
        await expect(count()).toBeHidden();

        await reloadApp();
        await expect(count()).toBeHidden();
        await expect(bell()).toHaveAccessibleName('Notifications');
    });

    test('the avatar opens the account menu, and it signs out', async () => {
        const menu = page.getByRole('group', { name: 'Account menu' });
        const avatar = page.locator('button.current-user');

        await avatar.click();
        await expect(menu).toBeVisible();
        await expect(menu.getByRole('link', { name: 'Profile' })).toHaveAttribute('href', '#/profile/');
        await expect(menu.getByTestId('account-username')).toHaveText(RECEIVER.username);

        await page.keyboard.press('Escape');
        await expect(menu).toBeHidden();
        await expect(avatar).toBeFocused();

        // Opening one closes the other.
        await avatar.click();
        await bell().click();
        await expect(menu).toBeHidden();
        await expect(panel()).toBeVisible();

        await avatar.click();
        await expect(panel()).toBeHidden();
        await menu.getByRole('button', { name: 'Sign out' }).click();
        await expect(new LoginPage(page).loginButton).toBeVisible();
    });
});
