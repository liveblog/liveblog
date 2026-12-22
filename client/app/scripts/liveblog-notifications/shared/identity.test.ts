import { describe, expect, it } from 'vitest';
import { initialsOf } from './identity';

describe('initialsOf', () => {
    it('takes one letter per word, like sdUserAvatar', () => {
        expect(initialsOf('Sam Rivera')).toBe('SR');
        expect(initialsOf('admin')).toBe('A');
        expect(initialsOf('')).toBe('');
    });
});
