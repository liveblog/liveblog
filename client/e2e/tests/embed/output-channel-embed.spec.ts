import { test, expect } from '../../fixtures';
import {
    LIVE_UPDATE_TIMEOUT,
    createDefaultThemeBlog,
    publishLiveUpdate,
    publishPost,
    registerDefaultTheme,
} from '../../api/embed';
import { EmbedPage } from '../../pages/embed.page';

const FIRST_POST_TEXT = 'Published before the embed opens';
const LIVE_UPDATE_TEXT = 'Published while the embed is open';

test.describe('Output channel embed', () => {
    // A 10-second poll cycle.
    test.slow();

    test('loads the blog posts for an anonymous visitor and picks up new ones', async ({ page, api }) => {
        await registerDefaultTheme(api);
        const blogId = await createDefaultThemeBlog(api, 'Output channel embed');
        await publishPost(api, blogId, FIRST_POST_TEXT);
        const output = await api.post<{ _id: string }>('/outputs', { name: 'Website', blog: blogId }, { as: 'admin' });
        expect(output.ok, JSON.stringify(output.body)).toBe(true);
        const outputId = output.body._id;

        const embed = new EmbedPage(page);
        const initialPosts = await embed.openOutput(blogId, outputId);
        const openedAt = Date.now();

        // The theme renders the first posts on the server, so they show up even
        // when the embed cannot fetch posts itself.
        expect(initialPosts.url()).toContain(`/client_blogs/${blogId}/${outputId}/posts?`);
        expect(initialPosts.status(), 'the output posts request succeeds').toBe(200);
        await expect(embed.post(FIRST_POST_TEXT)).toBeVisible();

        await publishLiveUpdate(api, blogId, LIVE_UPDATE_TEXT, openedAt);

        await expect(embed.post(LIVE_UPDATE_TEXT)).toBeVisible({ timeout: LIVE_UPDATE_TIMEOUT });
        await expect(embed.posts).toHaveCount(2);
    });
});
