import type { IssueCategory } from "../types";
import { ApiError, api } from "./api";

const DB_NAME = "civicfix-drafts-v1";
const STORE_NAME = "drafts";

export interface OfflineDraft {
  id: string;
  ownerSubject: string;
  idempotencyKey: string;
  category: IssueCategory;
  description: string;
  landmark: string;
  poleNumber: string;
  lat: number;
  lon: number;
  gpsAccuracyM: number | null;
  publicConsent: boolean;
  originalLanguage: string;
  photoBlob: Blob | null;
  photoName: string | null;
  status: "draft" | "queued" | "sync_error";
  retryCount: number;
  nextRetryAt: number;
  lastError: string | null;
  createdAt: string;
}

function openDraftDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(STORE_NAME)) {
        const store = db.createObjectStore(STORE_NAME, { keyPath: "id" });
        store.createIndex("ownerSubject", "ownerSubject", { unique: false });
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

export function generateUuid(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

export async function saveDraft(draft: OfflineDraft): Promise<void> {
  const db = await openDraftDb();
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, "readwrite");
    tx.objectStore(STORE_NAME).put(draft);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
  db.close();
}

export async function listDrafts(ownerSubject: string): Promise<OfflineDraft[]> {
  const db = await openDraftDb();
  const rows = await new Promise<OfflineDraft[]>((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, "readonly");
    const idx = tx.objectStore(STORE_NAME).index("ownerSubject");
    const req = idx.getAll(ownerSubject);
    req.onsuccess = () => resolve((req.result || []) as OfflineDraft[]);
    req.onerror = () => reject(req.error);
  });
  db.close();
  return rows.sort((a, b) => b.createdAt.localeCompare(a.createdAt));
}

export async function deleteDraft(id: string): Promise<void> {
  const db = await openDraftDb();
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, "readwrite");
    tx.objectStore(STORE_NAME).delete(id);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
  db.close();
}

export async function clearDraftsForAccount(ownerSubject: string): Promise<void> {
  const existing = await listDrafts(ownerSubject);
  for (const d of existing) {
    await deleteDraft(d.id);
  }
}

export function computeBackoffMs(retryCount: number, rand = Math.random()): number {
  const base = Math.min(60_000, 1_500 * Math.pow(2, retryCount));
  const jitter = Math.floor(rand * 500);
  return base + jitter;
}

export function isRetriableFailure(err: unknown): boolean {
  if (err instanceof ApiError) {
    // Only retry transient server failures (5xx) or rate limit (429); never 4xx input/auth errors
    return err.status >= 500 || err.status === 429;
  }
  // Network/fetch errors
  return true;
}

export function draftToFormData(draft: OfflineDraft): FormData {
  const form = new FormData();
  form.append("category", draft.category);
  form.append("description", draft.description);
  form.append("lat", String(draft.lat));
  form.append("lon", String(draft.lon));
  form.append("public_consent", String(draft.publicConsent));
  form.append("original_language", draft.originalLanguage);
  if (draft.landmark) form.append("landmark", draft.landmark);
  if (draft.poleNumber) form.append("pole_number", draft.poleNumber);
  if (draft.gpsAccuracyM !== null) form.append("gps_accuracy_m", String(draft.gpsAccuracyM));
  if (draft.photoBlob) {
    form.append("photo", draft.photoBlob, draft.photoName || "report.jpg");
  }
  return form;
}

export async function syncDraftQueue(
  ownerSubject: string,
  token: string,
  submitFn = api.submitIssue,
  force = false
): Promise<{ syncedRefs: string[]; failedCount: number }> {
  const drafts = await listDrafts(ownerSubject);
  const now = Date.now();
  const syncedRefs: string[] = [];
  let failedCount = 0;

  for (const draft of drafts) {
    if (draft.status === "sync_error" && !force) continue;
    if (!force && draft.nextRetryAt > now) continue;

    try {
      const form = draftToFormData(draft);
      const res = await submitFn(token, draft.idempotencyKey, form);
      await deleteDraft(draft.id);
      syncedRefs.push(res.reference_code);
    } catch (err) {
      failedCount += 1;
      const retriable = isRetriableFailure(err);
      const msg = err instanceof Error ? err.message : "Network error";
      await saveDraft({
        ...draft,
        status: retriable ? "queued" : "sync_error",
        retryCount: draft.retryCount + 1,
        nextRetryAt: retriable ? Date.now() + computeBackoffMs(draft.retryCount) : Number.MAX_SAFE_INTEGER,
        lastError: msg,
      });
    }
  }

  return { syncedRefs, failedCount };
}
