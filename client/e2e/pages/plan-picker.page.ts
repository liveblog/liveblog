import { expect, Locator, Page } from '@playwright/test';

/**
 * The in-app plan picker: a modal listing the active Solo and Team prices,
 * opened from the billing banner or the user menu. Each price is a button
 * carrying its Stripe price id, since the sandbox can hold other Solo and
 * Team products than the e2e ones.
 */
export class PlanPickerPage {
    readonly dialog: Locator;

    constructor(private page: Page) {
        this.dialog = page.locator('.plan-picker-modal');
    }

    /** Opens the picker from the user menu: avatar, then "Upgrade plan" or "Choose a plan". */
    static async openFromUserMenu(page: Page): Promise<PlanPickerPage> {
        // The item is hidden until its own /billing/status request resolves,
        // and the menu renders it only when opened.
        const itemReady = page.waitForResponse(
            (response) => response.url().includes('/billing/status') && response.request().method() === 'GET',
            { timeout: 30_000 },
        );
        await page.locator('button.current-user').click();
        await itemReady;
        const item = page.locator('[sd-choose-plan]');
        await expect(item).toBeVisible();
        await item.click();

        const picker = new PlanPickerPage(page);
        await picker.waitForPlans();
        return picker;
    }

    /** Waits for the modal to show and the plans request to settle. */
    async waitForPlans() {
        await expect(this.dialog).toBeVisible();
        // toBeVisible ignores opacity, and a modal left at opacity 0 still blocks clicks.
        await expect(this.dialog).toHaveCSS('opacity', '1');
        await expect(this.dialog.getByText('Loading plans...')).toHaveCount(0, { timeout: 30_000 });
    }

    product(productName: string): Locator {
        return this.dialog.getByRole('region', { name: productName, exact: true });
    }

    price(priceId: string): Locator {
        return this.dialog.locator(`[data-price-id="${priceId}"]`);
    }
}
