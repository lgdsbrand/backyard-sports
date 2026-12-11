"use client";

import React, { useMemo, useState } from "react";
import {
  clearDefaultFilter,
  deleteNamedFilterPreset,
  saveDefaultFilter,
  saveNamedFilterPreset,
  useSavedFiltersStore,
} from "@/lib/savedFilters";

export function SavedFilterBar<T extends Record<string, unknown>>({
  scope,
  currentConfig,
  onApplyConfig,
  onResetDefaults,
  cloudSignedIn = false,
}: {
  scope: string;
  currentConfig: T;
  onApplyConfig: (config: Partial<T>) => void;
  onResetDefaults: () => void;
  cloudSignedIn?: boolean;
}) {
  const store = useSavedFiltersStore();
  const [justSaved, setJustSaved] = useState(false);
  const [namingOpen, setNamingOpen] = useState(false);
  const [presetName, setPresetName] = useState("");
  const [activePresetId, setActivePresetId] = useState<string | null>(null);

  const hasSavedDefault = Boolean(store.defaults[scope]);
  const scopePresets = useMemo(
    () => store.presets.filter((p) => p.scope === scope),
    [store.presets, scope]
  );

  const handleSaveDefault = () => {
    saveDefaultFilter(scope, currentConfig);
    setJustSaved(true);
    setTimeout(() => setJustSaved(false), 2200);
  };

  const handleCreatePreset = (e: React.FormEvent) => {
    e.preventDefault();
    const created = saveNamedFilterPreset(scope, presetName, currentConfig);
    if (created) {
      setActivePresetId(created.id);
      setPresetName("");
      setNamingOpen(false);
    }
  };

  const handleReset = () => {
    clearDefaultFilter(scope);
    setActivePresetId(null);
    onResetDefaults();
  };

  return (
    <div className="saved-filter-bar" data-scope={scope}>
      <div className="sf-actions-row">
        <button
          id={`btn-save-filters-${scope}`}
          type="button"
          className={`sf-save-btn ${justSaved ? "saved" : ""}`}
          onClick={handleSaveDefault}
          title="Remember these Odds, EV & Confidence filters automatically next time you visit"
        >
          {justSaved ? "✓ Filters Saved!" : "💾 Save Filters"}
        </button>

        {!namingOpen ? (
          <button
            id={`btn-add-preset-${scope}`}
            type="button"
            className="sf-preset-add-btn"
            onClick={() => setNamingOpen(true)}
            title="Save a named filter preset you can swap to in 1 click"
          >
            + Save Preset
          </button>
        ) : (
          <form className="sf-name-form" onSubmit={handleCreatePreset}>
            <input
              type="text"
              className="sf-name-input"
              placeholder="Preset name (e.g. Safe Locks)"
              value={presetName}
              onChange={(e) => setPresetName(e.target.value)}
              maxLength={28}
              autoFocus
            />
            <button type="submit" className="sf-name-submit" disabled={!presetName.trim()}>
              Save
            </button>
            <button
              type="button"
              className="sf-name-cancel"
              onClick={() => {
                setNamingOpen(false);
                setPresetName("");
              }}
            >
              ×
            </button>
          </form>
        )}

        <button
          type="button"
          className="sf-reset-btn"
          onClick={handleReset}
          title="Reset to model defaults and clear saved default filter"
        >
          Reset
        </button>

        {hasSavedDefault && (
          <span className="sf-status-chip">
            {cloudSignedIn ? "☁️ Saved to Profile" : "✓ Saved on Device"}
          </span>
        )}
      </div>

      {scopePresets.length > 0 && (
        <div className="sf-presets-row">
          <span className="sf-presets-lbl">Saved Presets:</span>
          {scopePresets.map((p) => (
            <span
              key={p.id}
              className={`sf-preset-chip ${activePresetId === p.id ? "active" : ""}`}
            >
              <button
                type="button"
                className="sf-preset-load"
                onClick={() => {
                  setActivePresetId(p.id);
                  onApplyConfig(p.config as Partial<T>);
                }}
              >
                {p.name}
              </button>
              <button
                type="button"
                className="sf-preset-del"
                aria-label={`Delete ${p.name} preset`}
                onClick={() => {
                  if (activePresetId === p.id) setActivePresetId(null);
                  deleteNamedFilterPreset(p.id);
                }}
              >
                ×
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
