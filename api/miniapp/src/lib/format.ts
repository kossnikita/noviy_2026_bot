export function formatDurationMs(ms: number): string {
  const totalSeconds = Math.max(0, Math.round(Number(ms) / 1000));
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}:${String(seconds).padStart(2, '0')}`;
}

export function formatDateTime(
  iso: string | null | undefined,
): string {
  if (!iso) {
    return '—';
  }
  const trimmed = iso.trim();
  const normalized = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/.test(
    trimmed,
  )
    ? `${trimmed}Z`
    : trimmed;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) {
    return '—';
  }
  return new Intl.DateTimeFormat('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date);
}

export function toUnixSeconds(
  localDateTime: string,
): number | null {
  const match =
    /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?/.exec(
      localDateTime.trim(),
    );
  if (!match) {
    return null;
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);
  const second = Number(match[6] ?? '0');
  const date = new Date(
    year,
    month - 1,
    day,
    hour,
    minute,
    second,
    0,
  );
  if (
    Number.isNaN(date.getTime()) ||
    date.getFullYear() !== year ||
    date.getMonth() !== month - 1 ||
    date.getDate() !== day ||
    date.getHours() !== hour ||
    date.getMinutes() !== minute ||
    date.getSeconds() !== second
  ) {
    return null;
  }
  return Math.floor(date.getTime() / 1000);
}

export function toLocalDateTimeInput(
  timestampSeconds: number | null | undefined,
): string {
  if (timestampSeconds === null || timestampSeconds === undefined) {
    return '';
  }
  const date = new Date(Number(timestampSeconds) * 1000);
  if (Number.isNaN(date.getTime())) {
    return '';
  }
  const pad = (value: number) => String(value).padStart(2, '0');
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}`
  );
}

export function formatTimestamp(timestampSeconds: number | null | undefined): string {
  if (timestampSeconds === null || timestampSeconds === undefined) {
    return '—';
  }
  const date = new Date(Number(timestampSeconds) * 1000);
  if (Number.isNaN(date.getTime())) {
    return '—';
  }
  return formatDateTime(date.toISOString());
}

function currencyDigits(currency: string): number {
  try {
    const options = new Intl.NumberFormat('en', {
      style: 'currency',
      currency,
    }).resolvedOptions();
    return options.maximumFractionDigits ?? 2;
  } catch {
    return 2;
  }
}

const CURRENCY_SYMBOLS: Record<string, string> = {
  KZT: '₸',
  USD: '$',
  EUR: '€',
  GBP: '£',
  JPY: '¥',
  RUB: '₽',
};

export function formatMoney(
  amountMinor: number | null | undefined,
  currency: string | null | undefined,
): string {
  if (amountMinor === null || amountMinor === undefined || !currency) {
    return '—';
  }
  const code = currency.trim().toUpperCase();
  const digits = currencyDigits(code);
  const major = Number(amountMinor) / 10 ** digits;
  const symbol = CURRENCY_SYMBOLS[code] ?? code;
  try {
    const number = new Intl.NumberFormat('ru-RU', {
      minimumFractionDigits: 0,
      maximumFractionDigits: digits,
    }).format(major);
    return `${number} ${symbol}`;
  } catch {
    return `${major.toLocaleString('ru-RU')} ${symbol}`;
  }
}

export function formatFullName(user: {
  first_name?: string | null;
  last_name?: string | null;
}): string {
  return [user.first_name, user.last_name]
    .map((part) => (part ?? '').trim())
    .filter(Boolean)
    .join(' ');
}

export function userDisplayName(user: {
  first_name?: string | null;
  last_name?: string | null;
  username?: string | null;
  id?: number;
}): string {
  const full = formatFullName(user);
  if (full) {
    return full;
  }
  if (user.username) {
    return `@${user.username}`;
  }
  return user.id ? `ID ${user.id}` : 'Без имени';
}

export function pluralize(
  count: number,
  forms: [string, string, string],
): string {
  const value = Math.abs(Math.trunc(count));
  const mod10 = value % 10;
  const mod100 = value % 100;
  if (mod10 === 1 && mod100 !== 11) {
    return forms[0];
  }
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) {
    return forms[1];
  }
  return forms[2];
}

export function formatFileSize(bytes: number): string {
  if (bytes < 1024 * 1024) {
    return `${Math.max(1, Math.round(bytes / 1024))} КБ`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1).replace('.', ',')} МиБ`;
}
