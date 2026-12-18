import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { generateTimes } from 'liveblog-edit/components/dateTimePicker/utils';

describe('generateTimes', () => {
    // The slots are built on today's date, so a DST change day would shift them by an hour.
    beforeEach(() => {
        vi.useFakeTimers();
        vi.setSystemTime(new Date('2026-10-15T12:00:00Z'));
    });

    afterEach(() => {
        vi.useRealTimers();
    });

    it('produces 30 minute slots across a day', () => {
        const times = generateTimes('00:00', 30, 'minutes');

        expect(times).toHaveLength(48);
        expect(times.slice(0, 3)).toEqual(['00:00', '00:30', '01:00']);
        expect(times[47]).toBe('23:30');
    });

    it('produces hourly slots', () => {
        const times = generateTimes('00:00', 1, 'hours');

        expect(times).toHaveLength(24);
        expect(times[13]).toBe('13:00');
        expect(times[23]).toBe('23:00');
    });

    it('starts from the given time and wraps past midnight', () => {
        const times = generateTimes('22:00', 60, 'minutes');

        expect(times).toHaveLength(24);
        expect(times.slice(0, 3)).toEqual(['22:00', '23:00', '00:00']);
        expect(times[23]).toBe('21:00');
    });
});
