import { useState, type ChangeEvent, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { MapContainer, TileLayer } from "react-leaflet";
import { api } from "../lib/api";
import { generateUuid, saveDraft } from "../lib/offlineDrafts";
import type {
  AISuggestion,
  AuthUser,
  DuplicateCandidate,
  IssueCategory,
} from "../types";
import { ClickablePinPicker } from "./MapHelpers";

const CATEGORIES: IssueCategory[] = [
  "pothole",
  "garbage",
  "streetlight",
  "waterlogging",
  "footpath",
  "other",
];

export function ReportFormView({
  token,
  user,
  isOnline,
  onSubmitted,
}: {
  token: string;
  user: AuthUser;
  isOnline: boolean;
  onSubmitted: () => void;
}) {
  const { t, i18n } = useTranslation();
  const [category, setCategory] = useState<IssueCategory>("pothole");
  const [description, setDescription] = useState("");
  const [landmark, setLandmark] = useState("");
  const [poleNumber, setPoleNumber] = useState("");
  const [lat, setLat] = useState(22.4992);
  const [lon, setLon] = useState(88.3712);
  const [gpsAccuracy, setGpsAccuracy] = useState<number | null>(null);
  const [publicConsent, setPublicConsent] = useState(true);
  const [photoFile, setPhotoFile] = useState<File | null>(null);
  const [photoPreview, setPhotoPreview] = useState<string | null>(null);
  const [aiResult, setAiResult] = useState<AISuggestion | null>(null);
  const [aiLoading, setAiLoading] = useState(false);
  const [duplicates, setDuplicates] = useState<DuplicateCandidate[] | null>(null);
  const [dupLoading, setDupLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState<{ type: "ok" | "error" | "info"; text: string } | null>(
    null
  );
  const [draftKey, setDraftKey] = useState<string>(() => generateUuid());

  const handlePhotoChange = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0] || null;
    setPhotoFile(file);
    setAiResult(null);
    if (file) {
      const url = URL.createObjectURL(file);
      setPhotoPreview(url);
    } else {
      setPhotoPreview(null);
    }
  };

  const handleUseGps = () => {
    if (!navigator.geolocation) {
      setFeedback({
        type: "info",
        text: "Browser geolocation unavailable; adjust the map pin manually.",
      });
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLat(Number(pos.coords.latitude.toFixed(6)));
        setLon(Number(pos.coords.longitude.toFixed(6)));
        setGpsAccuracy(Math.round(pos.coords.accuracy));
      },
      () => {
        setFeedback({
          type: "info",
          text: "Location permission declined or unavailable; place the pin manually on the map.",
        });
      },
      { enableHighAccuracy: true, timeout: 8000 }
    );
  };

  const handleAiSuggest = async () => {
    if (!photoFile) return;
    setAiLoading(true);
    try {
      const res = await api.suggestCategoryAI(token, photoFile);
      setAiResult(res);
      if (!res.abstained && res.recommended_category) {
        setCategory(res.recommended_category);
      }
    } catch {
      setAiResult({
        status: "manual_review_required",
        abstained: true,
        recommended_category: null,
        suggestions: [],
        model_version: "unavailable",
        latency_ms: 0,
      });
    } finally {
      setAiLoading(false);
    }
  };

  const handleCheckDuplicates = async () => {
    setDupLoading(true);
    setFeedback(null);
    try {
      const res = await api.searchDuplicates(token, {
        lat,
        lon,
        category,
        description,
        radius_m: 40,
      });
      setDuplicates(res.candidates);
    } catch (err) {
      setFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Failed to search nearby duplicates",
      });
    } finally {
      setDupLoading(false);
    }
  };

  const handleFollowCandidate = async (candidate: DuplicateCandidate) => {
    try {
      await api.followIssue(token, candidate.issue_id);
      setFeedback({
        type: "ok",
        text: `Followed existing issue ${candidate.reference_code}. You will receive updates in your inbox.`,
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Could not follow issue",
      });
    }
  };

  const queueOfflineDraft = async (status: "draft" | "queued", errorMsg: string | null) => {
    await saveDraft({
      id: generateUuid(),
      ownerSubject: user.auth_subject,
      idempotencyKey: draftKey,
      category,
      description: description.trim(),
      landmark: landmark.trim(),
      poleNumber: poleNumber.trim(),
      lat,
      lon,
      gpsAccuracyM: gpsAccuracy,
      publicConsent,
      originalLanguage: i18n.language,
      photoBlob: photoFile,
      photoName: photoFile?.name || null,
      status,
      retryCount: 0,
      nextRetryAt: Date.now(),
      lastError: errorMsg,
      createdAt: new Date().toISOString(),
    });
    setDraftKey(generateUuid());
    setDescription("");
    setLandmark("");
    setPoleNumber("");
    setPhotoFile(null);
    setPhotoPreview(null);
    setDuplicates(null);
    onSubmitted();
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setFeedback(null);
    if (!description.trim()) {
      setFeedback({ type: "error", text: "Please enter a brief description." });
      return;
    }

    if (!isOnline) {
      await queueOfflineDraft("queued", "Saved while offline");
      setFeedback({
        type: "info",
        text: "Draft saved offline ('Not submitted yet') with stable retry key.",
      });
      return;
    }

    setSubmitting(true);
    try {
      const form = new FormData();
      form.append("category", category);
      form.append("description", description.trim());
      form.append("lat", String(lat));
      form.append("lon", String(lon));
      form.append("public_consent", String(publicConsent));
      form.append("original_language", i18n.language);
      if (landmark.trim()) form.append("landmark", landmark.trim());
      if (poleNumber.trim()) form.append("pole_number", poleNumber.trim());
      if (gpsAccuracy !== null) form.append("gps_accuracy_m", String(gpsAccuracy));
      if (aiResult) form.append("ai_suggestion_json", JSON.stringify(aiResult));
      if (photoFile) form.append("photo", photoFile);

      const res = await api.submitIssue(token, draftKey, form);
      setFeedback({
        type: "ok",
        text: t("report.submittedSuccess", { ref: res.reference_code }),
      });
      setDraftKey(generateUuid());
      setDescription("");
      setLandmark("");
      setPoleNumber("");
      setPhotoFile(null);
      setPhotoPreview(null);
      setAiResult(null);
      setDuplicates(null);
      onSubmitted();
    } catch (err) {
      if (err instanceof TypeError) {
        // Network disconnect during upload -> preserve draft with same Idempotency-Key
        await queueOfflineDraft("queued", "Network interrupted during upload");
        setFeedback({
          type: "info",
          text: "Connection dropped during upload; draft retained locally with the same Idempotency-Key.",
        });
      } else {
        setFeedback({
          type: "error",
          text: err instanceof Error ? err.message : "Report submission failed",
        });
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="card">
      <h2 style={{ marginTop: 0, color: "var(--navy)" }}>{t("report.title")}</h2>

      {!isOnline && <div className="alert alert-info">{t("report.offlineNotice")}</div>}
      {feedback && (
        <div
          className={`alert ${
            feedback.type === "ok"
              ? "alert-ok"
              : feedback.type === "error"
                ? "alert-error"
                : "alert-info"
          }`}
        >
          {feedback.text}
        </div>
      )}

      <form onSubmit={(e) => void handleSubmit(e)}>
        <div className="grid-2">
          <div>
            <div className="field">
              <label htmlFor="report-photo">{t("report.photoLabel")}</label>
              <input
                id="report-photo"
                type="file"
                accept="image/jpeg,image/png,image/webp"
                onChange={handlePhotoChange}
              />
              {photoPreview && (
                <div style={{ marginTop: "0.5rem" }}>
                  <img
                    src={photoPreview}
                    alt="Selected evidence preview"
                    style={{ maxHeight: "180px", borderRadius: "8px", border: "1px solid var(--border)" }}
                  />
                  <div style={{ marginTop: "0.4rem" }}>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      disabled={aiLoading || !isOnline}
                      onClick={() => void handleAiSuggest()}
                    >
                      {aiLoading ? t("common.loading") : t("report.aiSuggestBtn")}
                    </button>
                  </div>
                </div>
              )}
              {aiResult && (
                <div className="alert alert-info" style={{ marginTop: "0.5rem", marginBottom: 0 }}>
                  {aiResult.abstained || !aiResult.recommended_category
                    ? t("report.aiManualRequired")
                    : t("report.aiSuggested", {
                        cat: t(`categories.${aiResult.recommended_category}`),
                        conf: Math.round((aiResult.suggestions[0]?.confidence || 0) * 100),
                      })}
                </div>
              )}
            </div>

            <div className="field">
              <label>{t("report.categoryLabel")}</label>
              <div className="category-grid">
                {CATEGORIES.map((c) => (
                  <button
                    key={c}
                    type="button"
                    className={`cat-option ${category === c ? "active" : ""}`}
                    onClick={() => setCategory(c)}
                  >
                    {t(`categories.${c}`)}
                  </button>
                ))}
              </div>
            </div>

            <div className="field">
              <label htmlFor="report-desc">{t("report.descriptionLabel")}</label>
              <textarea
                id="report-desc"
                rows={4}
                maxLength={1000}
                required
                placeholder={t("report.descriptionPlaceholder")}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </div>

            <div className="field">
              <label htmlFor="report-landmark">{t("report.landmarkLabel")}</label>
              <input
                id="report-landmark"
                type="text"
                maxLength={200}
                value={landmark}
                onChange={(e) => setLandmark(e.target.value)}
              />
            </div>

            {category === "streetlight" && (
              <div className="field">
                <label htmlFor="report-pole">{t("report.poleLabel")}</label>
                <input
                  id="report-pole"
                  type="text"
                  maxLength={64}
                  value={poleNumber}
                  onChange={(e) => setPoleNumber(e.target.value)}
                />
              </div>
            )}
          </div>

          <div>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.4rem" }}>
              <strong style={{ fontSize: "0.9rem", color: "var(--navy)" }}>
                Pin Location ({lat.toFixed(5)}, {lon.toFixed(5)})
              </strong>
              <button type="button" className="btn btn-secondary btn-sm" onClick={handleUseGps}>
                {t("report.gpsBtn")}
              </button>
            </div>
            <p style={{ fontSize: "0.82rem", color: "var(--muted)", marginTop: 0 }}>
              {t("report.pinHelp")}
            </p>
            {gpsAccuracy !== null && gpsAccuracy > 40 && (
              <div className="alert alert-info">
                {t("report.gpsWeak", { acc: gpsAccuracy })}
              </div>
            )}

            <div className="picker-map">
              <MapContainer
                center={[lat, lon]}
                zoom={15}
                style={{ height: "100%", width: "100%" }}
              >
                <TileLayer
                  attribution="&copy; OpenStreetMap contributors"
                  url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                />
                <ClickablePinPicker
                  lat={lat}
                  lon={lon}
                  onSelect={(newLat, newLon) => {
                    setLat(newLat);
                    setLon(newLon);
                  }}
                />
              </MapContainer>
            </div>

            <div style={{ marginTop: "0.85rem" }}>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={dupLoading || !isOnline}
                onClick={() => void handleCheckDuplicates()}
              >
                {dupLoading ? t("common.loading") : t("report.checkDuplicates")}
              </button>
            </div>

            {duplicates !== null && (
              <div className="card" style={{ marginTop: "0.65rem", background: "#f9fbfc" }}>
                <h4 style={{ margin: "0 0 0.4rem", color: "var(--navy)" }}>
                  {t("report.duplicatesTitle")}
                </h4>
                {duplicates.length === 0 ? (
                  <p style={{ margin: 0, fontSize: "0.85rem", color: "var(--muted)" }}>
                    {t("report.duplicatesEmpty")}
                  </p>
                ) : (
                  <div className="issue-list">
                    {duplicates.map((cand) => (
                      <div key={cand.issue_id} className="issue-row">
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <strong>
                            {cand.reference_code} ({cand.distance_band})
                          </strong>
                          <span className="badge">
                            Score {cand.score.toFixed(2)} {cand.suggested ? "· Match" : ""}
                          </span>
                        </div>
                        <p style={{ margin: "0.25rem 0", fontSize: "0.84rem" }}>{cand.summary}</p>
                        <div style={{ fontSize: "0.76rem", color: "var(--muted)", marginBottom: "0.35rem" }}>
                          {cand.why_shown.join(" · ")}
                        </div>
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          onClick={() => void handleFollowCandidate(cand)}
                        >
                          {t("report.followInstead")}
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            <label
              style={{
                display: "flex",
                alignItems: "flex-start",
                gap: "0.5rem",
                marginTop: "1rem",
                fontSize: "0.88rem",
              }}
            >
              <input
                type="checkbox"
                checked={publicConsent}
                onChange={(e) => setPublicConsent(e.target.checked)}
              />
              <span>{t("report.publicConsent")}</span>
            </label>

            <div style={{ display: "flex", flexWrap: "wrap", gap: "0.6rem", marginTop: "1rem" }}>
              <button type="submit" className="btn btn-primary" disabled={submitting}>
                {submitting
                  ? t("common.loading")
                  : isOnline
                    ? t("report.submitBtn")
                    : t("report.saveOfflineBtn")}
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => void queueOfflineDraft("draft", null)}
              >
                {t("report.saveOfflineBtn")}
              </button>
            </div>
          </div>
        </div>
      </form>
    </div>
  );
}
