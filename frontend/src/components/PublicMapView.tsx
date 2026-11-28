import { useCallback, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { MapContainer, Marker, Polygon, Popup, TileLayer } from "react-leaflet";
import { api } from "../lib/api";
import type { AuthUser, HeatmapCell, IssueCategory, IssueRecord } from "../types";
import { createCategoryIcon, createClusterIcon, MapZoomTracker } from "./MapHelpers";

const CATEGORIES: IssueCategory[] = [
  "pothole",
  "garbage",
  "streetlight",
  "waterlogging",
  "footpath",
  "other",
];
const PUBLIC_STATUSES = ["verified", "assigned", "in_progress", "resolved", "closed"];

interface ClusterBucket {
  id: string;
  lat: number;
  lon: number;
  items: IssueRecord[];
}

export function PublicMapView({
  token,
  user,
  refreshKey,
}: {
  token: string | null;
  user: AuthUser | null;
  refreshKey: number;
}) {
  const { t } = useTranslation();
  const [issues, setIssues] = useState<IssueRecord[]>([]);
  const [heatmapCells, setHeatmapCells] = useState<HeatmapCell[]>([]);
  const [heatmapNote, setHeatmapNote] = useState("");
  const [category, setCategory] = useState("");
  const [status, setStatus] = useState("");
  const [showHeatmap, setShowHeatmap] = useState(false);
  const [listMode, setListMode] = useState(false);
  const [zoom, setZoom] = useState(13);
  const [selected, setSelected] = useState<IssueRecord | null>(null);
  const [followLoading, setFollowLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const tenantSlug = user?.tenant_slug || "kolkata-pilot";

  const loadData = useCallback(async () => {
    setError(null);
    try {
      const [pubRes, heatRes] = await Promise.all([
        api.getPublicIssues({
          category: category || undefined,
          status: status || undefined,
          tenant_slug: tenantSlug,
        }),
        api.getPublicHeatmap({
          category: category || undefined,
          tenant_slug: tenantSlug,
        }),
      ]);
      setIssues(pubRes.items);
      setHeatmapCells(heatRes.cells);
      setHeatmapNote(heatRes.note);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load public issues");
    }
  }, [category, status, tenantSlug]);

  useEffect(() => {
    void loadData();
  }, [loadData, refreshKey]);

  const openDetail = async (issue: IssueRecord) => {
    try {
      const detail = await api.getIssueDetail(issue.id, token);
      setSelected(detail);
    } catch {
      setSelected(issue);
    }
  };

  const handleToggleFollow = async (issue: IssueRecord) => {
    if (!token) return;
    setFollowLoading(true);
    try {
      const res = issue.is_following
        ? await api.unfollowIssue(token, issue.id)
        : await api.followIssue(token, issue.id);
      setSelected((prev) =>
        prev && prev.id === issue.id
          ? { ...prev, is_following: res.following, follower_count: res.follower_count }
          : prev
      );
      await loadData();
    } finally {
      setFollowLoading(false);
    }
  };

  // Zoom-dependent simple spatial clustering when zoomed out
  const clusters = useMemo<ClusterBucket[]>(() => {
    const valid = issues.filter((i) => i.public_lat !== null && i.public_lon !== null);
    if (zoom >= 15) {
      return valid.map((item) => ({
        id: item.id,
        lat: item.public_lat!,
        lon: item.public_lon!,
        items: [item],
      }));
    }
    const gridDeg = zoom <= 11 ? 0.025 : zoom <= 13 ? 0.008 : 0.003;
    const map = new Map<string, ClusterBucket>();
    for (const item of valid) {
      const gx = Math.round(item.public_lat! / gridDeg);
      const gy = Math.round(item.public_lon! / gridDeg);
      const key = `${gx}:${gy}`;
      const existing = map.get(key);
      if (existing) {
        existing.items.push(item);
        existing.lat =
          existing.items.reduce((acc, x) => acc + x.public_lat!, 0) / existing.items.length;
        existing.lon =
          existing.items.reduce((acc, x) => acc + x.public_lon!, 0) / existing.items.length;
      } else {
        map.set(key, {
          id: key,
          lat: item.public_lat!,
          lon: item.public_lon!,
          items: [item],
        });
      }
    }
    return Array.from(map.values());
  }, [issues, zoom]);

  return (
    <div>
      <div className="card" style={{ marginBottom: "1rem" }}>
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            justifyContent: "space-between",
            alignItems: "center",
            gap: "0.75rem",
          }}
        >
          <div>
            <h2 style={{ margin: 0, color: "var(--navy)" }}>{t("map.title")}</h2>
            <p style={{ margin: "0.2rem 0 0", color: "var(--muted)", fontSize: "0.88rem" }}>
              {t("map.subtitle")}
            </p>
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", alignItems: "center" }}>
            <select
              aria-label={t("map.allCategories")}
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            >
              <option value="">{t("map.allCategories")}</option>
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {t(`categories.${c}`)}
                </option>
              ))}
            </select>

            <select
              aria-label={t("map.allStatuses")}
              value={status}
              onChange={(e) => setStatus(e.target.value)}
            >
              <option value="">{t("map.allStatuses")}</option>
              {PUBLIC_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {t(`statuses.${s}`)}
                </option>
              ))}
            </select>

            <label style={{ display: "inline-flex", alignItems: "center", gap: "0.35rem", fontSize: "0.88rem" }}>
              <input
                type="checkbox"
                checked={showHeatmap}
                onChange={(e) => setShowHeatmap(e.target.checked)}
              />
              {t("map.showHeatmap")}
            </label>

            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setListMode((v) => !v)}
            >
              {listMode ? t("map.mapView") : t("map.listView")}
            </button>
          </div>
        </div>
      </div>

      {error && <div className="alert alert-error">{error}</div>}

      {showHeatmap && (
        <div className="alert alert-info">
          <strong>{t("map.showHeatmap")}:</strong> {t("map.suppressedNote")} {heatmapNote}
          <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginTop: "0.45rem" }}>
            {heatmapCells.map((cell) => (
              <span key={cell.ward_id} className="badge">
                {cell.ward_code}:{" "}
                {cell.suppressed ? "Suppressed (<3)" : `${cell.count ?? 0} verified`}
              </span>
            ))}
          </div>
        </div>
      )}

      <div className="grid-2">
        <div>
          {!listMode ? (
            <div className="map-container">
              <MapContainer
                center={[22.502, 88.371]}
                zoom={13}
                style={{ height: "100%", width: "100%" }}
              >
                <TileLayer
                  attribution="&copy; OpenStreetMap contributors"
                  url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                />
                <MapZoomTracker onZoomChange={setZoom} />

                {showHeatmap &&
                  heatmapCells.map((cell) => {
                    const positions = cell.geojson.coordinates[0].map(
                      ([lng, lat]) => [lat, lng] as [number, number]
                    );
                    const count = cell.count ?? 0;
                    const fillOpacity = cell.suppressed ? 0.1 : Math.min(0.45, 0.1 + count * 0.08);
                    return (
                      <Polygon
                        key={cell.ward_id}
                        positions={positions}
                        pathOptions={{
                          color: "#0f2942",
                          weight: 1.5,
                          fillColor: cell.suppressed ? "#94a3b8" : "#0d7c75",
                          fillOpacity,
                        }}
                      >
                        <Popup>
                          <strong>{cell.ward_name}</strong>
                          <div>
                            {cell.suppressed
                              ? "Suppressed (<3 verified)"
                              : `${count} verified issues`}
                          </div>
                        </Popup>
                      </Polygon>
                    );
                  })}

                {clusters.map((bucket) =>
                  bucket.items.length === 1 ? (
                    <Marker
                      key={bucket.id}
                      position={[bucket.lat, bucket.lon]}
                      icon={createCategoryIcon(bucket.items[0].category)}
                      eventHandlers={{
                        click: () => void openDetail(bucket.items[0]),
                      }}
                    >
                      <Popup>
                        <strong>{bucket.items[0].reference_code}</strong> —{" "}
                        {t(`categories.${bucket.items[0].category}`)}
                        <div style={{ fontSize: "0.82rem", marginTop: "0.25rem" }}>
                          {bucket.items[0].description.slice(0, 90)}
                        </div>
                      </Popup>
                    </Marker>
                  ) : (
                    <Marker
                      key={bucket.id}
                      position={[bucket.lat, bucket.lon]}
                      icon={createClusterIcon(bucket.items.length)}
                      eventHandlers={{
                        click: () => void openDetail(bucket.items[0]),
                      }}
                    >
                      <Popup>
                        <strong>{bucket.items.length} approved issues nearby</strong>
                        <ul style={{ paddingLeft: "1rem", margin: "0.3rem 0" }}>
                          {bucket.items.slice(0, 5).map((item) => (
                            <li key={item.id}>
                              <button
                                type="button"
                                className="btn btn-sm"
                                style={{ padding: "0.1rem 0.35rem", marginBottom: "0.2rem" }}
                                onClick={() => void openDetail(item)}
                              >
                                {item.reference_code} ({t(`categories.${item.category}`)})
                              </button>
                            </li>
                          ))}
                        </ul>
                      </Popup>
                    </Marker>
                  )
                )}
              </MapContainer>
            </div>
          ) : (
            <div className="card">
              <p style={{ marginTop: 0, fontSize: "0.86rem", color: "var(--muted)" }}>
                {t("map.attribution")}
              </p>
              <div className="issue-list">
                {issues.map((issue) => (
                  <button
                    key={issue.id}
                    type="button"
                    className="issue-row"
                    style={{ textAlign: "left" }}
                    onClick={() => void openDetail(issue)}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", gap: "0.5rem" }}>
                      <strong>
                        {issue.reference_code} · {t(`categories.${issue.category}`)}
                      </strong>
                      <span className={`badge badge-${issue.status}`}>
                        {t(`statuses.${issue.status}`)}
                      </span>
                    </div>
                    <div style={{ fontSize: "0.86rem", marginTop: "0.25rem" }}>
                      {issue.description}
                    </div>
                    <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginTop: "0.25rem" }}>
                      {issue.ward_name || "Unassigned Ward"} · {issue.landmark || "No landmark"}
                    </div>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Accessible side list always present for quick browsing and screen readers */}
        <div className="card" aria-label="Approved issue list">
          <h3 style={{ marginTop: 0, color: "var(--navy)" }}>
            {t("map.listView")} ({issues.length})
          </h3>
          {issues.length === 0 ? (
            <p style={{ color: "var(--muted)" }}>{t("map.noPublicIssues")}</p>
          ) : (
            <div className="issue-list" style={{ maxHeight: "380px", overflowY: "auto" }}>
              {issues.map((issue) => (
                <div
                  key={issue.id}
                  role="button"
                  tabIndex={0}
                  className={`issue-row ${selected?.id === issue.id ? "selected" : ""}`}
                  onClick={() => void openDetail(issue)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") void openDetail(issue);
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", gap: "0.5rem" }}>
                    <strong>{issue.reference_code}</strong>
                    <span className={`badge badge-${issue.status}`}>
                      {t(`statuses.${issue.status}`)}
                    </span>
                  </div>
                  <div style={{ fontSize: "0.84rem", fontWeight: 600, color: "var(--teal-dark)" }}>
                    {t(`categories.${issue.category}`)}
                  </div>
                  <div style={{ fontSize: "0.85rem", marginTop: "0.2rem" }}>
                    {issue.description.slice(0, 120)}
                  </div>
                  <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginTop: "0.25rem" }}>
                    {issue.ward_name || "Ward pending"} · {issue.follower_count} {t("map.followers")}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {selected && (
        <div
          className="drawer-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label={`Issue ${selected.reference_code}`}
          onClick={() => setSelected(null)}
        >
          <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <h3 style={{ margin: 0, color: "var(--navy)" }}>{selected.reference_code}</h3>
              <button type="button" className="btn btn-sm" onClick={() => setSelected(null)}>
                Close
              </button>
            </div>
            <div style={{ margin: "0.5rem 0", display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <span className={`badge badge-${selected.status}`}>
                {t(`statuses.${selected.status}`)}
              </span>
              <span className="badge">{t(`categories.${selected.category}`)}</span>
              {selected.ward_name && <span className="badge">{selected.ward_name}</span>}
            </div>
            <p>{selected.description}</p>
            {selected.landmark && (
              <p style={{ fontSize: "0.85rem", color: "var(--muted)" }}>
                <strong>{t("report.landmarkLabel")}:</strong> {selected.landmark}
              </p>
            )}
            <p style={{ fontSize: "0.82rem", color: "var(--muted)" }}>
              Public coarsened coordinates: {selected.public_lat?.toFixed(4)},{" "}
              {selected.public_lon?.toFixed(4)} · {selected.corroboration_count}{" "}
              {t("map.corroborations")} · {selected.follower_count} {t("map.followers")}
            </p>

            {token && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={followLoading}
                onClick={() => void handleToggleFollow(selected)}
              >
                {selected.is_following ? t("map.following") : t("map.follow")} (
                {selected.follower_count})
              </button>
            )}

            {selected.media.length > 0 && (
              <div style={{ marginTop: "1rem" }}>
                <h4 style={{ marginBottom: "0.4rem" }}>Approved Media</h4>
                <div style={{ display: "grid", gap: "0.5rem" }}>
                  {selected.media.map((m) => (
                    <div key={m.id}>
                      <img
                        src={m.url}
                        alt={`${selected.reference_code} ${m.kind}`}
                        style={{
                          width: "100%",
                          maxHeight: "220px",
                          objectFit: "cover",
                          borderRadius: "8px",
                        }}
                      />
                      <div style={{ fontSize: "0.75rem", color: "var(--muted)" }}>
                        {m.kind === "resolution_evidence" ? "Resolution evidence" : "Report photo"} (
                        {m.review_state})
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div style={{ marginTop: "1rem" }}>
              <h4 style={{ marginBottom: "0.3rem" }}>Status Timeline</h4>
              <ul className="timeline">
                {selected.events.map((ev) => (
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
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
