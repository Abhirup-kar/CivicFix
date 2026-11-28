import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "./lib/api";
import { clearDraftsForAccount, syncDraftQueue } from "./lib/offlineDrafts";
import type {
  AuthUser,
  DemoAccount,
  NotificationItem,
  NotificationPreference,
} from "./types";
import { AdminPanelView } from "./components/AdminPanelView";
import { MyReportsView } from "./components/MyReportsView";
import { PublicMapView } from "./components/PublicMapView";
import { ReportFormView } from "./components/ReportFormView";
import { StaffDashboardView } from "./components/StaffDashboardView";

type TabId = "map" | "report" | "my_reports" | "staff" | "admin";

export function App() {
  const { t, i18n } = useTranslation();
  const [accounts, setAccounts] = useState<DemoAccount[]>([]);
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [tab, setTab] = useState<TabId>("map");
  const [isOnline, setIsOnline] = useState<boolean>(
    typeof navigator !== "undefined" ? navigator.onLine : true
  );
  const [refreshKey, setRefreshKey] = useState(0);

  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [notifOpen, setNotifOpen] = useState(false);
  const [notifPrefs, setNotifPrefs] = useState<NotificationPreference>({
    in_app_enabled: true,
    push_enabled: false,
    email_enabled: false,
    push_token: null,
  });
  const [privacyOpen, setPrivacyOpen] = useState(false);

  const loginAs = useCallback(async (authSubject: string) => {
    const res = await api.devLogin(authSubject);
    setToken(res.access_token);
    setUser(res.user);
    setTab((prev) => {
      if (prev === "staff" && res.user.role === "citizen") return "map";
      if (prev === "admin" && res.user.role !== "admin") return "map";
      return prev;
    });
  }, []);

  useEffect(() => {
    api
      .getDemoAccounts()
      .then((list) => {
        setAccounts(list);
        const preferred =
          list.find((a) => a.auth_subject === "citizen@pilot.local") || list[0];
        if (preferred) {
          void loginAs(preferred.auth_subject);
        }
      })
      .catch(() => {
        // Ignore if offline on boot
      });
  }, [loginAs]);

  const refreshNotifications = useCallback(async () => {
    if (!token || !isOnline) return;
    try {
      const [items, prefs] = await Promise.all([
        api.getNotifications(token),
        api.getNotificationPrefs(token),
      ]);
      setNotifications(items);
      setNotifPrefs(prefs);
    } catch {
      // Ignore transient errors
    }
  }, [isOnline, token]);

  useEffect(() => {
    void refreshNotifications();
  }, [refreshNotifications, refreshKey]);

  useEffect(() => {
    const handleOnline = () => {
      setIsOnline(true);
      if (user && token) {
        void syncDraftQueue(user.auth_subject, token).then((res) => {
          if (res.syncedRefs.length > 0) setRefreshKey((k) => k + 1);
        });
      }
    };
    const handleOffline = () => setIsOnline(false);
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, [token, user]);

  const handlePersonaChange = async (newSubject: string) => {
    if (user) {
      // Clear previous account's offline drafts on shared devices if logging out/switching
      await clearDraftsForAccount(user.auth_subject);
    }
    await loginAs(newSubject);
    setRefreshKey((k) => k + 1);
  };

  const handleMarkRead = async (id: string) => {
    if (!token) return;
    await api.markNotificationRead(token, id);
    await refreshNotifications();
  };

  const handlePrefToggle = async (field: "in_app_enabled" | "push_enabled" | "email_enabled") => {
    if (!token) return;
    const next = {
      ...notifPrefs,
      [field]: !notifPrefs[field],
      push_token:
        field === "push_enabled" && !notifPrefs.push_enabled
          ? "web-in-app-opt-in"
          : notifPrefs.push_token,
    };
    const saved = await api.updateNotificationPrefs(token, next);
    setNotifPrefs(saved);
  };

  const unreadCount = notifications.filter((n) => !n.read_at).length;
  const isStaff =
    user && (user.role === "moderator" || user.role === "department_staff" || user.role === "admin");

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <img src="/icon.svg" alt="CivicFix emblem" width={32} height={32} />
          <div>
            <div className="brand-title">{t("appName")}</div>
            <div className="brand-sub">{t("tagline")}</div>
          </div>
        </div>

        <div className="topbar-controls">
          <span className={`status-pill ${isOnline ? "online" : "offline"}`}>
            {isOnline ? t("common.online") : t("common.offline")}
          </span>

          <select
            aria-label={t("common.language")}
            value={i18n.language}
            onChange={(e) => void i18n.changeLanguage(e.target.value)}
          >
            <option value="en">English</option>
            <option value="bn">বাংলা</option>
            <option value="hi">हिन्दी</option>
          </select>

          {accounts.length > 0 && (
            <select
              aria-label={t("common.persona")}
              value={user?.auth_subject || ""}
              onChange={(e) => void handlePersonaChange(e.target.value)}
            >
              {accounts.map((a) => (
                <option key={a.auth_subject} value={a.auth_subject}>
                  {a.display_name} [{a.tenant_slug}]
                </option>
              ))}
            </select>
          )}

          {user && (
            <button type="button" onClick={() => setNotifOpen(true)}>
              {t("common.notifications")} ({unreadCount})
            </button>
          )}

          <button type="button" onClick={() => setPrivacyOpen(true)}>
            {t("common.privacyPolicy")}
          </button>
        </div>
      </header>

      <nav className="main-nav" aria-label="Primary navigation">
        <button
          type="button"
          className={`nav-tab ${tab === "map" ? "active" : ""}`}
          onClick={() => setTab("map")}
        >
          {t("nav.map")}
        </button>
        {user && (
          <>
            <button
              type="button"
              className={`nav-tab ${tab === "report" ? "active" : ""}`}
              onClick={() => setTab("report")}
            >
              {t("nav.report")}
            </button>
            <button
              type="button"
              className={`nav-tab ${tab === "my_reports" ? "active" : ""}`}
              onClick={() => setTab("my_reports")}
            >
              {t("nav.myReports")}
            </button>
          </>
        )}
        {isStaff && (
          <button
            type="button"
            className={`nav-tab ${tab === "staff" ? "active" : ""}`}
            onClick={() => setTab("staff")}
          >
            {t("nav.staff")}
          </button>
        )}
        {user?.role === "admin" && (
          <button
            type="button"
            className={`nav-tab ${tab === "admin" ? "active" : ""}`}
            onClick={() => setTab("admin")}
          >
            {t("nav.admin")}
          </button>
        )}
      </nav>

      <main className="main-content">
        <div className="safety-banner" role="note">
          <strong>{t("safety.title")}:</strong> {t("safety.body")}
        </div>

        {tab === "map" && <PublicMapView token={token} user={user} refreshKey={refreshKey} />}

        {tab === "report" && user && token && (
          <ReportFormView
            token={token}
            user={user}
            isOnline={isOnline}
            onSubmitted={() => {
              setRefreshKey((k) => k + 1);
            }}
          />
        )}

        {tab === "my_reports" && user && token && (
          <MyReportsView
            token={token}
            user={user}
            isOnline={isOnline}
            refreshKey={refreshKey}
            onChanged={() => setRefreshKey((k) => k + 1)}
          />
        )}

        {tab === "staff" && isStaff && user && token && (
          <StaffDashboardView
            token={token}
            user={user}
            refreshKey={refreshKey}
            onMutated={() => setRefreshKey((k) => k + 1)}
          />
        )}

        {tab === "admin" && user?.role === "admin" && token && <AdminPanelView token={token} />}
      </main>

      {notifOpen && (
        <div className="drawer-backdrop" onClick={() => setNotifOpen(false)}>
          <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <h3 style={{ margin: 0 }}>{t("common.notifications")}</h3>
              <button type="button" className="btn btn-sm" onClick={() => setNotifOpen(false)}>
                Close
              </button>
            </div>
            <div className="card" style={{ boxShadow: "none", margin: "0.75rem 0" }}>
              <strong style={{ fontSize: "0.86rem" }}>Delivery Preferences (Opt-In)</strong>
              <div style={{ display: "flex", flexDirection: "column", gap: "0.35rem", marginTop: "0.4rem", fontSize: "0.85rem" }}>
                <label>
                  <input
                    type="checkbox"
                    checked={notifPrefs.in_app_enabled}
                    onChange={() => void handlePrefToggle("in_app_enabled")}
                  />{" "}
                  In-app inbox
                </label>
                <label>
                  <input
                    type="checkbox"
                    checked={notifPrefs.push_enabled}
                    onChange={() => void handlePrefToggle("push_enabled")}
                  />{" "}
                  Push alerts (without sensitive coordinates or descriptions)
                </label>
                <label>
                  <input
                    type="checkbox"
                    checked={notifPrefs.email_enabled}
                    onChange={() => void handlePrefToggle("email_enabled")}
                  />{" "}
                  Email status summaries
                </label>
              </div>
            </div>

            {notifications.length === 0 ? (
              <p style={{ color: "var(--muted)" }}>No notifications yet.</p>
            ) : (
              <div className="issue-list">
                {notifications.map((n) => (
                  <div key={n.id} className="issue-row">
                    <div style={{ display: "flex", justifyContent: "space-between" }}>
                      <strong>{n.title}</strong>
                      {!n.read_at && <span className="badge badge-submitted">New</span>}
                    </div>
                    <div style={{ fontSize: "0.86rem", margin: "0.2rem 0" }}>{n.body}</div>
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.75rem", color: "var(--muted)" }}>
                      <span>{new Date(n.created_at).toLocaleString()}</span>
                      {!n.read_at && (
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => void handleMarkRead(n.id)}
                        >
                          Mark read
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {privacyOpen && (
        <div className="drawer-backdrop" onClick={() => setPrivacyOpen(false)}>
          <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <h3 style={{ margin: 0 }}>{t("common.privacyPolicy")}</h3>
              <button type="button" className="btn btn-sm" onClick={() => setPrivacyOpen(false)}>
                Close
              </button>
            </div>
            <p style={{ fontSize: "0.9rem" }}>
              <strong>Data Minimization & Default Privacy:</strong> CivicFix collects only the
              category, description, map pin, and optional photograph needed to route and track local
              infrastructure defects. All newly submitted reports remain <strong>private</strong>{" "}
              until reviewed by an authorised moderator.
            </p>
            <p style={{ fontSize: "0.9rem" }}>
              <strong>Photo & Location Protection:</strong> Uploaded images are decoded, stripped of
              EXIF/GPS tags, and quarantined before review. Moderators blur faces, number plates,
              and private identifiers before any image becomes public. Public maps show coarsened
              coordinates (~30m grid), never reporter names or contact details.
            </p>
            <p style={{ fontSize: "0.9rem" }}>
              <strong>Retention & Takedown:</strong> Rejected media originals are deleted upon
              rejection. Published issues can be hidden via moderated takedown and corrected with an
              immutable audit log.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}

export default App;
