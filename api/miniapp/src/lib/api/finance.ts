import { apiRequest, queryString, type RequestOptions } from './client';
import type {
  CandidateLookup,
  Collection,
  CollectionCreateInput,
  CollectionParticipantPage,
  CollectionPatch,
  CollectionSummary,
  Payment,
  PaymentAction,
  PaymentPage,
  StatementAnalysis,
  StatementConfirmInput,
  UnpaidPage,
} from './types';

export function fetchCollections(
  options: RequestOptions = {},
): Promise<Collection[]> {
  return apiRequest<Collection[]>('/finance/collections', options);
}

export function createCollection(
  payload: CollectionCreateInput,
  options: RequestOptions = {},
): Promise<Collection> {
  return apiRequest<Collection>('/finance/collections', {
    ...options,
    method: 'POST',
    body: payload,
  });
}

export function fetchCollection(
  collectionId: number,
  options: RequestOptions = {},
): Promise<Collection> {
  return apiRequest<Collection>(
    `/finance/collections/${collectionId}`,
    options,
  );
}

export function updateCollection(
  collectionId: number,
  patch: CollectionPatch,
  options: RequestOptions = {},
): Promise<Collection> {
  return apiRequest<Collection>(
    `/finance/collections/${collectionId}`,
    {
      ...options,
      method: 'PATCH',
      body: patch,
    },
  );
}

export function fetchCollectionSummary(
  collectionId: number,
  options: RequestOptions = {},
): Promise<CollectionSummary> {
  return apiRequest<CollectionSummary>(
    `/finance/collections/${collectionId}/summary`,
    options,
  );
}

export function fetchCollectionParticipants(
  collectionId: number,
  input: { q?: string; limit?: number; offset?: number } = {},
  options: RequestOptions = {},
): Promise<CollectionParticipantPage> {
  return apiRequest<CollectionParticipantPage>(
    `/finance/collections/${collectionId}/participants${queryString({
      q: input.q,
      limit: input.limit ?? 30,
      offset: input.offset ?? 0,
    })}`,
    options,
  );
}

export function addCollectionParticipant(
  collectionId: number,
  userId: number,
  options: RequestOptions = {},
): Promise<Collection> {
  return apiRequest<Collection>(
    `/finance/collections/${collectionId}/participants`,
    {
      ...options,
      method: 'POST',
      body: { user_id: userId },
    },
  );
}

export function removeCollectionParticipant(
  collectionId: number,
  userId: number,
  options: RequestOptions = {},
): Promise<void> {
  return apiRequest<void>(
    `/finance/collections/${collectionId}/participants/${userId}`,
    {
      ...options,
      method: 'DELETE',
    },
  );
}

export function copyCollectionParticipants(
  collectionId: number,
  sourceCollectionId: number,
  options: RequestOptions = {},
): Promise<{ added: number }> {
  return apiRequest<{ added: number }>(
    `/finance/collections/${collectionId}/participants/copy-from/${sourceCollectionId}`,
    {
      ...options,
      method: 'POST',
    },
  );
}

export function lookupManualPayment(
  collectionId: number,
  query: string,
  options: RequestOptions = {},
): Promise<CandidateLookup> {
  return apiRequest<CandidateLookup>(
    `/finance/collections/${collectionId}/manual/lookup`,
    {
      ...options,
      method: 'POST',
      body: { query },
    },
  );
}

export function confirmManualPayment(
  collectionId: number,
  query: string,
  userId: number,
  options: RequestOptions = {},
): Promise<PaymentAction> {
  return apiRequest<PaymentAction>(
    `/finance/collections/${collectionId}/manual/payments`,
    {
      ...options,
      method: 'POST',
      body: { query, user_id: userId },
    },
  );
}

export function analyzeStatement(
  collectionId: number,
  file: File,
  options: RequestOptions = {},
): Promise<StatementAnalysis> {
  const form = new FormData();
  form.set('file', file);
  return apiRequest<StatementAnalysis>(
    `/finance/collections/${collectionId}/statements/analyze`,
    {
      ...options,
      method: 'POST',
      body: form,
    },
  );
}

export function confirmStatementPayment(
  collectionId: number,
  payload: StatementConfirmInput,
  options: RequestOptions = {},
): Promise<PaymentAction> {
  return apiRequest<PaymentAction>(
    `/finance/collections/${collectionId}/statements/confirm`,
    {
      ...options,
      method: 'POST',
      body: payload,
    },
  );
}

export function fetchPayments(
  collectionId: number,
  limit = 20,
  offset = 0,
  options: RequestOptions = {},
): Promise<PaymentPage> {
  return apiRequest<PaymentPage>(
    `/finance/collections/${collectionId}/payments${queryString({
      limit,
      offset,
    })}`,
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
  collectionId: number,
  limit = 20,
  offset = 0,
  options: RequestOptions = {},
): Promise<UnpaidPage> {
  return apiRequest<UnpaidPage>(
    `/finance/collections/${collectionId}/unpaid${queryString({
      limit,
      offset,
    })}`,
    options,
  );
}

export function payUnpaidUser(
  collectionId: number,
  userId: number,
  options: RequestOptions = {},
): Promise<PaymentAction> {
  return apiRequest<PaymentAction>(
    `/finance/collections/${collectionId}/unpaid/${userId}/pay`,
    {
      ...options,
      method: 'POST',
    },
  );
}
