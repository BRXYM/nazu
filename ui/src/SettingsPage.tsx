declare const __APP_VERSION__: string;
import { useState, type ComponentType } from "react";
import {
  Download,
  ExternalLink,
  FileText,
  FolderOpen,
  HardDrive,
  Info,
  LogIn,
  LogOut,
  RefreshCw,
  Search,
  Star,
  Wrench,
} from "lucide-react";
import { Button } from "./button";
import { UploaderEditor } from "./UploaderEditor";
import {
  Alert,
  Badge,
  Field,
  Input,
  Select,
  SettingCard,
  SettingRow,
  Switch,
} from "./ui";
import type {
  SettingsSectionId,
  State,
  UploaderCandidate,
  UploaderEntry,
  UpdateInfo,
} from "./types";

type Send = (action: string, value?: unknown, index?: number) => Promise<State | undefined>;

const navigation: {
  id: SettingsSectionId;
  label: string;
  description: string;
  icon: ComponentType<{ size?: number }>;
}[] = [
  { id: "search", label: "账号与搜索", description: "B 站登录、外部服务与音源", icon: Search },
  { id: "uploaders", label: "优先 UP 主", description: "搜索排序时优先匹配的 UP 主", icon: Star },
  { id: "local", label: "本地音乐", description: "本地媒体目录与扫描", icon: FolderOpen },
  { id: "cache", label: "音频缓存", description: "缓存位置与打开目录", icon: HardDrive },
  { id: "maintenance", label: "诊断与更新", description: "诊断包与版本检查", icon: Wrench },
  { id: "about", label: "关于", description: "版本、后台辅助与存储位置", icon: Info },
];

const modeLabels: Record<string, string> = {
  installed: "安装版",
  portable: "便携版",
  development: "开发模式",
};

function timeLabel(seconds?: number) {
  if (!seconds) return "";
  try {
    return new Date(seconds * 1000).toLocaleString("zh-CN", {
      year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
    });
  } catch {
    return "";
  }
}

