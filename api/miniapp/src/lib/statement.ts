import type {
  PaymentAction,
  StatementRow,
  StatementRowState,
} from './api';

export function outcomeReason(row: StatementRow): string {
  if (row.reason) {
    return row.reason;
  }
  const labels: Record<string, string> = {
    blocked: 'Сумма заблокирована',
    wrong_currency: 'Валюта не подходит',
    wrong_amount: 'Сумма не подходит',
    name_not_found: 'Имя не найдено',
    not_participant: 'Не участник сбора',
    already_paid: 'Уже оплатил',
  };
  return labels[row.status] ?? 'Строка не подходит';
}

export function isRemainingRowState(state?: StatementRowState): boolean {
  const status = state?.status ?? 'pending';
  return status === 'pending' || status === 'confirming' || status === 'error';
}

export function stateFromPaymentAction(
  row: Pick<StatementRow, 'guests_covered'>,
  action: PaymentAction,
): { state: StatementRowState; openSecondUser: boolean } {
  if (action.status === 'already_paid') {
    return { state: { status: 'already_paid' }, openSecondUser: false };
  }
  if (action.status !== 'created') {
    return {
      state: { status: 'error', error: 'Не удалось подтвердить оплату.' },
      openSecondUser: false,
    };
  }
  const payment = action.payment ?? null;
  const needsSecond = Boolean(
    row.guests_covered === 2 && payment && !payment.second_user,
  );
  return {
    state: {
      status: 'created',
      paymentId: payment?.id,
      secondUser: payment?.second_user ?? null,
    },
    openSecondUser: needsSecond,
  };
}
