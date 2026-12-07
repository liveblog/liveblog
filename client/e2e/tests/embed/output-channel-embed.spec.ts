import { test, expect } from '../../fixtures';
import { createDefaultThemeBlog, publishPost, registerDefaultTheme } from '../../api/embed';
import { EmbedPage } from '../../pages/embed.page';

const POST_TEXT = 'Published before the embed opens';

test.describe('Output channel embed', () => {
    test('loads the blog posts for an anonymous visitor', async ({ page, api }) => {
        await registerDefaultTheme(api);
        const blogId = await createDefaultThemeBlog(api, 'Output channel embed');
        await publishPost(api, blogId, POST_TEXT);
        const output = await api.post<{ _id: string }>('/outputs', { name: 'Website', blog: blogId }, { as: 'admin' });
        expect(output.ok, JSON.stringify(output.body)).toBe(true);
        const outputId = output.body._id;

        const embed = new EmbedPage(page);
        const initialPosts = await embed.openOutput(blogId, outputId);

        // The theme renders the first posts on the server, so they show up even
        // when the embed cannot fetch posts itself.
        expect(initialPosts.url()).toContain(`/client_blogs/${blogId}/${outputId}/posts?`);
        expect(initialPosts.status(), 'the output posts request succeeds').toBe(200);
        await expect(embed.post(POST_TEXT)).toBeVisible();
    });
});
