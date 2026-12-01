import { Page } from '@playwright/test';
import { test, expect } from '../../fixtures';
import { BlogPage } from '../../pages/blog.page';
import { EditorPage } from '../../pages/editor.page';
import { TimelinePage } from '../../pages/timeline.page';

// Blog index 3 ('title: end to end One') has 3 published posts.
const BLOG_INDEX = 3;

test('flags a post you are editing and clears it when you cancel', async ({ authenticatedPage }) => {
    const blog = new BlogPage(authenticatedPage);
    const timeline = new TimelinePage(authenticatedPage);
    const editor = new EditorPage(authenticatedPage);

    await blog.open(BLOG_INDEX);
    await timeline.editPost(0);

    await expect(timeline.editFlag(0)).toHaveText('You are working on this post.');
    await expect(timeline.editFlag(0)).toHaveAttribute('data-state', 'mine');
    await expect(timeline.editFlag(1)).toHaveCount(0);

    await editor.cancelEditing();

    await expect(timeline.editFlag(0)).toHaveCount(0);
});

test('shows who else is editing a post, live', async ({ authenticatedPage: adminPage, editorPage }) => {
    const adminTimeline = new TimelinePage(adminPage);
    const editorTimeline = new TimelinePage(editorPage);

    await new BlogPage(adminPage).open(BLOG_INDEX);
    await new BlogPage(editorPage).open(BLOG_INDEX);
    await editorTimeline.posts().first().waitFor();

    // admin starts editing: the editor sees it without reloading
    await adminTimeline.editPost(0);
    await expect(editorTimeline.editFlag(0)).toHaveText('Edwin the admin is working on this post.');
    await expect(editorTimeline.editFlag(0)).toHaveAttribute('data-state', 'other');

    // the editor is warned before joining
    await editorTimeline.editPost(0);
    const warning = editorPage.getByRole('dialog');
    await expect(warning).toContainText('another user is editing this post');
    await warning.getByRole('button', { name: 'OK' }).click();

    await expect(editorTimeline.editFlag(0)).toHaveText('You and Edwin the admin are working on this post.');
    await expect(editorTimeline.editFlag(0)).toHaveAttribute('data-state', 'many');
    await expect(adminTimeline.editFlag(0)).toHaveText('You and Victor the Editor are working on this post.');

    // admin leaves: only the editor is left on the post
    await new EditorPage(adminPage).cancelEditing();

    await expect(adminTimeline.editFlag(0)).toHaveText('Victor the Editor is working on this post.');
    await expect(editorTimeline.editFlag(0)).toHaveText('You are working on this post.');
    await expect(editorTimeline.editFlag(0)).toHaveAttribute('data-state', 'mine');
});

// Leaving the page with a post open must ask first. The browser shows its own
// text, so only the prompt type is checked. The leave goes on once accepted.
const leaveThroughPrompt = async (page: Page, leave: () => Promise<unknown>): Promise<void> => {
    const prompt = page.waitForEvent('dialog');
    const leaving = leave();
    const dialog = await prompt;

    expect(dialog.type()).toBe('beforeunload');
    await dialog.accept();
    await leaving;
};

// Each way of leaving an opened post must clear the flag for everyone else.
const leaveActions = {
    'goes back to the blog list': async (page: Page) => {
        await page.goto('/#/liveblog');
    },
    'reloads the page': async (page: Page) => {
        await leaveThroughPrompt(page, () => page.reload());
    },
    'closes the tab': async (page: Page) => {
        await leaveThroughPrompt(page, () => page.close({ runBeforeUnload: true }));
    },
};

for (const [action, leave] of Object.entries(leaveActions)) {
    test(`clears the flag when the editor ${action}`, async ({ authenticatedPage: adminPage, editorPage }) => {
        const editorTimeline = new TimelinePage(editorPage);

        await new BlogPage(adminPage).open(BLOG_INDEX);
        await new BlogPage(editorPage).open(BLOG_INDEX);
        await editorTimeline.posts().first().waitFor();

        await new TimelinePage(adminPage).editPost(0);
        await expect(editorTimeline.editFlag(0)).toHaveText('Edwin the admin is working on this post.');

        await leave(adminPage);

        await expect(editorTimeline.editFlag(0)).toHaveCount(0);
    });
}
