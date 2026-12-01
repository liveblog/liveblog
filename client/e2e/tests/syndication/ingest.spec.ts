import { test, expect } from '../../fixtures';
import { BlogPage } from '../../pages/blog.page';
import { createTextPost, postsWithText, seedLoopbackSyndication, uniqueText } from '../../api/syndication';

// Blog index 3 = 'title: end to end One' — has 1 pre-seeded syndication_in entry

test('lists available syndications in the ingest panel', async ({ authenticatedPage }) => {
    const blog = new BlogPage(authenticatedPage);

    await blog.open(3);
    await blog.openIngestPanel();

    await expect(blog.syndicatedBlogItems()).toHaveCount(1);
});

test('attaches a producer blog from the ingest panel and receives its new posts', async ({ authenticatedPage, api }) => {
    const syndication = await seedLoopbackSyndication(api);
    const blog = new BlogPage(authenticatedPage);

    await blog.openById(syndication.consumerBlogId);
    await blog.openIngestPanel();
    const status = await blog.attachSyndicatedBlog(
        syndication.producerName,
        syndication.producerBlogTitle,
        { autoPublish: true },
    );
    expect(status).toBe(201);

    await expect(blog.syndicatedBlogItems()).toHaveCount(1);
    await expect(blog.syndicatedBlogItems()).toContainText(syndication.producerBlogTitle);
    await expect(blog.syndicatedBlogItems().locator('.state-published')).toHaveText('ON');

    const text = uniqueText('Post for the attached blog');
    await createTextPost(api, syndication.producerBlogId, text);

    // The open timeline does not reliably show a syndicated post live, so
    // wait for delivery and then reload.
    await expect.poll(
        async () => (await postsWithText(api, syndication.consumerBlogId, text)).length,
        { timeout: 20_000 },
    ).toBe(1);
    await authenticatedPage.reload();
    await expect(blog.timelinePosts().filter({ hasText: text })).toHaveCount(1);
});
