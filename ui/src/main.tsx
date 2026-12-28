declare const __APP_VERSION__: string;
import { NowPlaying, useEmbedded } from "./NowPlaying";
import { AnimatePresence } from "motion/react";
import { ChevronUp } from "lucide-react";
import { TitleBar } from "./TitleBar";
import { useEffect, useState, useRef } from "react";
import { createRoot } from "react-dom/client";
import { motion, MotionConfig } from "motion/react";
import type { ActionDefinition } from "./actions";
import { CommandPalette } from "./CommandPalette";
import { SettingsPage } from "./SettingsPage";
import { UploaderEditor, uploaderKey, uploaderLabel } from "./UploaderEditor";
import { Dialog, Input, Switch } from "./ui";
import type { SettingsSectionId, Song, State, UploaderEntry } from "./types";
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
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [settingsSection, setSettingsSection] = useState<SettingsSectionId>("search");
  const [name, rename] = useState("");
  const [volume, adjust] = useState(50);
  const [repeat, loop] = useState(false);
  const [seek, scrub] = useState<number | null>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const actionsRef = useRef<ActionDefinition[]>([]);
  const list = state?.lists.find((l) => l.id === listId) ?? state?.lists[0];
  useEffect(() => {
    const off = window.desktopWindow.onCommand?.((command) => {
      const commands: Record<string, string> = {
        "play-toggle": "player.toggle", previous: "player.previous", next: "player.next",
      };
      const id = commands[command];
      if (!id) return;
      const action = actionsRef.current.find((item) => item.id === id);
      if (action && action.enabled !== false) void action.run();
    });
    return off;
  }, []);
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
    return () => {
      stopped = true;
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
  const uploaderNames = uploaderEntries.map(uploaderLabel).join("、");
  const uploaderCount = uploaderEntries.length;
  const uploadersDirty = JSON.stringify(uploaderEntries) !== savedUploaderKey;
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
  function togglePlayback() {
    if (!canPlay) return;
    return follow
      ? followCmd("toggle")
      : playback?.song
        ? send("toggle")
        : tracks.length && page === 0
          ? play(selected[0] ?? 0)
          : go(1);
  }
  function canStep(delta: number) {
    if (!follow) return true;
    return delta < 0 ? !(owned || !current?.can_previous) : !(!owned && !current?.can_next);
  }
  function stepPlayback(delta: number) {
    if (!canStep(delta)) return;
    return follow ? followCmd(delta < 0 ? "previous" : "next") : send("step", delta);
  }
  function toggleRepeat() {
    if (follow) return;
    loop(!repeat);
    return send("repeat", !repeat);
  }
  function openSettings(section: SettingsSectionId = "search") {
    setSettingsSection(section);
    go(4);
  }
  function focusSearch() {
    go(1);
    requestAnimationFrame(() => searchInput.current?.focus());
  }
  function openNeteaseImport() {
    setFolders([]);
    setAddress("");
    go(5);
  }
  const actions: ActionDefinition[] = [
    { id: "nav.library", title: "前往音乐库", category: "导航", keywords: ["library", "歌单", "播放列表"], run: () => go(0) },
    { id: "nav.search", title: "前往搜索音乐", category: "导航", keywords: ["search", "搜索", "找歌"], run: () => go(1) },
    { id: "nav.follow", title: "前往跟随播放器", category: "导航", keywords: ["follow", "跟随", "外部播放器"], run: () => go(2) },
    { id: "nav.api", title: "前往本机音频接口", category: "导航", keywords: ["api", "接口"], run: () => go(3) },
    { id: "nav.settings", title: "打开设置", category: "导航", keywords: ["settings", "preferences", "设置", "选项"], run: () => openSettings() },
    { id: "nav.favorites", title: "前往收藏与公开歌单", category: "导航", keywords: ["favorites", "netease", "网易云", "收藏"], run: () => go(5) },
    { id: "search.focus", title: "聚焦搜索框", category: "搜索", keywords: ["find", "查找", "搜索音乐"], run: focusSearch },
    ...rankRules.map<ActionDefinition>((rule) => ({
      id: `search.rule.${rule.value}`,
      title: `搜索规则：${rule.label}`,
      category: "搜索",
      keywords: ["search rule", "排序", rule.value],
      run: () => send("searchRule", rule.value),
    })),
    { id: "player.toggle", title: playing ? "暂停播放" : "播放 / 继续", category: "播放", keywords: ["play", "pause", "播放", "暂停"], enabled: canPlay, run: togglePlayback },
    { id: "player.previous", title: "上一首", category: "播放", keywords: ["previous", "prev", "上一首"], enabled: canStep(-1), run: () => stepPlayback(-1) },
    { id: "player.next", title: "下一首", category: "播放", keywords: ["next", "下一首"], enabled: canStep(1), run: () => stepPlayback(1) },
    { id: "player.expand", title: expanded ? "收起播放页" : "展开播放页", category: "播放", keywords: ["now playing", "播放页", "封面"], run: () => expand(!expanded) },
    { id: "player.repeat", title: repeat ? "关闭列表循环" : "开启列表循环", category: "播放", keywords: ["repeat", "loop", "循环"], enabled: !follow, run: toggleRepeat },
    { id: "player.autoReplace", title: state.autoReplace ? "关闭会员歌曲自动替换" : "开启会员歌曲自动替换", category: "播放", keywords: ["replace", "vip", "自动替换", "会员"], run: () => send("autoReplace", !state.autoReplace) },
    { id: "view.sidebar", title: compact ? "展开侧栏" : "收起侧栏", category: "视图", keywords: ["sidebar", "侧栏", "布局"], run: () => setCompact(!compact) },
    { id: "file.new", title: "新建歌单", category: "歌单", keywords: ["new playlist", "创建"], run: () => edit("create") },
    { id: "file.rename", title: "重命名当前歌单", category: "歌单", keywords: ["rename", "名称"], run: () => edit("rename") },
    { id: "file.delete", title: "删除当前歌单", category: "歌单", keywords: ["delete", "remove", "移除"], run: () => edit("delete") },
    { id: "file.import", title: "导入音视频文件", category: "歌单", keywords: ["import", "files", "本地文件"], run: () => send("files") },
    { id: "file.openCache", title: "打开音频缓存目录", category: "文件", keywords: ["cache", "folder", "缓存"], run: () => send("open") },
    { id: "library.scan", title: "重新扫描本地音乐", category: "本地音乐", keywords: ["scan", "refresh", "扫描"], enabled: Boolean(state.musicFolder), run: () => send("scan") },
    { id: "library.choose", title: "选择本地媒体目录", category: "本地音乐", keywords: ["folder", "目录", "本地"], run: () => send("scan", "choose") },
    { id: "settings.uploaders", title: "编辑优先 UP 主", category: "设置", keywords: ["uploader", "up", "up主", "uid"], run: () => show("uploaders") },
    { id: "settings.account", title: "设置：账号与搜索", category: "设置", keywords: ["bilibili", "b站", "音源", "账号"], run: () => openSettings("search") },
    { id: "settings.local", title: "设置：本地音乐", category: "设置", keywords: ["music folder", "媒体库"], run: () => openSettings("local") },
    { id: "settings.cache", title: "设置：音频缓存", category: "设置", keywords: ["cache", "缓存"], run: () => openSettings("cache") },
    { id: "settings.maintenance", title: "设置：诊断与更新", category: "设置", keywords: ["update", "diagnostics", "维护"], run: () => openSettings("maintenance") },
    { id: "account.biliLogin", title: "登录 B 站", category: "账号", keywords: ["bilibili", "login", "哔哩哔哩"], run: () => send("bili-login") },
    { id: "account.biliStatus", title: "刷新 B 站登录状态", category: "账号", keywords: ["bilibili", "status"], run: () => send("bili-status") },
    { id: "account.biliLogout", title: "清除 B 站登录", category: "账号", keywords: ["bilibili", "logout", "退出"], run: () => send("bili-logout") },
    { id: "diagnostics.export", title: "导出诊断包", category: "维护", keywords: ["diagnostic", "log", "日志", "反馈"], run: () => send("diagnostics") },
    { id: "update.check", title: "检查 Sumi 更新", category: "维护", keywords: ["update", "version", "升级", "版本"], run: () => send("checkUpdate") },
    { id: "help.open", title: "打开使用说明", category: "帮助", keywords: ["help", "manual", "教程"], run: () => show("help") },
    { id: "about.open", title: "关于 Sumi", category: "帮助", keywords: ["about", "version", "版本"], run: () => show("about") },
    { id: "app.quit", title: "退出 Sumi", category: "通用", keywords: ["exit", "quit", "关闭"], run: () => window.desktopWindow.run("quit") },
  ];
  actionsRef.current = actions;
  const actionById = new Map(actions.map((action) => [action.id, action]));
  const runAction = (id: string) => {
    const action = actionById.get(id);
    if (action && action.enabled !== false) void action.run();
  };
  return (
    <MotionConfig reducedMotion="user">
      <div className={compact ? "shell compact" : "shell"}>
        <TitleBar
          compact={compact}
          collapse={() => setCompact(!compact)}
          commands={() => setPaletteOpen(true)}
          settings={() => go(4)}
          uploaders={() => show("uploaders")}
          uploaderCount={uploaderCount}
          menus={{
            文件: [
              ["新建歌单", () => runAction("file.new")],
              ["导入音视频文件", () => runAction("file.import")],
              ["打开缓存目录", () => runAction("file.openCache")],
              ["退出 Sumi", () => runAction("app.quit")],
            ],
            播放: [
              [playing ? "暂停" : "播放", () => runAction("player.toggle")],
              ["上一首", () => runAction("player.previous")],
              ["下一首", () => runAction("player.next")],
              [expanded ? "收起播放页" : "展开播放页", () => runAction("player.expand")],
            ],
            视图: [
              [compact ? "展开侧栏" : "收起侧栏", () => runAction("view.sidebar")],
              ["命令面板", () => setPaletteOpen(true)],
              ["跟随播放器", () => runAction("nav.follow")],
              ["设置", () => runAction("nav.settings")],
            ],
            帮助: [
              ["检查更新", () => runAction("update.check")],
              ["导出诊断包", () => runAction("diagnostics.export")],
              ["使用说明", () => runAction("help.open")],
              ["关于 Sumi", () => runAction("about.open")],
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
              ref={searchInput}
              type="search"
              aria-label="搜索音乐"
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
        <Dialog
          open={modal === "help" || modal === "about"}
          title={modal === "help" ? "使用说明" : `Sumi v${state.version || __APP_VERSION__}`}
          onClose={() => show("")}
          footer={<Button onClick={() => show("")}>知道了</Button>}
        >
          {modal === "help" ? (
            <div className="help-content">
              <p>点击顶部「命令」按钮可以打开命令面板，搜索并执行播放、导航、歌单、设置和更新等操作。</p>
              <p>自动跟随会搜索匹配的 B 站音源，按当前进度播放，播完后通知原播放器切到下一首。请在原播放器中开启 Windows 媒体控制（SMTC）。</p>
              <p>托盘菜单可以控制播放；窗口最小化或不在前台时，导入和本地扫描完成会通过 Windows 通知提醒。界面异常退出时会自动尝试重新加载，播放中的音频需要重新播放。</p>
              <p>设置保存在数据目录的 settings.json，旧版设置文件会自动迁移并继续兼容。设置 → 诊断与更新可检查 GitHub 发布、打开下载页或导出本地诊断包；不会自动下载和安装更新。</p>
            </div>
          ) : (
            <div className="help-content">
              <p>独立音乐播放器 · Electron + React · Web Audio</p>
              <p>版本 v{state.version || __APP_VERSION__} · {state.installMode === "portable" ? "便携版" : state.installMode === "installed" ? "安装版" : "开发模式"}</p>
            </div>
          )}
        </Dialog>
        <Dialog
          open={modal === "uploaders"}
          title="优先 UP 主"
          onClose={() => show("")}
          size="lg"
          footer={(
            <Button variant="secondary" onClick={() => show("")}>
              关闭
            </Button>
          )}
        >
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
        </Dialog>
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
                {((i === 2 && follow) || (i === 3 && state.api) || (i === 4 && state.update?.status === "available")) && <i />}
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
                <span
                  className="follow-option"
                  title="播放歌曲时自动搜索匹配的 B 站音源，按当前进度播放，播完后通知原播放器下一首"
                >
                  <Switch
                    checked={state.autoReplace}
                    onChange={(value) => send("autoReplace", value)}
                    label="会员歌曲自动替换"
                  />
                </span>
                <span className="follow-option">
                  <Switch
                    checked={follow}
                    onChange={(value) => send("follow", value)}
                    label="自动跟随"
                  />
                </span>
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
                    已选 {uploaderCount} 个{uploadersDirty && " · 未保存"}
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
            <SettingsPage
              state={state}
              send={send}
              section={settingsSection}
              onSectionChange={setSettingsSection}
              uploaderEntries={uploaderEntries}
              onUploaderEntries={setUploaderEntries}
              onSearchUploaders={searchUploaders}
              onSaveUploaders={saveUploaders}
              source={source}
              onSourceChange={setSource}
              onOpenNetease={openNeteaseImport}
              onShowHelp={() => show("help")}
              notify={notify}
            />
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
                disabled={!canStep(-1)}
                title="上一首"
                onClick={() => stepPlayback(-1)}
              >
                <SkipBack />
              </Button>
              <Button
                className="rounded-full size-10"
                disabled={!canPlay}
                title="播放 / 暂停"
                onClick={togglePlayback}
              >
                {playing ? <Pause /> : <Play />}
              </Button>
              <Button
                variant="ghost"
                disabled={!canStep(1)}
                title="下一首"
                onClick={() => stepPlayback(1)}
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
              onClick={toggleRepeat}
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
        <Dialog
          open={Boolean(modal) && modal !== "help" && modal !== "about" && modal !== "uploaders"}
          title={{ create: "新建歌单", rename: "重命名歌单", delete: "删除歌单" }[modal] || "歌单"}
          onClose={() => show("")}
          size="sm"
        >
          <form
            className="dialog-form"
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
            {modal === "delete" ? (
              <p>确认删除「{list.name}」？此操作无法撤销。</p>
            ) : (
              <Input
                autoFocus
                type="text"
                aria-label="歌单名称"
                maxLength={60}
                required
                value={name}
                onChange={(e) => rename(e.target.value)}
                placeholder="输入歌单名称"
              />
            )}
            <div className="button-row justify-end">
              <Button type="button" variant="secondary" onClick={() => show("")}>取消</Button>
              <Button variant={modal === "delete" ? "destructive" : "default"}>确认</Button>
            </div>
          </form>
        </Dialog>
      </div>
      <CommandPalette open={paletteOpen} actions={actions} onClose={() => setPaletteOpen(false)} />
    </MotionConfig>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
