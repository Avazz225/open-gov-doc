"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  getGuardConfig,
  getGuardStatus,
  reidentifyTarget,
  updateGuardConfig,
  updateTargetConfig,
  type GuardStatusEntry,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// No editor for the target set itself (credentials/structure remain
// settings JSON, see ADR 0017/0091) - but since Post-Roadmap Phase 22
// Session 7 (ADR 0092), genuine editing of target *metadata*
// (object lock mode, archival role) per already-configured target, takes
// effect without a restart. Plus: guard status (device ID per target,
// pending re-replication) and the admin override that allows a degraded
// start on the next restart. Decommissioning (Phase 40 Session 1) - a
// confirmation dialog only on the way IN (checking the box), since that
// direction deletes object_copy rows; unchecking it (reactivation) just
// re-seeds pending copies, nothing destructive.
export function StorageGuard() {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [statusEntries, setStatusEntries] = useState<GuardStatusEntry[]>([]);
  const [unreachable, setUnreachable] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [savedAt, setSavedAt] = useState<number | null>(null);
  const [allowDegradedStart, setAllowDegradedStart] = useState(false);
  const [reidentifyingTarget, setReidentifyingTarget] = useState<string | null>(null);
  const [updatingTarget, setUpdatingTarget] = useState<string | null>(null);

  const reload = useCallback(async () => {
    if (!accessToken) return;
    setIsLoading(true);
    setUnreachable(false);
    setError(null);
    try {
      const [loadedConfig, loadedStatus] = await Promise.all([
        getGuardConfig(accessToken),
        getGuardStatus(accessToken),
      ]);
      setAllowDegradedStart(loadedConfig.allow_degraded_start);
      setStatusEntries(loadedStatus);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setUnreachable(true);
      }
    } finally {
      setIsLoading(false);
    }
  }, [accessToken]);

  useEffect(() => {
    reload();
  }, [reload]);

  async function handleReidentify(targetId: string) {
    if (!accessToken) return;
    if (!window.confirm(t("storageGuard.confirmReidentify", { targetId }))) return;
    setError(null);
    setReidentifyingTarget(targetId);
    try {
      await reidentifyTarget(accessToken, targetId);
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.loadError"));
    } finally {
      setReidentifyingTarget(null);
    }
  }

  async function handleToggleObjectLockMode(entry: GuardStatusEntry) {
    if (!accessToken) return;
    setError(null);
    setUpdatingTarget(entry.target_id);
    try {
      await updateTargetConfig(accessToken, entry.target_id, {
        objectLockMode: entry.object_lock_mode === "governance" ? null : "governance",
        role: entry.role,
        decommissioned: entry.decommissioned,
      });
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("storageGuard.targetConfigError"));
    } finally {
      setUpdatingTarget(null);
    }
  }

  async function handleToggleArchiveRole(entry: GuardStatusEntry) {
    if (!accessToken) return;
    setError(null);
    setUpdatingTarget(entry.target_id);
    try {
      await updateTargetConfig(accessToken, entry.target_id, {
        objectLockMode: entry.object_lock_mode,
        role: entry.role === "archive" ? null : "archive",
        decommissioned: entry.decommissioned,
      });
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("storageGuard.targetConfigError"));
    } finally {
      setUpdatingTarget(null);
    }
  }

  async function handleToggleDecommissioned(entry: GuardStatusEntry) {
    if (!accessToken) return;
    const nextValue = !entry.decommissioned;
    if (
      nextValue &&
      !window.confirm(t("storageGuard.confirmDecommission", { targetId: entry.target_id }))
    ) {
      return;
    }
    setError(null);
    setUpdatingTarget(entry.target_id);
    try {
      await updateTargetConfig(accessToken, entry.target_id, {
        objectLockMode: entry.object_lock_mode,
        role: entry.role,
        decommissioned: nextValue,
      });
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("storageGuard.targetConfigError"));
    } finally {
      setUpdatingTarget(null);
    }
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!accessToken) return;
    setError(null);
    setSavedAt(null);
    setIsSaving(true);
    try {
      await updateGuardConfig(accessToken, allowDegradedStart);
      setSavedAt(Date.now());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.loadError"));
    } finally {
      setIsSaving(false);
    }
  }

  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const secondaryBtn =
    "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const checkbox = "h-4 w-4 rounded border-border accent-accent";

  return (
    <div className="rounded-lg border border-border p-4 mb-6">
      <p className="text-sm opacity-80">{t("storageGuard.hint")}</p>

      {isLoading ? (
        <p>{t("common.loading")}</p>
      ) : unreachable ? (
        <p className="italic opacity-70">{t("storageGuard.unreachable")}</p>
      ) : (
        <>
          <div
            className="dms-scroll-x"
            // P105-S21 (WCAG 2.1.1): a scrolling box is reachable and named.
            role="group"
            aria-label={t("common.scrollRegion")}
            tabIndex={0}
          >
            <table className="data-table" style={{ marginBottom: "1rem" }}>
              <thead>
                <tr>
                  <th>{t("storageGuard.targetId")}</th>
                  <th>{t("storageGuard.deviceId")}</th>
                  <th>{t("storageGuard.verifiedAt")}</th>
                  <th>{t("storageGuard.pendingCopies")}</th>
                  <th>{t("storageGuard.objectLockMode")}</th>
                  <th>{t("storageGuard.archiveRole")}</th>
                  <th>{t("storageGuard.decommissioned")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {statusEntries.map((entry) => (
                  <tr key={entry.target_id}>
                    <td>{entry.target_id}</td>
                    <td>{entry.device_id ?? t("storageGuard.deviceIdUnknown")}</td>
                    <td className="whitespace-nowrap">
                      {entry.verified_at ? new Date(entry.verified_at).toLocaleString() : "-"}
                    </td>
                    <td>
                      <span className={`badge ${entry.pending_copies > 0 ? "down" : "ok"}`}>
                        {entry.pending_copies > 0
                          ? t("storageGuard.resyncing", { count: entry.pending_copies })
                          : t("storageGuard.inSync")}
                      </span>
                    </td>
                    <td>
                      <label className="checkbox-label">
                        <input
                          type="checkbox"
                          checked={entry.object_lock_mode === "governance"}
                          disabled={updatingTarget !== null}
                          onChange={() => handleToggleObjectLockMode(entry)}
                          className={checkbox}
                        />
                        {t("storageGuard.objectLockModeGovernance")}
                      </label>
                    </td>
                    <td>
                      <label className="checkbox-label">
                        <input
                          type="checkbox"
                          checked={entry.role === "archive"}
                          disabled={updatingTarget !== null}
                          onChange={() => handleToggleArchiveRole(entry)}
                          className={checkbox}
                        />
                        {t("storageGuard.archiveRoleLabel")}
                      </label>
                    </td>
                    <td>
                      <label className="checkbox-label">
                        <input
                          type="checkbox"
                          checked={entry.decommissioned}
                          disabled={updatingTarget !== null}
                          onChange={() => handleToggleDecommissioned(entry)}
                          className={checkbox}
                        />
                        {t("storageGuard.decommissionedLabel")}
                      </label>
                    </td>
                    <td>
                      <button
                        type="button"
                        onClick={() => handleReidentify(entry.target_id)}
                        disabled={reidentifyingTarget !== null}
                        className={secondaryBtn}
                      >
                        {reidentifyingTarget === entry.target_id
                          ? t("common.loading")
                          : t("storageGuard.reidentify")}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {statusEntries.length === 0 && (
            <p className="italic opacity-70">{t("storageGuard.empty")}</p>
          )}

          <form onSubmit={handleSubmit}>
            <label className="checkbox-label">
              <input
                type="checkbox"
                checked={allowDegradedStart}
                onChange={(event) => setAllowDegradedStart(event.target.checked)}
                className={checkbox}
              />
              {t("storageGuard.allowDegradedStart")}
            </label>
            <div className="flex gap-2">
              <button type="submit" disabled={isSaving} className={primaryBtn}>
                {t("common.save")}
              </button>
            </div>
          </form>
        </>
      )}

      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}
      {savedAt !== null && !error && (
        <p className="text-sm opacity-80">{t("storageGuard.saved")}</p>
      )}
    </div>
  );
}
