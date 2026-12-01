import { test, expect } from '../../fixtures';
import {
    attachProducerBlog,
    blogPosts,
    createTextPost,
    deletePost,
    detachProducerBlog,
    editTextPost,
    postsWithText,
    seedLoopbackSyndication,
    uniqueText,
} from '../../api/syndication';

// Delivery runs on the Celery worker, so every check polls. Post texts are
// unique per test so a task left over from an earlier test can never match.
const DELIVERY = { timeout: 20_000 };

test.describe('syndication delivery', () => {
    test.skip(({ uiRefresh }) => uiRefresh, 'API only, the UI mode does not apply');

    test('delivers a post published after the blog is attached', async ({ api }) => {
        const syndication = await seedLoopbackSyndication(api);
        await attachProducerBlog(api, syndication, { autoPublish: true });

        const text = uniqueText('Fresh producer post');
        await createTextPost(api, syndication.producerBlogId, text);

        await expect.poll(
            async () => (await postsWithText(api, syndication.consumerBlogId, text)).map((post) => post.status),
            DELIVERY,
        ).toEqual(['open']);
    });

    test('updates and then removes the consumer copy when the producer edits and deletes the post', async ({ api }) => {
        const syndication = await seedLoopbackSyndication(api);
        await attachProducerBlog(api, syndication, { autoPublish: true });

        const original = uniqueText('Original producer text');
        const edited = uniqueText('Edited producer text');
        const post = await createTextPost(api, syndication.producerBlogId, original);

        await expect.poll(
            async () => (await postsWithText(api, syndication.consumerBlogId, original)).length,
            DELIVERY,
        ).toBe(1);

        await editTextPost(api, post, edited);
        await expect.poll(
            async () => (await blogPosts(api, syndication.consumerBlogId)).map((p) => p.texts),
            DELIVERY,
        ).toEqual([[edited]]);

        await deletePost(api, post);
        await expect.poll(
            async () => (await blogPosts(api, syndication.consumerBlogId)).length,
            DELIVERY,
        ).toBe(0);
    });

    test('copies the published posts that exist when the blog is attached', async ({ api }) => {
        const syndication = await seedLoopbackSyndication(api);
        const draft = uniqueText('Existing draft');
        const first = uniqueText('Existing post one');
        const second = uniqueText('Existing post two');
        // Created first: posts go out oldest first, so a draft sent by mistake would land before the open ones.
        await createTextPost(api, syndication.producerBlogId, draft, 'draft');
        await createTextPost(api, syndication.producerBlogId, first);
        await createTextPost(api, syndication.producerBlogId, second);

        await attachProducerBlog(api, syndication, { autoPublish: true });

        await expect.poll(
            async () => (await blogPosts(api, syndication.consumerBlogId)).flatMap((post) => post.texts).sort(),
            DELIVERY,
        ).toEqual([first, second].sort());
    });

    test('holds incoming posts as contributions when autopublish is off', async ({ api }) => {
        const syndication = await seedLoopbackSyndication(api);
        await attachProducerBlog(api, syndication, { autoPublish: false });

        const text = uniqueText('Post awaiting review');
        await createTextPost(api, syndication.producerBlogId, text);

        await expect.poll(
            async () => (await postsWithText(api, syndication.consumerBlogId, text)).map((post) => post.status),
            DELIVERY,
        ).toEqual(['submitted']);
    });

    // LBSD-2975: unlink_syndicated_posts fails on a real worker (no tenant context), so the copy keeps syndication_in.
    test.fixme('unlinks the consumer copies when the blog is detached', async ({ api }) => {
        const syndication = await seedLoopbackSyndication(api);
        await attachProducerBlog(api, syndication, { autoPublish: true });

        const text = uniqueText('Post before detaching');
        await createTextPost(api, syndication.producerBlogId, text);
        await expect.poll(
            async () => (await postsWithText(api, syndication.consumerBlogId, text)).length,
            DELIVERY,
        ).toBe(1);
        const [copy] = await postsWithText(api, syndication.consumerBlogId, text);

        await detachProducerBlog(api, syndication);

        await expect.poll(async () => {
            const response = await api.get<{ syndication_in?: string | null }>(`/posts/${copy.id}`, { as: 'admin' });
            return { status: response.status, syndicationIn: response.body.syndication_in ?? null };
        }, DELIVERY).toEqual({ status: 200, syndicationIn: null });
    });
});
