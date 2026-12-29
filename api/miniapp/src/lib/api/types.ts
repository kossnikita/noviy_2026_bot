export interface MiniAppUser {
  id: number;
  username?: string | null;
  first_name?: string | null;
  last_name?: string | null;
  is_admin: boolean;
}

export interface UserRecord {
  id: number;
  username?: string | null;
  first_name?: string | null;
  last_name?: string | null;
  is_admin: boolean;
  is_blacklisted: boolean;
  registered_at: string;
  last_active: string;
}

export interface UserPage {
  items: UserRecord[];
  total: number;
}

export interface UserCreateInput {
  id: number;
  username?: string | null;
  first_name?: string | null;
  last_name?: string | null;
  is_admin: boolean;
  is_blacklisted: boolean;
}

export interface UserPatch {
  username?: string | null;
  first_name?: string | null;
  last_name?: string | null;
  is_admin?: boolean;
  is_blacklisted?: boolean;
}

export interface AccessState {
  allow_new_users: boolean;
  guest_features_enabled: boolean;
}

export interface UsersSummary {
  total: number;
  admins: number;
  banned: number;
}

export interface Collection {
  id: number;
  title: string;
  fee_amount_minor: number;
  fee_amount: string;
  currency: string;
  tolerance_percent: string;
  reminders_enabled: boolean;
  created_by?: number | null;
  created_at: string;
  updated_at: string;
  participants_count: number;
  paid_count: number;
  unpaid_count: number;
  total_minor: number;
  payments_count: number;
}

export interface CollectionCreateInput {
  title: string;
  fee_amount: string;
  currency: string;
  tolerance_percent: string;
  reminders_enabled?: boolean;
}

export interface CollectionPatch {
  title?: string;
  fee_amount?: string;
  tolerance_percent?: string;
  reminders_enabled?: boolean;
}

export interface CollectionSummary {
  id: number;
  title: string;
  fee_amount_minor: number;
  fee_amount: string;
  currency: string;
  tolerance_percent: string;
  reminders_enabled: boolean;
  unique_payers: number;
  payments_count: number;
  anonymous_halves: number;
  total_minor: number;
  unpaid_count: number;
  participants_count: number;
  paid_count: number;
}

export interface FinanceOverview {
  available: boolean;
  collections_count: number;
  unpaid_count: number;
  payments_count: number;
  totals_minor: Record<string, number>;
}

export interface CollectionParticipant extends UserRecord {
  paid: boolean;
}

export interface CollectionParticipantPage {
  items: CollectionParticipant[];
  total: number;
}

export interface UserCollection {
  id: number;
  title: string;
  fee_amount_minor: number;
  fee_amount: string;
  currency: string;
  tolerance_percent: string;
  reminders_enabled: boolean;
  participates: boolean;
}

export interface TracksSummary {
  total: number;
  accepting_enabled: boolean;
  accepting: boolean;
  closed: boolean;
  close_at_ts?: number | null;
  max_tracks_per_user: number;
  max_track_duration_ms: number;
}

export interface Overview {
  access: AccessState;
  users: UsersSummary;
  tracks: TracksSummary;
  finance: FinanceOverview;
}

export interface TrackItem {
  id: number;
  spotify_id: string;
  name: string;
  artist: string;
  url?: string | null;
  added_by: number;
  added_at?: string | null;
  author_username?: string | null;
  author_first_name?: string | null;
  author_last_name?: string | null;
  author_label: string;
}

export interface TrackPage {
  items: TrackItem[];
  total: number;
}

export interface TrackSettings {
  max_tracks_per_user: number;
  max_track_duration_ms: number;
  tracks_close_at_ts?: number | null;
  tracks_closed: boolean;
  tracks_accepting_enabled: boolean;
  tracks_accepting: boolean;
  event_timezone: string;
}

export interface TrackSettingsPatch {
  max_tracks_per_user?: number;
  max_track_duration_ms?: number;
  tracks_close_at_ts?: number | null;
}

export interface Candidate {
  user_id: number;
  username?: string | null;
  first_name?: string | null;
  last_name?: string | null;
  is_blacklisted: boolean;
}

export interface CandidateLookup {
  status: string;
  candidate?: Candidate | null;
  reason?: string | null;
}

export interface Payment {
  id: number;
  collection_id: number;
  user_id: number;
  second_user_id?: number | null;
  first_user?: UserRecord | null;
  second_user?: UserRecord | null;
  amount_minor: number;
  currency: string;
  guests_covered: number;
  source: string;
  payer_details?: string | null;
  created_by?: number | null;
  created_at: string;
  cancelled_at?: string | null;
  cancelled_by?: number | null;
}

export interface PaymentAction {
  status: string;
  payment?: Payment | null;
}

export interface PaymentPage {
  items: Payment[];
  total: number;
}

export interface UnpaidPage {
  items: UserRecord[];
  total: number;
}

export interface StatementRow {
  row_index: number;
  date?: string | null;
  status: string;
  reason?: string | null;
  candidate?: Candidate | null;
  amount_minor?: number | null;
  currency?: string | null;
  guests_covered: number;
  details: string;
}

export interface StatementAnalysis {
  rows: StatementRow[];
  errors: string[];
}

export interface StatementRowState {
  status:
    | 'pending'
    | 'confirming'
    | 'created'
    | 'skipped'
    | 'already_paid'
    | 'error';
  paymentId?: number;
  secondUser?: UserRecord | null;
  error?: string;
}

export interface StatementConfirmInput {
  user_id: number;
  amount_minor: number;
  currency: string;
  guests_covered: number;
  details?: string | null;
}

export interface ApiTokenItem {
  id: number;
  name: string;
  created_at: string;
  is_protected: boolean;
}

export interface ApiTokenPage {
  items: ApiTokenItem[];
  total: number;
}

export interface ApiTokenCreateInput {
  name: string;
  token_hash: string;
}
