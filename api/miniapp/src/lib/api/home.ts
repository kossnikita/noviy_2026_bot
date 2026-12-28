import { apiRequest, type RequestOptions } from './client';
import type { AccessState, MiniAppUser, Overview } from './types';

export function fetchMe(
  options: RequestOptions = {},
): Promise<MiniAppUser> {
  return apiRequest<MiniAppUser>('/me', options);
}

export function fetchOverview(
  options: RequestOptions = {},
): Promise<Overview> {
  return apiRequest<Overview>('/overview', options);
}

export function setNewUsersAccess(
  enabled: boolean,
  options: RequestOptions = {},
): Promise<AccessState> {
  return apiRequest<AccessState>('/access/new-users', {
    ...options,
    method: 'PUT',
    body: { enabled },
  });
}

export function setGuestFeaturesAccess(
  enabled: boolean,
  options: RequestOptions = {},
): Promise<AccessState> {
  return apiRequest<AccessState>('/access/guest-features', {
    ...options,
    method: 'PUT',
    body: { enabled },
  });
}
