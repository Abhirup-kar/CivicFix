import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../lib/api";
import {
  deleteDraft,
  listDrafts,
  syncDraftQueue,
  type OfflineDraft,
} from "../lib/offlineDrafts";
import type { AuthUser, IssueRecord } from "../types";

export function MyReportsView({
  token,
  user,
  isOnline,
  refreshKey,
  onChanged,
}: {
  token: string;
  user: AuthUser;
  isOnline: boolean;
  refreshKey: number;
  onChanged: () => void;
}) {
  const { t } = useTranslation();
  const [reports, setReports] = useState<IssueRecord[]>([]);
  const [drafts, setDrafts] = useState<OfflineDraft[]>([]);
  const [syncMsg, setSyncMsg] = useState<string | null>(null);
  const [reopenTarget, setReopenTarget] = useState<string | null>(null);
  const [reopenReason, setReopenReason] = useState("");
  const [loading, setLoading] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const localDrafts = await listDrafts(user.auth_subject);
      setDrafts(localDrafts);
      if (isOnline) {
        const res = await api.getMyIssues(token);
        setReports(res.items);
      }
    } finally {
      setLoading(false);
    }
  }, [isOnline, token, user.auth_subject]);

  useEffect(() => {
    void loadAll();
  }, [loadAll, refreshKey]);

  const handleSyncDrafts = async () => {
    setSyncMsg(null);
    const result = await syncDraftQueue(user.auth_subject, token, api.submitIssue, true);
    if (result.syncedRefs.length > 0) {
      setSyncMsg(`Synced reports: ${result.syncedRefs.join(", ")}`);
      onChanged();
    } else if (result.failedCount > 0) {
      setSyncMsg(`${result.failedCount} draft(s) could not be synced yet.`);
    }
    await loadAll();
  };

  const handleDeleteDraft = async (id: string) => {
    await deleteDraft(id);
    await loadAll();
  };

  const handleReopenRequest = async (issueId: string) => {
    if (!reopenReason.trim()) return;
    await api.requestReopen(token, issueId, reopenReason.trim());
    setReopenTarget(null);
    setReopenReason("");
    await loadAll();
  };

  return (
    <div style={{ display: "grid", gap: "1rem" }}>
      <div className="card">
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            justifyContent: "space-between",
            alignItems: "center",
            gap: "0.5rem",
          }}
        >
          <h2 style={{ margin: 0, color: "var(--navy)" }}>{t("myReports.draftsTitle")}</h2>
          {drafts.length > 0 && (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={!isOnline}
              onClick={() => void handleSyncDrafts()}
            >
              {t("myReports.syncNow")} ({drafts.length})
            </button>
          )}
        </div>

        {syncMsg && (
          <div className="alert alert-info" style={{ marginTop: "0.75rem" }}>
            {syncMsg}
          </div>
        )}

        {drafts.length === 0 ? (
          <p style={{ color: "var(--muted)", marginBottom: 0 }}>{t("myReports.noDrafts")}</p>
        ) : (
          <div className="issue-list" style={{ marginTop: "0.75rem" }}>
            {drafts.map((d) => (
              <div key={d.id} className="issue-row">
                <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.4rem" }}>
                  <strong>{t(`categories.${d.category}`)}</strong>
                  <span className="badge badge-in_progress">
                    {t("myReports.notSubmittedBadge")} · {d.status}
                  </span>
                </div>
                <p style={{ margin: "0.3rem 0", fontSize: "0.9rem" }}>{d.description}</p>
                {d.lastError && (
                  <p style={{ margin: "0.2rem 0", fontSize: "0.8rem", color: "var(--danger)" }}>
                    Last error: {d.lastError}
                  </p>
                )}
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: "0.78rem", color: "var(--muted)" }}>
                  <span>Idempotency key: {d.idempotencyKey.slice(0, 8)}…</span>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => void handleDeleteDraft(d.id)}
                  >
                    {t("myReports.deleteDraft")}
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="card">
        <h2 style={{ marginTop: 0, color: "var(--navy)" }}>{t("myReports.title")}</h2>
        {loading && <p>{t("common.loading")}</p>}
        {!loading && reports.length === 0 ? (
          <p style={{ color: "var(--muted)" }}>{t("myReports.noReports")}</p>
        ) : (
          <div className="issue-list">
            {reports.map((rep) => (
              <div key={rep.id} className="card" style={{ boxShadow: "none" }}>
                <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
                  <div>
                    <strong style={{ fontSize: "1.05rem", color: "var(--navy)" }}>
                      {rep.reference_code}
                    </strong>{" "}
                    · <span>{t(`categories.${rep.category}`)}</span>
                  </div>
                  <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
                    <span className={`badge badge-${rep.status}`}>
                      {t(`statuses.${rep.status}`)}
                    </span>
                    <span className="badge">{rep.visibility}</span>
                  </div>
                </div>

                {rep.merged_into && (
                  <div className="alert alert-info" style={{ marginTop: "0.6rem" }}>
                    {t("myReports.mergedBanner", {
                      ref: rep.merged_into.canonical_reference_code,
                      status: t(`statuses.${rep.merged_into.canonical_status}`),
                    })}
                  </div>
                )}

                <p style={{ margin: "0.5rem 0" }}>{rep.description}</p>
                <div style={{ fontSize: "0.8rem", color: "var(--muted)" }}>
                  Ward: {rep.ward_name || "Under review"} · Department:{" "}
                  {rep.department_name || "Unassigned"} · Submitted:{" "}
                  {new Date(rep.created_at).toLocaleString()}
                </div>

                {rep.media.length > 0 && (
                  <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginTop: "0.6rem" }}>
                    {rep.media.map((m) => (
                      <div key={m.id}>
                        <img
                          src={m.thumb_url || m.url}
                          alt={`${rep.reference_code} ${m.kind}`}
                          style={{
                            width: "120px",
                            height: "90px",
                            objectFit: "cover",
                            borderRadius: "6px",
                            border: "1px solid var(--border)",
                          }}
                        />
                        <div style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
                          {m.kind === "resolution_evidence" ? "Evidence" : "Photo"} ({m.review_state})
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                <details style={{ marginTop: "0.65rem" }}>
                  <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: "0.86rem" }}>
                    Timeline ({rep.events.length})
                  </summary>
                  <ul className="timeline">
                    {rep.events.map((ev) => (
                      <li key={ev.id}>
                        <strong>{ev.new_status || ev.event_type}</strong>{" "}
                        <span style={{ color: "var(--muted)" }}>({ev.actor_role})</span>
                        {ev.reason && <div>{ev.reason}</div>}
                        <div style={{ fontSize: "0.75rem", color: "var(--muted)" }}>
                          {new Date(ev.created_at).toLocaleString()}
                        </div>
                      </li>
                    ))}
                  </ul>
                </details>

                {(rep.status === "resolved" || rep.status === "closed") && !rep.reopen_requested && (
                  <div style={{ marginTop: "0.65rem" }}>
                    {reopenTarget === rep.id ? (
                      <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                        <input
                          type="text"
                          placeholder={t("myReports.reopenReasonPlaceholder")}
                          value={reopenReason}
                          onChange={(e) => setReopenReason(e.target.value)}
                          style={{ flex: 1, minWidth: "200px", padding: "0.4rem" }}
                        />
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          onClick={() => void handleReopenRequest(rep.id)}
                        >
                          {t("myReports.submitReopen")}
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => setReopenTarget(null)}
                        >
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => setReopenTarget(rep.id)}
                      >
                        {t("myReports.reopenPrompt")}
                      </button>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
