import { apiRequest, type RequestOptions } from './client';
import type {
  ApiTokenCreateInput,
  ApiTokenItem,
  ApiTokenPage,
} from './types';

export function fetchApiTokens(
  options: RequestOptions = {},
): Promise<ApiTokenPage> {
  return apiRequest<ApiTokenPage>('/api-tokens', options);
}

export function createApiToken(
  payload: ApiTokenCreateInput,
  options: RequestOptions = {},
): Promise<ApiTokenItem> {
  return apiRequest<ApiTokenItem>('/api-tokens', {
    ...options,
    method: 'POST',
    body: {
      name: payload.name,
      token_hash: payload.token_hash,
    },
  });
}

export function deleteApiToken(
  tokenId: number,
  options: RequestOptions = {},
): Promise<void> {
  return apiRequest<void>(`/api-tokens/${tokenId}`, {
    ...options,
    method: 'DELETE',
  });
}
