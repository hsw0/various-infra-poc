// GET /api/groups combines Grouper workflows and membership-based seat requests.
export interface RequestSummary {
  id: string;
  group: string;
  applicant: string;
  applicantLogin: string;
  department?: string;
  reason: string;
  decisionReason?: string;
  approvers?: string[];
  decidedBy?: string;
  time: number | null;
}

interface WorkflowEvent extends RequestSummary {
  action: 'initiate' | 'approve' | 'disapprove';
  state: string;
  applying: boolean;
}

export interface Seat {
  seat: string;
  cents: number;
}

interface PreviousSeat {
  old_seat: string | null;
  old_cents: number | null;
}

export interface SeatSelection extends PreviousSeat {
  seat: string;
  cents: number;
}

interface SeatRequest extends RequestSummary, SeatSelection {
  state: 'pending' | 'approved' | 'rejected' | 'cancelled';
  // Only present for pending returns in the approver's inbox.
  returnBatchFull?: boolean;
}

export type Approval = RequestSummary | SeatRequest;

// Comparison rows can contain invalid ledger values flagged for manual review.
interface Comparison extends PreviousSeat {
  login: string;
  seat: string | null;
  cents: number | null;
  action: 'ADD' | 'UPDATE' | 'REMOVE' | 'REVIEW' | null;
}

export interface SeatChange extends Comparison {
  subjectId: string;
  name: string;
  // Only removals carry a reference to the reviewed ledger row.
  confirmationCode?: string;
  action: NonNullable<Comparison['action']>;
}

export interface PortalPermission {
  group: `access:${string}:${string}`;
  service: string;
  title: string;
  description: string;
  approvers: string[];
}

interface ProductInfo {
  name: string;
  keywords: string[];
  description: string;
  icon?: string;
  url?: string | null;
  placeholder: string;
}

interface SeatOptions {
  fulfillment: 'groupBudget' | 'manual';
  approvers: string[];
  canRequest?: boolean;
  seats: Partial<Record<Seat['seat'], { label: string; description: string; budget: number }>>;
}

export type PortalProduct = ProductInfo & (
  | ({ id: string; group: `app:${string}:users` } & SeatOptions)
  | { id: string; group?: never; fulfillment?: never; approvers?: never; seats?: never; canRequest?: never }
);

export interface PortalApplication {
  group: string;
  name: string;
  title?: string;
  client: string;
  icon: string;
  url?: string | null;
  keywords: string[];
  placeholder: string;
  description: string;
  approvers: string[];
}

export interface PortalData {
  subjectId: string;
  login: string;
  employee: string;
  profile: Partial<Record<'mail' | 'displayName' | 'givenName' | 'sn' | 'title' | 'department' |
    'businessCategory' | 'objectSid' | 'objectGUID' | 'mS-DS-ConsistencyGuid', string>>;
  directory: Record<'division' | 'department' | 'team', string[]>;
  managed: string[];
  memberships: string[];
  myServices: {
    id: string; name: string; description: string; icon?: string; url?: string | null; member: boolean; admin: boolean;
  }[] | null;
  available: string[];
  canReview: boolean;
  titles: Record<string, string>;
  // The portal resolves the configuration's approver logins to display names.
  products: PortalProduct[];
  applications: PortalApplication[];
  permissions: PortalPermission[];
  history: WorkflowEvent[];
  historyHasMore?: boolean;
  approvals: RequestSummary[];
  // null means the observation failed. An empty list is a successful observation.
  appAccess: string[] | null;
  provisioned: string[] | null;
  // Includes grants still attached to an inactive service account.
  retainedGroups?: string[] | null;
  accounts: {
    service: string;
    name: string;
    directory: string;
    id: string;
    userName?: string;
    active?: boolean;
    attributes: { label: string; value: string }[];
  }[] | null;
  slack: { excluded: true } | {
    name: string; description: string; icon?: string; url?: string | null; keywords: string[]; excluded?: false;
  };
  automaticServices: {
    id: string; name: string; description: string; icon?: string; url?: string | null; keywords: string[];
  }[];
  licenses: {
    operator: boolean;
    seats: (Comparison & { service: string })[];
    history: SeatRequest[];
    approvals: SeatRequest[];
    assignments?: { service: string; changes: SeatChange[]; finalReturn: boolean }[];
    changes: SeatChange[];
    finalReturn: boolean;
  };
}

// POST responses include plan details for preview and the verified count for apply.
export interface OperationResult {
  ok?: boolean;
  error?: string;
  id?: string;
  digest?: string;
  changes?: SeatChange[];
  applied?: number;
}
