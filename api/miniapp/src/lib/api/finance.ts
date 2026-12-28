import { apiRequest, queryString, type RequestOptions } from './client';
import type {
  CandidateLookup,
  FinanceSettings,
  FinanceSummary,
  Payment,
  PaymentAction,
  PaymentPage,
  StatementAnalysis,
  StatementConfirmInput,
  UnpaidPage,
} from './types';

export function fetchFinanceSummary(
  options: RequestOptions = {},
): Promise<FinanceSummary> {
  return apiRequest<FinanceSummary>('/finance', options);
}

export function fetchFinanceSettings(
  options: RequestOptions = {},
): Promise<FinanceSettings> {
  return apiRequest<FinanceSettings>('/finance/settings', options);
}

export function updateFinanceSettings(
  payload: { fee_amount: string; tolerance_percent: string },
  options: RequestOptions = {},
): Promise<FinanceSettings> {
  return apiRequest<FinanceSettings>('/finance/settings', {
    ...options,
    method: 'PUT',
    body: payload,
  });
}

export function lookupManualPayment(
  query: string,
  options: RequestOptions = {},
): Promise<CandidateLookup> {
  return apiRequest<CandidateLookup>('/finance/manual/lookup', {
    ...options,
    method: 'POST',
    body: { query },
  });
}

export function confirmManualPayment(
  query: string,
  userId: number,
  options: RequestOptions = {},
): Promise<PaymentAction> {
  return apiRequest<PaymentAction>('/finance/manual/payments', {
    ...options,
    method: 'POST',
    body: { query, user_id: userId },
  });
}

export function analyzeStatement(
  file: File,
  options: RequestOptions = {},
): Promise<StatementAnalysis> {
  const form = new FormData();
  form.set('file', file);
  return apiRequest<StatementAnalysis>('/finance/statements/analyze', {
    ...options,
    method: 'POST',
    body: form,
  });
}

export function confirmStatementPayment(
  payload: StatementConfirmInput,
  options: RequestOptions = {},
): Promise<PaymentAction> {
  return apiRequest<PaymentAction>('/finance/statements/confirm', {
    ...options,
    method: 'POST',
    body: payload,
  });
}

export function fetchPayments(
  limit = 20,
  offset = 0,
  options: RequestOptions = {},
): Promise<PaymentPage> {
  return apiRequest<PaymentPage>(
    `/finance/payments${queryString({ limit, offset })}`,
    options,
  );
}

export function fetchPayment(
  paymentId: number,
  options: RequestOptions = {},
): Promise<Payment> {
  return apiRequest<Payment>(`/finance/payments/${paymentId}`, options);
}

export function cancelPayment(
  paymentId: number,
  options: RequestOptions = {},
): Promise<Payment> {
  return apiRequest<Payment>(`/finance/payments/${paymentId}/cancel`, {
    ...options,
    method: 'POST',
  });
}

export function lookupSecondUser(
  paymentId: number,
  query: string,
  options: RequestOptions = {},
): Promise<CandidateLookup> {
  return apiRequest<CandidateLookup>(
    `/finance/payments/${paymentId}/second-user/lookup`,
    {
      ...options,
      method: 'POST',
      body: { query },
    },
  );
}

export function attachSecondUser(
  paymentId: number,
  userId: number,
  options: RequestOptions = {},
): Promise<Payment> {
  return apiRequest<Payment>(
    `/finance/payments/${paymentId}/second-user`,
    {
      ...options,
      method: 'POST',
      body: { user_id: userId },
    },
  );
}

export function fetchUnpaid(
  limit = 20,
  offset = 0,
  options: RequestOptions = {},
): Promise<UnpaidPage> {
  return apiRequest<UnpaidPage>(
    `/finance/unpaid${queryString({ limit, offset })}`,
    options,
  );
}

export function payUnpaidUser(
  userId: number,
  options: RequestOptions = {},
): Promise<PaymentAction> {
  return apiRequest<PaymentAction>(`/finance/unpaid/${userId}/pay`, {
    ...options,
    method: 'POST',
  });
}
