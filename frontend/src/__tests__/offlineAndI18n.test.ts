import { describe, expect, it, vi } from "vitest";
import { resources } from "../i18n";
import { ApiError } from "../lib/api";
import {
  clearDraftsForAccount,
  computeBackoffMs,
  generateUuid,
  isRetriableFailure,
  listDrafts,
  saveDraft,
  syncDraftQueue,
} from "../lib/offlineDrafts";

function collectLeafKeys(obj: Record<string, unknown>, prefix = ""): string[] {
  const keys: string[] = [];
  for (const [k, v] of Object.entries(obj)) {
    const path = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === "object" && !Array.isArray(v)) {
      keys.push(...collectLeafKeys(v as Record<string, unknown>, path));
    } else {
      keys.push(path);
    }
  }
  return keys.sort();
}

describe("i18n language parity", () => {
  it("contains matching translation keys across English, Bengali, and Hindi", () => {
    const enKeys = collectLeafKeys(resources.en.translation as unknown as Record<string, unknown>);
    const bnKeys = collectLeafKeys(resources.bn.translation as unknown as Record<string, unknown>);
    const hiKeys = collectLeafKeys(resources.hi.translation as unknown as Record<string, unknown>);
    expect(bnKeys).toEqual(enKeys);
    expect(hiKeys).toEqual(enKeys);
  });
});

describe("offline draft IndexedDB queue", () => {
  it("persists drafts with stable Idempotency-Key, retries 503/network, skips 422, and clears on logout", async () => {
    const account = "citizen@pilot.local";
    await clearDraftsForAccount(account);

    const idemKey = generateUuid();
    await saveDraft({
      id: generateUuid(),
      ownerSubject: account,
      idempotencyKey: idemKey,
      category: "pothole",
      description: "Offline pothole draft near Gate 2",
      landmark: "Gate 2",
      poleNumber: "",
      lat: 22.5,
      lon: 88.37,
      gpsAccuracyM: 15,
      publicConsent: true,
      originalLanguage: "en",
      photoBlob: null,
      photoName: null,
      status: "queued",
      retryCount: 0,
      nextRetryAt: 0,
      lastError: null,
      createdAt: new Date().toISOString(),
    });

    const saved = await listDrafts(account);
    expect(saved).toHaveLength(1);
    expect(saved[0].idempotencyKey).toBe(idemKey);

    // 1. Transient 503 failure keeps draft queued with exponential backoff
    const submitTransientFail = vi.fn().mockRejectedValue(new ApiError(503, "UNAVAILABLE", "Retry"));
    const res1 = await syncDraftQueue(account, "tok", submitTransientFail, true);
    expect(res1.syncedRefs).toEqual([]);
    expect(res1.failedCount).toBe(1);
    const afterTransient = await listDrafts(account);
    expect(afterTransient[0].status).toBe("queued");
    expect(afterTransient[0].retryCount).toBe(1);
    expect(isRetriableFailure(new ApiError(503, "UNAVAILABLE", "Retry"))).toBe(true);
    expect(isRetriableFailure(new ApiError(422, "VALIDATION", "Invalid"))).toBe(false);
    expect(computeBackoffMs(2, 0.5)).toBeGreaterThanOrEqual(6000);

    // 2. Retry succeeds using the EXACT same Idempotency-Key and deletes draft
    const submitOk = vi.fn().mockResolvedValue({
      id: "id-1",
      reference_code: "CF-1999",
      status: "submitted",
      visibility: "private",
      category: "pothole",
      version: 1,
    });
    const res2 = await syncDraftQueue(account, "tok", submitOk, true);
    expect(res2.syncedRefs).toEqual(["CF-1999"]);
    expect(submitOk).toHaveBeenCalledWith("tok", idemKey, expect.any(FormData));
    expect(await listDrafts(account)).toHaveLength(0);

    // 3. 422 invalid input marks draft as sync_error (not auto-retried) and clears cleanly on logout
    await saveDraft({
      id: generateUuid(),
      ownerSubject: account,
      idempotencyKey: generateUuid(),
      category: "pothole",
      description: "Bad draft",
      landmark: "",
      poleNumber: "",
      lat: 22.5,
      lon: 88.37,
      gpsAccuracyM: null,
      publicConsent: true,
      originalLanguage: "en",
      photoBlob: null,
      photoName: null,
      status: "queued",
      retryCount: 0,
      nextRetryAt: 0,
      lastError: null,
      createdAt: new Date().toISOString(),
    });
    const submit422 = vi.fn().mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", "Bad GPS"));
    await syncDraftQueue(account, "tok", submit422, true);
    const errDrafts = await listDrafts(account);
    expect(errDrafts[0].status).toBe("sync_error");

    await clearDraftsForAccount(account);
    expect(await listDrafts(account)).toHaveLength(0);
  });
});
