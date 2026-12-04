import { Page, Locator } from '@playwright/test';
import { BasePage } from './base.page';

export class BlogPage extends BasePage {
    constructor(page: Page) {
        super(page);
    }

    async open(index: number): Promise<void> {
        await this.page.goto('/#/liveblog');
        await this.page.locator('ul.card-list li[ng-repeat]').first().waitFor();
        await this.page.locator('ul.card-list li[ng-repeat]').nth(index).click();
        await this.page.locator('.column--timeline').waitFor();
    }

    async openById(blogId: string): Promise<void> {
        await this.page.goto(`/#/liveblog/edit/${blogId}`);
        await this.page.locator('.column--timeline').waitFor();
    }

    async openEditorPanel(): Promise<void> {
        await this.page.locator('button.navbtn[ng-click="openPanel(\'editor\')"]').dispatchEvent('click');
        await this.page.locator('.st-text-block').waitFor();
    }

    async openDraftsPanel(): Promise<void> {
        await this.page.locator('button.navbtn[ng-click="openPanel(\'drafts\')"]').dispatchEvent('click');
        await this.page.locator('.panel--draft').waitFor();
    }

    draftPosts(): Locator {
        return this.page.locator('.panel--draft lb-post');
    }

    async openContributionsPanel(): Promise<void> {
        await this.page.locator('button.navbtn[ng-click="openPanel(\'contributions\')"]').dispatchEvent('click');
        await this.page.locator('.panel--contribution').waitFor();
    }

    contributionsUnreadCount(): Locator {
        return this.page.getByTitle('Contributions').locator('.notification-counter');
    }

    contributionPosts(): Locator {
        return this.page.locator('.panel--contribution lb-post');
    }

    async publishContributionPost(index: number): Promise<void> {
        await this.contributionPosts().nth(index).hover();
        await this.contributionPosts().nth(index).locator('a[ng-click="publishPost(post)"]').click();
    }

    async editContributionPost(index: number): Promise<void> {
        await this.contributionPosts().nth(index).hover();
        await this.contributionPosts().nth(index).locator('a[ng-click="onEditClick(post)"]').click();
    }

    hasEditButtonOnContribution(index: number): Locator {
        return this.contributionPosts().nth(index).locator('a[ng-click="onEditClick(post)"]');
    }

    async filterContributionsByMember(username: string): Promise<void> {
        await this.page.locator('.panel--contribution [ng-click="self.toggleSelector()"]').click();
        await this.page.locator(`.panel--contribution [data-username="${username}"]`).click();
        await this.page.locator('.panel--contribution [ng-click="self.confirmPreselection(); self.toggleSelector()"]').click();
    }

    timelinePosts(): Locator {
        return this.page.locator('.column--timeline .timeline-posts-list:not(.pinned) lb-post');
    }

    async editTimelinePost(index: number): Promise<void> {
        await this.timelinePosts().nth(index).hover();
        await this.timelinePosts().nth(index).locator('a[ng-click="onEditClick(post)"]').click();
    }

    async openEditorPanelForFreetype(): Promise<void> {
        await this.page.locator('button.navbtn[ng-click="openPanel(\'editor\')"]').dispatchEvent('click');
        // Scope to .panel--editor to avoid matching .scorecard-top in timeline post previews.
        await this.page.locator('.panel--editor .scorecard-top').waitFor();
    }

    // Waits on the panel header: the syndicated blogs list has no height
    // while the blog has no syndications.
    async openIngestPanel(): Promise<void> {
        await this.page.locator('button.navbtn[ng-click="openPanel(\'ingest\')"]').dispatchEvent('click');
        await this.ingestAddButton().waitFor();
    }

    private ingestAddButton(): Locator {
        return this.page.locator('.panel--contribution button[ng-click="openSyndBlogsModal()"]');
    }

    ingestUnreadCount(): Locator {
        return this.page.getByTitle('Ingest').locator('.notification-counter');
    }

    syndicatedBlogItems(): Locator {
        return this.page.locator('.syndicated-blogs-list .blog-item');
    }

    // The incoming list loads when the panel opens and only refreshes on a later notification.
    async openIncomingSyndication(producerBlogTitle: string): Promise<void> {
        await this.syndicatedBlogItems().filter({ hasText: producerBlogTitle }).click();
        await this.incomingSyndicationPanel().getByRole('heading', { name: producerBlogTitle }).waitFor();
    }

    private incomingSyndicationPanel(): Locator {
        return this.page.locator('.panel__incoming-syndication');
    }

    incomingSyndicatedPosts(): Locator {
        return this.incomingSyndicationPanel().locator('ul.posts > li');
    }

    async publishIncomingPost(text: string): Promise<void> {
        const post = this.incomingSyndicatedPosts().filter({ hasText: text });
        await post.hover();
        await post.locator('a[ng-click="publish(post)"]').click();
    }

    async attachSyndicatedBlog(
        producerName: string,
        blogTitle: string,
        { autoPublish }: { autoPublish: boolean },
    ): Promise<number> {
        await this.ingestAddButton().click();
        await this.page.locator('.select-producer select').selectOption({ label: producerName });

        const blogItem = this.page.locator('ul.producers-list li.blog-item', { hasText: blogTitle });
        await blogItem.click();
        if (autoPublish) {
            await blogItem.locator('[sd-switch]').click();
        }

        const syndicate = this.page.waitForResponse((response) =>
            response.url().includes('/syndicate/') && response.request().method() === 'POST');
        await this.page.locator('.modal__footer button[ng-click="attach()"]').click();
        return (await syndicate).status();
    }

    async openCommentsPanel(): Promise<void> {
        await this.page.locator('button.navbtn[ng-click="openPanel(\'comments\')"]').dispatchEvent('click');
        await this.page.locator('.panel--comments').waitFor();
    }

    commentPosts(): Locator {
        return this.page.locator('.panel--comments lb-post');
    }

    async publishCommentPost(index: number): Promise<void> {
        await this.commentPosts().nth(index).hover();
        await this.commentPosts().nth(index).locator('a[ng-click="publishPost(post)"]').click();
    }

    async editCommentPost(index: number): Promise<void> {
        await this.commentPosts().nth(index).hover();
        await this.commentPosts().nth(index).locator('a[ng-click="onEditClick(post)"]').click();
    }

    publishButton(): Locator {
        return this.page.locator('[ng-click="publish()"]');
    }

    async typeAndPublish(text: string): Promise<void> {
        const textBlock = this.page.locator('.st-text-block');
        await textBlock.waitFor();
        await textBlock.click();
        await this.page.keyboard.type(text);
        await this.page.locator('[ng-click="publish()"]:not([disabled])').waitFor();
        await this.page.locator('[ng-click="publish()"]').click();
    }
}
