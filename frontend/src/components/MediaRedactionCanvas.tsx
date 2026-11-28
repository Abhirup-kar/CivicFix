import { useRef, useState, type MouseEvent } from "react";
import { useTranslation } from "react-i18next";
import type { MediaItem, RedactionBox } from "../types";

export function MediaRedactionCanvas({
  media,
  canModerate,
  onReview,
}: {
  media: MediaItem;
  canModerate: boolean;
  onReview: (
    mediaId: string,
    decision: "approved" | "redacted" | "rejected",
    boxes: RedactionBox[]
  ) => Promise<void>;
}) {
  const { t } = useTranslation();
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const [boxes, setBoxes] = useState<RedactionBox[]>([]);
  const [dragStart, setDragStart] = useState<{ x: number; y: number } | null>(null);
  const [activeBox, setActiveBox] = useState<RedactionBox | null>(null);
  const [busy, setBusy] = useState(false);

  const toNormalized = (e: MouseEvent<HTMLDivElement>) => {
    const rect = wrapperRef.current?.getBoundingClientRect();
    if (!rect || rect.width === 0 || rect.height === 0) return { x: 0, y: 0 };
    const x = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const y = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
    return { x, y };
  };

  const onMouseDown = (e: MouseEvent<HTMLDivElement>) => {
    if (!canModerate) return;
    const pt = toNormalized(e);
    setDragStart(pt);
    setActiveBox({ x: pt.x, y: pt.y, width: 0.01, height: 0.01 });
  };

  const onMouseMove = (e: MouseEvent<HTMLDivElement>) => {
    if (!dragStart) return;
    const pt = toNormalized(e);
    const x = Math.min(dragStart.x, pt.x);
    const y = Math.min(dragStart.y, pt.y);
    const width = Math.abs(pt.x - dragStart.x);
    const height = Math.abs(pt.y - dragStart.y);
    setActiveBox({ x, y, width, height });
  };

  const onMouseUp = () => {
    if (activeBox && activeBox.width > 0.02 && activeBox.height > 0.02) {
      setBoxes((prev) => [
        ...prev,
        {
          x: Number(activeBox.x.toFixed(4)),
          y: Number(activeBox.y.toFixed(4)),
          width: Number(activeBox.width.toFixed(4)),
          height: Number(activeBox.height.toFixed(4)),
        },
      ]);
    }
    setDragStart(null);
    setActiveBox(null);
  };

  const submitReview = async (decision: "approved" | "redacted" | "rejected") => {
    setBusy(true);
    try {
      await onReview(media.id, decision, decision === "redacted" ? boxes : []);
      if (decision === "redacted") setBoxes([]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card" style={{ boxShadow: "none", marginBottom: "0.75rem" }}>
      <div style={{ display: "flex", justifyContent: "space-between", marginBottom: "0.4rem", fontSize: "0.84rem" }}>
        <strong>{media.kind === "resolution_evidence" ? "Resolution Evidence" : "Citizen Photo"}</strong>
        <span className="badge">{media.review_state}</span>
      </div>
      {canModerate && (
        <p style={{ margin: "0 0 0.45rem", fontSize: "0.8rem", color: "var(--muted)" }}>
          {t("staff.blurInstructions")}
        </p>
      )}
      <div
        ref={wrapperRef}
        className="redact-wrapper"
        onMouseDown={onMouseDown}
        onMouseMove={onMouseMove}
        onMouseUp={onMouseUp}
      >
        <img src={media.url} alt={`Issue media ${media.id}`} draggable={false} />
        {[...boxes, ...(activeBox ? [activeBox] : [])].map((b, idx) => (
          <div
            key={idx}
            className="redact-box"
            style={{
              left: `${b.x * 100}%`,
              top: `${b.y * 100}%`,
              width: `${b.width * 100}%`,
              height: `${b.height * 100}%`,
            }}
          />
        ))}
      </div>

      {canModerate && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.45rem", marginTop: "0.55rem" }}>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={busy || boxes.length === 0}
            onClick={() => void submitReview("redacted")}
          >
            {t("staff.redactApprove")} ({boxes.length})
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={busy}
            onClick={() => void submitReview("approved")}
          >
            {t("staff.approveMedia")}
          </button>
          <button
            type="button"
            className="btn btn-danger btn-sm"
            disabled={busy}
            onClick={() => void submitReview("rejected")}
          >
            {t("staff.rejectMedia")}
          </button>
          {boxes.length > 0 && (
            <button type="button" className="btn btn-sm" onClick={() => setBoxes([])}>
              Clear Boxes
            </button>
          )}
        </div>
      )}
    </div>
  );
}
