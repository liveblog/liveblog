import { expect, Locator, Page } from '@playwright/test';

// Prices are matched by Stripe id, as the sandbox can hold other Solo and Team products.
export class PlanPickerPage {
    readonly dialog: Locator;

    constructor(private page: Page) {
        this.dialog = page.locator('.plan-picker-modal');
    }

    static async openFromUserMenu(page: Page): Promise<PlanPickerPage> {
        // The item stays hidden until its own /billing/status request resolves.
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

    async waitForPlans() {
        await expect(this.dialog).toBeVisible();
        // toBeVisible also passes for an invisible modal with opacity 0.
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
