import path from 'path';
import { readFileSync } from 'fs';
import { test, expect } from '../../fixtures';
import { ApiClient } from '../../api/client';
import { EmbedPage } from '../../pages/embed.page';

const DEFAULT_THEME_JSON = path.resolve(__dirname, '../../../../server/liveblog/themes/themes_assets/default/theme.json');

// The theme's `postsPerPage` default.
const POSTS_PER_PAGE = 10;

// The embed polls for new posts every 10 seconds.
const LIVE_UPDATE_TIMEOUT = 25_000;

const LIVE_UPDATE_TEXT = 'Live update after the sort';
const NEXT_LIVE_UPDATE_TEXT = 'Next live update';

// The `test` prepopulate profile registers only forest, angular and classic.
// Over REST the theme is stored under the admin's tenant instead of as a
// system theme, which is enough for the embed: a bundled theme's templates
// and assets are read from disk by name.
async function registerDefaultTheme(api: ApiClient): Promise<void> {
    // `contributors` is not part of the themes schema.
    const { contributors: _contributors, ...theme } = JSON.parse(readFileSync(DEFAULT_THEME_JSON, 'utf8'));
    const response = await api.post('/themes', theme, { as: 'admin' });
    expect(response.ok, JSON.stringify(response.body)).toBe(true);
}

async function createBlog(api: ApiClient): Promise<string> {
    const response = await api.post<{ _id: string }>(
        '/blogs',
        { title: 'Embed live updates', blog_preferences: { theme: 'default', language: 'en' } },
        { as: 'admin' },
    );
    expect(response.ok, JSON.stringify(response.body)).toBe(true);
    return response.body._id;
}

async function publishPost(api: ApiClient, blogId: string, text: string): Promise<string> {
    const item = await api.post<{ _id: string }>('/items', { text, blog: blogId, item_type: 'text' }, { as: 'admin' });
    expect(item.ok, JSON.stringify(item.body)).toBe(true);

    const post = await api.post<{ _id: string }>('/posts', {
        blog: blogId,
        post_status: 'open',
        groups: [
            { id: 'root', refs: [{ idRef: 'main' }], role: 'grpRole:NEP' },
            { id: 'main', refs: [{ residRef: item.body._id }], role: 'grpRole:Main' },
        ],
    }, { as: 'admin' });
    expect(post.ok, JSON.stringify(post.body)).toBe(true);
    return post.body._id;
}

// Posts are stamped to the whole second, and the embed polls for posts stamped
// strictly after a watermark: the moment the page loaded, then the newest post
// it has seen. A post published within the watermark's second is never fetched,
// so wait for the next second after `since` (taken no earlier than the watermark).
async function publishLiveUpdate(api: ApiClient, blogId: string, text: string, since: number): Promise<string> {
    const nextSecond = (Math.floor(since / 1000) + 1) * 1000;
    await expect.poll(() => Date.now(), { intervals: [50], timeout: 2_000 }).toBeGreaterThanOrEqual(nextSecond);
    return publishPost(api, blogId, text);
}

async function createBlogWithPosts(api: ApiClient, count: number): Promise<string> {
    await registerDefaultTheme(api);
    const blogId = await createBlog(api);
    for (let i = 1; i <= count; i++) {
        await publishPost(api, blogId, `Seeded post ${i}`);
    }
    return blogId;
}

test.describe('Default theme embed: live updates', () => {
    // Seeding posts over the API plus a 10-second poll cycle.
    test.slow();

    test('adds a new post at the bottom when sorted oldest first', async ({ page, api }) => {
        const blogId = await createBlogWithPosts(api, 3);
        const embed = new EmbedPage(page);
        await embed.open(blogId, 'default');
        const openedAt = Date.now();
        await embed.sortBy('Oldest first');

        const newPostId = await publishLiveUpdate(api, blogId, LIVE_UPDATE_TEXT, openedAt);

        await expect(embed.post(LIVE_UPDATE_TEXT)).toBeVisible({ timeout: LIVE_UPDATE_TIMEOUT });
        await expect(embed.posts).toHaveCount(4);
        await expect(embed.posts.last(), 'the new post is the last one').toHaveAttribute('data-post-id', newPostId);
    });

    test('adds a new post at the top when sorted newest first', async ({ page, api }) => {
        const blogId = await createBlogWithPosts(api, 3);
        const embed = new EmbedPage(page);
        await embed.open(blogId, 'default');
        const openedAt = Date.now();
        await embed.sortBy('Newest first');

        const newPostId = await publishLiveUpdate(api, blogId, LIVE_UPDATE_TEXT, openedAt);

        await expect(embed.post(LIVE_UPDATE_TEXT)).toBeVisible({ timeout: LIVE_UPDATE_TIMEOUT });
        await expect(embed.posts).toHaveCount(4);
        await expect(embed.posts.first(), 'the new post is the first one').toHaveAttribute('data-post-id', newPostId);
    });

    test('leaves a new post to "Load more" when sorted oldest first with pages left', async ({ page, api }) => {
        const blogId = await createBlogWithPosts(api, POSTS_PER_PAGE + 1);
        const embed = new EmbedPage(page);
        await embed.open(blogId, 'default');
        const openedAt = Date.now();

        // Every post on the page before the sort, so the sort itself has to
        // bring "Load more" back for the post it leaves on the second page.
        await embed.loadMore.click();
        await expect(embed.posts).toHaveCount(POSTS_PER_PAGE + 1);
        await embed.sortBy('Oldest first');
        await expect(embed.posts).toHaveCount(POSTS_PER_PAGE);
        await expect(embed.loadMore).toBeVisible();

        const polled = embed.waitForLiveUpdate(LIVE_UPDATE_TEXT, LIVE_UPDATE_TIMEOUT);
        const newPostId = await publishLiveUpdate(api, blogId, LIVE_UPDATE_TEXT, openedAt);
        const publishedAt = Date.now();
        await polled;

        await expect(embed.post(LIVE_UPDATE_TEXT), 'the new post waits for "Load more"').toHaveCount(0);

        await embed.loadMore.click();

        await expect(embed.posts).toHaveCount(POSTS_PER_PAGE + 2);
        await expect(embed.posts.last(), 'the new post is the last one').toHaveAttribute('data-post-id', newPostId);
        await expect(embed.loadMore).toBeHidden();

        // Now that every page is loaded, the next live update goes straight to the end.
        const nextPostId = await publishLiveUpdate(api, blogId, NEXT_LIVE_UPDATE_TEXT, publishedAt);

        await expect(embed.post(NEXT_LIVE_UPDATE_TEXT)).toBeVisible({ timeout: LIVE_UPDATE_TIMEOUT });
        await expect(embed.posts.last(), 'the next post is the last one').toHaveAttribute('data-post-id', nextPostId);
        await expect(embed.loadMore).toBeHidden();
    });
});
