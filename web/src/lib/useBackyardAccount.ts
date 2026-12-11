"use client";

import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type { User } from "@supabase/supabase-js";
import {
  autoGradeTrackedPlays,
  type GradingResultsPayload,
} from "@/lib/autoGrade";
import type { ParlayLeg, TrackedPlay } from "@/lib/canvasCards";
import type { EuroMatchup } from "@/lib/soccerTypes";
import {
  mergeSavedFilters,
  readSavedFiltersLocal,
  SAVED_FILTERS_EVENT,
  writeSavedFiltersLocal,
} from "@/lib/savedFilters";
import {
  clearAllUserPlays,
  deleteUserPlay,
  fetchUserPlays,
  fetchUserProfile,
  getSupabaseClient,
  upsertUserPlaysBulk,
  upsertUserProfile,
} from "@/lib/supabase";

export type SyncStatus = "idle" | "syncing" | "synced" | "error";
export type BackyardTheme = "light" | "dark";

export function useBackyardAccount(initialSoccerResults?: EuroMatchup[]) {
  // Supabase Auth & Cloud Profile State
  const [user, setUser] = useState<User | null>(null);
  const [username, setUsername] = useState<string>("");
  const [syncStatus, setSyncStatus] = useState<SyncStatus>("idle");
  const unitSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const hydratedUserIdRef = useRef<string | null>(null);

  // Persistent Dark / Light Mode Theme (SSR-safe via useSyncExternalStore)
  const theme: BackyardTheme = useSyncExternalStore(
    (onStoreChange) => {
      window.addEventListener("storage", onStoreChange);
      window.addEventListener("backyard-theme-change", onStoreChange);
      return () => {
        window.removeEventListener("storage", onStoreChange);
        window.removeEventListener("backyard-theme-change", onStoreChange);
      };
    },
    () => {
      try {
        return window.localStorage.getItem("backyard_theme") === "dark" ? "dark" : "light";
      } catch {
        return "light";
      }
    },
    () => "light"
  );

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  const setLocalTheme = (next: BackyardTheme) => {
    try {
      window.localStorage.setItem("backyard_theme", next);
      window.dispatchEvent(new Event("backyard-theme-change"));
    } catch {
      // ignore storage errors
    }
  };

  const setTheme = (next: BackyardTheme) => {
    if (next === theme) return;
    setLocalTheme(next);
    if (user) {
      void upsertUserProfile(user.id, { theme: next });
    }
  };

  const toggleTheme = () => {
    setTheme(theme === "dark" ? "light" : "dark");
  };

  // Shared Persistent Blank Unit Size ($) Input
  const unitInputStr = useSyncExternalStore(
    (onStoreChange) => {
      window.addEventListener("storage", onStoreChange);
      window.addEventListener("backyard-unit-change", onStoreChange);
      return () => {
        window.removeEventListener("storage", onStoreChange);
        window.removeEventListener("backyard-unit-change", onStoreChange);
      };
    },
    () => {
      try {
        return (
          window.localStorage.getItem("backyard_unit_input") ??
          window.localStorage.getItem("nhlml_unit_input") ??
          ""
        );
      } catch {
        return "";
      }
    },
    () => ""
  );

  const unitSize: number | null = useMemo(() => {
    const trimmed = unitInputStr.trim();
    if (!trimmed) return null;
    const parsed = Number(trimmed);
    return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
  }, [unitInputStr]);

  const setLocalUnitInput = (cleaned: string) => {
    try {
      window.localStorage.setItem("backyard_unit_input", cleaned);
      window.dispatchEvent(new Event("backyard-unit-change"));
    } catch {
      // ignore storage errors
    }
  };

  const handleUnitInputChange = (raw: string) => {
    const cleaned = raw.replace(/[^0-9.]/g, "");
    setLocalUnitInput(cleaned);
    if (user) {
      if (unitSaveTimerRef.current) clearTimeout(unitSaveTimerRef.current);
      const parsed = cleaned.trim() ? Number(cleaned) : null;
      const numericUnit =
        parsed !== null && Number.isFinite(parsed) && parsed > 0 ? parsed : null;
      const uid = user.id;
      unitSaveTimerRef.current = setTimeout(() => {
        setSyncStatus("syncing");
        void upsertUserProfile(uid, { unit_size: numericUnit }).then((ok) =>
          setSyncStatus(ok ? "synced" : "error")
        );
      }, 600);
    }
  };

  // Shared Persistent Cross-Sport My Plays Tracker
  const playsRawStr = useSyncExternalStore(
    (onStoreChange) => {
      window.addEventListener("storage", onStoreChange);
      window.addEventListener("backyard-plays-change", onStoreChange);
      return () => {
        window.removeEventListener("storage", onStoreChange);
        window.removeEventListener("backyard-plays-change", onStoreChange);
      };
    },
    () => {
      try {
        return (
          window.localStorage.getItem("backyard_tracked_plays") ??
          window.localStorage.getItem("nhlml_tracked_plays") ??
          "[]"
        );
      } catch {
        return "[]";
      }
    },
    () => "[]"
  );

  const trackedPlays: TrackedPlay[] = useMemo(() => {
    try {
      const parsed = JSON.parse(playsRawStr);
      return Array.isArray(parsed) ? (parsed as TrackedPlay[]) : [];
    } catch {
      return [];
    }
  }, [playsRawStr]);

  const trackedIds = useMemo(() => new Set(trackedPlays.map((p) => p.id)), [trackedPlays]);

  const saveTrackedPlaysLocal = (next: TrackedPlay[]) => {
    try {
      window.localStorage.setItem("backyard_tracked_plays", JSON.stringify(next));
      window.dispatchEvent(new Event("backyard-plays-change"));
    } catch {
      // ignore storage errors
    }
  };

  // Hydrate & sync user session from Supabase Auth
  useEffect(() => {
    const sb = getSupabaseClient();
    if (!sb) return;

    const hydrateUserAccount = async (u: User) => {
      if (hydratedUserIdRef.current === u.id) return;
      hydratedUserIdRef.current = u.id;
      setSyncStatus("syncing");

      try {
        const [profile, cloudPlays] = await Promise.all([
          fetchUserProfile(u.id),
          fetchUserPlays(u.id),
        ]);

        const fallbackName =
          (u.user_metadata?.username as string | undefined) ||
          (u.user_metadata?.full_name as string | undefined) ||
          u.email?.split("@")[0] ||
          "Member";
        setUsername(profile?.username || fallbackName);

        // Sync Unit Size (cloud wins if present; else upload local guest value)
        if (profile && profile.unit_size !== null && profile.unit_size > 0) {
          setLocalUnitInput(String(profile.unit_size));
        } else {
          const localU = window.localStorage.getItem("backyard_unit_input") || "";
          const parsedLocal = Number(localU);
          if (localU && Number.isFinite(parsedLocal) && parsedLocal > 0) {
            await upsertUserProfile(u.id, {
              unit_size: parsedLocal,
              username: fallbackName,
            });
          }
        }

        if (profile?.theme) {
          setLocalTheme(profile.theme);
        }

        // Sync Saved Sport Filters (merge cloud + local guest filters)
        const localFilters = readSavedFiltersLocal();
        const mergedFilters = mergeSavedFilters(profile?.saved_filters, localFilters);
        const hasAnyFilters =
          Object.keys(mergedFilters.defaults).length > 0 ||
          mergedFilters.presets.length > 0;
        if (hasAnyFilters) {
          writeSavedFiltersLocal(mergedFilters, false);
          if (
            !profile?.saved_filters &&
            (Object.keys(localFilters.defaults).length > 0 ||
              localFilters.presets.length > 0)
          ) {
            await upsertUserProfile(u.id, { saved_filters: mergedFilters });
          }
        }

        // Merge local guest plays + cloud plays cleanly without duplicates
        let localGuestPlays: TrackedPlay[] = [];
        try {
          const raw =
            window.localStorage.getItem("backyard_tracked_plays") ??
            window.localStorage.getItem("nhlml_tracked_plays") ??
            "[]";
          const parsed = JSON.parse(raw);
          if (Array.isArray(parsed)) localGuestPlays = parsed as TrackedPlay[];
        } catch {
          localGuestPlays = [];
        }

        const cloudMap = new Map<string, TrackedPlay>();
        for (const cp of cloudPlays) cloudMap.set(cp.id, cp);

        const guestOnly: TrackedPlay[] = [];
        for (const lp of localGuestPlays) {
          if (!cloudMap.has(lp.id)) {
            guestOnly.push(lp);
            cloudMap.set(lp.id, lp);
          }
        }

        if (guestOnly.length > 0) {
          await upsertUserPlaysBulk(u.id, guestOnly);
        }

        const merged = Array.from(cloudMap.values()).sort((a, b) =>
          (b.addedAt || "").localeCompare(a.addedAt || "")
        );
        saveTrackedPlaysLocal(merged);
        setSyncStatus("synced");
      } catch {
        setSyncStatus("error");
      }
    };

    void sb.auth.getSession().then(({ data }) => {
      const sessUser = data.session?.user ?? null;
      setUser(sessUser);
      if (sessUser) {
        void hydrateUserAccount(sessUser);
      }
    });

    const { data: listener } = sb.auth.onAuthStateChange((_event, session) => {
      const nextUser = session?.user ?? null;
      setUser(nextUser);
      if (nextUser) {
        void hydrateUserAccount(nextUser);
      } else {
        hydratedUserIdRef.current = null;
        setUsername("");
        setSyncStatus("idle");
      }
    });

    return () => {
      listener.subscription.unsubscribe();
    };
  }, []);

  // Sync saved sport filters to Supabase whenever saved while logged in
  useEffect(() => {
    if (!user) return;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const onFiltersChange = (evt: Event) => {
      const custom = evt as CustomEvent<{ syncCloud?: boolean }>;
      if (custom.detail && custom.detail.syncCloud === false) return;
      if (timer) clearTimeout(timer);
      const uid = user.id;
      timer = setTimeout(() => {
        setSyncStatus("syncing");
        const latest = readSavedFiltersLocal();
        void upsertUserProfile(uid, { saved_filters: latest }).then((ok) =>
          setSyncStatus(ok ? "synced" : "idle")
        );
      }, 450);
    };
    window.addEventListener(SAVED_FILTERS_EVENT, onFiltersChange);
    return () => {
      window.removeEventListener(SAVED_FILTERS_EVENT, onFiltersChange);
      if (timer) clearTimeout(timer);
    };
  }, [user]);

  const syncPlayToCloud = (play: TrackedPlay) => {
    if (!user) return;
    setSyncStatus("syncing");
    void upsertUserPlaysBulk(user.id, [play]).then((ok) =>
      setSyncStatus(ok ? "synced" : "error")
    );
  };

  const toggleSingleTrackedPlay = (play: Omit<TrackedPlay, "addedAt" | "status">) => {
    if (trackedIds.has(play.id)) {
      saveTrackedPlaysLocal(trackedPlays.filter((p) => p.id !== play.id));
      if (user) {
        setSyncStatus("syncing");
        void deleteUserPlay(user.id, play.id).then((ok) =>
          setSyncStatus(ok ? "synced" : "error")
        );
      }
    } else {
      const next: TrackedPlay = {
        ...play,
        sport: play.sport ?? "NHL",
        status: "PENDING",
        addedAt: new Date().toISOString(),
      };
      saveTrackedPlaysLocal([next, ...trackedPlays]);
      syncPlayToCloud(next);
    }
  };

  const addParlayPlay = (params: {
    legs: ParlayLeg[];
    title: string;
    odds: number | null;
    units: number;
    modelProb: number | null;
    fallbackDate: string;
  }) => {
    if (params.legs.length < 2) return;
    const uniqueMatchups = Array.from(new Set(params.legs.map((l) => l.matchup)));
    const uniqueSports = Array.from(new Set(params.legs.map((l) => l.sport ?? "NHL")));
    const matchupLabel =
      uniqueMatchups.length === 1
        ? uniqueMatchups[0]
        : `${uniqueMatchups.length} Games`;
    const parlaySport: TrackedPlay["sport"] =
      uniqueSports.length > 1 ? "MULTI" : uniqueSports[0];
    const parlayDate = params.legs[0]?.date || params.fallbackDate;
    const nowIso = new Date().toISOString();
    const newParlay: TrackedPlay = {
      id: `parlay-${nowIso}`,
      sport: parlaySport,
      gameId: params.legs[0]?.gameId || 0,
      date: parlayDate,
      matchup: matchupLabel,
      market: "Parlay",
      sideLabel: params.title,
      odds: params.odds,
      modelProb: params.modelProb,
      units: params.units,
      status: "PENDING",
      addedAt: nowIso,
      legs: [...params.legs],
    };
    saveTrackedPlaysLocal([newParlay, ...trackedPlays]);
    syncPlayToCloud(newParlay);
  };

  const handleUpdatePlayUnits = (id: string, units: number) => {
    let edited: TrackedPlay | null = null;
    const next = trackedPlays.map((p) => {
      if (p.id !== id) return p;
      edited = { ...p, units };
      return edited;
    });
    saveTrackedPlaysLocal(next);
    if (edited) syncPlayToCloud(edited);
  };

  const handleCyclePlayStatus = (id: string) => {
    const order: TrackedPlay["status"][] = ["PENDING", "WIN", "LOSS", "PUSH"];
    let edited: TrackedPlay | null = null;
    const next = trackedPlays.map((p) => {
      if (p.id !== id) return p;
      const idx = order.indexOf(p.status);
      const nextStatus = order[(idx + 1) % order.length];
      edited = {
        ...p,
        status: nextStatus,
        manualOverride: nextStatus !== "PENDING",
        autoGraded: false,
      };
      return edited;
    });
    saveTrackedPlaysLocal(next);
    if (edited) syncPlayToCloud(edited);
  };

  const handleRemovePlay = (id: string) => {
    saveTrackedPlaysLocal(trackedPlays.filter((p) => p.id !== id));
    if (user) {
      setSyncStatus("syncing");
      void deleteUserPlay(user.id, id).then((ok) =>
        setSyncStatus(ok ? "synced" : "error")
      );
    }
  };

  const handleClearPlays = () => {
    saveTrackedPlaysLocal([]);
    if (user) {
      setSyncStatus("syncing");
      void clearAllUserPlays(user.id).then((ok) =>
        setSyncStatus(ok ? "synced" : "error")
      );
    }
  };

  const handleSaveProfile = async ({
    username: nextName,
    unitInput,
  }: {
    username: string;
    unitInput: string;
  }) => {
    setUsername(nextName);
    setLocalUnitInput(unitInput);
    if (user) {
      setSyncStatus("syncing");
      const parsed = unitInput.trim() ? Number(unitInput) : null;
      const numericUnit =
        parsed !== null && Number.isFinite(parsed) && parsed > 0 ? parsed : null;
      const ok = await upsertUserProfile(user.id, {
        username: nextName || null,
        unit_size: numericUnit,
        theme,
      });
      setSyncStatus(ok ? "synced" : "error");
    }
  };

  const handleSignOut = async () => {
    const sb = getSupabaseClient();
    if (sb) {
      await sb.auth.signOut();
    }
    hydratedUserIdRef.current = null;
    setUser(null);
    setUsername("");
    setSyncStatus("idle");
  };

  // Cross-Sport Auto-Grading (NHL box scores + Soccer recent results)
  const [nhlGradingResults, setNhlGradingResults] =
    useState<GradingResultsPayload | null>(null);
  const [fetchedSoccerResults, setFetchedSoccerResults] = useState<EuroMatchup[]>([]);

  useEffect(() => {
    let alive = true;
    fetch("/data/nhl/grading_results.json")
      .then((res) => (res.ok ? (res.json() as Promise<GradingResultsPayload>) : null))
      .then((data) => {
        if (alive && data) setNhlGradingResults(data);
      })
      .catch(() => {
        // ignore silently
      });

    if (!initialSoccerResults) {
      fetch("/data/soccer/snapshot.json")
        .then((res) =>
          res.ok ? (res.json() as Promise<{ recent_results?: EuroMatchup[] }>) : null
        )
        .then((data) => {
          if (alive && data?.recent_results) {
            setFetchedSoccerResults(data.recent_results);
          }
        })
        .catch(() => {
          // ignore silently
        });
    }

    return () => {
      alive = false;
    };
  }, [initialSoccerResults]);

  const effectiveSoccerResults = initialSoccerResults ?? fetchedSoccerResults;

  useEffect(() => {
    if (trackedPlays.length === 0) return;
    const { updated, changed } = autoGradeTrackedPlays(
      trackedPlays,
      nhlGradingResults,
      effectiveSoccerResults
    );
    if (changed) {
      saveTrackedPlaysLocal(updated);
      if (user) {
        const changedRows = updated.filter((p, i) => p !== trackedPlays[i]);
        if (changedRows.length > 0) {
          void upsertUserPlaysBulk(user.id, changedRows);
        }
      }
    }
  }, [nhlGradingResults, effectiveSoccerResults, trackedPlays, user]);

  const displayName = username || user?.email?.split("@")[0] || "Member";

  return {
    user,
    username,
    displayName,
    syncStatus,
    theme,
    setTheme,
    toggleTheme,
    unitInputStr,
    unitSize,
    handleUnitInputChange,
    trackedPlays,
    trackedIds,
    toggleSingleTrackedPlay,
    addParlayPlay,
    handleUpdatePlayUnits,
    handleCyclePlayStatus,
    handleRemovePlay,
    handleClearPlays,
    handleSaveProfile,
    handleSignOut,
  };
}
