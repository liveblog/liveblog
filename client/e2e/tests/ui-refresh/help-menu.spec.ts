import { test, expect } from '../../fixtures';

test.describe('Help menu in the top bar', () => {
    test.skip(({ uiRefresh }) => !uiRefresh, 'the Help icon menu exists in the refreshed UI only');

    test('links, About, Escape and the bell', async ({ authenticatedPage: page }) => {
        const helpButton = page.getByTestId('help-button');
        const menu = page.getByTestId('help-menu');

        await expect(page.locator('body > .liveblog-help')).toHaveCount(0);
        await expect(helpButton).toHaveAttribute('aria-label', 'Help');

        await helpButton.click();
        await expect(menu).toBeVisible();
        await expect(helpButton).toHaveAttribute('aria-expanded', 'true');

        const helpdesk = menu.getByRole('link', { name: /Helpdesk/ });
        const github = menu.getByRole('link', { name: /Github/ });

        await expect(helpdesk).toHaveAttribute('href', 'https://liveblog.pro/helpdesk');
        await expect(github).toHaveAttribute('href', 'https://github.com/liveblog/liveblog');
        for (const link of [helpdesk, github]) {
            await expect(link).toHaveAttribute('target', '_blank');
        }

        await menu.getByRole('button', { name: 'About' }).click();
        await expect(menu).toBeHidden();
        const about = page.locator('.about-modal');
        await expect(about.getByRole('heading', { name: 'About' })).toBeVisible();
        await about.locator('.modal__close').click();
        await expect(about.getByRole('heading', { name: 'About' })).toBeHidden();

        await helpButton.click();
        await expect(menu).toBeVisible();
        await page.keyboard.press('Escape');
        await expect(menu).toBeHidden();
        await expect(helpButton).toBeFocused();

        await helpButton.click();
        await expect(menu).toBeVisible();
        await page.getByTestId('notification-bell').click();
        await expect(menu).toBeHidden();
        await expect(page.getByRole('dialog', { name: 'Notifications' })).toBeVisible();
        await expect(helpButton).toHaveAttribute('aria-expanded', 'false');
    });
});
