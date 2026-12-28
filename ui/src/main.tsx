declare const __APP_VERSION__: string;
import { NowPlaying, useEmbedded, type Appearance } from "./NowPlaying";
import { AnimatePresence } from "motion/react";
import { ChevronUp } from "lucide-react";
import { TitleBar } from "./TitleBar";
import { useEffect, useState, useRef } from "react";
import { createRoot } from "react-dom/client";
import { motion, MotionConfig } from "motion/react";
import {
  Heart,
  Music2,
  Library,
  Search,
  Radio,
  AudioLines,
  ArrowLeftRight,
  Settings,
  Plug,
  Play,
  Pause,
  Plus,
  SkipBack,
  SkipForward,
  Repeat,
  Volume2,
  ArrowUp,
  ArrowDown,
  Trash2,
  Headphones,
  FolderOpen,
  Pencil,
  Disc3,
  Star,
} from "lucide-react";
import { Button } from "./button";
import "./style.css";

type Song = {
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
type UploaderEntry = { mid: string; name: string };
type UploaderCandidate = { mid: string; name: string; info?: string };
type List = { id: string; name: string; songs: Song[] };
type State = {
  preferred: string;
  autoFollow: boolean;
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
};
const token = location.hash.slice(1);
const sections = [
  "音乐库",
  "搜索音乐",
  "跟随播放器",
  "本机音频接口",
  "设置",
  "收藏",
];
const icons = [Library, Search, Radio, Plug, Settings, Heart];
const rankRules = [
  {
    value: "balanced",
    label: "接近优先 · 播放量择优",
    hint: "在音频指纹或元数据最接近的匹配中，选择播放量最高的版本",
  },
  {
    value: "popular",
    label: "播放量最高优先",
    hint: "在匹配当前曲目的候选中，优先播放播放量最高的版本",
  },
  {
    value: "match",
    label: "音频匹配度优先",
    hint: "优先选择指纹或元数据最接近的版本，播放量仅用于同分比较",
  },
  {
    value: "duration",
    label: "时长最接近优先",
    hint: "在匹配当前曲目的候选中，优先选择时长最接近原曲的版本",
  },
];
function uploaderKey(name = "") {
  return name.normalize("NFKC").trim().toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
}
function uploaderLabel(entry: UploaderEntry) {
  return entry.name || `UP 主 ${entry.mid}`;
}
function mergeUploaderEntry(entries: UploaderEntry[], candidate: UploaderEntry) {
  const mid = String(candidate.mid || "").trim();
  const name = String(candidate.name || "").trim();
  if (!mid && !name) return entries;
  const next = entries.map((entry) => ({ ...entry }));
  if (mid) {
    const sameMid = next.findIndex((entry) => entry.mid === mid);
    if (sameMid >= 0) {
      next[sameMid] = { mid, name: name || next[sameMid].name };
      return next;
    }
    const key = uploaderKey(name);
    const legacy = next.findIndex(
      (entry) => !entry.mid && !!key && uploaderKey(entry.name) === key,
    );
    if (legacy >= 0) {
      next[legacy] = { mid, name: name || next[legacy].name };
      return next;
    }
    return [...next, { mid, name }];
  }
  const key = uploaderKey(name);
  if (!key || next.some((entry) => uploaderKey(entry.name) === key)) return entries;
  return [...next, { mid: "", name }];
}
function UploaderEditor({
  entries,
  saved,
  onChange,
  onSearch,
  onSave,
}: {
  entries: UploaderEntry[];
  saved: UploaderEntry[];
  onChange: (entries: UploaderEntry[]) => void;
  onSearch: (query: string) => Promise<UploaderCandidate[]>;
  onSave: () => Promise<boolean>;
}) {
  const [saving, setSaving] = useState(false);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<UploaderCandidate[]>([]);
  const [searching, setSearching] = useState(false);
  const [searched, setSearched] = useState(false);
  const [searchError, setSearchError] = useState("");
  const [manual, setManual] = useState("");
  const sequence = useRef(0);
  const dirty = JSON.stringify(entries) !== JSON.stringify(saved);
  const names = entries.map(uploaderLabel).join("、");

  async function save() {
    if (saving) return;
    setSaving(true);
    try {
      await onSave();
    } finally {
      setSaving(false);
    }
  }
  async function runSearch() {
    const text = query.trim();
    if (!text || searching) return;
    const current = ++sequence.current;
    setSearching(true);
    setSearchError("");
    try {
      const found = await onSearch(text);
      if (current !== sequence.current) return;
      setResults(found);
      setSearched(true);
    } catch (error) {
      if (current !== sequence.current) return;
      setResults([]);
      setSearched(true);
      setSearchError(error instanceof Error ? error.message : String(error || "搜索失败，请稍后重试"));
    } finally {
      if (current === sequence.current) setSearching(false);
    }
  }
  function add(entry: UploaderEntry) {
    onChange(mergeUploaderEntry(entries, entry));
  }
  return (
    <div className="uploader-setting">
      <div className="uploader-heading">
        <b>
          <Star size={15} />
          优先 UP 主
        </b>
        <small>
          {dirty ? "有未保存更改" : entries.length ? `已保存 ${entries.length} 个` : "尚未设置"}
        </small>
      </div>
      <small>
        搜索并添加 B 站 UP 主，保存名称和唯一 UID（mid）。匹配时优先按 UID 判定，UP
        主改名后仍有效；没有 UID 的旧配置按名称回退。
      </small>
      <form
        className="uploader-search"
        onSubmit={(e) => {
          e.preventDefault();
          void runSearch();
        }}
      >
        <input
          type="search"
          aria-label="搜索 B 站 UP 主"
          placeholder="输入名称，搜索全站 UP 主"
          value={query}
          maxLength={80}
          onChange={(e) => setQuery(e.target.value)}
        />
        <Button type="submit" size="sm" variant="secondary" disabled={searching || !query.trim()}>
          <Search size={14} />
          {searching ? "搜索中…" : "搜索 UP 主"}
        </Button>
      </form>
      {searchError && (
        <small className="uploader-error" role="alert">
          {searchError}
        </small>
      )}
      {searched && !searching && !searchError && !results.length && (
        <small className="uploader-empty-hint">
          没有找到相关 UP 主，可尝试更完整的关键词，或在下方手动添加名称。
        </small>
      )}
      {results.length > 0 && (
        <div className="uploader-results" role="list" aria-label="UP 主搜索结果">
          {results.map((candidate) => {
            const hasMid = entries.some((entry) => entry.mid === candidate.mid);
            const key = uploaderKey(candidate.name);
            const legacy = entries.some(
              (entry) => !entry.mid && !!key && uploaderKey(entry.name) === key,
            );
            return (
              <div className="uploader-result" role="listitem" key={candidate.mid}>
                <div className="uploader-result-info">
                  <b title={candidate.name}>{candidate.name}</b>
                  <small title={candidate.info}>
                    UID {candidate.mid}
                    {candidate.info ? ` · ${candidate.info}` : ""}
                  </small>
                </div>
                <Button
                  type="button"
                  size="sm"
                  variant={hasMid ? "ghost" : "secondary"}
                  disabled={hasMid}
                  onClick={() => add({ mid: candidate.mid, name: candidate.name })}
                >
                  {hasMid ? "已添加" : legacy ? "绑定 UID" : "添加"}
                </Button>
              </div>
            );
          })}
        </div>
      )}
      <div className="uploader-entries" role="list" aria-label="已选优先 UP 主">
        {entries.length ? (
          entries.map((entry, index) => (
            <div
              className="uploader-entry"
              role="listitem"
              key={entry.mid || `name:${uploaderKey(entry.name)}:${index}`}
            >
              <div className="uploader-entry-info">
                <b title={uploaderLabel(entry)}>{uploaderLabel(entry)}</b>
                <small>
                  {entry.mid ? `UID ${entry.mid}` : "仅名称匹配，建议搜索后绑定 UID"}
                </small>
              </div>
              <button
                type="button"
                className="uploader-remove"
                title={`移除 ${uploaderLabel(entry)}`}
                aria-label={`移除 ${uploaderLabel(entry)}`}
                onClick={() => onChange(entries.filter((_, i) => i !== index))}
              >
                <Trash2 size={14} />
              </button>
            </div>
          ))
        ) : (
          <small className="uploader-empty-hint">
            尚未添加优先 UP 主。搜索并添加后会保存 UID，优先按 UID 精确匹配。
          </small>
        )}
      </div>
      <form
        className="uploader-manual"
        onSubmit={(e) => {
          e.preventDefault();
          const name = manual.trim();
          if (!name || !uploaderKey(name)) return;
          add({ mid: "", name });
          setManual("");
        }}
      >
        <input
          aria-label="手动添加 UP 主名称"
          placeholder="手动添加名称（未绑定 UID）"
          value={manual}
          maxLength={60}
          onChange={(e) => setManual(e.target.value)}
        />
        <Button type="submit" size="sm" variant="ghost" disabled={!manual.trim() || !uploaderKey(manual)}>
          添加名称
        </Button>
      </form>
      <div className="uploader-actions">
        <Button size="sm" variant="secondary" disabled={saving} onClick={save}>
          {saving ? "保存中…" : "保存优先 UP 主"}
        </Button>
        <small className="truncate" title={names}>
          {entries.length ? `已选：${names}` : "尚未设置优先 UP 主"}
        </small>
      </div>
    </div>
  );
}
function plays(value = 0) {
  if (value >= 100000000) return (value / 100000000).toFixed(1).replace(/\.0$/, "") + " 亿";
  if (value >= 10000) return (value / 10000).toFixed(1).replace(/\.0$/, "") + " 万";
  return String(value);
}
function playerName(source = "") {
  const apps = ["cloudmusic", "qqmusic", "kugou", "kwmusic", "kuwo", "spotify", "applemusic", "zunemusic", "foobar2000", "aimp"];
  const names = ["网易云音乐", "QQ 音乐", "酷狗音乐", "酷我音乐", "酷我音乐", "Spotify", "Apple Music", "媒体播放器", "foobar2000", "AIMP"];
  return names[apps.findIndex((id) => source.toLowerCase().includes(id))] || source.replace(/\.exe$/i, "") || "播放器";
}
function clock(value = 0) {
  return (
    Math.floor(value / 60) +
    ":" +
    String(Math.floor(value % 60)).padStart(2, "0")
  );
}
async function request(action: string, params: object) {
  const res = await fetch("/rpc", {
    method: "POST",
    headers: { Authorization: token, "Content-Type": "application/json" },
    body: JSON.stringify({ action, ...params }),
  });
  if (res.status === 204) return;
  const result = await res.json();
  if (!res.ok) throw Error(result.error);
  return result as State;
}

function App() {
  const [state, setState] = useState<State>();
  const revision = useRef(-1);
  const [expanded, expand] = useState(false);
  const embedded = useEmbedded(
    token,
    state?.playback?.song?.source === "local"
      ? state.playback.song.source_id
      : undefined,
  );
  const session = state?.["follow-track"];
  const sessionKey = session && JSON.stringify([session.source, session.title, session.artist, session.album]);
  const sessionArt = useEmbedded(token, sessionKey, "session-cover");
  const [compact, setCompact] = useState(false);
  const platform = "netease";
  const [uid, setUid] = useState("");
  const [address, setAddress] = useState("");
  const [folders, setFolders] = useState<State["folders"]>([]);
  const [basket, setBasket] = useState<Record<string, [string, number]>>({});
  const [fetching, setFetching] = useState(false);
  const [page, setPage] = useState(0);
  const [listId, setList] = useState("");
  const [rows, select] = useState<number[]>([]);
  const [source, setSource] = useState("bilibili");
  const [serviceName, setServiceName] = useState("");
  const [base, setBase] = useState("");
  const [query, setQuery] = useState("");
  const [uploaderEntries, setUploaderEntries] = useState<UploaderEntry[]>([]);
  const savedUploaderKey = JSON.stringify(state?.preferredUploaders || []);
  useEffect(() => {
    setUploaderEntries(state?.preferredUploaders || []);
  }, [savedUploaderKey]);
  const [relay, setRelay] = useState(true);
  const [message, notify] = useState("");
  const [busy, loading] = useState(false);
  const [modal, show] = useState("");
  const [name, rename] = useState("");
  const [volume, adjust] = useState(50);
  const [repeat, loop] = useState(false);
  const [seek, scrub] = useState<number | null>(null);
  const list = state?.lists.find((l) => l.id === listId) ?? state?.lists[0];
  function apply(data?: State) {
    if (data && data.revision > revision.current) {
      if (revision.current < 0) {
        setSource(data.preferred || "local");
        if (data.autoFollow) setPage(2);
      }
      revision.current = data.revision;
      setState(data);
    }
  }
  async function send(action: string, value?: unknown, index?: number) {
    try {
      const data = await request(action, { value, list: list?.id, index });
      apply(data);
      return data;
    } catch (e) {
      notify(String(e));
    }
  }
  async function saveUploaders() {
    const data = await send("preferredUploaders", uploaderEntries);
    if (data) {
      if (data.preferredUploaders) setUploaderEntries(data.preferredUploaders);
      notify("已保存优先 UP 主，下次搜索生效");
      return true;
    }
    return false;
  }
  async function searchUploaders(query: string) {
    const data = await request("searchUploaders", { value: query });
    apply(data);
    return data?.uploaderSearch?.results || [];
  }
  function go(id: number) {
    expand(false);
    setPage(id);
    select([]);
  }
  useEffect(() => {
    let stopped = false;
    async function poll() {
      try {
        apply(await request("state", { revision: revision.current }));
      } catch {
        notify("连接播放器失败，正在重试");
      }
      if (!stopped) setTimeout(poll, 350);
    }
    poll();
    function shortcut(e: KeyboardEvent) {
      if (e.ctrlKey && e.key === "f") {
        e.preventDefault();
        go(1);
        document.querySelector<HTMLInputElement>("input[type=search]")?.focus();
      }
    }
    window.addEventListener("keydown", shortcut);
    return () => {
      stopped = true;
      window.removeEventListener("keydown", shortcut);
    };
  }, []);
  useEffect(() => {
    if (state?.notice && !state.notice.startsWith("正在播放 ·"))
      notify(state.notice);
  }, [state?.notice]);
  useEffect(() => {
    if (message) {
      const timer = setTimeout(() => notify(""), 4000);
      return () => clearTimeout(timer);
    }
  }, [message]);
  useEffect(() => {
    if (page === 2) select([]);
    scrub(null);
  }, [sessionKey, state?.["follow-owned"]]);
  if (!state || !list) return <main>{message || "正在打开歌单…"}</main>;
  const collection = state.collection;
  const picks = Object.values(basket);
  const preferredList = state.preferredUploaders || [];
  const preferredMids = new Set(
    preferredList.map((entry) => entry.mid.trim()).filter(Boolean),
  );
  const preferredNameOnlyKeys = new Set(
    preferredList
      .filter((entry) => !entry.mid.trim())
      .map((entry) => uploaderKey(entry.name))
      .filter(Boolean),
  );
  const preferredNameKeys = new Set(
    preferredList.map((entry) => uploaderKey(entry.name)).filter(Boolean),
  );
  const isPreferredUploader = (song: Song) => {
    const mid = (song.author_mid || "").trim();
    const key = uploaderKey(song.author || "");
    if (mid) return preferredMids.has(mid) || (!!key && preferredNameOnlyKeys.has(key));
    return !!key && preferredNameKeys.has(key);
  };
  const uploaderNames = preferredList.map(uploaderLabel).join("、");
  async function loadCollection(id: string) {
    setFetching(true);
    const result = await send("collection", {
      source: platform,
      id: id.trim(),
    });
    if (result?.collection && !result.collection.songs.length)
      notify("没有可读取的曲目");
    setFetching(false);
  }
  const playback = state.playback;
  const follow = !!state["follow-state"];
  const owned = !!state["follow-owned"];
  const upstream = state["follow-track"];
  const activeSong = owned ? state["follow-song"] : undefined;
  const current = upstream && activeSong ? { ...upstream, title: activeSong.title, artist: activeSong.author, album: "" } : upstream;
  const progress = follow ? (owned ? state["follow-progress"] : current) : playback;
  const playing = progress?.state === "playing";
  const video = follow ? state["follow-cover"] || sessionArt : state.cover;
  const art = follow ? video : embedded || video;
  const player = playerName(current?.source);
  const origin = owned ? player + " · Sumi 接管" : player;
  const sourceName = state.sources[state.preferred || "local"]?.name || "本地音乐";
  const known = progress?.position != null;
  const membership = state["follow-membership"];
  const category = membership?.kind || "checking";
  const duration = progress?.duration || (follow && !owned ? membership?.duration : 0) || 0;
  const position = seek ?? progress?.position ?? 0;
  const elapsed = clock(state["follow-elapsed"]);
  const canSeek = duration > 0 && (!follow || owned || (known && current?.can_seek));
  const statusText = !follow ? "已关闭" : !current ? "等待连接" : playing ? "播放中" :
    progress?.state === "paused" ? "已暂停" : progress?.state === "stopped" ? "已停止" : "准备中";
  function applySeek(value: number) {
    if (canSeek) follow ? send("follow-command", "seek", value) : send("seek", value);
    scrub(null);
  }
  const tracks =
    page === 0
      ? list.songs
      : page === 1
        ? state.results.filter((song) => song.source === source || (source === "local" && song.source === "file"))
        : (state["follow-candidates"] ?? []);
  const matches = page === 2 ? state["follow-matches"] || [] : [];
  const unavailable = (index: number) => matches[index] === "无可用音轨";
  const selected = rows.filter((i) => tracks[i]);
  const one = selected.length === 1;
  const canPlay = !follow || owned || (playing ? current?.can_pause : current?.can_play);
  function play(index: number) {
    if (page === 2 && unavailable(index)) return notify("此结果无可用音轨，请稍后重试或在音源设置中检查");
    if (page === 2) return send("follow-command", "select", index);
    if (owned) {
      notify("请先停止跟随播放器");
      return;
    }
    return page === 0 ? send("play", index) : send("preview", [index]);
  }
  async function move(delta: number) {
    const target = selected[0] + delta;
    if (
      target >= 0 &&
      target < tracks.length &&
      (await send("move", [selected[0], delta]))
    )
      select([target]);
  }
  function edit(action: string) {
    rename(action === "create" ? "" : (list?.name ?? ""));
    show(action);
  }
  const followCmd = (command: string) => send("follow-command", command);
  return (
    <MotionConfig reducedMotion="user">
      <div className={compact ? "shell compact" : "shell"}>
        <TitleBar
          compact={compact}
          collapse={() => setCompact(!compact)}
          settings={() => go(4)}
          uploaders={() => show("uploaders")}
          uploaderCount={state.preferredUploaders?.length || 0}

          menus={{
            文件: [
              ["新建歌单", () => edit("create")],
              ["打开缓存目录", () => send("open")],
              ["退出 Sumi", () => window.desktopWindow.run("close")],
            ],
            播放: [
              [
                "播放 / 暂停",
                () =>
                  document
                    .querySelector<HTMLButtonElement>(
                      'footer [title="播放 / 暂停"]',
                    )
                    ?.click(),
              ],
              [
                "上一首",
                () =>
                  document
                    .querySelector<HTMLButtonElement>('footer [title="上一首"]')
                    ?.click(),
              ],
              [
                "下一首",
                () =>
                  document
                    .querySelector<HTMLButtonElement>('footer [title="下一首"]')
                    ?.click(),
              ],
            ],
            视图: [
              [compact ? "展开侧栏" : "收起侧栏", () => setCompact(!compact)],
              ["跟随播放器", () => go(2)],
              ["设置", () => go(4)],
            ],
            帮助: [
              ["使用说明", () => show("help")],
              ["关于 Sumi", () => show("about")],
            ],
          }}
        >
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if ((!query.trim() && source !== "local") || busy) return;
              go(1);
              loading(true);
              const result = await send("search", {
                query: query.trim(),
                relay,
                source,
              });
              loading(false);
              select(result?.results.length ? [result.selected] : []);
            }}
          >
            <select
              aria-label="音源"
              value={source}
              disabled={busy}
              onChange={(e) => {
                setSource(e.target.value);
                select([]);
              }}
            >
              {Object.entries(state.sources)
                .filter(([key]) => key !== "netease")
                .map(([key, item]) => (
                  <option key={key} value={key}>
                    {item.name}
                  </option>
                ))}
            </select>
            <input
              type="search"
              aria-label="搜索音乐（Ctrl+F）"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={
                source === "local"
                  ? "输入歌名或留空查看全部本地音视频"
                  : source === "url"
                    ? "粘贴音频或视频直链"
                    : "输入视频标题、歌名或歌手"
              }
              maxLength={2048}
            />
            <Button variant="ghost" title="搜索" disabled={busy}>
              <Search />
            </Button>
          </form>
        </TitleBar>
        {(modal === "help" || modal === "about") && (
          <div className="overlay">
            <div className="dialog flex">
              <strong>{modal === "help" ? "使用说明" : "Sumi " + __APP_VERSION__}</strong>
              <p>
                {modal === "help"
                  ? "按 Ctrl+F 搜索音乐，按住 Ctrl 多选添加。自动跟随会搜索匹配的 B 站音源，按当前进度播放，播完后通知原播放器切到下一首。请在原播放器中开启 Windows 媒体控制（SMTC）。"
                  : "独立音乐播放器 · Electron + React · Web Audio"}
              </p>
              <Button onClick={() => show("")}>知道了</Button>
            </div>
          </div>
        )}
        {modal === "uploaders" && (
          <div className="overlay">
            <div className="dialog uploader-dialog">
              <UploaderEditor
                entries={uploaderEntries}
                saved={state.preferredUploaders || []}
                onChange={setUploaderEntries}
                onSearch={searchUploaders}
                onSave={async () => {
                  if (await saveUploaders()) {
                    show("");
                    return true;
                  }
                  return false;
                }}
              />
              <section>
                <Button variant="secondary" onClick={() => show("")}>
                  关闭
                </Button>
              </section>
            </div>
          </div>
        )}
        <aside>
          {[0, 5, 1, 2, 3, 4].map((i) => {
            const section = sections[i];
            const Icon = icons[i];
            return (
              <button
                className={page === i ? "nav active" : "nav"}
                key={section}
                title={section}
                onClick={() => go(i)}
              >
                <Icon size={18} />
                <span>{section}</span>
                {((i === 2 && follow) || (i === 3 && state.api)) && <i />}
              </button>
            );
          })}
          <div className="flex items-center justify-between mt-7 mb-2 px-2 text-xs text-slate-500">
            我的歌单 · {state.lists.length}
            <Button
              variant="ghost"
              size="icon-sm"
              title="新建歌单"
              onClick={() => edit("create")}
            >
              <Plus />
            </Button>
          </div>
          <div className="overflow-auto">
            {state.lists.map((l) => (
              <button
                key={l.id}
                title={l.name}
                className={page === 0 && l === list ? "nav chosen" : "nav"}
                onClick={() => {
                  setList(l.id);
                  go(0);
                }}
              >
                <Music2 size={16} />
                <span className="truncate">{l.name}</span>
                <small className="ml-auto">{l.songs.length}</small>
              </button>
            ))}
          </div>
        </aside>
        <motion.main
          key={page + list.id}
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.16 }}
        >
          <header>
            <h2 className="truncate" title={page === 0 ? list.name : ""}>
              {page === 0 ? list.name : sections[page]}
            </h2>
            {page === 0 && (
              <>
                <small>{tracks.length} 首</small>
                <div className="ml-auto flex">
                  <Button
                    variant="ghost"
                    title="重命名"
                    onClick={() => edit("rename")}
                  >
                    <Pencil />
                  </Button>
                  <Button
                    variant="ghost"
                    title="删除歌单"
                    onClick={() => edit("delete")}
                  >
                    <Trash2 />
                  </Button>
                </div>
              </>
            )}
            {page === 2 && (
              <div className="follow-options">
                <button className="follow-switch" role="switch" aria-checked={state.autoReplace}
                  title="播放歌曲时自动搜索匹配的 B 站音源，按当前进度播放，播完后通知原播放器下一首"
                  onClick={() => send("autoReplace", !state.autoReplace)}>
                  会员歌曲自动替换 <span />
                </button>
                <button className="follow-switch" role="switch" aria-checked={follow}
                  onClick={() => send("follow", !follow)}>
                  自动跟随 <span />
                </button>
              </div>
            )}
          </header>
          {page === 0 && (
            <section>
              <Button variant="secondary" onClick={() => send("files")}>
                <FolderOpen />
                导入音视频
              </Button>
              <small>首次播放时提取视频音轨，保存在音频缓存目录</small>
            </section>
          )}
          {page === 0 && tracks.length > 0 && (
            <section>
              <Button onClick={() => play(0)}>
                <Play />
                播放全部
              </Button>
              <Button variant="secondary" onClick={() => go(1)}>
                <Plus />
                搜索加歌
              </Button>
              {selected.length > 0 && (
                <>
                  <Button
                    variant="ghost"
                    disabled={!one}
                    onClick={() => move(-1)}
                    title="上移"
                  >
                    <ArrowUp />
                  </Button>
                  <Button
                    variant="ghost"
                    disabled={!one}
                    onClick={() => move(1)}
                    title="下移"
                  >
                    <ArrowDown />
                  </Button>
                  <Button
                    variant="ghost"
                    onClick={() => {
                      send("remove", selected);
                      select([]);
                    }}
                  >
                    移除所选
                  </Button>
                </>
              )}
            </section>
          )}
          {page === 1 && (
            <>
              <section>
                <Button
                  disabled={!selected.length || busy}
                  onClick={() => send("add", selected)}
                >
                  <Plus />
                  添加所选
                </Button>
                <Button
                  variant="secondary"
                  disabled={!one}
                  onClick={() => play(selected[0])}
                >
                  <Headphones />
                  {follow && current ? "接力播放" : "试听"}
                </Button>
                <small className="truncate">添加到 · {list.name}</small>
              </section>
              {source === "bilibili" && (
                <section className="search-preferences">
                  <div className="search-rule">
                    <small>搜索规则</small>
                    <select
                      aria-label="搜索排序规则"
                      value={state.searchRule || "balanced"}
                      onChange={(e) => send("searchRule", e.target.value)}
                    >
                      {rankRules.map((rule) => (
                        <option key={rule.value} value={rule.value}>
                          {rule.label}
                        </option>
                      ))}
                    </select>
                    <small className="truncate" title={rankRules.find((rule) => rule.value === (state.searchRule || "balanced"))?.hint}>
                      {rankRules.find((rule) => rule.value === (state.searchRule || "balanced"))?.hint}
                    </small>
                  </div>
                  <UploaderEditor
                    entries={uploaderEntries}
                    saved={state.preferredUploaders || []}
                    onChange={setUploaderEntries}
                    onSearch={searchUploaders}
                    onSave={saveUploaders}
                  />
                </section>
              )}
            </>
          )}
          {page === 2 && (
            <div className="follow-panel">
              <div className="session-card">
                {video && <img className="session-wash" src={video} alt="" referrerPolicy="no-referrer" />}
                <div className="session-art">
                  {video ? <img src={video} alt="当前曲目封面" referrerPolicy="no-referrer" /> : <Disc3 size={65} strokeWidth={1.2} />}
                </div>
                <div className="session-info">
                  <div className="session-source">
                    <span className={playing ? "live" : ""}><AudioLines size={15} />{statusText}</span>
                    {current && <b className="truncate" title={current.source}>{origin}</b>}
                    {current && <span className={"membership " + category} title="曲库标记不代表当前账号的会员权益">
                      {{checking:"识别中…",vip:"VIP 会员歌曲",regular:"非会员歌曲",unknown:"类型未知",restricted:"会员限制"}[category]}
                    </span>}
                  </div>
                  <h3 className="truncate" title={current?.title}>{current?.title || (follow ? "等待播放器" : "自动跟随已关闭")}</h3>
                  <div className="session-artist truncate">{current ?
                    [current.artist || "未知歌手", current.album].filter(Boolean).join("  ·  ") :
                    follow ? "在音乐播放器中开启 Windows 媒体控制（SMTC）并播放歌曲" : "开启后，Sumi 会自动识别正在播放的曲目"}</div>
                  {current && (known && duration > 0 ?
                    <div className="session-time">
                      <span>{clock(position)}</span>
                      <progress value={position} max={duration} aria-label="当前播放进度" />
                      <span>{clock(duration)}</span>
                    </div> :
                    <div className="session-time">
                      {known ? "已播放 " + clock(position) : owned ? "正在读取进度…" : "已跟随播放 " + elapsed}
                      {!known && !owned && <span>{duration ? "总时长 " + clock(duration) : "播放器未提供进度"}</span>}
                    </div>)}
                </div>
              </div>
              {follow && current && <div className="follow-note" role="status">
                <i className={playing ? "live" : ""} />
                <span>{state["follow-status"] || "正在读取播放信息…"}</span>
                {!owned && category === "unknown" && <Button size="sm" variant="secondary"
                  onClick={() => followCmd("retry")}>重新识别</Button>}
                {!!matches.length && matches.every(label => label === "无可用音轨") &&
                  <Button size="sm" variant="secondary" onClick={() => go(4)}>音源设置</Button>}
                {owned && <Button size="sm" variant="secondary" onClick={() => followCmd("return")}>
                  <ArrowLeftRight />交回播放器</Button>}
              </div>}
              <label className="relay-option">
                <input type="checkbox" checked={relay} onChange={(e) => setRelay(e.target.checked)} />
                顶部搜索命中当前歌曲时自动接力，播完通知原播放器切到下一首
              </label>
              <div className="follow-preferences">
                <div className="search-rule">
                  <small>搜索规则</small>
                  <select
                    aria-label="跟随搜索排序规则"
                    value={state.searchRule || "balanced"}
                    onChange={(e) => send("searchRule", e.target.value)}
                  >
                    {rankRules.map((rule) => (
                      <option key={rule.value} value={rule.value}>
                        {rule.label}
                      </option>
                    ))}
                  </select>
                  <small className="truncate" title={rankRules.find((rule) => rule.value === (state.searchRule || "balanced"))?.hint}>
                    {rankRules.find((rule) => rule.value === (state.searchRule || "balanced"))?.hint}
                  </small>
                </div>
                <button
                  type="button"
                  className="uploader-shortcut"
                  title={uploaderNames ? `优先 UP 主：${uploaderNames}` : "设置优先 UP 主"}
                  onClick={() => show("uploaders")}
                >
                  <Star size={14} />
                  <span>优先 UP 主</span>
                  <small>
                    {state.preferredUploaders?.length
                      ? `${state.preferredUploaders.length} 个：${uploaderNames}`
                      : "未设置"}
                  </small>
                  <Pencil size={13} />
                </button>
              </div>
              <div className="candidate-heading">
                <strong>候选音源{tracks.length > 0 && <small> {tracks.length}</small>}</strong>
                <button title="前往音源设置" onClick={() => go(4)}>{sourceName}<Settings size={14} /></button>
                {one && !owned && !unavailable(selected[0]) && <Button size="sm" onClick={() => play(selected[0])}><Play />播放所选</Button>}
                <Button size="sm" variant="secondary" disabled={!current || owned} onClick={() => followCmd("search")}>
                  <Search />搜索并接力
                </Button>
              </div>
              {!tracks.length && <div className="candidate-hint">
                <Radio size={22} />
                <div>{!follow ? "开启自动跟随后可搜索替代版本" : !current ? "连接播放器后，这里会显示匹配结果" :
                  !state.autoReplace ? "自动替换已关闭，仍可手动搜索和播放其他版本。" :
                  "播放歌曲时自动搜索并匹配 B 站音源，按当前进度播放，播完后通知原播放器切到下一首。"}</div>
              </div>}
            </div>
          )}
          {(page < 2 || (page === 2 && tracks.length > 0)) &&
            (tracks.length ? (
              <div className="tracks">
                <div className="line heading">
                  <span>歌曲</span>
                  <span>歌手 / UP 主</span>
                  <span>时长</span>
                </div>
                {tracks.map((song, i) => (
                  <div
                    className={
                      "line track " + (selected.includes(i) ? "selected" : "")
                    }
                    key={
                      song.source +
                      ":" +
                      (song.source_id || song.bvid + ":" + song.page)
                    }
                    onDoubleClick={() => play(i)}
                    onClick={(e) =>
                      select(
                        e.ctrlKey
                          ? selected.includes(i)
                            ? selected.filter((n) => n !== i)
                            : [...selected, i].sort((a, b) => a - b)
                          : [i],
                      )
                    }
                  >
                    <span
                      title={song.title}
                      className="flex items-center gap-3"
                    >
                      <button
                        title={unavailable(i) ? "无可用音轨" : "播放"}
                        disabled={unavailable(i)}
                        className="disabled:opacity-30"
                        onClick={(e) => {
                          e.stopPropagation();
                          play(i);
                        }}
                      >
                        <Play size={15} />
                      </button>
                      <b className="truncate font-medium">{song.title}</b>
                      {matches[i] && <small className={"shrink-0 " + (matches[i].startsWith("最佳") ? "text-emerald-700 font-semibold" : "")}>{matches[i]}</small>}
                    </span>
                    <span className="truncate">
                      {song.source === "local"
                        ? "本地 · "
                        : song.source === "netease"
                          ? "网易云 · "
                          : ""}
                      {song.author}
                      {isPreferredUploader(song) && (
                        <small className="preferred-badge">优先 UP 主</small>
                      )}
                    </span>
                    <span title={song.play ? `播放 ${song.play}` : undefined}>
                      {clock(song.duration)}
                      {song.play ? ` · ${plays(song.play)}` : ""}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <div className="empty">
                <Disc3 size={44} strokeWidth={1.4} />
                <strong>
                  {
                    ["这张歌单还没有歌曲", "搜索喜欢的音乐", "等待匹配的音源"][
                      page
                    ]
                  }
                </strong>
                {page === 0 && (
                  <Button onClick={() => go(1)}>
                    <Plus />
                    搜索加歌
                  </Button>
                )}
              </div>
            ))}
          {page === 5 && (
            <>
              <section>
                {platform === "netease" && (
                  <input
                    placeholder="网易云用户 UID"
                    value={uid}
                    onChange={(e) => setUid(e.target.value)}
                  />
                )}
                <Button
                  variant="secondary"
                  disabled={fetching}
                  onClick={async () => {
                    setFetching(true);
                    const data = await send("folders", {
                      source: platform,
                      uid: uid.trim(),
                    });
                    setFolders(data?.folders || []);
                    if (data && !data.folders?.length)
                      notify("没有可读取的列表");
                    setFetching(false);
                  }}
                >
                  {platform === "netease" ? "读取公开歌单" : "我的收藏夹"}
                </Button>
              </section>
              {folders?.length ? (
                <select
                  value=""
                  onChange={(e) => {
                    setAddress(e.target.value);
                    loadCollection(e.target.value);
                  }}
                  disabled={fetching}
                >
                  <option value="" disabled>
                    选择歌单或收藏夹
                  </option>
                  {folders.map((folder) => (
                    <option key={folder.id} value={folder.id}>
                      {folder.title}
                    </option>
                  ))}
                </select>
              ) : null}
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  loadCollection(address);
                }}
              >
                <input
                  required
                  value={address}
                  onChange={(e) => setAddress(e.target.value)}
                  placeholder={
                    platform === "netease"
                      ? "网易云公开歌单链接或编号"
                      : "网易云歌单编号"
                  }
                />
                <Button disabled={fetching}>
                  {fetching ? "读取中…" : "读取列表"}
                </Button>
              </form>
              <section>
                <Button
                  variant="secondary"
                  disabled={!collection}
                  onClick={() => {
                    if (!collection) return;
                    const next = { ...basket };
                    collection.songs.forEach(
                      (song, i) =>
                        (next[
                          song.source +
                            ":" +
                            (song.source_id || song.bvid) +
                            ":" +
                            song.page
                        ] = [collection.key, i]),
                    );
                    setBasket(next);
                  }}
                >
                  全选当前
                </Button>
                <Button variant="ghost" onClick={() => setBasket({})}>
                  清空选择
                </Button>
                <select
                  className="ml-auto max-w-44"
                  value={list.id}
                  onChange={(e) => setList(e.target.value)}
                >
                  {state.lists.map((l) => (
                    <option key={l.id} value={l.id}>
                      {l.name}
                    </option>
                  ))}
                </select>
                <Button
                  disabled={!picks.length || fetching}
                  onClick={async () => {
                    const data = await send("combine", picks);
                    if (data) {
                      setBasket({});
                      notify(data.notice || "已加入歌单");
                    }
                  }}
                >
                  加入歌单（{picks.length}）
                </Button>
              </section>
              {collection ? (
                <>
                  <b className="truncate shrink-0">
                    {collection.key.startsWith("netease:")
                      ? "网易云"
                      : "外部服务"}{" "}
                    · {collection.title} · {collection.songs.length} 首
                  </b>
                  <div className="tracks">
                    {collection.songs.map((song, i) => {
                      const key =
                        song.source +
                        ":" +
                        (song.source_id || song.bvid) +
                        ":" +
                        song.page;
                      return (
                        <label className="line track" key={key}>
                          <span className="flex gap-3 items-center min-w-0">
                            <input
                              className="accent-primary"
                              type="checkbox"
                              checked={!!basket[key]}
                              onChange={(e) => {
                                const next = { ...basket };
                                if (e.target.checked)
                                  next[key] = [collection.key, i];
                                else delete next[key];
                                setBasket(next);
                              }}
                            />
                            <span className="truncate">{song.title}</span>
                          </span>
                          <span className="truncate">{song.author}</span>
                          <span>{clock(song.duration)}</span>
                        </label>
                      );
                    })}
                  </div>
                </>
              ) : (
                <p>切换歌单可保留勾选。播放时通过指定的外部服务匹配音源。</p>
              )}
            </>
          )}
          {page === 3 && (
            <>
              <p>
                允许本机应用搜索外部音源、获取临时链接或通过 POST /v1/play
                发送媒体地址给 Sumi 播放。
              </p>
              <strong>{state.api?.[0] ?? "接口已关闭"}</strong>
              <section>
                <Button onClick={() => send("api", !state.api)}>
                  {state.api ? "停用接口" : "启用接口"}
                </Button>
                <Button
                  variant="secondary"
                  disabled={!state.api}
                  onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(
                        state.api![0] +
                          "\nAuthorization: Bearer " +
                          state.api![1],
                      );
                      notify("连接信息已复制");
                    } catch {
                      notify("剪贴板不可用");
                    }
                  }}
                >
                  复制地址和令牌
                </Button>
              </section>
              <p>GET /v1/search　 POST /v1/resolve　 GET /v1/audio/…</p>
            </>
          )}
          {page === 4 && (
            <>
              <UploaderEditor
                entries={uploaderEntries}
                saved={state.preferredUploaders || []}
                onChange={setUploaderEntries}
                onSearch={searchUploaders}
                onSave={saveUploaders}
              />
              <strong>哔哩哔哩网页登录</strong>
              <p>搜索复用 Sumi 内的 B 站网页会话。登录后关闭网页并刷新状态。播放时直接使用 B 站视频音轨，也可使用授权媒体库或本地缓存。</p>
              <section>
                <Button onClick={() => send("bili-login")}>登录 B 站</Button>
                <Button variant="secondary" onClick={() => send("bili-status")}>刷新状态</Button>
                <Button variant="ghost" onClick={() => send("bili-logout")}>清除登录</Button>
                <small>{state.biliStatus || "尚未检查"}</small>
              </section>
              <section>
                <b>B 站视频对应的授权媒体库</b>
                <select value={state.videoLibrary} onChange={(e) => send("videoLibrary", e.target.value)}>
                  <option value="">仅本地缓存和含 BV 号的文件</option>
                  {Object.entries(state.sources).filter(([, item]) => item.base).map(([key, item]) =>
                    <option key={key} value={key}>{item.name}</option>)}
                </select>
              </section>
              <strong>外部搜索服务</strong>
              <p>
                填写搜索程序提供的 HTTP
                服务根地址。添加后，可在顶部音源菜单中选择。
              </p>
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (await send("connect", { name: serviceName, base })) {
                    setBase("");
                    setServiceName("");
                    notify("已添加搜索服务");
                  }
                }}
              >
                <input
                  required
                  maxLength={32}
                  value={serviceName}
                  onChange={(e) => setServiceName(e.target.value)}
                  placeholder="服务名称"
                />
                <input
                  required
                  type="url"
                  value={base}
                  onChange={(e) => setBase(e.target.value)}
                  placeholder="http://127.0.0.1:8080"
                />
                <Button>添加</Button>
              </form>
              {Object.entries(state.sources)
                .filter(([, s]) => s.base)
                .map(([id, s]) => (
                  <section key={id}>
                    <b>{s.name}</b>
                    <small className="truncate">{s.base}</small>
                    <Button
                      variant="ghost"
                      onClick={async () => {
                        if ((await send("disconnect", id)) && source === id)
                          setSource("url");
                      }}
                    >
                      移除服务
                    </Button>
                  </section>
                ))}
              {(
                <section>
                  <b>跟随播放器时优先搜索</b>
                  <select
                    value={state.preferred}
                    onChange={(e) => { setSource(e.target.value || "local"); send("preferred", e.target.value); }}
                  >
                    <option value="bilibili">哔哩哔哩（网页）</option>
                    <option value="">本地音乐</option>
                    {Object.entries(state.sources)
                      .filter(([, s]) => s.base)
                      .map(([id, s]) => (
                        <option value={id} key={id}>
                          {s.name}
                        </option>
                      ))}
                  </select>
                </section>
              )}
              <strong>音源管理</strong>
              {Object.entries(state.sources)
                .filter(([id, item]) => !item.base && id !== "url" && id !== "bilibili")
                .map(([id, item]) => (
                  <section key={id}>
                    <b>{item.name}</b>
                    {id === "netease" && (
                      <Button
                        variant="secondary"
                        onClick={() => {
                          setFolders([]);
                          setAddress("");
                          go(5);
                        }}
                      >
                        导入公开歌单
                      </Button>
                    )}
                    {item.directory && (
                      <>
                        <Button
                          variant="secondary"
                          onClick={() => send("scan", "choose")}
                        >
                          选择媒体目录
                        </Button>
                        <Button
                          disabled={!state.musicFolder}
                          variant="ghost"
                          onClick={() => send("scan")}
                        >
                          重新扫描
                        </Button>
                      </>
                    )}
                  </section>
                ))}
              <p className="break-all">
                {state.musicFolder ||
                  "选择媒体目录后，启动时自动扫描本地音视频。"}
              </p>
              <strong>音频缓存</strong>
              <p>播放时自动保存音频和网易云对应关系，下次优先播放本地版本。</p>
              <input readOnly value={state.folder} />
              <section>
                <Button onClick={() => send("folder")}>更改目录</Button>
                <Button variant="secondary" onClick={() => send("open")}>
                  <FolderOpen />
                  打开目录
                </Button>
                <Button
                  variant="ghost"
                  onClick={() => send("folder", "default")}
                >
                  恢复默认
                </Button>
              </section>
              <p>
                默认保存在程序旁的 AudioCache
                文件夹。切换目录后，旧文件保留在原处。
              </p>
            </>
          )}
        </motion.main>
        <AnimatePresence>
          {expanded && (
            <NowPlaying
              title={
                (follow ? current?.title : playback?.song?.title) ||
                "当前没有播放"
              }
              artist={(follow ? current?.artist : playback?.song?.author) || ""}
              source={follow ? origin : playback?.playlist || "Sumi"}
              audio={follow ? sessionArt : embedded}
              video={video}
              playing={playing}
              initial={state.appearance}
              save={(v) => send("appearance", v)}
              close={() => expand(false)}
            />
          )}
        </AnimatePresence>
        <footer>
          <button
            title={expanded ? "收起播放页" : "展开播放页"}
            className="flex items-center gap-3 min-w-0 text-left"
            onClick={() => expand(!expanded)}
          >
            {art ? (
              <img
                className="size-11 object-cover rounded-md"
                src={art}
                alt=""
                referrerPolicy="no-referrer"
              />
            ) : (
              <Disc3 size={35} className="text-primary shrink-0" />
            )}
            <div className="truncate">
              <b>
                {follow
                  ? current?.title || "等待播放器"
                  : playback?.song?.title || "当前没有播放"}
              </b>
              <small className="block">
                {follow
                  ? [current?.artist, origin].filter(Boolean).join(" · ")
                  : playback?.song
                    ? playback.playlist +
                      " · " +
                      (playback.local ? "本地音频" : playback.provider)
                    : ""}
              </small>
            </div>
            <ChevronUp size={17} className={expanded ? "rotate-180" : ""} />
          </button>
          <div className="flex flex-col gap-1 items-center">
            <div className="flex items-center gap-2">
              <Button
                variant="ghost"
                disabled={follow && (owned || !current?.can_previous)}
                title="上一首"
                onClick={() => follow ? followCmd("previous") : send("step", -1)}
              >
                <SkipBack />
              </Button>
              <Button
                className="rounded-full size-10"
                disabled={!canPlay}
                title="播放 / 暂停"
                onClick={() =>
                  follow
                    ? followCmd("toggle")
                    : playback?.song
                      ? send("toggle")
                      : tracks.length && page === 0
                        ? play(selected[0] ?? 0)
                        : go(1)
                }
              >
                {playing ? <Pause /> : <Play />}
              </Button>
              <Button
                variant="ghost"
                disabled={follow && !owned && !current?.can_next}
                title="下一首"
                onClick={() => (follow ? followCmd("next") : send("step", 1))}
              >
                <SkipForward />
              </Button>
            </div>
            <div className="flex items-center w-full gap-2">
              {follow && !known ? (
                <small className="follow-clock">{!current ? "等待播放器" : owned ? "正在读取进度…" : "已跟随播放 " + elapsed}</small>
              ) : <>
                <small>{clock(position)}</small>
                <input className="flex-1" type="range" aria-label="播放进度"
                  disabled={!canSeek} max={duration || 1} step="0.1" value={position}
                  onChange={(e) => scrub(+e.target.value)}
                  onPointerUp={(e) => applySeek(+e.currentTarget.value)}
                  onPointerCancel={() => scrub(null)}
                  onKeyUp={(e) => applySeek(+e.currentTarget.value)} />
                <small>{duration ? clock(duration) : "--:--"}</small>
              </>}
            </div>
          </div>
          <div className="flex justify-end items-center gap-3">
            <Button
              variant="ghost"
              title="列表循环"
              disabled={follow}
              className={repeat ? "text-primary bg-secondary" : ""}
              onClick={() => {
                loop(!repeat);
                send("repeat", !repeat);
              }}
            >
              <Repeat />
            </Button>
            <Volume2 size={17} />
            <input
              type="range"
              className="w-24"
              title="Sumi 播放音量"
              disabled={follow && !owned}
              value={volume}
              onChange={(e) => {
                adjust(+e.target.value);
                send("volume", +e.target.value / 100);
              }}
            />
          </div>
        </footer>
        {message && <div className="toast">{message}</div>}
        {modal && modal !== "help" && modal !== "about" && modal !== "uploaders" && (
          <div className="overlay">
            <form
              className="dialog"
              onSubmit={async (e) => {
                e.preventDefault();
                const data = await send(modal, name);
                if (data) {
                  if (modal === "create") setList(data.lists.at(-1)!.id);
                  go(0);
                  show("");
                }
              }}
            >
              <strong>
                {
                  {
                    create: "新建歌单",
                    rename: "重命名歌单",
                    delete: "删除歌单",
                  }[modal]
                }
              </strong>
              {modal === "delete" ? (
                <p>确认删除「{list.name}」？</p>
              ) : (
                <input
                  autoFocus
                  type="text"
                  maxLength={60}
                  required
                  value={name}
                  onChange={(e) => rename(e.target.value)}
                />
              )}
              <section>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => show("")}
                >
                  取消
                </Button>
                <Button>确认</Button>
              </section>
            </form>
          </div>
        )}
      </div>
    </MotionConfig>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
