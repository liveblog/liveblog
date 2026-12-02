import { Page, Locator, Response } from '@playwright/test';
import { API_BASE } from '../config';

// The backend serves the public embed next to the API, not on the client URL.
const BACKEND_ROOT = API_BASE.replace(/\/api\/?$/, '');

export type PostOrder = 'Editorial' | 'Newest first' | 'Oldest first';

// Page and sort requests carry `page=`; the 10-second live update poll does not.
function isPostsRequest(response: Response, { poll }: { poll: boolean }): boolean {
    const url = response.url();
    return url.includes('/api/client_blogs/') && url.includes('/posts?') && url.includes('&page=') !== poll;
}

/** Public embed of a blog rendered by an SEO theme (`default` and its children). */
export class EmbedPage {
    readonly posts: Locator;
    readonly loadMore: Locator;

    constructor(private page: Page) {
        // Not getByRole('article'): post content renders nested <article> elements.
        this.posts = page.locator('[data-timeline-normal] > [data-post-id]');
        this.loadMore = page.getByRole('button', { name: 'Load more posts' });
    }

    post(text: string): Locator {
        return this.posts.filter({ hasText: text });
    }

    async open(blogId: string, theme: string): Promise<void> {
        const initialRender = this.page.waitForResponse((res) => isPostsRequest(res, { poll: false }));
        await this.page.goto(`${BACKEND_ROOT}/embed/${blogId}/theme/${theme}`);

        // The embed rewrites `http://` in its API host to EMBED_PROTOCOL, which
        // defaults to https unless LIVEBLOG_DEBUG is set. On a plain-http stack
        // every request of the theme then fails and nothing on the page reacts.
        const apiHost = await this.page.evaluate(() => (window as unknown as { LB: { api_host: string } }).LB.api_host);
        if (!apiHost.startsWith(BACKEND_ROOT)) {
            throw new Error(`embed API host is ${apiHost}, expected ${BACKEND_ROOT}/: start the backend with EMBED_PROTOCOL=http://`);
        }

        await initialRender;
    }

    async sortBy(order: PostOrder): Promise<void> {
        const sorted = this.page.waitForResponse((res) => isPostsRequest(res, { poll: false }));
        await this.page.getByRole('menuitem', { name: order }).click();
        await sorted;
    }

    /** Resolves once a live update poll has returned a post containing `text`. */
    waitForLiveUpdate(text: string, timeout: number): Promise<Response> {
        return this.page.waitForResponse(
            async (res) => isPostsRequest(res, { poll: true }) && (await res.text()).includes(text),
            { timeout },
        );
    }
}
