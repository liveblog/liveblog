import { API_BASE } from '../config';
import { ApiClient, ApiResponse } from './client';

// One instance plays both roles: its consumer webhook and producer API point
// back at the same server. validate_secure_url allows localhost.
const API_ROOT = API_BASE.replace(/\/$/, '');
const WEBHOOK_URL = `${API_ROOT}/syndication/webhook`;
const PRODUCER_API_URL = `${API_ROOT}/`;

type PostStatus = 'open' | 'draft' | 'submitted';

export interface LoopbackSyndication {
    producerBlogId: string;
    consumerBlogId: string;
    producerId: string;
    producerName: string;
    producerBlogTitle: string;
}

export interface PublishedPost {
    itemId: string;
    postId: string;
}

export interface BlogPostSummary {
    id: string;
    status: string;
    texts: string[];
}

interface Created { _id: string; _etag: string }

interface BlogPostsResponse {
    _items: Array<{
        _id: string;
        post_status: string;
        groups: Array<{ id: string; refs: Array<{ item?: { text?: string } }> }>;
    }>;
}

function expectStatus<T>(response: ApiResponse<T>, status: number, what: string): T {
    if (response.status !== status) {
        throw new Error(`${what} returned ${response.status} ${JSON.stringify(response.body)}`);
    }
    return response.body;
}

export function uniqueText(label: string): string {
    return `${label} ${Math.random().toString(36).slice(2, 10)}`;
}

/**
 * Seeds both sides of a loopback syndication as admin: a syndication-enabled
 * producer blog, a consumer (whose API key the producer uses), a consumer
 * blog and a producer. Nothing is attached yet.
 */
export async function seedLoopbackSyndication(api: ApiClient): Promise<LoopbackSyndication> {
    const suffix = Math.random().toString(36).slice(2, 8);
    const producerBlogTitle = `Producer blog ${suffix}`;
    const producerName = `Loopback producer ${suffix}`;

    const producerBlog = expectStatus(
        await api.post<Created>('/blogs', { title: producerBlogTitle, syndication_enabled: true }, { as: 'admin' }),
        201, 'create producer blog',
    );
    const consumerBlog = expectStatus(
        await api.post<Created>('/blogs', { title: `Consumer blog ${suffix}` }, { as: 'admin' }),
        201, 'create consumer blog',
    );
    const consumer = expectStatus(
        await api.post<Created>('/consumers', {
            name: `Loopback consumer ${suffix}`,
            webhook_url: WEBHOOK_URL,
            contacts: [{ first_name: 'Connie', last_name: 'Consumer', email: 'consumer@example.com' }],
        }, { as: 'admin' }),
        201, 'create consumer',
    );
    const { api_key: apiKey } = expectStatus(
        await api.get<{ api_key: string }>(`/consumers/${consumer._id}`, { as: 'admin' }),
        200, 'read consumer api key',
    );
    const producer = expectStatus(
        await api.post<Created>('/producers', {
            name: producerName,
            api_url: PRODUCER_API_URL,
            consumer_api_key: apiKey,
            contacts: [{ first_name: 'Percy', last_name: 'Producer', email: 'producer@example.com' }],
        }, { as: 'admin' }),
        201, 'create producer',
    );

    return {
        producerBlogId: producerBlog._id,
        consumerBlogId: consumerBlog._id,
        producerId: producer._id,
        producerName,
        producerBlogTitle,
    };
}

export async function attachProducerBlog(
    api: ApiClient,
    syndication: LoopbackSyndication,
    { autoPublish }: { autoPublish: boolean },
): Promise<void> {
    expectStatus(
        await api.post(
            `/producers/${syndication.producerId}/syndicate/${syndication.producerBlogId}`,
            { consumer_blog_id: syndication.consumerBlogId, auto_publish: autoPublish },
            { as: 'admin' },
        ),
        201, 'attach producer blog',
    );
}

export async function detachProducerBlog(api: ApiClient, syndication: LoopbackSyndication): Promise<void> {
    expectStatus(
        await api.delete(
            `/producers/${syndication.producerId}/syndicate/${syndication.producerBlogId}`,
            { as: 'admin' },
            { consumer_blog_id: syndication.consumerBlogId },
        ),
        204, 'detach producer blog',
    );
}

export async function createTextPost(
    api: ApiClient,
    blogId: string,
    text: string,
    status: PostStatus = 'open',
): Promise<PublishedPost> {
    const item = expectStatus(
        await api.post<Created>('/items', { text, blog: blogId, item_type: 'text' }, { as: 'admin' }),
        201, 'create item',
    );
    const post = expectStatus(
        await api.post<Created>('/posts', {
            blog: blogId,
            post_status: status,
            groups: [
                { id: 'root', refs: [{ idRef: 'main' }], role: 'grpRole:NEP' },
                { id: 'main', refs: [{ residRef: item._id }], role: 'grpRole:Main' },
            ],
        }, { as: 'admin' }),
        201, 'create post',
    );

    return { itemId: item._id, postId: post._id };
}

// The editor posts a new item and re-saves the post with the new ref instead of
// patching the item, but both reach consumers the same way: re-saving an open
// post with post_status open sends an update, and the task reads the items then.
export async function editTextPost(api: ApiClient, post: PublishedPost, text: string): Promise<void> {
    const item = expectStatus(await api.get<Created>(`/items/${post.itemId}`, { as: 'admin' }), 200, 'read item');
    expectStatus(
        await api.patch(`/items/${post.itemId}`, { text }, { as: 'admin', ifMatch: item._etag }),
        200, 'edit item',
    );

    const current = expectStatus(
        await api.get<Created & { groups: unknown }>(`/posts/${post.postId}`, { as: 'admin' }),
        200, 'read post',
    );
    expectStatus(
        await api.patch(
            `/posts/${post.postId}`,
            { post_status: 'open', groups: current.groups },
            { as: 'admin', ifMatch: current._etag },
        ),
        200, 'republish post',
    );
}

export async function deletePost(api: ApiClient, post: PublishedPost): Promise<void> {
    const current = expectStatus(await api.get<Created>(`/posts/${post.postId}`, { as: 'admin' }), 200, 'read post');
    expectStatus(
        await api.patch(`/posts/${post.postId}`, { deleted: true }, { as: 'admin', ifMatch: current._etag }),
        200, 'delete post',
    );
}

// Every post of the blog (any status) with the texts of its items, read
// through the authenticated API, which embeds the items in the refs.
export async function blogPosts(api: ApiClient, blogId: string): Promise<BlogPostSummary[]> {
    const response = expectStatus(
        await api.get<BlogPostsResponse>(`/blogs/${blogId}/posts?max_results=200`, { as: 'admin' }),
        200, 'list blog posts',
    );

    return response._items.map((post) => ({
        id: post._id,
        status: post.post_status,
        texts: post.groups
            .filter((group) => group.id === 'main')
            .flatMap((group) => group.refs.map((ref) => ref.item?.text ?? '')),
    }));
}

export async function postsWithText(api: ApiClient, blogId: string, text: string): Promise<BlogPostSummary[]> {
    return (await blogPosts(api, blogId)).filter((post) => post.texts.some((t) => t.includes(text)));
}
