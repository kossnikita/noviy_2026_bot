import { describe, expect, it } from 'vitest';

import type { Payment, StatementRow } from './api';
import {
  isRemainingRowState,
  outcomeReason,
  stateFromPaymentAction,
} from './statement';

const row: StatementRow = {
  row_index: 1,
  date: '25.12.26',
  status: 'pending',
  reason: null,
  candidate: {
    user_id: 7,
    username: 'bob',
    first_name: 'Bob',
    last_name: null,
    is_blacklisted: false,
  },
  amount_minor: 1000000,
  currency: 'KZT',
  guests_covered: 2,
  details: 'Bob',
};

function payment(overrides: Partial<Payment> = {}): Payment {
  return {
    id: 99,
    collection_id: 1,
    user_id: 7,
    second_user_id: null,
    first_user: null,
    second_user: null,
    amount_minor: 1000000,
    currency: 'KZT',
    guests_covered: 2,
    source: 'pdf',
    payer_details: 'Bob',
    created_by: 1,
    created_at: '2026-12-28T10:00:00',
    cancelled_at: null,
    cancelled_by: null,
    ...overrides,
  };
}

describe('statement row state', () => {
  it('marks created 2x payments as needing a second participant', () => {
    const result = stateFromPaymentAction(row, {
      status: 'created',
      payment: payment(),
    });
    expect(result.state.status).toBe('created');
    expect(result.state.paymentId).toBe(99);
    expect(result.openSecondUser).toBe(true);
  });

  it('does not open second participant for 1x payments', () => {
    const result = stateFromPaymentAction(
      { guests_covered: 1 },
      { status: 'created', payment: payment({ guests_covered: 1 }) },
    );
    expect(result.openSecondUser).toBe(false);
  });

  it('handles already paid without opening a dialog', () => {
    const result = stateFromPaymentAction(row, { status: 'already_paid' });
    expect(result.state.status).toBe('already_paid');
    expect(result.openSecondUser).toBe(false);
  });

  it('maps skipped and pending states', () => {
    expect(isRemainingRowState(undefined)).toBe(true);
    expect(isRemainingRowState({ status: 'error' })).toBe(true);
    expect(isRemainingRowState({ status: 'created' })).toBe(false);
    expect(isRemainingRowState({ status: 'skipped' })).toBe(false);
  });

  it('gives a readable reason for skipped rows', () => {
    expect(outcomeReason({ ...row, status: 'name_not_found' })).toBe(
      'Имя не найдено',
    );
    expect(
      outcomeReason({ ...row, status: 'wrong_amount', reason: 'сумма не подходит' }),
    ).toBe('сумма не подходит');
    expect(
      outcomeReason({ ...row, status: 'not_participant', reason: null }),
    ).toBe('Не участник сбора');
  });
});
