import type { Appearance } from "./NowPlaying";

export type Song = {
  title: string;
  author: string;
  author_mid?: string;
  duration: number;
  bvid: string;
  source: string;
  source_id: string;
  page: number;
  play?: number;
};

export type UploaderEntry = { mid: string; name: string };
export type UploaderCandidate = { mid: string; name: string; info?: string };
export type List = { id: string; name: string; songs: Song[] };

export type UpdateInfo = {
  status: "available" | "latest" | "error";
  currentVersion: string;
  latestVersion: string | null;
  url: string;
  notes: string;
  publishedAt: string;
  mode: "development" | "portable" | "installed";
  checkedAt: number;
  error: string | null;
};

export type SettingsSectionId =
  | "search"
  | "uploaders"
  | "local"
  | "cache"
  | "maintenance"
  | "about";

export type State = {
  preferred: string;
  autoFollow: boolean;
  quitOnClose: boolean;
  autoReplace: boolean;
  searchRule?: string;
  preferredUploaders?: UploaderEntry[];
  uploaderSearch?: { query: string; results: UploaderCandidate[] };
  "follow-membership"?: { kind: "checking" | "vip" | "regular" | "unknown" | "restricted"; duration?: number };
  biliStatus?: string;
  videoLibrary: string;
  revision: number;
  musicFolder: string;
  folders?: { id: string; title: string }[];
  collection?: { key: string; title: string; songs: Song[] };
  appearance?: Appearance;
  cover?: string;
  "follow-cover"?: string;
  "follow-progress"?: { state: string; position: number; duration: number };
  sources: Record<string, { base?: string; name: string; directory: boolean }>;
  lists: List[];
  folder: string;
  results: Song[];
  selected: number;
  notice?: string;
  api?: [string, string];
  playback?: {
    song?: Song;
    playlist: string;
    state: string;
    local: boolean;
    provider: string;
    position: number;
    duration: number;
  };
  "follow-state"?: boolean;
  "follow-owned"?: boolean;
  "follow-status"?: string;
  "follow-elapsed"?: number;
  "follow-song"?: Song;
  "follow-track"?: {
    title: string; artist: string; source: string; album: string; state: string;
    position: number | null; duration: number; can_play: boolean; can_pause: boolean;
    can_previous: boolean; can_next: boolean; can_seek: boolean;
  };
  "follow-candidates"?: Song[];
  "follow-matches"?: string[];
  installMode?: "development" | "portable" | "installed";
  version?: string;
  update?: UpdateInfo;
  diagnostics?: string;
};
