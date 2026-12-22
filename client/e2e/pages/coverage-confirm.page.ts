import { Locator, Page } from '@playwright/test';

export class CoverageConfirmPage {
    readonly dialog: Locator;
    readonly startButton: Locator;
    readonly notNowButton: Locator;

    constructor(page: Page) {
        this.dialog = page.locator('.coverage-confirm-modal');
        this.startButton = this.dialog.getByRole('button', { name: 'Start coverage' });
        this.notNowButton = this.dialog.getByRole('button', { name: 'Not now' });
    }
}
