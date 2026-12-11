import { createClient, type SupabaseClient } from "@supabase/supabase-js";
import type { ParlayLeg, TrackedPlay } from "./canvasCards";
import type { BackyardSavedFilters } from "./savedFilters";

const SUPABASE_URL = process.env.NEXT_PUBLIC_SUPABASE_URL || "";
const SUPABASE_KEY =
  process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY ||
  process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ||
  "";

export const isSupabaseConfigured = Boolean(SUPABASE_URL && SUPABASE_KEY);

let browserClient: SupabaseClient | null = null;

export function getSupabaseClient(): SupabaseClient | null {
  if (!isSupabaseConfigured) return null;
  if (!browserClient) {
    browserClient = createClient(SUPABASE_URL, SUPABASE_KEY, {
      auth: {
        persistSession: true,
        autoRefreshToken: true,
        detectSessionInUrl: true,
      },
    });
  }
  return browserClient;
}

export interface UserProfileRecord {
  id: string;
  username: string | null;
  unit_size: number | null;
  theme: "light" | "dark";
  saved_filters?: BackyardSavedFilters | null;
  updated_at?: string;
}

interface TrackedPlayDbRow {
  id: string;
  user_id: string;
  sport: string;
  game_id: string;
  date: string;
  matchup: string;
  market: string;
  side_label: string;
  odds: number | null;
  model_prob: number | null;
  units: number;
  status: string;
  legs: ParlayLeg[] | null;
  actual_summary: string | null;
  auto_graded: boolean;
  manual_override: boolean;
  added_at: string;
}

function playToDbRow(userId: string, play: TrackedPlay): TrackedPlayDbRow {
  return {
    id: play.id,
    user_id: userId,
    sport: play.sport ?? "NHL",
    game_id: String(play.gameId),
    date: play.date,
    matchup: play.matchup,
    market: play.market,
    side_label: play.sideLabel,
    odds: play.odds ?? null,
    model_prob: play.modelProb ?? null,
    units: play.units,
    status: play.status,
    legs: play.legs ?? null,
    actual_summary: play.actualSummary ?? null,
    auto_graded: Boolean(play.autoGraded),
    manual_override: Boolean(play.manualOverride),
    added_at: play.addedAt || new Date().toISOString(),
  };
}

function dbRowToPlay(row: TrackedPlayDbRow): TrackedPlay {
  const numGameId = Number(row.game_id);
  const gameId =
    row.sport === "SOCCER" || Number.isNaN(numGameId) ? row.game_id : numGameId;
  return {
    id: row.id,
    sport: (row.sport as TrackedPlay["sport"]) || "NHL",
    gameId,
    date: row.date,
    matchup: row.matchup,
    market: row.market as TrackedPlay["market"],
    sideLabel: row.side_label,
    odds: row.odds,
    modelProb: row.model_prob !== null ? Number(row.model_prob) : null,
    units: Number(row.units) || 1,
    status: (row.status as TrackedPlay["status"]) || "PENDING",
    addedAt: row.added_at,
    legs: Array.isArray(row.legs) ? row.legs : undefined,
    actualSummary: row.actual_summary ?? undefined,
    autoGraded: Boolean(row.auto_graded),
    manualOverride: Boolean(row.manual_override),
  };
}

export async function fetchUserProfile(userId: string): Promise<UserProfileRecord | null> {
  const sb = getSupabaseClient();
  if (!sb) return null;

  const fullRes = await sb
    .from("profiles")
    .select("id, username, unit_size, theme, saved_filters, updated_at")
    .eq("id", userId)
    .maybeSingle();

  if (!fullRes.error && fullRes.data) {
    return {
      id: fullRes.data.id,
      username: fullRes.data.username ?? null,
      unit_size:
        fullRes.data.unit_size !== null && fullRes.data.unit_size !== undefined
          ? Number(fullRes.data.unit_size)
          : null,
      theme: fullRes.data.theme === "dark" ? "dark" : "light",
      saved_filters: (fullRes.data.saved_filters as BackyardSavedFilters | null) ?? null,
      updated_at: fullRes.data.updated_at,
    };
  }

  // Graceful fallback if saved_filters column hasn't been added via SQL yet
  const { data, error } = await sb
    .from("profiles")
    .select("id, username, unit_size, theme, updated_at")
    .eq("id", userId)
    .maybeSingle();
  if (error || !data) return null;
  return {
    id: data.id,
    username: data.username ?? null,
    unit_size: data.unit_size !== null && data.unit_size !== undefined ? Number(data.unit_size) : null,
    theme: data.theme === "dark" ? "dark" : "light",
    saved_filters: null,
    updated_at: data.updated_at,
  };
}

export async function upsertUserProfile(
  userId: string,
  patch: Partial<Pick<UserProfileRecord, "username" | "unit_size" | "theme" | "saved_filters">>
): Promise<boolean> {
  const sb = getSupabaseClient();
  if (!sb) return false;
  const { error } = await sb.from("profiles").upsert(
    {
      id: userId,
      ...patch,
      updated_at: new Date().toISOString(),
    },
    { onConflict: "id" }
  );
  if (error && "saved_filters" in patch) {
    // Retry without saved_filters if DB column hasn't been migrated yet
    const rest = { ...patch };
    delete rest.saved_filters;
    if (Object.keys(rest).length === 0) return false;
    const retry = await sb.from("profiles").upsert(
      {
        id: userId,
        ...rest,
        updated_at: new Date().toISOString(),
      },
      { onConflict: "id" }
    );
    return !retry.error;
  }
  return !error;
}

export async function fetchUserPlays(userId: string): Promise<TrackedPlay[]> {
  const sb = getSupabaseClient();
  if (!sb) return [];
  const { data, error } = await sb
    .from("tracked_plays")
    .select("*")
    .eq("user_id", userId)
    .order("added_at", { ascending: false })
    .limit(500);
  if (error || !data) return [];
  return (data as TrackedPlayDbRow[]).map(dbRowToPlay);
}

export async function upsertUserPlaysBulk(
  userId: string,
  plays: TrackedPlay[]
): Promise<boolean> {
  const sb = getSupabaseClient();
  if (!sb || plays.length === 0) return false;
  const rows = plays.map((p) => playToDbRow(userId, p));
  const { error } = await sb
    .from("tracked_plays")
    .upsert(rows, { onConflict: "user_id,id" });
  return !error;
}

export async function deleteUserPlay(userId: string, playId: string): Promise<boolean> {
  const sb = getSupabaseClient();
  if (!sb) return false;
  const { error } = await sb
    .from("tracked_plays")
    .delete()
    .eq("user_id", userId)
    .eq("id", playId);
  return !error;
}

export async function clearAllUserPlays(userId: string): Promise<boolean> {
  const sb = getSupabaseClient();
  if (!sb) return false;
  const { error } = await sb
    .from("tracked_plays")
    .delete()
    .eq("user_id", userId);
  return !error;
}
