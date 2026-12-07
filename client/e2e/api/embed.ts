import path from 'path';
import { readFileSync } from 'fs';
import { expect } from '@playwright/test';
import { ApiClient } from './client';

const DEFAULT_THEME_JSON = path.resolve(__dirname, '../../../server/liveblog/themes/themes_assets/default/theme.json');

// The embed polls for new posts every 10 seconds.
export const LIVE_UPDATE_TIMEOUT = 25_000;

// The `test` prepopulate profile does not register `default`. Registered over
// REST it belongs to the admin's tenant, which is enough for the embed.
export async function registerDefaultTheme(api: ApiClient): Promise<void> {
    // `contributors` is not part of the themes schema.
    const { contributors: _contributors, ...theme } = JSON.parse(readFileSync(DEFAULT_THEME_JSON, 'utf8'));
    const response = await api.post('/themes', theme, { as: 'admin' });
    expect(response.ok, JSON.stringify(response.body)).toBe(true);
}

export async function createDefaultThemeBlog(api: ApiClient, title: string): Promise<string> {
    const response = await api.post<{ _id: string }>(
        '/blogs',
        { title, blog_preferences: { theme: 'default', language: 'en' } },
        { as: 'admin' },
    );
    expect(response.ok, JSON.stringify(response.body)).toBe(true);
    return response.body._id;
}

export async function publishPost(api: ApiClient, blogId: string, text: string): Promise<string> {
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

// Posts are stamped to the whole second.
export async function nextSecondAfter(since: number): Promise<void> {
    const nextSecond = (Math.floor(since / 1000) + 1) * 1000;
    await expect.poll(() => Date.now(), { intervals: [50], timeout: 2_000 }).toBeGreaterThanOrEqual(nextSecond);
}

// The embed polls for posts stamped strictly after the newest one it has seen.
export async function publishLiveUpdate(api: ApiClient, blogId: string, text: string, since: number): Promise<string> {
    await nextSecondAfter(since);
    return publishPost(api, blogId, text);
}
