import { Locator, Page } from '@playwright/test';

/** The dialog that confirms every start of a Go plan's paid days. */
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
