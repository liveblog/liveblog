import { Page } from '@playwright/test';
import { test, expect } from '../../fixtures';
import { ApiClient } from '../../api/client';
import { BlogPage } from '../../pages/blog.page';
import {
    DELIVERY,
    attachProducerBlog,
    createTextPost,
    postsWithText,
    seedLoopbackSyndication,
    uniqueText,
} from '../../api/syndication';

test('shows a syndicated post on the open timeline without a reload', async ({ authenticatedPage, api }) => {
    const syndication = await seedLoopbackSyndication(api);
    await attachProducerBlog(api, syndication, { autoPublish: true });
    const blog = new BlogPage(authenticatedPage);
    await blog.openById(syndication.consumerBlogId);
    await expect(blog.timelinePosts()).toHaveCount(0);

    const text = uniqueText('Live syndicated post');
    await createTextPost(api, syndication.producerBlogId, text);

    await expect(blog.timelinePosts().filter({ hasText: text })).toHaveCount(1, DELIVERY);
    await expect(blog.ingestUnreadCount()).toHaveCount(0);
});

test.describe('with autopublish off', () => {
    async function deliverHeldPost({ authenticatedPage, api }: { authenticatedPage: Page; api: ApiClient }) {
        const syndication = await seedLoopbackSyndication(api);
        await attachProducerBlog(api, syndication, { autoPublish: false });
        const blog = new BlogPage(authenticatedPage);
        await blog.openById(syndication.consumerBlogId);

        const text = uniqueText('Syndicated post for review');
        await createTextPost(api, syndication.producerBlogId, text);
        await expect.poll(
            async () => (await postsWithText(api, syndication.consumerBlogId, text)).map((post) => post.status),
            DELIVERY,
        ).toEqual(['submitted']);

        return { syndication, blog, text };
    }

    test('holds the syndicated post in the ingest panel, off the timeline', async ({ authenticatedPage, api }) => {
        const { syndication, blog, text } = await deliverHeldPost({ authenticatedPage, api });

        // Once a later notification reaches the Contributions badge, the Ingest badge has settled.
        // A live timeline post can't serve here: the open timeline misses same-second changes.
        await createTextPost(api, syndication.consumerBlogId, uniqueText('Consumer contribution'), 'submitted');
        await expect(blog.contributionsUnreadCount()).toHaveText('1');
        await expect(blog.ingestUnreadCount()).toHaveText('1');

        // An ordinary post proves the timeline has loaded before checking the held one is absent.
        const control = uniqueText('Consumer own post');
        await createTextPost(api, syndication.consumerBlogId, control);
        await authenticatedPage.reload();
        await expect(blog.timelinePosts().filter({ hasText: control })).toHaveCount(1);
        await expect(blog.timelinePosts().filter({ hasText: text })).toHaveCount(0);

        await blog.openIngestPanel();
        await blog.openIncomingSyndication(syndication.producerBlogTitle);
        await expect(blog.incomingSyndicatedPosts().filter({ hasText: text })).toHaveCount(1);
    });

    test('publishes the held post from the ingest panel to the timeline', async ({ authenticatedPage, api }) => {
        const { syndication, blog, text } = await deliverHeldPost({ authenticatedPage, api });

        await blog.openIngestPanel();
        await blog.openIncomingSyndication(syndication.producerBlogTitle);
        await blog.publishIncomingPost(text);

        await expect(blog.incomingSyndicatedPosts().filter({ hasText: text })).toHaveCount(0);
        await expect.poll(
            async () => (await postsWithText(api, syndication.consumerBlogId, text)).map((post) => post.status),
        ).toEqual(['open']);

        // Checked after a reload: the open timeline misses a change made within the same
        // second as the newest change it already fetched (`_updated gt` in retrieveUpdate).
        await authenticatedPage.reload();
        await expect(blog.timelinePosts().filter({ hasText: text })).toHaveCount(1);
    });
});
