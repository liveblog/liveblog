import { Page, Locator, expect } from '@playwright/test';
import { BasePage } from './base.page';

export interface NewUserForm {
    firstName: string;
    lastName: string;
    username: string;
    email: string;
    role?: string;
}

export class UsersPage extends BasePage {
    readonly rows: Locator;
    readonly createButton: Locator;
    readonly filter: Locator;
    readonly previewPane: Locator;
    readonly firstName: Locator;
    readonly lastName: Locator;
    readonly username: Locator;
    readonly email: Locator;
    readonly role: Locator;
    readonly saveButton: Locator;
    readonly confirmDialog: Locator;

    constructor(page: Page) {
        super(page);
        // Nested action lists also render <li>; only user rows contain the username cell.
        this.rows = page.locator('ul.table-body > li').filter({ has: page.locator('div.username') });
        this.createButton = page.locator('button.sd-create-btn');
        this.filter = page.locator('#user-filter');
        this.previewPane = page.locator('.preview-pane');
        this.firstName = this.previewPane.locator('#first-name');
        this.lastName = this.previewPane.locator('#last-name');
        this.username = this.previewPane.locator('#username');
        this.email = this.previewPane.locator('#email');
        this.role = this.previewPane.locator('#user_role');
        this.saveButton = this.previewPane.locator('#save-edit-btn');
        this.confirmDialog = page.locator('.modal__dialog').filter({ hasText: 'Please confirm' });
    }

    async open(): Promise<void> {
        await this.openSection('#/users/');
        await this.rows.first().waitFor();
    }

    row(username: string): Locator {
        return this.rows.filter({ has: this.page.locator('div.username').getByText(username, { exact: true }) });
    }

    async select(username: string): Promise<void> {
        await this.row(username).click();
        await this.previewPane.locator('#username').waitFor();
    }

    async startCreate(): Promise<void> {
        await this.createButton.click();
        await this.firstName.waitFor();
    }

    async fillNewUser(user: NewUserForm): Promise<void> {
        await this.firstName.fill(user.firstName);
        await this.lastName.fill(user.lastName);
        await this.username.fill(user.username);
        await this.email.fill(user.email);

        if (user.role) {
            await this.role.selectOption({ label: user.role });
        }
    }

    // A `users:created` push (fired by seeding through the API) makes the list refetch and
    // can re-initialise the open form, discarding edits made in the meantime; retry until
    // the form keeps them.
    async edit(changes: { lastName?: string; role?: string }): Promise<void> {
        await expect(async () => {
            if (changes.lastName !== undefined) {
                await this.lastName.fill(changes.lastName);
            }

            if (changes.role) {
                await this.role.selectOption({ label: changes.role });
            }

            await expect(this.saveButton).toBeEnabled({ timeout: 2000 });
        }).toPass();
    }

    async saveAndWait(method: 'POST' | 'PATCH'): Promise<void> {
        const saved = this.page.waitForResponse((response) => (
            response.request().method() === method
            && /\/liveblog_users(\/|$)/.test(new URL(response.url()).pathname)
            && response.ok()
        ));

        // The username and email uniqueness validators are debounced async validators;
        // a click while they are pending is swallowed by `userForm.$valid && save()`.
        await expect(this.previewPane.locator('.ng-pending')).toHaveCount(0);
        await expect(this.saveButton).toBeEnabled();
        await this.saveButton.click();
        await saved;
    }

    async disable(username: string): Promise<void> {
        const row = this.row(username);
        await row.hover();
        await row.locator('a[title="Disable user"]').click();

        const disabled = this.page.waitForResponse((response) => (
            ['DELETE', 'PATCH'].includes(response.request().method())
            && /\/liveblog_users\//.test(response.url())
            && response.ok()
        ));
        await this.confirmDialog.getByRole('button', { name: 'OK' }).click();
        await disabled;
    }

    async showFilter(label: 'Active' | 'Pending' | 'Disabled' | 'All'): Promise<void> {
        await this.filter.selectOption({ label });
    }

    async enable(username: string): Promise<void> {
        const row = this.row(username);
        await row.hover();

        const enabled = this.page.waitForResponse((response) => (
            response.request().method() === 'PATCH'
            && /\/liveblog_users\//.test(response.url())
            && response.ok()
        ));
        await row.locator('a[title="Enable user"]').click();
        await enabled;
    }
}
