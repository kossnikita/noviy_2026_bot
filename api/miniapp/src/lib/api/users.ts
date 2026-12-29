import { apiRequest, queryString, type RequestOptions } from './client';
import type {
  UserCollection,
  UserCreateInput,
  UserPage,
  UserPatch,
  UserRecord,
} from './types';

export function fetchUsers(
  input: { q?: string; limit?: number; offset?: number } = {},
  options: RequestOptions = {},
): Promise<UserPage> {
  return apiRequest<UserPage>(
    `/users${queryString({
      q: input.q,
      limit: input.limit ?? 30,
      offset: input.offset ?? 0,
    })}`,
    options,
  );
}

export function fetchUser(
  userId: number,
  options: RequestOptions = {},
): Promise<UserRecord> {
  return apiRequest<UserRecord>(`/users/${userId}`, options);
}

export function createUser(
  payload: UserCreateInput,
  options: RequestOptions = {},
): Promise<UserRecord> {
  return apiRequest<UserRecord>('/users', {
    ...options,
    method: 'POST',
    body: payload,
  });
}

export function updateUser(
  userId: number,
  patch: UserPatch,
  options: RequestOptions = {},
): Promise<UserRecord> {
  return apiRequest<UserRecord>(`/users/${userId}`, {
    ...options,
    method: 'PATCH',
    body: patch,
  });
}

export function fetchUserCollections(
  userId: number,
  options: RequestOptions = {},
): Promise<UserCollection[]> {
  return apiRequest<UserCollection[]>(`/users/${userId}/collections`, options);
}

export function setUserCollectionParticipation(
  userId: number,
  collectionId: number,
  participates: boolean,
  options: RequestOptions = {},
): Promise<UserCollection> {
  return apiRequest<UserCollection>(
    `/users/${userId}/collections/${collectionId}`,
    {
      ...options,
      method: 'PUT',
      body: { participates },
    },
  );
}
