import { describe, expect, it } from 'vitest';
import { isNavigationKey } from './pointerModality';

const press = (key: string, modifiers: { metaKey?: boolean; ctrlKey?: boolean; altKey?: boolean } = {}) => ({
    key: key,
    metaKey: false,
    ctrlKey: false,
    altKey: false,
    ...modifiers,
});

describe('isNavigationKey', () => {
    it('counts keys that move focus or act on it', () => {
        ['Tab', 'Enter', ' ', 'Escape', 'ArrowDown', 'a'].forEach((key) => {
            expect(isNavigationKey(press(key))).toBe(true);
        });
    });

    it('ignores modifiers alone and shortcuts', () => {
        ['Shift', 'Meta', 'Control', 'Alt', 'CapsLock'].forEach((key) => {
            expect(isNavigationKey(press(key))).toBe(false);
        });
        expect(isNavigationKey(press('Tab', { metaKey: true }))).toBe(false);
        expect(isNavigationKey(press('4', { metaKey: true }))).toBe(false);
        expect(isNavigationKey(press('r', { ctrlKey: true }))).toBe(false);
    });
});
