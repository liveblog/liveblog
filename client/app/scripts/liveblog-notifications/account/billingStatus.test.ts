import { describe, expect, it } from 'vitest';
import { IBillingStatus } from '../../liveblog-billing/status';
import { menuDotKey, planLinkLabel } from './billingStatus';

const billingStatus = (overrides: Partial<IBillingStatus> = {}): IBillingStatus => ({
    billingRequired: true,
    accessAllowed: true,
    redirect: null,
    status: 'active',
    tenantId: 'tenant',
    canChoosePlan: true,
    planExpiresAt: null,
    ...overrides,
});

describe('planLinkLabel', () => {
    it('is null without a status, without billing or when no plan can be chosen', () => {
        expect(planLinkLabel(null)).toBeNull();
        expect(planLinkLabel(billingStatus({ billingRequired: false }))).toBeNull();
        expect(planLinkLabel(billingStatus({ canChoosePlan: false }))).toBeNull();
    });

    it('offers an upgrade on a plan that expires or is scheduled', () => {
        expect(planLinkLabel(billingStatus({ planExpiresAt: '2026-12-24T10:00:00Z' }))).toBe('Upgrade plan');
        expect(planLinkLabel(billingStatus({ status: 'scheduled' }))).toBe('Upgrade plan');
    });

    it('offers to choose a plan otherwise', () => {
        expect(planLinkLabel(billingStatus({ status: 'canceled' }))).toBe('Choose a plan');
    });
});

describe('menuDotKey', () => {
    const scheduled = { status: 'scheduled', planAutoStartAt: '2027-01-20T10:00:00Z' };

    it('is the key the classic dot remembers', () => {
        expect(menuDotKey(billingStatus(scheduled)))
            .toEqual(['tenant', 'menu-seen', 'scheduled', '2027-01-20T10:00:00Z']);
    });

    it('is null unless billing is required and a plan is scheduled', () => {
        expect(menuDotKey(null)).toBeNull();
        expect(menuDotKey(billingStatus())).toBeNull();
        expect(menuDotKey(billingStatus({ ...scheduled, billingRequired: false }))).toBeNull();
    });
});
