import { test, expect } from '../../fixtures';
import { ApiClient } from '../../api/client';
import {
    LIVE_UPDATE_TIMEOUT,
    createDefaultThemeBlog,
    nextSecondAfter,
    publishLiveUpdate,
    publishPost,
    registerDefaultTheme,
} from '../../api/embed';
import { EmbedPage } from '../../pages/embed.page';

// The theme's `postsPerPage` default.
const POSTS_PER_PAGE = 10;

const LIVE_UPDATE_TEXT = 'Live update after the sort';
const NEXT_LIVE_UPDATE_TEXT = 'Next live update';

// Post ids come back oldest first. `distinctSeconds` gives every post its own
// second, for tests that compare the seeded posts by date.
async function createBlogWithPosts(
    api: ApiClient,
    count: number,
    { distinctSeconds = false } = {},
): Promise<{ blogId: string; postIds: string[] }> {
    await registerDefaultTheme(api);
    const blogId = await createDefaultThemeBlog(api, 'Embed live updates');
    const postIds: string[] = [];
    for (let i = 1; i <= count; i++) {
        if (distinctSeconds && i > 1) {
            await nextSecondAfter(Date.now());
        }
        postIds.push(await publishPost(api, blogId, `Seeded post ${i}`));
    }
    return { blogId, postIds };
}

// What reordering in the editor does: `order` becomes one more than the top post's.
async function movePostToTop(api: ApiClient, postId: string, topPostId: string): Promise<void> {
    const top = await api.get<{ order: number }>(`/posts/${topPostId}`, { as: 'admin' });
    const post = await api.get<{ _etag: string }>(`/posts/${postId}`, { as: 'admin' });
    const response = await api.patch(
        `/posts/${postId}`,
        { order: top.body.order + 1 },
        { as: 'admin', ifMatch: post.body._etag },
    );
    expect(response.ok, JSON.stringify(response.body)).toBe(true);
}

test.describe('Default theme embed: live updates', () => {
    // Seeding posts over the API plus a 10-second poll cycle.
    test.slow();

    test('adds a new post at the bottom when sorted oldest first', async ({ page, api }) => {
        const { blogId } = await createBlogWithPosts(api, 3);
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
        const { blogId } = await createBlogWithPosts(api, 3);
        const embed = new EmbedPage(page);
        await embed.open(blogId, 'default');
        const openedAt = Date.now();
        await embed.sortBy('Newest first');

        const newPostId = await publishLiveUpdate(api, blogId, LIVE_UPDATE_TEXT, openedAt);

        await expect(embed.post(LIVE_UPDATE_TEXT)).toBeVisible({ timeout: LIVE_UPDATE_TIMEOUT });
        await expect(embed.posts).toHaveCount(4);
        await expect(embed.posts.first(), 'the new post is the first one').toHaveAttribute('data-post-id', newPostId);
    });

    test('adds a new post at the top in editorial order', async ({ page, api }) => {
        const { blogId, postIds } = await createBlogWithPosts(api, 3, { distinctSeconds: true });
        const [oldest, , newest] = postIds;
        // Editorial follows the editor's manual order, which newest first ignores.
        await movePostToTop(api, oldest, newest);
        const embed = new EmbedPage(page);
        // Editorial is the theme's default order.
        await embed.open(blogId, 'default');
        const openedAt = Date.now();
        await expect(embed.posts.first(), 'the reordered post is the first one').toHaveAttribute('data-post-id', oldest);

        const newPostId = await publishLiveUpdate(api, blogId, LIVE_UPDATE_TEXT, openedAt);
        const publishedAt = Date.now();

        await expect(embed.post(LIVE_UPDATE_TEXT)).toBeVisible({ timeout: LIVE_UPDATE_TIMEOUT });
        await expect(embed.posts.first(), 'the new post is the first one').toHaveAttribute('data-post-id', newPostId);
        await expect(embed.posts.nth(1)).toHaveAttribute('data-post-id', oldest);

        await embed.sortBy('Newest first');
        await expect(embed.posts.nth(1)).toHaveAttribute('data-post-id', newest);
        await expect(embed.posts.last()).toHaveAttribute('data-post-id', oldest);
        await embed.sortBy('Editorial');
        await expect(embed.posts).toHaveCount(4);
        await expect(embed.posts.first()).toHaveAttribute('data-post-id', newPostId);
        await expect(embed.posts.nth(1)).toHaveAttribute('data-post-id', oldest);

        const nextPostId = await publishLiveUpdate(api, blogId, NEXT_LIVE_UPDATE_TEXT, publishedAt);

        await expect(embed.post(NEXT_LIVE_UPDATE_TEXT)).toBeVisible({ timeout: LIVE_UPDATE_TIMEOUT });
        await expect(embed.posts.first(), 'the next post is the first one').toHaveAttribute('data-post-id', nextPostId);
    });

    test('leaves a new post to "Load more" when sorted oldest first with pages left', async ({ page, api }) => {
        const { blogId } = await createBlogWithPosts(api, POSTS_PER_PAGE + 1);
        const embed = new EmbedPage(page);
        await embed.open(blogId, 'default');
        const openedAt = Date.now();

        // Load every post first, so the sort itself has to bring "Load more" back.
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
