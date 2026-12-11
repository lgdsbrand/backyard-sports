"use client";

import { useMemo, useSyncExternalStore } from "react";

export const SAVED_FILTERS_STORAGE_KEY = "backyard_saved_filters";
export const SAVED_FILTERS_EVENT = "backyard-filters-change";

export interface SavedFilterPreset {
  id: string;
  name: string;
  scope: string;
  config: Record<string, unknown>;
  savedAt: string;
}

export interface BackyardSavedFilters {
  defaults: Record<string, Record<string, unknown>>;
  presets: SavedFilterPreset[];
}

const EMPTY_FILTERS: BackyardSavedFilters = {
  defaults: {},
  presets: [],
};

export function readSavedFiltersLocal(): BackyardSavedFilters {
  if (typeof window === "undefined") return EMPTY_FILTERS;
  try {
    const raw = window.localStorage.getItem(SAVED_FILTERS_STORAGE_KEY);
    if (!raw) return EMPTY_FILTERS;
    const parsed = JSON.parse(raw) as Partial<BackyardSavedFilters>;
    return {
      defaults:
        parsed && typeof parsed.defaults === "object" && parsed.defaults !== null
          ? parsed.defaults
          : {},
      presets: Array.isArray(parsed?.presets) ? parsed.presets : [],
    };
  } catch {
    return EMPTY_FILTERS;
  }
}

export function writeSavedFiltersLocal(
  next: BackyardSavedFilters,
  emitCloudSync = true
): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(SAVED_FILTERS_STORAGE_KEY, JSON.stringify(next));
    window.dispatchEvent(
      new CustomEvent(SAVED_FILTERS_EVENT, { detail: { syncCloud: emitCloudSync } })
    );
  } catch {
    // ignore storage errors
  }
}

export function mergeSavedFilters(
  cloud: BackyardSavedFilters | null | undefined,
  local: BackyardSavedFilters
): BackyardSavedFilters {
  const mergedDefaults: Record<string, Record<string, unknown>> = {
    ...(local.defaults || {}),
    ...(cloud?.defaults || {}),
  };

  const presetMap = new Map<string, SavedFilterPreset>();
  for (const p of cloud?.presets || []) {
    if (p?.id) presetMap.set(p.id, p);
  }
  for (const p of local.presets || []) {
    if (p?.id && !presetMap.has(p.id)) {
      presetMap.set(p.id, p);
    }
  }

  return {
    defaults: mergedDefaults,
    presets: Array.from(presetMap.values()).sort((a, b) =>
      (b.savedAt || "").localeCompare(a.savedAt || "")
    ),
  };
}

export function saveDefaultFilter(
  scope: string,
  config: Record<string, unknown>
): void {
  const cur = readSavedFiltersLocal();
  writeSavedFiltersLocal({
    ...cur,
    defaults: {
      ...cur.defaults,
      [scope]: config,
    },
  });
}

export function clearDefaultFilter(scope: string): void {
  const cur = readSavedFiltersLocal();
  const nextDefaults = { ...cur.defaults };
  delete nextDefaults[scope];
  writeSavedFiltersLocal({
    ...cur,
    defaults: nextDefaults,
  });
}

export function saveNamedFilterPreset(
  scope: string,
  name: string,
  config: Record<string, unknown>
): SavedFilterPreset | null {
  const clean = name.trim();
  if (!clean) return null;
  const cur = readSavedFiltersLocal();
  const nowIso = new Date().toISOString();
  const existingIdx = cur.presets.findIndex(
    (p) => p.scope === scope && p.name.toLowerCase() === clean.toLowerCase()
  );
  const preset: SavedFilterPreset = {
    id:
      existingIdx >= 0
        ? cur.presets[existingIdx].id
        : `fp-${scope}-${nowIso.replace(/[^0-9]/g, "")}`,
    name: clean,
    scope,
    config,
    savedAt: nowIso,
  };
  const nextPresets =
    existingIdx >= 0
      ? cur.presets.map((p, i) => (i === existingIdx ? preset : p))
      : [preset, ...cur.presets];
  writeSavedFiltersLocal({
    ...cur,
    presets: nextPresets,
  });
  return preset;
}

export function deleteNamedFilterPreset(id: string): void {
  const cur = readSavedFiltersLocal();
  writeSavedFiltersLocal({
    ...cur,
    presets: cur.presets.filter((p) => p.id !== id),
  });
}

export function useSavedFiltersStore(): BackyardSavedFilters {
  const rawStr = useSyncExternalStore(
    (onStoreChange) => {
      window.addEventListener("storage", onStoreChange);
      window.addEventListener(SAVED_FILTERS_EVENT, onStoreChange);
      return () => {
        window.removeEventListener("storage", onStoreChange);
        window.removeEventListener(SAVED_FILTERS_EVENT, onStoreChange);
      };
    },
    () => {
      try {
        return window.localStorage.getItem(SAVED_FILTERS_STORAGE_KEY) ?? "";
      } catch {
        return "";
      }
    },
    () => ""
  );

  return useMemo(() => {
    if (!rawStr) return EMPTY_FILTERS;
    try {
      const parsed = JSON.parse(rawStr) as Partial<BackyardSavedFilters>;
      return {
        defaults:
          parsed && typeof parsed.defaults === "object" && parsed.defaults !== null
            ? parsed.defaults
            : {},
        presets: Array.isArray(parsed?.presets) ? parsed.presets : [],
      };
    } catch {
      return EMPTY_FILTERS;
    }
  }, [rawStr]);
}
