// Mirrors docs/contract.md. Do not change shapes here without changing the contract.

export type AccountType = "operating" | "customer_funds";
export type StatusLevel = "safe" | "watch" | "urgent";
export type Days = 30 | 60 | 90;

export interface Runway {
  months: number | null;
  cash_out_date: string | null;
  beyond_horizon: boolean;
  max_months: number;
}

export interface Status {
  level: StatusLevel;
  label: string;
}

export interface Change {
  type: string;
  label: string;
  [field: string]: unknown;
}

export interface ScenarioState {
  changes: Change[];
  runway_before: Runway;
  runway_after: Runway;
  status_before: Status;
  status_after: Status;
  months_change: number | null;
  engine_summary: string | null;
}

export interface ForecastEvent {
  kind: "bill" | "payout" | "invoice" | "retainer" | "raise";
  id: string;
  name: string;
  amount: number;
  category?: string;
}

export interface DailyPoint {
  date: string;
  balance: number;
  change: number;
  events: ForecastEvent[];
}

export interface Series {
  starting_balance: number;
  ending_balance: number;
  lowest_balance: number;
  lowest_date: string;
  goes_below_zero: boolean;
  first_negative_date: string | null;
  daily: DailyPoint[];
  warnings: string[];
}

export interface ForecastResponse {
  days: Days;
  as_of: string;
  currency: string;
  baseline: Series;
  scenario: Series | null;
}

export interface Dataset {
  id: string;
  name: string;
  description: string;
  kind: "demo" | "upload";
}

export interface DatasetsResponse {
  datasets: Dataset[];
  active: string | null;
}

export interface Account {
  account_id: string;
  account_name: string;
  type: AccountType;
  balance: number;
  counts_toward_runway: boolean;
}

export interface UpcomingPayout {
  id: string;
  source: string;
  amount: number;
  scheduled_date: string;
  expected_date: string | null;
  days_late: number | null;
  likely_late: boolean;
  p_late: number | null;
  overdue: boolean;
  note: string | null;
}

export interface UpcomingCost {
  id: string;
  name: string;
  amount: number;
  date: string;
  cost_type: "fixed" | "usage";
}

export interface Summary {
  dataset: { id: string; name: string; kind: "demo" | "upload" };
  company: string;
  as_of: string;
  currency: string;
  accounts: Account[];
  operating_cash: number;
  runway: Runway;
  status: Status;
  headline: string;
  summary: string[];
  warnings: string[];
  upcoming_window_days: number;
  upcoming_payouts: UpcomingPayout[];
  upcoming_costs: UpcomingCost[];
  suggested_questions: string[];
  scenario: ScenarioState | null;
}

export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
}

export interface AskResponse {
  question: string;
  understood: boolean;
  answer: string;
  source: "llm" | "fallback";
  change: Change | null;
  scenario: ScenarioState | null;
}

export interface UploadFileReport {
  file: "accounts" | "transactions" | "invoices";
  filename: string;
  row_count: number;
  columns: string[];
  missing_columns: string[];
  preview: Record<string, string>[];
}

export interface UploadAccount {
  account_id: string;
  account_name: string;
  balance: number;
  currency: string;
  suggested_type: AccountType;
  type: AccountType;
}

export interface UploadError {
  file: string;
  row: number | null;
  column: string | null;
  message: string;
}

export interface UploadResponse {
  status: "needs_tagging" | "loaded" | "invalid";
  files: UploadFileReport[];
  accounts: UploadAccount[];
  errors: UploadError[];
  active: string | null;
}

export interface UploadFiles {
  accounts: File;
  transactions: File;
  invoices?: File | null;
}
