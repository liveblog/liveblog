import path from 'path';
import { test, expect } from '../../fixtures';
import { BlogsListPage } from '../../pages/blogs-list.page';
import { BlogPage } from '../../pages/blog.page';
import { BlogSettingsPage } from '../../pages/blog-settings.page';

const ACTIVE_COUNT = 4;
const ARCHIVED_COUNT = 1;
const TEST_IMAGE = path.resolve(__dirname, '../../../../server/features/steps/fixtures/bike.jpg');

test('uploads a blog image', async ({ authenticatedPage }) => {
    const list = new BlogsListPage(authenticatedPage);
    const settings = new BlogSettingsPage(authenticatedPage);

    await list.open();
    await list.openBlogSettings(1); // blog without a pre-existing image
    await settings.uploadBlogImage(TEST_IMAGE);
    await settings.saveAndClose();

    await settings.reopenSettings();
    await expect(settings.blogImage()).toBeVisible();
});

test('removes a blog image', async ({ authenticatedPage }) => {
    const list = new BlogsListPage(authenticatedPage);
    const settings = new BlogSettingsPage(authenticatedPage);

    await list.open();
    await list.openBlogSettings(0); // 'title: end to end image' has a seeded picture_url
    await settings.removeBlogImage();
    await settings.saveAndClose();

    await settings.reopenSettings();
    await expect(settings.blogImage()).not.toBeVisible();
});

test('modifies blog title', async ({ authenticatedPage }) => {
    const list = new BlogsListPage(authenticatedPage);
    const settings = new BlogSettingsPage(authenticatedPage);

    await list.open();
    await list.openBlogSettings(0);
    await settings.updateTitle('updated title');
    await settings.saveAndClose();

    await authenticatedPage.goto('/#/liveblog');
    await expect(list.blogTitles().first()).toHaveText('updated title');
});

test('modifies blog description', async ({ authenticatedPage }) => {
    const list = new BlogsListPage(authenticatedPage);
    const settings = new BlogSettingsPage(authenticatedPage);

    await list.open();
    await list.openBlogSettings(0);
    await settings.updateDescription('Test description');
    await settings.saveAndClose();

    await list.open();
    await list.openBlogSettings(0);
    expect(await settings.getDescription()).toBe('Test description');
});

test('adds a team member', async ({ authenticatedPage }) => {
    const list = new BlogsListPage(authenticatedPage);
    const settings = new BlogSettingsPage(authenticatedPage);

    await list.open();
    await list.openBlogSettings(0);
    await settings.openTeamTab();
    await settings.editTeam();
    await settings.searchAndAddMember('g');
    await settings.doneTeamEdit();
    await settings.saveAndClose();

    await settings.reopenSettings();
    await settings.openTeamTab();
    await expect(settings.teamMembers()).toHaveCount(1);
});

test('shows original creator name and username', async ({ authenticatedPage }) => {
    const list = new BlogsListPage(authenticatedPage);
    const settings = new BlogSettingsPage(authenticatedPage);

    await list.open();
    await list.openBlogSettings(0);
    await settings.openTeamTab();

    await expect(settings.ownerDisplayName()).toHaveText('Victor the Editor');
    await expect(settings.ownerUsername()).toHaveText('editor');
});

test('archives a blog', async ({ authenticatedPage }) => {
    const list = new BlogsListPage(authenticatedPage);
    const settings = new BlogSettingsPage(authenticatedPage);

    await list.open();
    await list.openBlogSettings(0);
    await settings.toggleStatus();
    await settings.saveAndClose();

    await authenticatedPage.goto('/#/liveblog');
    await list.selectState('archived');
    await expect(list.blogItems).toHaveCount(ARCHIVED_COUNT + 1);
});

test('activates an archived blog', async ({ authenticatedPage }) => {
    const list = new BlogsListPage(authenticatedPage);
    const settings = new BlogSettingsPage(authenticatedPage);

    await list.open();
    await list.selectState('archived');
    await list.openBlogSettings(0);
    await settings.toggleStatus();
    await settings.saveAndClose();

    await authenticatedPage.goto('/#/liveblog');
    await list.selectState('active');
    await expect(list.blogItems).toHaveCount(ACTIVE_COUNT + 1);
});

test('removes a blog', async ({ authenticatedPage }) => {
    const list = new BlogsListPage(authenticatedPage);
    const settings = new BlogSettingsPage(authenticatedPage);

    await list.open();
    await expect(list.blogItems).toHaveCount(ACTIVE_COUNT);

    await list.openBlogSettings(0);
    await settings.removeBlog();

    await authenticatedPage.goto('/#/liveblog');
    await expect(list.blogItems).toHaveCount(ACTIVE_COUNT - 1);
});

test('can do CRUD operations on output channels', async ({ authenticatedPage }) => {
    const list = new BlogsListPage(authenticatedPage);
    const settings = new BlogSettingsPage(authenticatedPage);

    await list.open();
    await list.openBlogSettings(0);
    await settings.openOutputsTab();

    await expect(settings.outputItems).toHaveCount(0);

    await settings.createOutput('Test Output');
    await expect(settings.outputItems).toHaveCount(1);

    await settings.deleteFirstOutput();
    await expect(settings.outputItems).toHaveCount(0);
});

// One of the two dates is always on the other side of a clock change from today.
for (const startDate of ['2030-01-15T09:00:00+00:00', '2030-07-15T09:00:00+00:00']) {
    test(`saving other settings keeps the coverage start of ${startDate}`, async ({ authenticatedPage, api }) => {
        const settings = new BlogSettingsPage(authenticatedPage);
        const created = await api.post<{ _id: string }>('/blogs', { title: 'Later', start_date: startDate }, { as: 'admin' });
        expect(created.status).toBe(201);

        await new BlogPage(authenticatedPage).openById(created.body._id);
        await settings.reopenSettings();
        await settings.updateTitle('Later, renamed');
        await settings.saveAndClose();

        const saved = await api.get<{ title: string; start_date: string }>(`/blogs/${created.body._id}`, { as: 'admin' });
        expect(saved.body.title).toBe('Later, renamed');
        expect(new Date(saved.body.start_date).getTime()).toBe(new Date(startDate).getTime());
    });
}