export function SettingsPage({
  state,
  send,
  section,
  onSectionChange,
  uploaderEntries,
  onUploaderEntries,
  onSearchUploaders,
  onSaveUploaders,
  source,
  onSourceChange,
  onOpenNetease,
  onShowHelp,
  notify,
}: {
  state: State;
  send: Send;
  section: SettingsSectionId;
  onSectionChange: (section: SettingsSectionId) => void;
  uploaderEntries: UploaderEntry[];
  onUploaderEntries: (entries: UploaderEntry[]) => void;
  onSearchUploaders: (query: string) => Promise<UploaderCandidate[]>;
  onSaveUploaders: () => Promise<boolean>;
  source: string;
  onSourceChange: (source: string) => void;
  onOpenNetease: () => void;
  onShowHelp: () => void;
  notify: (message: string) => void;
}) {
  const [serviceName, setServiceName] = useState("");
  const [base, setBase] = useState("");
  const [checking, setChecking] = useState(false);
  const [diagnosing, setDiagnosing] = useState(false);
  const [savingCloseBehavior, setSavingCloseBehavior] = useState(false);
  const mode = state.update?.mode || state.installMode || "development";
  const version = state.version || __APP_VERSION__;
  const services = Object.entries(state.sources).filter(([, item]) => Boolean(item.base));
  const managedSources = Object.entries(state.sources).filter(
    ([id, item]) => !item.base && id !== "url" && id !== "bilibili" && !item.directory,
  );

  async function saveCloseBehavior(checked: boolean) {
    setSavingCloseBehavior(true);
    try {
      await send("quit-on-close", checked);
    } finally {
      setSavingCloseBehavior(false);
    }
  }

  async function checkUpdate() {
    if (checking) return;
    setChecking(true);
    try {
      await send("checkUpdate");
    } finally {
      setChecking(false);
    }
  }
  async function exportDiagnostics() {
    if (diagnosing) return;
    setDiagnosing(true);
    try {
      const data = await send("diagnostics");
      if (data?.diagnostics) notify("诊断包已导出");
    } finally {
      setDiagnosing(false);
    }
  }
  async function openRelease(url: string) {
    try {
      await window.desktopWindow.run("open-release", { url });
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error));
    }
  }
  async function reveal(path: string) {
    try {
      await window.desktopWindow.run("reveal", { path });
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error));
    }
  }
  async function removeSource(id: string) {
    const data = await send("disconnect", id);
    if (data && source === id) onSourceChange("url");
  }

  return (
    <div className="settings-layout">
      <nav className="settings-nav" aria-label="设置分类">
        <div className="settings-nav-title">设置</div>
        {navigation.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.id}
              type="button"
              className={section === item.id ? "settings-nav-item active" : "settings-nav-item"}
              aria-current={section === item.id ? "page" : undefined}
              onClick={() => onSectionChange(item.id)}
            >
              <Icon size={16} />
              <span>
                <b>{item.label}</b>
                <small>{item.description}</small>
              </span>
            </button>
          );
        })}
      </nav>
      <div className="settings-detail">
        {section === "search" && (
          <>
            <SettingCard
              title="哔哩哔哩账号"
              description="搜索复用 Sumi 内的 B 站网页会话。登录后关闭网页并刷新状态；播放时直接使用视频音轨或本地缓存。"
              actions={<Badge tone={state.biliStatus === "已登录" ? "success" : "default"}>{state.biliStatus || "尚未检查"}</Badge>}
            >
              <div className="button-row">
                <Button onClick={() => send("bili-login")}><LogIn size={15} />登录 B 站</Button>
                <Button variant="secondary" onClick={() => send("bili-status")}><RefreshCw size={15} />刷新状态</Button>
                <Button variant="ghost" onClick={() => send("bili-logout")}><LogOut size={15} />清除登录</Button>
              </div>
            </SettingCard>

            <SettingCard
              title="视频对应的授权媒体库"
              description="播放 B 站视频时，优先从指定媒体库读取对应音频，仍保留本地缓存回退。"
            >
              <Field label="媒体库" htmlFor="setting-video-library">
                <Select
                  id="setting-video-library"
                  value={state.videoLibrary}
                  onChange={(event) => send("videoLibrary", event.target.value)}
                >
                  <option value="">仅本地缓存和含 BV 号的文件</option>
                  {services.map(([key, item]) => (
                    <option key={key} value={key}>{item.name}</option>
                  ))}
                </Select>
              </Field>
            </SettingCard>

            <SettingCard
              title="外部搜索服务"
              description="填写搜索程序提供的 HTTP 服务根地址。添加后可在顶部音源菜单选择。"
            >
              <form
                className="form-row"
                onSubmit={async (event) => {
                  event.preventDefault();
                  const data = await send("connect", { name: serviceName, base });
                  if (data) {
                    setBase("");
                    setServiceName("");
                    notify("已添加搜索服务");
                  }
                }}
              >
                <Field label="服务名称" htmlFor="setting-service-name">
                  <Input
                    id="setting-service-name"
                    required
                    maxLength={32}
                    value={serviceName}
                    onChange={(event) => setServiceName(event.target.value)}
                    placeholder="例如：局域网搜索"
                  />
                </Field>
                <Field label="服务地址" htmlFor="setting-service-base">
                  <Input
                    id="setting-service-base"
                    required
                    type="url"
                    value={base}
                    onChange={(event) => setBase(event.target.value)}
                    placeholder="http://127.0.0.1:8080"
                  />
                </Field>
                <Button type="submit" className="self-end">添加服务</Button>
              </form>
              {services.length > 0 ? (
                <div className="ui-list">
                  {services.map(([id, item]) => (
                    <div className="ui-list-row" key={id}>
                      <div className="ui-list-main">
                        <b>{item.name}</b>
                        <small className="truncate">{item.base}</small>
                      </div>
                      <Button variant="ghost" size="sm" onClick={() => removeSource(id)}>移除服务</Button>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="ui-muted">尚未添加外部搜索服务。</p>
              )}
            </SettingCard>

            <SettingCard
              title="跟随播放器时优先搜索"
              description="自动跟随播放器播放时，优先使用这里的音源匹配当前曲目。"
            >
              <Field label="优先音源" htmlFor="setting-preferred-source">
                <Select
                  id="setting-preferred-source"
                  value={state.preferred}
                  onChange={(event) => {
                    onSourceChange(event.target.value || "local");
                    void send("preferred", event.target.value);
                  }}
                >
                  <option value="bilibili">哔哩哔哩（网页）</option>
                  <option value="">本地音乐</option>
                  {services.map(([id, item]) => (
                    <option value={id} key={id}>{item.name}</option>
                  ))}
                </Select>
              </Field>
            </SettingCard>

            <SettingCard title="音源管理" description="管理内置音源和目录扫描之外的来源。">
              {managedSources.length ? managedSources.map(([id, item]) => (
                <SettingRow key={id} label={item.name} description={item.base || "内置音源"}>
                  {id === "netease" && (
                    <Button variant="secondary" size="sm" onClick={onOpenNetease}>
                      导入公开歌单
                    </Button>
                  )}
                </SettingRow>
              )) : <p className="ui-muted">没有可管理的其他音源。</p>}
            </SettingCard>
          </>
        )}

        {section === "uploaders" && (
          <SettingCard
            title="优先 UP 主"
            description="在 B 站搜索结果中优先排列指定 UP 主的音源；保存 UID 后改名仍可匹配。"
          >
            <UploaderEditor
              entries={uploaderEntries}
              saved={state.preferredUploaders || []}
              onChange={onUploaderEntries}
              onSearch={onSearchUploaders}
              onSave={onSaveUploaders}
            />
          </SettingCard>
        )}

        {section === "local" && (
          <SettingCard
            title="本地媒体目录"
            description="选择媒体目录后，Sumi 会在启动时自动扫描其中的音视频并加入本地音源。"
          >
            <Field label="当前目录" htmlFor="setting-music-folder" hint="支持常见音视频格式，切换目录不会移动原文件。">
              <Input
                id="setting-music-folder"
                readOnly
                value={state.musicFolder}
                placeholder="尚未选择媒体目录"
              />
            </Field>
            <div className="button-row">
              <Button onClick={() => send("scan", "choose")}><FolderOpen size={15} />选择媒体目录</Button>
              <Button variant="secondary" disabled={!state.musicFolder} onClick={() => send("scan")}>
                <RefreshCw size={15} />重新扫描
              </Button>
            </div>
          </SettingCard>
        )}

        {section === "cache" && (
          <SettingCard
            title="音频缓存"
            description="播放时自动保存音频和网易云对应关系，下次优先播放本地版本。切换目录后旧文件保留在原处。"
          >
            <Field label="缓存目录" htmlFor="setting-audio-folder">
              <Input id="setting-audio-folder" readOnly value={state.folder} />
            </Field>
            <div className="button-row">
              <Button onClick={() => send("folder")}>更改目录</Button>
              <Button variant="secondary" onClick={() => send("open")}>
                <FolderOpen size={15} />打开目录
              </Button>
              <Button variant="ghost" onClick={() => send("folder", "default")}>恢复默认</Button>
            </div>
            <p className="ui-muted">默认保存在程序旁的 AudioCache 文件夹。</p>
          </SettingCard>
        )}

        {section === "maintenance" && (
          <>
            <SettingCard
              title="版本与更新"
              description="只检查 GitHub 上的最新发布，不会自动下载或安装。更新时请根据安装方式手动覆盖。"
              actions={<Badge tone="primary">{modeLabels[mode] || mode}</Badge>}
            >
              <SettingRow label="当前版本" description={`Sumi v${version}`}>
                <Button variant="secondary" size="sm" disabled={checking} onClick={checkUpdate}>
                  <RefreshCw size={14} className={checking ? "spin" : ""} />
                  {checking ? "检查中…" : "检查更新"}
                </Button>
              </SettingRow>
              {state.update && <UpdateResult info={state.update} onOpen={() => openRelease(state.update!.url)} />}
              <Alert tone="info" title={mode === "portable" ? "便携版更新方式" : mode === "installed" ? "安装版更新方式" : "开发模式"}>
                {mode === "portable"
                  ? "下载发布页中的便携压缩包，退出 Sumi 后解压覆盖程序文件；请保留同级 data 和 AudioCache 目录。"
                  : mode === "installed"
                    ? "下载并运行最新安装包即可，歌单、设置和缓存保留在用户数据目录中。"
                    : "当前从源码运行，可直接拉取最新代码并重新构建界面与依赖。"}
              </Alert>
            </SettingCard>

            <SettingCard
              title="导出诊断包"
              description="打包版本、运行环境、设置摘要和最近的桌面/播放日志，便于反馈问题。不会自动上传，也不会包含歌单数据库、登录网页会话或令牌。"
            >
              <div className="button-row">
                <Button disabled={diagnosing} onClick={exportDiagnostics}>
                  <FileText size={15} />{diagnosing ? "正在打包…" : "导出诊断包"}
                </Button>
              </div>
              {state.diagnostics && (
                <Alert
                  tone="success"
                  title="诊断包已保存"
                  action={
                    <Button variant="secondary" size="sm" onClick={() => reveal(state.diagnostics!)}>
                      在文件夹中显示
                    </Button>
                  }
                >
                  <span className="break-all">{state.diagnostics}</span>
                </Alert>
              )}
            </SettingCard>
          </>
        )}

        {section === "about" && (
          <>
            <SettingCard title="关于 Sumi" description="独立音乐播放器 · Electron + React · Web Audio">
              <SettingRow label="版本" description={`Sumi v${version} · ${modeLabels[mode] || mode}`} />
              <SettingRow label="设置存储" description="统一保存在数据目录的 settings.json，并自动读取和兼容旧版设置文件。" />
              <SettingRow label="使用说明">
                <Button variant="secondary" size="sm" onClick={onShowHelp}>打开使用说明</Button>
              </SettingRow>
            </SettingCard>
            <SettingCard title="后台辅助" description="Sumi 不注册全局快捷键，避免占用其他程序的键盘操作。">
              <SettingRow
                htmlFor="quit-on-close"
                label="关闭窗口时完全退出"
                description="开启后，关闭主窗口会停止播放并退出 Sumi。关闭此开关时，窗口会隐藏到系统托盘，播放和自动跟随继续运行。要完全退出，可选择托盘菜单中的「退出 Sumi」。"
              >
                <Switch
                  checked={state.quitOnClose}
                  disabled={savingCloseBehavior}
                  id="quit-on-close"
                  onChange={saveCloseBehavior}
                />
              </SettingRow>
              <p className="ui-muted">顶部「命令」按钮可以打开命令面板；最小化后可通过系统托盘恢复窗口和控制播放。窗口不在前台时，导入与本地扫描完成会发送 Windows 通知。</p>
            </SettingCard>
          </>
        )}
      </div>
    </div>
  );
}

function UpdateResult({ info, onOpen }: { info: UpdateInfo; onOpen: () => void }) {
  if (info.status === "available") {
    return (
      <Alert
        tone="success"
        title={`发现新版本 v${info.latestVersion}`}
        action={
          <Button size="sm" onClick={onOpen}>
            <ExternalLink size={14} />打开发布页
          </Button>
        }
      >
        <p>当前版本 v{info.currentVersion}，可前往 GitHub Releases 查看说明并手动下载。</p>
        {info.notes && <pre className="update-notes">{info.notes}</pre>}
        {info.checkedAt > 0 && <small>检查时间：{timeLabel(info.checkedAt)}</small>}
      </Alert>
    );
  }
  if (info.status === "latest") {
    return (
      <Alert tone="success" title={`已是最新版本 v${info.currentVersion}`}>
        <small>检查时间：{timeLabel(info.checkedAt)}</small>
      </Alert>
    );
  }
  return (
    <Alert tone="warning" title="检查更新失败" action={
      <Button variant="secondary" size="sm" onClick={onOpen}>
        <Download size={14} />打开发布页
      </Button>
    }>
      {info.error || "暂时无法连接更新服务器，请稍后重试。"}
    </Alert>
  );
}
