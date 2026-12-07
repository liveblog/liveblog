import { expect } from '@playwright/test';
import { ApiClient } from './client';
import { createTextPost } from './syndication';

// The embed polls for new posts every 10 seconds.
export const LIVE_UPDATE_TIMEOUT = 25_000;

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
    return (await createTextPost(api, blogId, text)).postId;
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
