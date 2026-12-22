import { Page, Locator, Response } from '@playwright/test';
import { BasePage } from './base.page';

export class ThemesPage extends BasePage {
    readonly themeCards: Locator;
    readonly newThemeButton: Locator;

    constructor(page: Page) {
        super(page);
        this.themeCards = page.locator('.theme.card');
        // A label bound to the hidden file input, so setInputFiles reaches the input through it.
        this.newThemeButton = page.getByTitle('New Theme', { exact: true });
    }

    async open(): Promise<void> {
        await this.openSection('#/themes/');
        await this.themeCards.first().waitFor();
    }

    async uploadTheme(filePath: string): Promise<Response> {
        const uploaded = this.page.waitForResponse((response) => (
            response.url().endsWith('/theme-upload') && response.request().method() === 'POST'
        ));

        await this.newThemeButton.setInputFiles(filePath);

        return uploaded;
    }

    notification(text: string): Locator {
        return this.page.locator('.notification-holder .alert', { hasText: text });
    }

    private cardByLabel(label: string): Locator {
        return this.themeCards.filter({ has: this.page.getByRole('heading', { name: label, exact: true }) });
    }

    defaultMark(label: string): Locator {
        return this.cardByLabel(label).locator('.default-theme');
    }

    async setAsDefault(label: string): Promise<void> {
        await this.cardByLabel(label).locator('button[ng-click="self.makeDefault(theme)"]').click();
    }

    async openSettings(index: number): Promise<void> {
        await this.themeCards.nth(index).locator('button[ng-click="self.openThemeSettings(theme)"]').click();
        await this.page.locator('[name="postsPerPage"]').waitFor();
    }

    async getPostsPerPage(): Promise<string> {
        return this.page.locator('[name="postsPerPage"]').inputValue();
    }

    async fillPostsPerPage(value: string): Promise<void> {
        await this.page.locator('[name="postsPerPage"]').fill(value);
    }

    async saveAndCloseSettings(): Promise<void> {
        await this.page.locator('button[ng-click="vm.submitSettings(true)"]').click();
        await this.page.locator('[name="postsPerPage"]').waitFor({ state: 'hidden' });
    }
}
