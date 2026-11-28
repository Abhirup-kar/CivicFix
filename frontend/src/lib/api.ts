import type {
  AISuggestion,
  AuthUser,
  DemoAccount,
  DepartmentItem,
  DuplicateCandidate,
  HeatmapCell,
  IssueRecord,
  NotificationItem,
  NotificationPreference,
  RedactionBox,
  StaffAssignee,
  StaffMetrics,
  WardItem,
} from "../types";

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null
): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (!(options.body instanceof FormData) && options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(path, { ...options, headers });
  if (!res.ok) {
    let code = `HTTP_${res.status}`;
    let message = `Request failed (${res.status})`;
    try {
      const payload = await res.json();
      if (payload?.error?.code) code = payload.error.code;
      if (payload?.error?.message) message = payload.error.message;
    } catch {
      // Keep fallback message
    }
    throw new ApiError(res.status, code, message);
  }
  const contentType = res.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    return (await res.json()) as T;
  }
  return (await res.text()) as unknown as T;
}

export const api = {
  getDemoAccounts(): Promise<DemoAccount[]> {
    return request<DemoAccount[]>("/api/v1/auth/demo-accounts");
  },
  devLogin(authSubject: string): Promise<{ access_token: string; user: AuthUser }> {
    return request("/api/v1/auth/dev-login", {
      method: "POST",
      body: JSON.stringify({ auth_subject: authSubject }),
    });
  },
  getMe(token: string): Promise<AuthUser> {
    return request("/api/v1/auth/me", {}, token);
  },
  getPublicIssues(params?: {
    category?: string;
    status?: string;
    tenant_slug?: string;
  }): Promise<{ items: IssueRecord[]; count: number }> {
    const qs = new URLSearchParams();
    if (params?.category) qs.set("category", params.category);
    if (params?.status) qs.set("status", params.status);
    if (params?.tenant_slug) qs.set("tenant_slug", params.tenant_slug);
    return request(`/api/v1/public/issues?${qs.toString()}`);
  },
  getPublicHeatmap(params?: {
    category?: string;
    tenant_slug?: string;
  }): Promise<{ cells: HeatmapCell[]; note: string; suppression_threshold: number }> {
    const qs = new URLSearchParams();
    if (params?.category) qs.set("category", params.category);
    if (params?.tenant_slug) qs.set("tenant_slug", params.tenant_slug);
    return request(`/api/v1/public/heatmap?${qs.toString()}`);
  },
  getIssueDetail(issueId: string, token?: string | null): Promise<IssueRecord> {
    return request(`/api/v1/issues/${issueId}`, {}, token);
  },
  getMyIssues(token: string): Promise<{ items: IssueRecord[]; count: number }> {
    return request("/api/v1/me/issues", {}, token);
  },
  submitIssue(
    token: string,
    idempotencyKey: string,
    form: FormData
  ): Promise<{
    id: string;
    reference_code: string;
    status: string;
    visibility: string;
    category: string;
    version: number;
  }> {
    return request(
      "/api/v1/issues",
      {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyKey },
        body: form,
      },
      token
    );
  },
  searchDuplicates(
    token: string,
    payload: {
      lat: number;
      lon: number;
      category: string;
      description: string;
      radius_m?: number;
    }
  ): Promise<{ candidates: DuplicateCandidate[]; suggestion_threshold: number }> {
    return request(
      "/api/v1/duplicates/search",
      { method: "POST", body: JSON.stringify(payload) },
      token
    );
  },
  followIssue(
    token: string,
    issueId: string
  ): Promise<{ issue_id: string; following: boolean; follower_count: number }> {
    return request(`/api/v1/issues/${issueId}/follow`, { method: "POST" }, token);
  },
  unfollowIssue(
    token: string,
    issueId: string
  ): Promise<{ issue_id: string; following: boolean; follower_count: number }> {
    return request(`/api/v1/issues/${issueId}/follow`, { method: "DELETE" }, token);
  },
  requestReopen(token: string, issueId: string, reason: string): Promise<unknown> {
    return request(
      `/api/v1/issues/${issueId}/reopen-request`,
      { method: "POST", body: JSON.stringify({ reason }) },
      token
    );
  },
  suggestCategoryAI(token: string, photo: Blob): Promise<AISuggestion> {
    const form = new FormData();
    form.append("photo", photo, "photo.jpg");
    return request("/api/v1/ai/suggest", { method: "POST", body: form }, token);
  },
  getNotifications(token: string): Promise<NotificationItem[]> {
    return request("/api/v1/me/notifications", {}, token);
  },
  markNotificationRead(token: string, id: string): Promise<unknown> {
    return request(`/api/v1/me/notifications/${id}/read`, { method: "POST" }, token);
  },
  getNotificationPrefs(token: string): Promise<NotificationPreference> {
    return request("/api/v1/me/notification-preferences", {}, token);
  },
  updateNotificationPrefs(
    token: string,
    prefs: NotificationPreference
  ): Promise<NotificationPreference> {
    return request(
      "/api/v1/me/notification-preferences",
      { method: "PUT", body: JSON.stringify(prefs) },
      token
    );
  },
  // Staff endpoints
  getStaffIssues(
    token: string,
    params?: {
      status?: string;
      category?: string;
      ward_id?: string;
      sort_by?: string;
    }
  ): Promise<{ items: IssueRecord[]; count: number }> {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.category) qs.set("category", params.category);
    if (params?.ward_id) qs.set("ward_id", params.ward_id);
    if (params?.sort_by) qs.set("sort_by", params.sort_by);
    return request(`/api/v1/staff/issues?${qs.toString()}`, {}, token);
  },
  getStaffIssueDetail(token: string, issueId: string): Promise<IssueRecord> {
    return request(`/api/v1/staff/issues/${issueId}`, {}, token);
  },
  getStaffAssignees(token: string): Promise<StaffAssignee[]> {
    return request("/api/v1/staff/assignees", {}, token);
  },
  updateStaffStatus(
    token: string,
    issueId: string,
    payload: Record<string, unknown>
  ): Promise<IssueRecord> {
    return request(
      `/api/v1/staff/issues/${issueId}/status`,
      { method: "PATCH", body: JSON.stringify(payload) },
      token
    );
  },
  uploadResolutionEvidence(
    token: string,
    issueId: string,
    file: File,
    note?: string
  ): Promise<IssueRecord> {
    const form = new FormData();
    form.append("photo", file);
    if (note) form.append("note", note);
    return request(
      `/api/v1/staff/issues/${issueId}/evidence`,
      { method: "POST", body: form },
      token
    );
  },
  reviewMedia(
    token: string,
    issueId: string,
    mediaId: string,
    decision: "approved" | "redacted" | "rejected",
    boxes: RedactionBox[] = [],
    reason?: string
  ): Promise<IssueRecord> {
    return request(
      `/api/v1/staff/issues/${issueId}/media/${mediaId}/review`,
      {
        method: "POST",
        body: JSON.stringify({ decision, boxes, reason }),
      },
      token
    );
  },
  mergeIssue(
    token: string,
    duplicateId: string,
    canonicalId: string,
    expectedVersion: number,
    reason: string
  ): Promise<{ duplicate: IssueRecord; canonical: IssueRecord }> {
    return request(
      `/api/v1/staff/issues/${duplicateId}/merge`,
      {
        method: "POST",
        body: JSON.stringify({
          canonical_id: canonicalId,
          expected_version: expectedVersion,
          reason,
        }),
      },
      token
    );
  },
  unmergeIssue(token: string, duplicateId: string, reason: string): Promise<IssueRecord> {
    return request(
      `/api/v1/staff/issues/${duplicateId}/unmerge`,
      { method: "POST", body: JSON.stringify({ reason }) },
      token
    );
  },
  takedownIssue(token: string, issueId: string, reason: string): Promise<IssueRecord> {
    return request(
      `/api/v1/staff/issues/${issueId}/takedown`,
      { method: "POST", body: JSON.stringify({ reason }) },
      token
    );
  },
  getStaffMetrics(token: string): Promise<StaffMetrics> {
    return request("/api/v1/staff/metrics", {}, token);
  },
  exportMetricsText(token: string, format: "csv" | "json"): Promise<string> {
    return request(`/api/v1/staff/metrics/export?format=${format}`, {}, token);
  },
  // Admin endpoints
  getDepartments(token: string): Promise<DepartmentItem[]> {
    return request("/api/v1/admin/departments", {}, token);
  },
  createDepartment(
    token: string,
    payload: { code: string; name: string; default_categories: string[] }
  ): Promise<DepartmentItem> {
    return request(
      "/api/v1/admin/departments",
      { method: "POST", body: JSON.stringify(payload) },
      token
    );
  },
  getWards(token: string): Promise<WardItem[]> {
    return request("/api/v1/admin/wards", {}, token);
  },
  getAdminUsers(token: string): Promise<
    {
      id: string;
      auth_subject: string;
      display_name: string;
      role: string;
      department_id: string | null;
      active: boolean;
      mfa_verified: boolean;
    }[]
  > {
    return request("/api/v1/admin/users", {}, token);
  },
  updateUserRole(
    token: string,
    userId: string,
    payload: { role: string; department_id: string | null; active: boolean }
  ): Promise<unknown> {
    return request(
      `/api/v1/admin/users/${userId}/role`,
      { method: "PATCH", body: JSON.stringify(payload) },
      token
    );
  },
  getAuditEvents(token: string): Promise<
    {
      id: string;
      issue_id: string;
      reference_code: string;
      actor_role: string;
      event_type: string;
      old_status: string | null;
      new_status: string | null;
      reason: string | null;
      created_at: string;
    }[]
  > {
    return request("/api/v1/admin/audit-events", {}, token);
  },
};
