import { test, expect } from '../../fixtures/billing';
import { registerE2EUser } from '../../api/billing';
import { getTenant, setGoPrep, setGoPrepEditsUsed } from '../../api/tenants-db';
import { BillingBannerPage } from '../../pages/billing-banner.page';
import { BlogPage } from '../../pages/blog.page';
import { CoverageConfirmPage } from '../../pages/coverage-confirm.page';
import { EditorPage } from '../../pages/editor.page';
import { LoginPage } from '../../pages/login.page';
import { TimelinePage } from '../../pages/timeline.page';

// Before a first Go purchase's days start, the tenant may publish one welcome
// post and edit it 5 times; publishing a second post or a sixth edit starts
// the days, after a confirm.

const GO_DAYS = 3;
const DAY_MS = 86_400_000;

test.describe('LiveBlog Go before coverage starts', () => {
    test('publishing a second post asks before starting the coverage', async ({ page, api, catalog, shot }) => {
        const user = await registerE2EUser(api, 'go-prep');
        await setGoPrep(user.tenantId, { priceId: catalog.go.priceId, paidDays: GO_DAYS });
        const created = await api.post<{ _id: string }>('/blogs', { title: `Go prep ${Date.now()}` }, { as: user });
        expect(created.status).toBe(201);

        await new LoginPage(page).signIn(user.username, user.password);
        const blog = new BlogPage(page);
        await blog.openById(created.body._id);
        await blog.openEditorPanel();

        const editor = new EditorPage(page);
        const timeline = new TimelinePage(page);
        await editor.typeText('Welcome post');
        await editor.publish();
        await expect(timeline.posts()).toHaveCount(1);
        expect(await getTenant(user.tenantId)).toMatchObject({ go_prep_published_posts: 1, plan_started_at: null });

        // In the editor the notice sits in the timeline header, never over the editor.
        const banner = new BillingBannerPage(page);
        await expect(banner.notice).toContainText('Coverage not started');
        await expect(banner.noticeStartCoverageButton).toBeVisible();
        await expect(banner.banner).toHaveCount(0);

        await editor.typeText('Second post');
        await editor.publishButton().click();
        const confirm = new CoverageConfirmPage(page);
        await expect(confirm.dialog).toBeVisible();
        await expect(confirm.dialog).toContainText('Publishing a second post starts your coverage.');
        await expect(confirm.dialog).toContainText(`Your ${GO_DAYS} days of coverage will end on`);
        await shot('second post asks to start coverage');

        await confirm.notNowButton.click();
        await expect(confirm.dialog).toBeHidden();
        await expect(page.locator('.notification-holder')).toContainText('Not saved. Your coverage has not started.');
        await expect(timeline.posts()).toHaveCount(1);
        await expect(editor.textBlock()).toContainText('Second post');
        expect(await getTenant(user.tenantId)).toMatchObject({ go_prep_published_posts: 1, plan_started_at: null });

        await editor.publishButton().click();
        await expect(confirm.dialog).toBeVisible();
        const startedFrom = Date.now();
        await confirm.startButton.click();
        await page.locator('.notification-holder .alert:has-text("Post saved")').waitFor();
        await expect(timeline.posts()).toHaveCount(2);
        await shot('second post published, coverage started');

        const tenant = await getTenant(user.tenantId);
        expect(tenant.plan_started_at).toBeInstanceOf(Date);
        const expires = (tenant.plan_expires_at as Date).getTime();
        expect(expires).toBeGreaterThanOrEqual(startedFrom + GO_DAYS * DAY_MS - 60_000);
        expect(expires).toBeLessThanOrEqual(Date.now() + GO_DAYS * DAY_MS + 60_000);
        await expect(banner.notice).toHaveCount(0);
    });

    test('the sixth edit of the welcome post asks before starting the coverage', async ({ page, api, catalog, shot }) => {
        const user = await registerE2EUser(api, 'go-prep-edits');
        await setGoPrep(user.tenantId, { priceId: catalog.go.priceId, paidDays: GO_DAYS });
        const created = await api.post<{ _id: string }>('/blogs', { title: `Go prep edits ${Date.now()}` }, { as: user });
        expect(created.status).toBe(201);

        await new LoginPage(page).signIn(user.username, user.password);
        const blog = new BlogPage(page);
        await blog.openById(created.body._id);
        await blog.openEditorPanel();

        const editor = new EditorPage(page);
        const timeline = new TimelinePage(page);
        const notifications = page.locator('.notification-holder');
        await editor.typeText('Welcome post');
        await editor.publish();
        await expect(timeline.posts()).toHaveCount(1);

        // Four edits used: the next one is the last free edit.
        await setGoPrepEditsUsed(user.tenantId, 4);
        await timeline.editPost(0);
        await editor.typeText(' edit five');
        await editor.publish();
        await expect(notifications).toContainText('This was the last free edit of your welcome post.');
        await expect(timeline.postText(0)).toContainText('edit five');
        await shot('last free edit notice');
        expect(await getTenant(user.tenantId)).toMatchObject({ go_prep_edits: 5, plan_started_at: null });

        // Out of the window that makes one save's requests count once.
        await setGoPrepEditsUsed(user.tenantId, 5);
        await timeline.editPost(0);
        await editor.typeText(' edit six');
        await editor.publishButton().click();
        const confirm = new CoverageConfirmPage(page);
        await expect(confirm.dialog).toBeVisible();
        await expect(confirm.dialog).toContainText('This update starts your coverage: the welcome post has used its 5 free edits.');
        await expect(confirm.dialog).toContainText(`Your ${GO_DAYS} days of coverage will end on`);
        await shot('sixth edit asks to start coverage');

        await confirm.notNowButton.click();
        await expect(confirm.dialog).toBeHidden();
        await expect(notifications).toContainText('Not saved. Your coverage has not started.');
        await expect(timeline.postText(0)).not.toContainText('edit six');
        expect(await getTenant(user.tenantId)).toMatchObject({ go_prep_edits: 5, plan_started_at: null });

        await editor.publishButton().click();
        await expect(confirm.dialog).toBeVisible();
        const startedFrom = Date.now();
        await confirm.startButton.click();
        await page.locator('.notification-holder .alert:has-text("Post saved")').waitFor();
        await expect(timeline.postText(0)).toContainText('edit six');
        await expect(timeline.posts()).toHaveCount(1);

        const tenant = await getTenant(user.tenantId);
        expect(tenant.plan_started_at).toBeInstanceOf(Date);
        const expires = (tenant.plan_expires_at as Date).getTime();
        expect(expires).toBeGreaterThanOrEqual(startedFrom + GO_DAYS * DAY_MS - 60_000);
        expect(expires).toBeLessThanOrEqual(Date.now() + GO_DAYS * DAY_MS + 60_000);
        await expect(new BillingBannerPage(page).notice).toHaveCount(0);
    });
});
