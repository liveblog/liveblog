// The logged-in user's own profile (#/profile/). Each test asserts a round trip
// through liveblog_users or upload.
import { deflateSync } from 'zlib';
import { test, expect } from '../../fixtures';
import { ProfilePage } from '../../pages/profile.page';
import { getUserByUsername } from '../../api/seed';

const CRC_TABLE = Array.from({ length: 256 }, (_, n) => {
    let c = n;

    for (let k = 0; k < 8; k++) {
        c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    }

    return c >>> 0;
});

function crc32(buffer: Buffer): number {
    let c = 0xffffffff;

    for (const byte of buffer) {
        c = CRC_TABLE[(c ^ byte) & 0xff] ^ (c >>> 8);
    }

    return (c ^ 0xffffffff) >>> 0;
}

function pngChunk(type: string, data: Buffer): Buffer {
    const body = Buffer.concat([Buffer.from(type), data]);
    const length = Buffer.alloc(4);
    const crc = Buffer.alloc(4);
    length.writeUInt32BE(data.length);
    crc.writeUInt32BE(crc32(body));

    return Buffer.concat([length, body, crc]);
}

// The avatar dialog requires at least 200x200 pixels; a diagonal gradient keeps the crop preview non-trivial.
function gradientPng(size: number): Buffer {
    const header = Buffer.alloc(13);
    header.writeUInt32BE(size, 0);
    header.writeUInt32BE(size, 4);
    header.set([8, 2, 0, 0, 0], 8);

    const stride = size * 3 + 1;
    const raw = Buffer.alloc(stride * size);

    for (let y = 0; y < size; y++) {
        for (let x = 0; x < size; x++) {
            const offset = y * stride + 1 + x * 3;
            raw[offset] = (x * 255) / size;
            raw[offset + 1] = (y * 255) / size;
            raw[offset + 2] = ((x + y) * 255) / (2 * size);
        }
    }

    return Buffer.concat([
        Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
        pngChunk('IHDR', header),
        pngChunk('IDAT', deflateSync(raw)),
        pngChunk('IEND', Buffer.alloc(0)),
    ]);
}

test('own profile shows the logged-in user details and a saved edit survives a reload', async ({ authenticatedPage, api }) => {
    const profile = new ProfilePage(authenticatedPage);
    await profile.openOwn();

    await expect(profile.firstName).toHaveValue('Edwin');
    await expect(profile.lastName).toHaveValue('the admin');

    await profile.firstName.fill('Edwina');
    await profile.save();

    await authenticatedPage.reload();
    await expect(profile.firstName).toHaveValue('Edwina');
    expect((await getUserByUsername(api, 'admin'))?.first_name).toBe('Edwina');
});

test('sign-off edited on the author tab is persisted', async ({ authenticatedPage, api }) => {
    const profile = new ProfilePage(authenticatedPage);
    await profile.openOwn();
    await profile.openAuthorInfo();
    await profile.signOff.fill('EDW');
    await profile.save();

    await authenticatedPage.reload();
    await profile.openAuthorInfo();
    await expect(profile.signOff).toHaveValue('EDW');
    expect((await getUserByUsername(api, 'admin'))?.sign_off).toBe('EDW');
});

test('avatar uploaded from the profile is saved on the user', async ({ authenticatedPage, api }) => {
    const profile = new ProfilePage(authenticatedPage);
    await profile.openOwn();
    expect((await getUserByUsername(api, 'admin'))?.picture_url).toBeFalsy();

    await profile.uploadAvatar({ name: 'avatar.png', mimeType: 'image/png', buffer: gradientPng(300) });
    await profile.save();

    const user = await getUserByUsername(api, 'admin');
    expect(user?.picture_url).toBeTruthy();

    await authenticatedPage.reload();
    await expect(profile.avatarImage).toHaveAttribute('src', /.+/);
    await expect.poll(() => profile.avatarImage.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
});
