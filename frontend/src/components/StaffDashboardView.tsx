import { useCallback, useEffect, useState, type ChangeEvent } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, api } from "../lib/api";
import type {
  AuthUser,
  DepartmentItem,
  IssueCategory,
  IssueRecord,
  IssueStatus,
  RedactionBox,
  StaffAssignee,
  StaffMetrics,
  WardItem,
} from "../types";
import { MediaRedactionCanvas } from "./MediaRedactionCanvas";

const ALL_CATEGORIES: IssueCategory[] = [
  "pothole",
  "garbage",
  "streetlight",
  "waterlogging",
  "footpath",
  "other",
];
const ALL_STATUSES: IssueStatus[] = [
  "submitted",
  "verified",
  "assigned",
  "in_progress",
  "resolved",
  "closed",
  "rejected",
  "merged",
  "reopened",
];

function validNextStatuses(current: IssueStatus, role: string): IssueStatus[] {
  const isMod = role === "moderator" || role === "admin";
  const isStaff = isMod || role === "department_staff";
  if (!isStaff) return [];
  switch (current) {
    case "submitted":
      return isMod ? ["verified", "rejected"] : [];
    case "verified":
      return isMod ? ["assigned", "rejected"] : [];
    case "assigned":
      return ["in_progress", "verified"];
    case "in_progress":
      return ["resolved", "assigned"];
    case "resolved":
      return ["closed", "reopened"];
    case "reopened":
      return ["assigned", "verified"];
    case "closed":
      return isMod ? ["reopened"] : [];
    default:
      return [];
  }
}

