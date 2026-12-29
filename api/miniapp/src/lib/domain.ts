import type {
  FinanceOverview,
  TracksSummary,
  TrackSettings,
  UsersSummary,
} from './api';
import { formatTimestamp, pluralize } from './format';

export interface TrackAcceptanceState {
  checked: boolean;
  disabled: boolean;
  lamp: 'on' | 'off' | 'warn' | 'danger';
  description: string;
}

type TrackStateShape = Pick<
  TracksSummary,
  'accepting_enabled' | 'closed' | 'close_at_ts'
> | TrackSettings;

function closedOf(tracks: TrackStateShape): boolean {
  if ('tracks_closed' in tracks) {
    return (tracks as TrackSettings).tracks_closed;
  }
  return (tracks as Pick<TracksSummary, 'closed'>).closed;
}

function acceptingEnabledOf(tracks: TrackStateShape): boolean {
  if ('tracks_accepting_enabled' in tracks) {
    return (tracks as TrackSettings).tracks_accepting_enabled;
  }
  return (tracks as Pick<TracksSummary, 'accepting_enabled'>).accepting_enabled;
}

function closeAtOf(tracks: TrackStateShape): number | null | undefined {
  if ('tracks_close_at_ts' in tracks) {
    return (tracks as TrackSettings).tracks_close_at_ts;
  }
  return (tracks as Pick<TracksSummary, 'close_at_ts'>).close_at_ts;
}

export function trackAcceptanceState(
  tracks: TrackStateShape,
): TrackAcceptanceState {
  const closed = closedOf(tracks);
  const enabled = acceptingEnabledOf(tracks);
  const closeAt = closeAtOf(tracks);
  if (closed) {
    return {
      checked: false,
      disabled: true,
      lamp: 'danger',
      description: 'Закрыт по таймеру. Снимите закрытие в настройках.',
    };
  }
  const timer = closeAt ? ` · закроется ${formatTimestamp(closeAt)}` : '';
  if (!enabled) {
    return {
      checked: false,
      disabled: false,
      lamp: 'warn',
      description: `Приостановлен вручную${timer}`,
    };
  }
  return {
    checked: true,
    disabled: false,
    lamp: 'on',
    description: `Открыт${timer}`,
  };
}

export function usersSummaryText(
  users: Pick<UsersSummary, 'total'>,
): string {
  return `${users.total} ${pluralize(users.total, [
    'пользователь',
    'пользователя',
    'пользователей',
  ])}`;
}

export function financeSummaryText(
  finance: Pick<
    FinanceOverview,
    'available' | 'collections_count' | 'unpaid_count'
  >,
): string {
  if (!finance.available || finance.collections_count === 0) {
    return 'Сборы не созданы';
  }
  const collections = `${finance.collections_count} ${pluralize(
    finance.collections_count,
    ['сбор', 'сбора', 'сборов'],
  )}`;
  const unpaid = `${finance.unpaid_count} ${pluralize(
    finance.unpaid_count,
    ['не оплатил', 'не оплатили', 'не оплатили'],
  )}`;
  return `${collections} · ${unpaid}`;
}

export function trackTimerNote(tracks: TrackStateShape): string {
  if (closedOf(tracks)) {
    return 'Приём закрыт по таймеру.';
  }
  const closeAt = closeAtOf(tracks);
  if (closeAt) {
    return `Автозакрытие: ${formatTimestamp(closeAt)}.`;
  }
  return 'Автозакрытие не задано.';
}
