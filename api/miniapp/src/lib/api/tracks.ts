import { apiRequest, queryString, type RequestOptions } from './client';
import type {
  TrackPage,
  TrackSettings,
  TrackSettingsPatch,
} from './types';

export function fetchTracks(
  limit = 50,
  offset = 0,
  options: RequestOptions = {},
): Promise<TrackPage> {
  return apiRequest<TrackPage>(
    `/tracks${queryString({ limit, offset })}`,
    options,
  );
}

export function fetchTrackSettings(
  options: RequestOptions = {},
): Promise<TrackSettings> {
  return apiRequest<TrackSettings>('/tracks/settings', options);
}

export function patchTrackSettings(
  patch: TrackSettingsPatch,
  options: RequestOptions = {},
): Promise<TrackSettings> {
  return apiRequest<TrackSettings>('/tracks/settings', {
    ...options,
    method: 'PATCH',
    body: patch,
  });
}

export function setTrackAcceptance(
  enabled: boolean,
  options: RequestOptions = {},
): Promise<TrackSettings> {
  return apiRequest<TrackSettings>('/tracks/acceptance', {
    ...options,
    method: 'PUT',
    body: { enabled },
  });
}