export function StaffDashboardView({
  token,
  user,
  refreshKey,
  onMutated,
}: {
  token: string;
  user: AuthUser;
  refreshKey: number;
  onMutated: () => void;
}) {
  const { t } = useTranslation();
  const [metrics, setMetrics] = useState<StaffMetrics | null>(null);
  const [queue, setQueue] = useState<IssueRecord[]>([]);
  const [selected, setSelected] = useState<IssueRecord | null>(null);
  const [departments, setDepartments] = useState<DepartmentItem[]>([]);
  const [wards, setWards] = useState<WardItem[]>([]);
  const [assignees, setAssignees] = useState<StaffAssignee[]>([]);

  const [filterStatus, setFilterStatus] = useState("");
  const [filterCategory, setFilterCategory] = useState("");
  const [filterWard, setFilterWard] = useState("");
  const [sortBy, setSortBy] = useState("priority");

  const [nextStatus, setNextStatus] = useState<string>("");
  const [reason, setReason] = useState("");
  const [deptId, setDeptId] = useState("");
  const [assigneeId, setAssigneeId] = useState("");
  const [severity, setSeverity] = useState(0.5);
  const [exposure, setExposure] = useState(0.5);
  const [overrideScore, setOverrideScore] = useState("");
  const [overrideReason, setOverrideReason] = useState("");
  const [publishPublic, setPublishPublic] = useState(true);

  const [mergeReason, setMergeReason] = useState("");
  const [takedownReason, setTakedownReason] = useState("");
  const [evidenceFile, setEvidenceFile] = useState<File | null>(null);
  const [evidenceNote, setEvidenceNote] = useState("");

  const [feedback, setFeedback] = useState<{ type: "ok" | "error"; text: string } | null>(null);

  const canModerate = user.role === "moderator" || user.role === "admin";

  const loadQueueAndMetrics = useCallback(async () => {
    try {
      const [mRes, qRes, dRes, wRes, aRes] = await Promise.all([
        api.getStaffMetrics(token),
        api.getStaffIssues(token, {
          status: filterStatus || undefined,
          category: filterCategory || undefined,
          ward_id: filterWard || undefined,
          sort_by: sortBy,
        }),
        api.getDepartments(token),
        api.getWards(token),
        api.getStaffAssignees(token),
      ]);
      setMetrics(mRes);
      setQueue(qRes.items);
      setDepartments(dRes);
      setWards(wRes);
      setAssignees(aRes);
    } catch (err) {
      setFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Failed to load staff queue",
      });
    }
  }, [filterCategory, filterStatus, filterWard, sortBy, token]);

  useEffect(() => {
    void loadQueueAndMetrics();
  }, [loadQueueAndMetrics, refreshKey]);

  const selectIssue = async (id: string) => {
    setFeedback(null);
    try {
      const detail = await api.getStaffIssueDetail(token, id);
      setSelected(detail);
      const nextOpts = validNextStatuses(detail.status, user.role);
      setNextStatus(nextOpts[0] || "");
      setDeptId(detail.department_id || "");
      setAssigneeId(detail.assignee_id || "");
      setSeverity(detail.severity ?? 0.5);
      setExposure(detail.exposure ?? 0.5);
      setOverrideScore("");
      setOverrideReason("");
      setReason("");
    } catch (err) {
      setFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Failed to inspect issue",
      });
    }
  };

  const handleTransition = async () => {
    if (!selected || !nextStatus) return;
    setFeedback(null);
    try {
      const payload: Record<string, unknown> = {
        new_status: nextStatus,
        expected_version: selected.version || 1,
        reason: reason.trim() || undefined,
        department_id: deptId || undefined,
        assignee_id: assigneeId || undefined,
        severity,
        exposure,
        publish_public: publishPublic,
      };
      if (overrideScore.trim() !== "") {
        payload.priority_override = Number(overrideScore);
        payload.priority_override_reason = overrideReason.trim();
      }
      await api.updateStaffStatus(token, selected.id, payload);
      setFeedback({ type: "ok", text: `Updated ${selected.reference_code} to ${nextStatus}.` });
      await selectIssue(selected.id);
      await loadQueueAndMetrics();
      onMutated();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setFeedback({
          type: "error",
          text: `${err.message} Refreshed latest version.`,
        });
        await selectIssue(selected.id);
      } else {
        setFeedback({
          type: "error",
          text: err instanceof Error ? err.message : "Status update failed",
        });
      }
    }
  };

  const handleMediaReview = async (
    mediaId: string,
    decision: "approved" | "redacted" | "rejected",
    boxes: RedactionBox[]
  ) => {
    if (!selected) return;
    await api.reviewMedia(token, selected.id, mediaId, decision, boxes);
    setFeedback({ type: "ok", text: `Media marked ${decision}.` });
    await selectIssue(selected.id);
    onMutated();
  };

  const handleUploadEvidence = async () => {
    if (!selected || !evidenceFile) return;
    await api.uploadResolutionEvidence(token, selected.id, evidenceFile, evidenceNote);
    setEvidenceFile(null);
    setEvidenceNote("");
    setFeedback({
      type: "ok",
      text: "Resolution evidence uploaded (pending moderator review before public display).",
    });
    await selectIssue(selected.id);
  };

  const handleMerge = async (canonicalId: string) => {
    if (!selected) return;
    const why = mergeReason.trim() || "Verified duplicate of canonical report";
    try {
      await api.mergeIssue(token, selected.id, canonicalId, selected.version || 1, why);
      setFeedback({ type: "ok", text: `Merged ${selected.reference_code} into canonical issue.` });
      setMergeReason("");
      await selectIssue(selected.id);
      await loadQueueAndMetrics();
      onMutated();
    } catch (err) {
      setFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Merge failed",
      });
    }
  };

  const handleUnmerge = async () => {
    if (!selected) return;
    const why = mergeReason.trim() || "Audited merge reversal";
    await api.unmergeIssue(token, selected.id, why);
    setFeedback({ type: "ok", text: `Reversed merge for ${selected.reference_code}.` });
    await selectIssue(selected.id);
    await loadQueueAndMetrics();
    onMutated();
  };

  const handleTakedown = async () => {
    if (!selected || !takedownReason.trim()) return;
    await api.takedownIssue(token, selected.id, takedownReason.trim());
    setTakedownReason("");
    setFeedback({ type: "ok", text: `${selected.reference_code} hidden from public view.` });
    await selectIssue(selected.id);
    await loadQueueAndMetrics();
    onMutated();
  };

  const handleExport = async (format: "csv" | "json") => {
    const content = await api.exportMetricsText(token, format);
    const blob = new Blob([content], {
      type: format === "csv" ? "text/csv;charset=utf-8" : "application/json",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = format === "csv" ? "civicfix-ward-coverage.csv" : "civicfix-metrics.json";
    a.click();
    URL.revokeObjectURL(url);
  };

  const nextChoices = selected ? validNextStatuses(selected.status, user.role) : [];

  return (
    <div>
      {metrics && (
        <>
          <div className="grid-kpi">
            <div className="kpi-card">
              <div className="kpi-label">{t("staff.open")}</div>
              <div className="kpi-value">{metrics.open_count}</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">{t("staff.awaitingReview")}</div>
              <div className="kpi-value">{metrics.awaiting_review_count}</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">{t("staff.inProgress")}</div>
              <div className="kpi-value">{metrics.in_progress_count}</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">{t("staff.resolved7d")}</div>
              <div className="kpi-value">{metrics.resolved_7d_count}</div>
            </div>
          </div>

          <div className="card" style={{ marginBottom: "1rem" }}>
            <div
              style={{
                display: "flex",
                flexWrap: "wrap",
                justifyContent: "space-between",
                alignItems: "center",
                gap: "0.5rem",
              }}
            >
              <div>
                <strong>Operational KPIs</strong>{" "}
                <span style={{ fontSize: "0.82rem", color: "var(--muted)" }}>
                  (Unresolved: {metrics.unresolved_count} / Unique total: {metrics.total_unique_count})
                </span>
              </div>
              <div style={{ display: "flex", gap: "0.5rem" }}>
                <button type="button" className="btn btn-sm" onClick={() => void handleExport("csv")}>
                  {t("staff.exportCsv")}
                </button>
                <button type="button" className="btn btn-sm" onClick={() => void handleExport("json")}>
                  {t("staff.exportJson")}
                </button>
              </div>
            </div>
            <div
              style={{
                display: "flex",
                flexWrap: "wrap",
                gap: "1rem",
                marginTop: "0.6rem",
                fontSize: "0.84rem",
              }}
            >
              <span>
                Median verification:{" "}
                <strong>
                  {metrics.median_verification_hours !== null
                    ? `${metrics.median_verification_hours}h`
                    : "n/a"}
                </strong>{" "}
                (n={metrics.verification_denominator})
              </span>
              <span>
                Median / p90 resolution:{" "}
                <strong>
                  {metrics.median_resolution_hours !== null
                    ? `${metrics.median_resolution_hours}h / ${metrics.p90_resolution_hours}h`
                    : "n/a"}
                </strong>{" "}
                (closed cohort n={metrics.closed_cohort_denominator})
              </span>
              <span>
                Reopened: <strong>{metrics.reopened_percentage}%</strong>
              </span>
              <span>
                Merges: <strong>{metrics.duplicate_merges_count}</strong>
              </span>
              <span>
                Median backlog age:{" "}
                <strong>
                  {metrics.median_backlog_age_hours !== null
                    ? `${metrics.median_backlog_age_hours}h`
                    : "n/a"}
                </strong>
              </span>
            </div>
          </div>
        </>
      )}

      {feedback && (
        <div className={`alert ${feedback.type === "ok" ? "alert-ok" : "alert-error"}`}>
          {feedback.text}
        </div>
      )}

      <div className="grid-2">
        <div className="card">
          <h2 style={{ marginTop: 0, color: "var(--navy)" }}>{t("staff.title")}</h2>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginBottom: "0.75rem" }}>
            <select
              aria-label="Filter status"
              value={filterStatus}
              onChange={(e) => setFilterStatus(e.target.value)}
            >
              <option value="">All statuses</option>
              {ALL_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
            <select
              aria-label="Filter category"
              value={filterCategory}
              onChange={(e) => setFilterCategory(e.target.value)}
            >
              <option value="">All categories</option>
              {ALL_CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
            <select
              aria-label="Filter ward"
              value={filterWard}
              onChange={(e) => setFilterWard(e.target.value)}
            >
              <option value="">All wards</option>
              {wards.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.code} — {w.name}
                </option>
              ))}
            </select>
            <select aria-label="Sort by" value={sortBy} onChange={(e) => setSortBy(e.target.value)}>
              <option value="priority">Sort: Priority</option>
              <option value="age">Sort: Oldest first</option>
              <option value="created_at">Sort: Newest first</option>
            </select>
          </div>

          <div className="issue-list" style={{ maxHeight: "620px", overflowY: "auto" }}>
            {queue.map((item) => (
              <div
                key={item.id}
                role="button"
                tabIndex={0}
                className={`issue-row ${selected?.id === item.id ? "selected" : ""}`}
                onClick={() => void selectIssue(item.id)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") void selectIssue(item.id);
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", gap: "0.4rem" }}>
                  <strong>
                    {item.reference_code} · {t(`categories.${item.category}`)}
                  </strong>
                  <span className={`badge badge-${item.status}`}>{item.status}</span>
                </div>
                <div style={{ fontSize: "0.84rem", marginTop: "0.25rem" }}>
                  {item.description.slice(0, 120)}
                </div>
                <div style={{ fontSize: "0.76rem", color: "var(--muted)", marginTop: "0.25rem" }}>
                  Priority {item.priority_score} · {item.ward_name || "No ward"}
                  {item.ward_ambiguous ? " (Boundary review)" : ""} · v{item.version}
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="card">
          <h2 style={{ marginTop: 0, color: "var(--navy)" }}>{t("staff.reviewPanel")}</h2>
          {!selected ? (
            <p style={{ color: "var(--muted)" }}>{t("staff.selectIssuePrompt")}</p>
          ) : (
            <div>
              <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.4rem" }}>
                <strong>
                  {selected.reference_code} · v{selected.version}
                </strong>
                <div style={{ display: "flex", gap: "0.35rem" }}>
                  <span className={`badge badge-${selected.status}`}>{selected.status}</span>
                  <span className="badge">{selected.visibility}</span>
                </div>
              </div>
              <p>{selected.description}</p>
              <p style={{ fontSize: "0.82rem", color: "var(--muted)" }}>
                Exact GPS: {selected.lat?.toFixed(5)}, {selected.lon?.toFixed(5)} · Ward:{" "}
                {selected.ward_name || "Unmatched"}{" "}
                {selected.ward_ambiguous ? "⚠️ Ambiguous boundary" : ""}
              </p>

              {selected.media.map((m) => (
                <MediaRedactionCanvas
                  key={m.id}
                  media={m}
                  canModerate={canModerate}
                  onReview={handleMediaReview}
                />
              ))}

              {nextChoices.length > 0 && (
                <div className="card" style={{ boxShadow: "none", marginBottom: "0.75rem" }}>
                  <h4 style={{ margin: "0 0 0.5rem" }}>{t("staff.transitionStatus")}</h4>
                  <div className="field">
                    <label>Next Status</label>
                    <select value={nextStatus} onChange={(e) => setNextStatus(e.target.value)}>
                      {nextChoices.map((s) => (
                        <option key={s} value={s}>
                          {s}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="field">
                    <label>Department</label>
                    <select value={deptId} onChange={(e) => setDeptId(e.target.value)}>
                      <option value="">Keep current</option>
                      {departments.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.name}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="field">
                    <label>Assignee</label>
                    <select value={assigneeId} onChange={(e) => setAssigneeId(e.target.value)}>
                      <option value="">Unassigned</option>
                      {assignees.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.display_name} ({a.role})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.5rem" }}>
                    <div className="field">
                      <label>Severity ({severity.toFixed(2)})</label>
                      <input
                        type="range"
                        min={0}
                        max={1}
                        step={0.05}
                        value={severity}
                        onChange={(e) => setSeverity(Number(e.target.value))}
                      />
                    </div>
                    <div className="field">
                      <label>Exposure ({exposure.toFixed(2)})</label>
                      <input
                        type="range"
                        min={0}
                        max={1}
                        step={0.05}
                        value={exposure}
                        onChange={(e) => setExposure(Number(e.target.value))}
                      />
                    </div>
                  </div>
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.5rem" }}>
                    <div className="field">
                      <label>Priority Override (optional)</label>
                      <input
                        type="number"
                        min={0}
                        max={100}
                        placeholder="e.g. 90"
                        value={overrideScore}
                        onChange={(e) => setOverrideScore(e.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label>Override Reason</label>
                      <input
                        type="text"
                        placeholder="Logged reason"
                        value={overrideReason}
                        onChange={(e) => setOverrideReason(e.target.value)}
                      />
                    </div>
                  </div>
                  <div className="field">
                    <label>Audit Reason / Note</label>
                    <input
                      type="text"
                      placeholder="Required for reject/reopen; recommended for all transitions"
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                    />
                  </div>
                  {nextStatus === "verified" && (
                    <label style={{ display: "flex", gap: "0.4rem", marginBottom: "0.6rem", fontSize: "0.85rem" }}>
                      <input
                        type="checkbox"
                        checked={publishPublic}
                        onChange={(e) => setPublishPublic(e.target.checked)}
                      />
                      Publish coarsened pin to public map (if reporter consented)
                    </label>
                  )}
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    onClick={() => void handleTransition()}
                  >
                    Apply Transition (v{selected.version})
                  </button>
                </div>
              )}

              <div className="card" style={{ boxShadow: "none", marginBottom: "0.75rem" }}>
                <h4 style={{ margin: "0 0 0.5rem" }}>{t("staff.attachEvidence")}</h4>
                <input
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  onChange={(e: ChangeEvent<HTMLInputElement>) =>
                    setEvidenceFile(e.target.files?.[0] || null)
                  }
                />
                <input
                  type="text"
                  placeholder="Repair completion note"
                  value={evidenceNote}
                  onChange={(e) => setEvidenceNote(e.target.value)}
                  style={{ width: "100%", marginTop: "0.4rem", padding: "0.4rem" }}
                />
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  style={{ marginTop: "0.45rem" }}
                  disabled={!evidenceFile}
                  onClick={() => void handleUploadEvidence()}
                >
                  Upload Evidence
                </button>
              </div>

              {canModerate && selected.duplicate_candidates && selected.duplicate_candidates.length > 0 && (
                <div className="card" style={{ boxShadow: "none", marginBottom: "0.75rem" }}>
                  <h4 style={{ margin: "0 0 0.4rem" }}>Nearby Exact Duplicate Candidates</h4>
                  <input
                    type="text"
                    placeholder="Merge reason (e.g. Same pothole at Gate 3)"
                    value={mergeReason}
                    onChange={(e) => setMergeReason(e.target.value)}
                    style={{ width: "100%", marginBottom: "0.5rem", padding: "0.4rem" }}
                  />
                  {selected.duplicate_candidates.map((cand) => (
                    <div key={cand.issue_id} className="issue-row" style={{ marginBottom: "0.4rem" }}>
                      <div style={{ display: "flex", justifyContent: "space-between" }}>
                        <strong>
                          {cand.reference_code} ({cand.distance_m}m)
                        </strong>
                        <span className="badge">Score {cand.score.toFixed(2)}</span>
                      </div>
                      <div style={{ fontSize: "0.82rem", margin: "0.2rem 0" }}>{cand.summary}</div>
                      {(selected.status === "submitted" || selected.status === "verified") && (
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          onClick={() => void handleMerge(cand.issue_id)}
                        >
                          {t("staff.mergeBtn")}
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {canModerate && selected.status === "merged" && (
                <div className="card" style={{ boxShadow: "none", marginBottom: "0.75rem" }}>
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => void handleUnmerge()}>
                    Reverse Merge
                  </button>
                </div>
              )}

              {canModerate && selected.visibility === "public" && (
                <div className="card" style={{ boxShadow: "none", marginBottom: "0.75rem" }}>
                  <h4 style={{ margin: "0 0 0.4rem" }}>Public Content Takedown</h4>
                  <div style={{ display: "flex", gap: "0.4rem" }}>
                    <input
                      type="text"
                      placeholder="Mandatory takedown reason"
                      value={takedownReason}
                      onChange={(e) => setTakedownReason(e.target.value)}
                      style={{ flex: 1, padding: "0.4rem" }}
                    />
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      disabled={!takedownReason.trim()}
                      onClick={() => void handleTakedown()}
                    >
                      Hide
                    </button>
                  </div>
                </div>
              )}

              <div>
                <h4 style={{ marginBottom: "0.3rem" }}>Audit History</h4>
                <ul className="timeline">
                  {selected.events.map((ev) => (
                    <li key={ev.id}>
                      <strong>{ev.event_type}</strong> {ev.old_status || "—"} →{" "}
                      {ev.new_status || "—"} ({ev.actor_role})
                      {ev.reason && <div>{ev.reason}</div>}
                      <div style={{ fontSize: "0.75rem", color: "var(--muted)" }}>
                        {new Date(ev.created_at).toLocaleString()}
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
