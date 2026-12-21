import { Page, Locator } from '@playwright/test';
import { BasePage } from './base.page';

export class ProfilePage extends BasePage {
    readonly firstName: Locator;
    readonly lastName: Locator;
    readonly saveButton: Locator;
    readonly authorTab: Locator;
    readonly signOff: Locator;
    readonly avatarFigure: Locator;
    readonly avatarImage: Locator;

    constructor(page: Page) {
        super(page);
        this.firstName = page.locator('#first-name');
        this.lastName = page.locator('#last-name');
        this.saveButton = page.locator('#save-edit-btn');
        this.authorTab = page.locator('.profile-info button.nav-tabs__link', { hasText: 'Author info' });
        this.signOff = page.locator('#sign_off');
        this.avatarFigure = page.locator('.profile-pic figure.avatar');
        this.avatarImage = this.avatarFigure.locator('img');
    }

    // The avatar in the top bar opens the notification pane (classic UI) or the account menu (refreshed UI).
    async openOwn(): Promise<void> {
        await this.page.locator('button.current-user').click();
        await this.page.locator(
            '.notification-pane.show a[href="#/profile/"], [data-testid="account-menu"] a[href="#/profile/"]'
        ).click();
        await this.firstName.waitFor();
    }

    async save(): Promise<void> {
        const saved = this.page.waitForResponse((response) => (
            response.request().method() === 'PATCH'
            && /\/liveblog_users\//.test(response.url())
            && response.ok()
        ));

        await this.saveButton.click();
        await saved;
    }

    async openAuthorInfo(): Promise<void> {
        await this.authorTab.click();
        await this.signOff.waitFor();
    }

    async uploadAvatar(file: { name: string; mimeType: string; buffer: Buffer }): Promise<void> {
        await this.avatarFigure.hover();
        await this.avatarFigure.locator('a.change-photo').click();
        await this.page.locator('.modal__body input[type="file"]').setInputFiles(file);
        await this.page.locator('.modal__footer button.submit:not([disabled])').click();
    }
}
