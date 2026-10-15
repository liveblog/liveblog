import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { pollCalculations, timeLeftCalculation } from './utils';

const NOW = new Date('2026-10-15T12:00:00Z');

const poll = (votes: number[], activeUntil = '2026-10-17T12:00:00Z') => ({
    question: 'Which one?',
    active_until: activeUntil,
    answers: votes.map((count, i) => ({ option: `option ${i}`, votes: count })),
});

const percentages = (body: ReturnType<typeof pollCalculations>) => body.answers.map((a) => a.percentage);

describe('pollCalculations', () => {
    beforeEach(() => {
        vi.useFakeTimers();
        vi.setSystemTime(NOW);
    });

    afterEach(() => {
        vi.useRealTimers();
    });

    it('sorts answers by votes and computes exact percentages', () => {
        const result = pollCalculations(poll([1, 3]));

        expect(result.totalVotes).toBe(4);
        expect(result.answers).toEqual([
            { option: 'option 1', votes: 3, percentage: 75 },
            { option: 'option 0', votes: 1, percentage: 25 },
        ]);
    });

    it('adds the rounding shortfall so percentages sum to 100', () => {
        const result = pollCalculations(poll([1, 1, 1]));

        expect(percentages(result)).toEqual([34, 33, 33]);
    });

    it('removes the rounding excess so percentages sum to 100', () => {
        const result = pollCalculations(poll([1, 1, 1, 1, 1, 1]));

        expect(percentages(result).reduce((sum, p) => sum + p, 0)).toBe(100);
        expect([...percentages(result)].sort((a, b) => a - b)).toEqual([16, 16, 17, 17, 17, 17]);
    });

    it('gives the missing point to an answer with the largest remainder', () => {
        // Raw shares are 36.36, 36.36 and 27.27, which round to 36 + 36 + 27 = 99.
        const result = pollCalculations(poll([4, 4, 3]));

        expect(result.answers).toEqual([
            { option: 'option 0', votes: 4, percentage: 37 },
            { option: 'option 1', votes: 4, percentage: 36 },
            { option: 'option 2', votes: 3, percentage: 27 },
        ]);
    });

    it('reports zero percent for every answer when nobody voted', () => {
        const result = pollCalculations(poll([0, 0]));

        expect(result.totalVotes).toBe(0);
        expect(percentages(result)).toEqual([0, 0]);
    });

    it('marks an open poll as not elapsed with a relative time left', () => {
        const result = pollCalculations(poll([1], '2026-10-17T12:00:00Z'));

        expect(result.elapsed).toBe(false);
        expect(result.timeLeft).toBe('in 2 days');
    });

    it('marks a poll past its end date as elapsed', () => {
        const result = pollCalculations(poll([1], '2026-10-15T11:00:00Z'));

        expect(result.elapsed).toBe(true);
        expect(result.timeLeft).toBe('an hour ago');
    });
});

describe('timeLeftCalculation', () => {
    beforeEach(() => {
        vi.useFakeTimers();
        vi.setSystemTime(NOW);
    });

    afterEach(() => {
        vi.useRealTimers();
    });

    it('splits the remaining time into days, hours and minutes', () => {
        expect(timeLeftCalculation('2026-10-17T15:30:00Z')).toEqual({ days: 2, hours: 3, minutes: 30 });
    });
});
