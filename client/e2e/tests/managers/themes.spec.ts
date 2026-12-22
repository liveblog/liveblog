import path from 'path';
import { test, expect } from '../../fixtures/index';
import { PERSONAS } from '../../api/client';
import { API_BASE } from '../../config';
import { ThemesPage } from '../../pages/themes.page';

const THEME_COUNT = 4;

// Extends `angular`, which the `test` prepopulate profile provides.
const THEME_PACKAGE = path.resolve(__dirname, '../../../../server/features/steps/fixtures/dog-theme.zip');
const THEME_PACKAGE_NAME = 'actual-dog';
const THEME_PACKAGE_LABEL = 'Actual Dog';
const PACKAGE_WITHOUT_MANIFEST = path.resolve(__dirname, '../../fixtures/theme-without-manifest.zip');

test.describe('Themes Manager', () => {
    test('lists all themes', async ({ authenticatedPage }) => {
        const page = new ThemesPage(authenticatedPage);
        await page.open();

        await expect(page.themeCards).toHaveCount(THEME_COUNT);
    });

    test('can set a theme as default', async ({ authenticatedPage }) => {
        const page = new ThemesPage(authenticatedPage);
        await page.open();

        // By name, because themes saved in the same second have no fixed order.
        await expect(page.defaultMark('Classic Theme')).toBeVisible();
        await expect(page.defaultMark('forest')).toBeHidden();

        await page.setAsDefault('forest');

        await expect(page.defaultMark('forest')).toBeVisible();
        await expect(page.defaultMark('Classic Theme')).toBeHidden();
    });

    test('can change theme settings', async ({ authenticatedPage }) => {
        const page = new ThemesPage(authenticatedPage);
        await page.open();

        await page.openSettings(1);
        await page.fillPostsPerPage('111');
        await page.saveAndCloseSettings();

        await page.openSettings(1);
        expect(await page.getPostsPerPage()).toBe('111');
        await page.saveAndCloseSettings();
    });

    test('uploads a theme package', async ({ authenticatedPage }) => {
        const page = new ThemesPage(authenticatedPage);
        await page.open();
        await expect(page.themeCards).toHaveCount(THEME_COUNT);

        const response = await page.uploadTheme(THEME_PACKAGE);

        expect(response.status()).toBe(200);
        await expect(page.notification('Theme uploaded and added')).toBeVisible();
        await expect(page.themeCards).toHaveCount(THEME_COUNT + 1);
        await expect(page.themeCards.filter({ hasText: THEME_PACKAGE_LABEL })).toHaveCount(1);
    });

    test('rejects a theme package without theme.json', async ({ authenticatedPage }) => {
        const page = new ThemesPage(authenticatedPage);
        await page.open();

        const response = await page.uploadTheme(PACKAGE_WITHOUT_MANIFEST);

        expect(response.status()).toBe(400);
        await expect(page.notification('A theme needs a theme.json file')).toBeVisible();
        await expect(page.themeCards).toHaveCount(THEME_COUNT);
    });

    test('uploaded theme can be downloaded as a zip', async ({ authenticatedPage, api, request }) => {
        const page = new ThemesPage(authenticatedPage);
        await page.open();

        const upload = await page.uploadTheme(THEME_PACKAGE);
        expect(upload.status()).toBe(200);

        const token = await api.login(PERSONAS.admin);
        const download = await request.get(`${API_BASE}/theme-download/${THEME_PACKAGE_NAME}`, {
            headers: { Authorization: `Basic ${Buffer.from(`${token}:`).toString('base64')}` },
        });

        expect(download.status()).toBe(200);
        expect(download.headers()['content-type']).toBe('application/zip');
        expect((await download.body()).subarray(0, 2).toString()).toBe('PK');
    });
});
