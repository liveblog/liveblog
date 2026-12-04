// User management (#/users/). Every test asserts a round trip through the
// liveblog_users and roles endpoints: UI changes are checked after a reload and
// against the API.
import { test, expect } from '../../fixtures';
import { UsersPage } from '../../pages/users.page';
import { NEW_USER, createUser, getRoleId, getUserByUsername } from '../../api/seed';

const SEEDED_USERNAMES = ['admin', 'contributor', 'editor', 'test_user'];

test('users list shows the seeded users with their roles', async ({ authenticatedPage, api }) => {
    const users = new UsersPage(authenticatedPage);
    await users.open();

    for (const username of SEEDED_USERNAMES) {
        await expect(users.row(username)).toHaveCount(1);
    }

    await expect(users.row('contributor').locator('div.role')).toHaveText('Contributor');
    await expect(users.row('editor').locator('div.role')).toHaveText('Editor');

    const apiUsers = await api.get<{ _items: Array<{ username: string }> }>('/liveblog_users', { as: 'admin' });
    expect(apiUsers.body._items.map((user) => user.username).sort()).toEqual([...SEEDED_USERNAMES].sort());
});

test('admin creates a user that persists after reload and exists in the API', async ({ authenticatedPage, api }) => {
    const users = new UsersPage(authenticatedPage);
    await users.open();
    await users.startCreate();
    await users.fillNewUser({
        firstName: NEW_USER.first_name,
        lastName: NEW_USER.last_name,
        username: NEW_USER.username,
        email: NEW_USER.email,
        role: 'Editor',
    });
    await users.saveAndWait('POST');

    await authenticatedPage.reload();
    await users.rows.first().waitFor();
    // The new user has not been activated yet, so the default "Active" filter hides it as pending.
    await users.showFilter('Pending');
    await expect(users.row(NEW_USER.username)).toContainText(`${NEW_USER.first_name} ${NEW_USER.last_name}`);
    await expect(users.row(NEW_USER.username)).toContainText(NEW_USER.email);

    const created = await getUserByUsername(api, NEW_USER.username);
    expect(created).toMatchObject({
        first_name: NEW_USER.first_name,
        last_name: NEW_USER.last_name,
        email: NEW_USER.email,
        role: await getRoleId(api, 'Editor'),
    });
});

test('admin edits a user last name and role, and the change survives a reload', async ({ authenticatedPage, api }) => {
    const users = new UsersPage(authenticatedPage);
    await createUser(api, { ...NEW_USER, role: await getRoleId(api, 'Contributor') });
    await users.open();
    await users.select(NEW_USER.username);

    await expect(users.role.locator('option')).toHaveText(['Editor', 'Contributor']);
    await users.edit({ lastName: 'the renamed', role: 'Editor' });
    await users.saveAndWait('PATCH');

    await authenticatedPage.reload();
    await users.rows.first().waitFor();
    await expect(users.row(NEW_USER.username)).toContainText(`${NEW_USER.first_name} the renamed`);
    await expect(users.row(NEW_USER.username).locator('div.role')).toHaveText('Editor');

    const updated = await getUserByUsername(api, NEW_USER.username);
    expect(updated).toMatchObject({ last_name: 'the renamed', role: await getRoleId(api, 'Editor') });
});

test('admin disables a user and enables them again', async ({ authenticatedPage, api }) => {
    const users = new UsersPage(authenticatedPage);
    await createUser(api, NEW_USER);
    await users.open();
    await expect(users.row(NEW_USER.username)).not.toContainText('disabled');
    await users.disable(NEW_USER.username);

    await expect(users.row(NEW_USER.username)).toContainText('disabled');
    expect((await getUserByUsername(api, NEW_USER.username))?.is_enabled).toBe(false);

    await authenticatedPage.reload();
    await users.rows.first().waitFor();
    await expect(users.row(NEW_USER.username)).toHaveCount(0);
    await users.showFilter('Disabled');
    await expect(users.row(NEW_USER.username)).toContainText('disabled');

    await users.enable(NEW_USER.username);
    await expect(users.row(NEW_USER.username)).not.toContainText('disabled');
    expect((await getUserByUsername(api, NEW_USER.username))?.is_enabled).toBe(true);
});

test('creating a user with a taken username is rejected in the form', async ({ authenticatedPage, api }) => {
    const users = new UsersPage(authenticatedPage);
    await users.open();
    await users.startCreate();
    await users.fillNewUser({
        firstName: NEW_USER.first_name,
        lastName: NEW_USER.last_name,
        username: 'contributor',
        email: NEW_USER.email,
    });

    await expect(users.previewPane.getByText('sorry, this username is already taken.')).toBeVisible();
    await expect(users.saveButton).toBeDisabled();

    const apiUsers = await api.get<{ _items: Array<{ username: string }> }>('/liveblog_users', { as: 'admin' });
    expect(apiUsers.body._items.map((user) => user.username).sort()).toEqual([...SEEDED_USERNAMES].sort());
});

test('a contributor has no access to user management', async ({ contributorPage, api }) => {
    await contributorPage.locator('[ng-click="toggleMenu()"]').click();
    // Wait for the menu entries to render, otherwise the absence check passes on an empty menu.
    await expect(contributorPage.locator('[href^="#/"][title]')).not.toHaveCount(0);
    await expect(contributorPage.locator('[href="#/users/"][title]')).toHaveCount(0);

    const response = await api.post('/liveblog_users', {
        username: NEW_USER.username,
        password: NEW_USER.password,
        email: NEW_USER.email,
        first_name: NEW_USER.first_name,
        last_name: NEW_USER.last_name,
    }, { as: 'contributor' });

    expect(response.status).toBe(403);
    expect(await getUserByUsername(api, NEW_USER.username)).toBeUndefined();
});
