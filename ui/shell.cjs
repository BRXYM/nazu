const {
  app, BrowserWindow, dialog, ipcMain, Menu, Notification, Tray, nativeImage, screen, session, shell,
} = require("electron");
const { createHash } = require("node:crypto");
const path = require("node:path");
const { readFileSync } = require("node:fs");
const { loadWindowState, saveWindowState, captureWindowState } = require("./window-state.cjs");
const address = process.env.PLAYLIST_WINDOW;
app.setPath("userData", process.env.SUMI_PROFILE);
app.commandLine.appendSwitch("autoplay-policy", "no-user-gesture-required");
let main;
let tray;
let quitting = false;
app
  .whenReady()
  .then(async () => {
    const site = session.fromPartition("persist:sumi-bilibili");
    site.setPermissionRequestHandler((_wc, _permission, reply) => reply(false));
    site.setPermissionCheckHandler(() => false);
    // Media elements play Bilibili DASH audio directly from the CDN. The CDN requires
    // the site Referer and the renderer uses crossOrigin="anonymous" for Web Audio.
    function installMediaHeaders(ses) {
      const urls = [
        "http://*.bilivideo.com/*",
        "https://*.bilivideo.com/*",
        "http://*.bilivideo.cn/*",
        "https://*.bilivideo.cn/*",
        "http://*.hdslb.com/*",
        "https://*.hdslb.com/*",
      ];
      ses.webRequest.onBeforeSendHeaders({ urls }, (details, callback) => {
        const requestHeaders = details.requestHeaders || {};
        requestHeaders.Referer = "https://www.bilibili.com/";
        callback({ requestHeaders });
      });
      ses.webRequest.onHeadersReceived({ urls }, (details, callback) => {
        const responseHeaders = details.responseHeaders || {};
        for (const key of Object.keys(responseHeaders)) {
          if (key.toLowerCase() === "access-control-allow-origin") delete responseHeaders[key];
        }
        responseHeaders["Access-Control-Allow-Origin"] = ["*"];
        callback({ responseHeaders });
      });
    }
    installMediaHeaders(session.defaultSession);
    installMediaHeaders(site);
    const MIXIN_KEY_ENC_TAB = [
      46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41,
      13, 37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34,
      44, 52,
    ];
    function mediaUrlAllowed(value) {
      try {
        const url = new URL(value);
        return url.protocol === "https:" &&
          [".bilivideo.com", ".bilivideo.cn", ".hdslb.com"].some(host => url.hostname.endsWith(host));
      } catch {
        return false;
      }
    }
    function pickDashAudio(audio) {
      const usable = (Array.isArray(audio) ? audio : []).filter(item => {
        if (!item) return false;
        const urls = [item.baseUrl, item.base_url, ...(item.backupUrl || item.backup_url || [])];
        return urls.some(value => typeof value === "string" && mediaUrlAllowed(value));
      });
      const aac = usable.filter(item => /mp4a|aac/i.test(String(item.codecs || "") + " " + String(item.codecid || "")));
      const pool = (aac.length ? aac : usable).slice().sort((a, b) => (Number(b.bandwidth) || 0) - (Number(a.bandwidth) || 0));
      for (const item of pool) {
        const urls = [item.baseUrl, item.base_url, ...(item.backupUrl || item.backup_url || [])];
        const url = urls.find(value => typeof value === "string" && mediaUrlAllowed(value));
        if (url) return { ...item, url };
      }
      return null;
    }
    let seeded = 0;
    async function seedSite() {
      if (Date.now() - seeded < 60000) return;
      const win = siteWindow(false);
      const timeout = setTimeout(() => { if (!win.isDestroyed()) win.destroy(); }, 15000);
      try {
        await win.loadURL("https://www.bilibili.com/");
        await new Promise(resolve => setTimeout(resolve, 600));
        seeded = Date.now();
      } finally {
        clearTimeout(timeout);
        if (!win.isDestroyed()) win.destroy();
      }
    }
    async function siteFetch(url, init = {}, retry = true) {
      const response = await site.fetch(url, {
        credentials: "include", redirect: "error", cache: "no-store",
        signal: AbortSignal.timeout(10000), ...init,
      });
      if (response.status === 412 && retry) {
        await seedSite();
        return siteFetch(url, init, false);
      }
      if (!response.ok) throw Error(`B 站接口不可用（${response.status}）`);
      return response;
    }
    async function biliJson(url, params = {}) {
      const target = new URL(url);
      for (const [key, value] of Object.entries(params)) {
        if (value !== undefined && value !== null) target.searchParams.set(key, String(value));
      }
      const response = await siteFetch(target.href, { headers: { Referer: "https://www.bilibili.com/" } });
      return await response.json();
    }
    let wbiKeys = null;
    async function getWbiKeys(fresh = false) {
      if (!fresh && wbiKeys && Date.now() - wbiKeys.at < 30 * 60 * 1000) return wbiKeys;
      const info = await biliJson("https://api.bilibili.com/x/web-interface/nav");
      const { img_url, sub_url } = info.data?.wbi_img || {};
      const key = value => {
        const name = String(value || "").split("/").pop() || "";
        return name.slice(0, name.lastIndexOf("."));
      };
      const imgKey = key(img_url), subKey = key(sub_url);
      if (!imgKey || !subKey) throw Error("无法获取 B 站请求签名");
      wbiKeys = { imgKey, subKey, at: Date.now() };
      return wbiKeys;
    }
    function signedQuery(params, keys) {
      const orig = keys.imgKey + keys.subKey;
      const mixin = MIXIN_KEY_ENC_TAB.map(index => orig[index] || "").join("").slice(0, 32);
      const values = { ...params, wts: Math.round(Date.now() / 1000) };
      const query = Object.keys(values)
        .filter(key => values[key] !== undefined && values[key] !== null)
        .sort()
        .map(key => `${encodeURIComponent(key)}=${encodeURIComponent(String(values[key]).replace(/[!'()*]/g, ""))}`)
        .join("&");
      const rid = createHash("md5").update(query + mixin).digest("hex");
      return { query: `${query}&w_rid=${rid}`, rid };
    }
    const videoCache = new Map();
    async function resolveVideo(bvid, page = 1) {
      if (!/^BV[a-zA-Z0-9]{10}$/.test(bvid || "")) throw Error("视频 BV 号无效");
      const pageNumber = Number.isInteger(page) && page > 0 ? page : 1;
      const cacheKey = `${bvid}:${pageNumber}`;
      const hit = videoCache.get(cacheKey);
      if (hit && Date.now() - hit.at < 15 * 60 * 1000) return hit.value;
      const view = await biliJson("https://api.bilibili.com/x/web-interface/view", { bvid });
      if (view.code !== 0 || !view.data) throw Error(view.message || "B 站视频信息获取失败");
      const video = view.data;
      const pages = Array.isArray(video.pages) ? video.pages : [];
      const current = pages.find(row => row.page === pageNumber) || (pageNumber === 1 ? pages[0] : null);
      if (!current || !current.cid) throw Error("视频分 P 不存在或已失效");
      const playurl = async fresh => {
        const keys = await getWbiKeys(fresh);
        const signed = signedQuery({ bvid, cid: current.cid, fnval: 4048, fnver: 0, fourk: 1 }, keys);
        const response = await siteFetch(
          `https://api.bilibili.com/x/player/wbi/playurl?${signed.query}`,
          { headers: { Referer: "https://www.bilibili.com/" } },
        );
        const info = await response.json();
        if (info.code !== 0 || !info.data) {
          if (!fresh) return playurl(true);
          throw Error(info.message || "B 站音轨获取失败");
        }
        return info.data;
      };
      const data = await playurl(false);
      const chosen = pickDashAudio(data.dash?.audio);
      if (!chosen) throw Error("该视频没有可用音轨");
      const value = {
        bvid, page: current.page || pageNumber, cid: current.cid, audioUrl: chosen.url,
        duration: Number(current.duration || video.duration || data.dash?.duration || 0),
        title: video.title || bvid, author: video.owner?.name || "",
        author_mid: String(video.owner?.mid || ""), cover: video.pic || "",
        codecs: String(chosen.codecs || chosen.codecid || ""), bandwidth: Number(chosen.bandwidth) || 0,
      };
      videoCache.set(cacheKey, { at: Date.now(), value });
      if (videoCache.size > 40) videoCache.delete(videoCache.keys().next().value);
      return value;
    }
    let login;
    function siteWindow(show) {
      const win = new BrowserWindow({
        show, width: 1120, height: 760, parent: main, autoHideMenuBar: true,
        webPreferences: { session: site, sandbox: true, contextIsolation: true,
          nodeIntegration: false, backgroundThrottling: false, autoplayPolicy: "user-gesture-required" },
      });
      win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
      const guard = (event, url) => {
        const link = new URL(url);
        if (link.protocol !== "https:" || !/(^|\.)bilibili\.com$/.test(link.hostname))
          event.preventDefault();
      };
      win.webContents.on("will-navigate", guard);
      win.webContents.on("will-redirect", guard);
      return win;
    }
    async function account() {
      const response = await site.fetch("https://api.bilibili.com/x/web-interface/nav", {
        credentials: "include", redirect: "error", cache: "no-store", signal: AbortSignal.timeout(8000),
      });
      const info = await response.json();
      if (info.code !== 0 && info.code !== -101) throw Error("B 站登录状态查询失败");
      return info.data?.isLogin ? "已登录" : "未登录";
    }
    async function searchVideos(query) {
      const win = siteWindow(false);
      const url = new URL("https://search.bilibili.com/video");
      url.searchParams.set("keyword", String(query).slice(0, 150));
      const timeout = setTimeout(() => { if (!win.isDestroyed()) win.destroy(); }, 19000);
      try {
        await win.loadURL(url.href);
        for (let i = 0; i < 24; i++) {
          const result = await win.webContents.executeJavaScript(`(() => {
            const parseViews = text => {
              const match = String(text || '').replace(/[,，]/g, '').trim().match(/([\\d.]+)\\s*(亿|万|千|k|m)?/i);
              if (!match) return 0;
              const units = { '亿': 1e8, '万': 1e4, '千': 1e3, k: 1e3, m: 1e6 };
              const value = parseFloat(match[1]) * (units[(match[2] || '').toLowerCase()] || 1);
              return Number.isFinite(value) ? Math.round(value) : 0;
            };
            const rows = [];
            for (const a of document.querySelectorAll('a[href*="/video/BV"]')) {
              const bvid = a.href.match(/[/]video[/](BV[a-zA-Z0-9]{10})/)?.[1];
              const card = a.closest('.bili-video-card, .video-item, .bili-video-card__wrap') || a;
              const title = card.querySelector('h3, .bili-video-card__info--tit')?.textContent || a.title;
              if (!bvid || !title || rows.some(row => row.bvid === bvid)) continue;
              const stats = card.querySelector('.bili-video-card__stats');
              const play = card.querySelector('.bili-video-card__stats--item')?.textContent ||
                card.querySelector('.bili-video-card__stats__play, .play')?.textContent ||
                stats?.innerText?.split(/\\r?\\n/)[0] || '';
              const authorEl = card.querySelector('.bili-video-card__info--author, .up-name');
              const authorLink = authorEl?.closest('a[href*="space.bilibili.com"]') ||
                card.querySelector('a[href*="space.bilibili.com"]');
              const authorMid = authorLink?.href?.match(/space[.]bilibili[.]com[/](\\d+)/)?.[1] || '';
              const author = authorEl?.textContent?.trim() ||
                authorLink?.querySelector('span')?.textContent?.trim() ||
                authorLink?.textContent?.trim().split('·')[0].trim() || '';
              rows.push({bvid, title: title.trim().slice(0, 250),
                author,
                author_mid: authorMid,
                duration: card.querySelector('.bili-video-card__stats__duration, .duration')?.textContent?.trim() || '',
                play: parseViews(play)});
              if (rows.length >= 30) break;
            }
            return {rows, empty: /没有找到相关|没有搜索结果|暂无搜索结果/.test(document.body.innerText)};
          })()`);
          if (result.rows.length || result.empty) return result.rows;
          await new Promise(resolve => setTimeout(resolve, 350));
        }
        throw Error("未读取到视频列表");
      } catch {
        throw Error("B 站搜索页不可用，请在设置中检查登录或完成网页验证");
      } finally {
        clearTimeout(timeout);
        if (!win.isDestroyed()) win.destroy();
      }
    }
    async function searchUploaders(query) {
      const win = siteWindow(false);
      const url = new URL("https://search.bilibili.com/upuser");
      url.searchParams.set("keyword", String(query).slice(0, 80));
      const timeout = setTimeout(() => { if (!win.isDestroyed()) win.destroy(); }, 19000);
      try {
        await win.loadURL(url.href);
        for (let i = 0; i < 24; i++) {
          const result = await win.webContents.executeJavaScript(`(() => {
            const clean = text => String(text || '').replace(/\\s+/g, ' ').trim();
            const rows = [];
            for (const card of document.querySelectorAll('.b-user-info-card, .bili-user-card')) {
              const link = card.querySelector('a[href*="space.bilibili.com"]');
              const mid = link?.href?.match(/space[.]bilibili[.]com[/](\\d+)/)?.[1] || '';
              const nameEl = card.querySelector('h2 a[href*="space.bilibili.com"], h2 a, .bili-user-card__name, .user-name');
              const name = clean(nameEl?.getAttribute('title') || nameEl?.textContent || '');
              if (!mid || !name || rows.some(row => row.mid === mid)) continue;
              const info = clean(card.querySelector('p.text2, p.b_text, .bili-user-card__info, .user-info')?.textContent || '');
              rows.push({mid, name: name.slice(0, 60), info: info.slice(0, 160)});
              if (rows.length >= 24) break;
            }
            return {rows, empty: /没有找到相关|没有搜索结果|暂无搜索结果|未找到相关/.test(document.body.innerText || '')};
          })()`);
          if (result.rows.length || result.empty) return result.rows;
          await new Promise(resolve => setTimeout(resolve, 350));
        }
        throw Error("未读取到 UP 主列表");
      } catch (error) {
        throw Error(error?.message?.includes("UP 主列表")
          ? "B 站搜索页未返回 UP 主"
          : "B 站 UP 主搜索不可用，请在设置中检查登录或完成网页验证");
      } finally {
        clearTimeout(timeout);
        if (!win.isDestroyed()) win.destroy();
      }
    }
    const profile = app.getPath("userData");
    const stateFile = path.join(profile, "window-state.json");
    const settingsFile = path.resolve(profile, "..", "settings.json");
    const quitOnClose = () => {
      try {
        return JSON.parse(readFileSync(settingsFile, "utf8"))?.quitOnClose === true;
      } catch (error) {
        if (error.code !== "ENOENT") console.error("settings:", error.message);
        return false;
      }
    };
    const iconPath = process.env.PLAYLIST_ICON;
    const displayList = () => {
      const primary = screen.getPrimaryDisplay();
      return [primary, ...screen.getAllDisplays().filter((display) => display.id !== primary.id)];
    };
    const initial = loadWindowState(stateFile, displayList());
    let saveTimer;

    const showMain = () => {
      if (!main || main.isDestroyed()) return;
      if (main.isMinimized()) main.restore();
      if (!main.isVisible()) main.show();
      if (typeof main.moveTop === "function") main.moveTop();
      main.focus();
    };
    const persistWindowState = () => {
      if (!main || main.isDestroyed()) return;
      try {
        saveWindowState(stateFile, captureWindowState(main));
      } catch (error) {
        console.error("window-state:", error.message);
      }
    };
    const scheduleWindowSave = () => {
      clearTimeout(saveTimer);
      saveTimer = setTimeout(persistWindowState, 300);
    };
    const sendRendererCommand = (command) => {
      if (main && !main.isDestroyed() && !main.webContents.isDestroyed()) {
        main.webContents.send("sumi:command", command);
      }
    };
    const showNativeNotification = (title, body) => {
      if (!Notification.isSupported()) return false;
      // The in-app toast is already visible while Sumi is focused.
      if (main && !main.isDestroyed() && main.isFocused() && !main.isMinimized()) return false;
      const text = String(body || "").trim().slice(0, 240);
      const heading = String(title || "").trim().slice(0, 60) || "Sumi";
      if (!text) return false;
      const notification = new Notification({ title: heading, body: text, icon: iconPath });
      notification.on("click", showMain);
      notification.show();
      return true;
    };
    const buildTray = () => {
      if (!iconPath) return;
      let image = nativeImage.createFromPath(iconPath);
      if (image.isEmpty()) return;
      image = image.resize({ width: 16, height: 16 });
      tray = new Tray(image);
      tray.setToolTip("Sumi");
      tray.setContextMenu(Menu.buildFromTemplate([
        { label: "显示 Sumi", click: showMain },
        { type: "separator" },
        { label: "播放 / 暂停", click: () => sendRendererCommand("play-toggle") },
        { label: "上一首", click: () => sendRendererCommand("previous") },
        { label: "下一首", click: () => sendRendererCommand("next") },
        { type: "separator" },
        {
          label: "退出 Sumi",
          click: () => {
            quitting = true;
            app.quit();
          },
        },
      ]));
      tray.on("click", showMain);
      tray.on("double-click", showMain);
    };
    const recentCrashes = [];
    const recoverRenderer = (_event, details) => {
      if (quitting || !main || main.isDestroyed()) return;
      if (details.reason === "clean-exit") return;
      const now = Date.now();
      while (recentCrashes.length && now - recentCrashes[0] > 60000) recentCrashes.shift();
      console.error(`renderer gone: ${details.reason} (${details.exitCode})`);
      if (recentCrashes.length >= 2) {
        dialog.showErrorBox(
          "Sumi 界面异常",
          "播放界面连续异常退出，请重新启动 Sumi。详细原因已写入桌面日志。",
        );
        quitting = true;
        app.quit();
        return;
      }
      recentCrashes.push(now);
      setTimeout(() => {
        if (!quitting && main && !main.isDestroyed()) main.reload();
      }, 350);
    };

    const bounds = {};
    if (Number.isFinite(initial.x) && Number.isFinite(initial.y)) {
      bounds.x = initial.x;
      bounds.y = initial.y;
    }
    main = new BrowserWindow({
      title: "Sumi",
      icon: iconPath,
      ...bounds,
      width: initial.width,
      height: initial.height,
      minWidth: 860,
      minHeight: 610,
      frame: false,
      show: false,
      backgroundColor: "#f7f8fb",
      webPreferences: {
        preload: path.join(__dirname, "window.cjs"),
        sandbox: true,
        contextIsolation: true,
        nodeIntegration: false,
        backgroundThrottling: false,
      },
    });
    main.setMenu(null);
    main.webContents.on("will-navigate", (e) => e.preventDefault());
    main.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    main.on("resize", scheduleWindowSave);
    main.on("move", scheduleWindowSave);
    main.on("maximize", scheduleWindowSave);
    main.on("unmaximize", scheduleWindowSave);
    main.on("close", (event) => {
      clearTimeout(saveTimer);
      persistWindowState();
      if (!quitting && tray && !tray.isDestroyed() && !quitOnClose()) {
        event.preventDefault();
        main.hide();
      }
    });
    main.on("closed", () => {
      clearTimeout(saveTimer);
      if (tray && !tray.isDestroyed()) tray.destroy();
      app.quit();
    });
    main.webContents.on("render-process-gone", recoverRenderer);
    app.on("before-quit", () => {
      quitting = true;
      clearTimeout(saveTimer);
      persistWindowState();
    });
    app.on("will-quit", () => {
      if (tray && !tray.isDestroyed()) tray.destroy();
    });
    buildTray();
    const report = () =>
      main.webContents.send("sumi:maximized", main.isMaximized());
    main.on("maximize", report);
    main.on("unmaximize", report);
    ipcMain.handle("sumi:window", async (event, cmd, args = {}) => {
      if (
        event.sender !== main.webContents ||
        event.senderFrame !== main.webContents.mainFrame
      )
        throw Error("非法窗口");
      switch (cmd) {
        case "activate":
          showMain();
          return true;
        case "notify":
          return showNativeNotification(args?.title, args?.body);
        case "open-release": {
          let target;
          try {
            target = new URL(String(args?.url || ""));
          } catch {
            throw Error("更新链接无效");
          }
          if (
            target.protocol !== "https:" ||
            target.hostname !== "github.com" ||
            target.username || target.password || (target.port && target.port !== "443") ||
            !/^\/BRXYM\/sumi\/releases(?:\/|$)/.test(target.pathname)
          ) {
            throw Error("更新链接无效");
          }
          await shell.openExternal(target.href);
          return true;
        }
        case "reveal": {
          const target = String(args?.path || "");
          if (!target) throw Error("路径无效");
          const resolved = path.resolve(target);
          const dataRoot = path.resolve(profile, "..");
          const relative = path.relative(dataRoot, resolved);
          if (!relative || relative.startsWith("..") || path.isAbsolute(relative)) {
            throw Error("路径无效");
          }
          shell.showItemInFolder(resolved);
          return true;
        }
        case "bili-login":
          if (login && !login.isDestroyed()) { login.show(); return; }
          login = siteWindow(true);
          await login.loadURL("https://passport.bilibili.com/login");
          return;
        case "bili-status":
          return account();
        case "bili-logout":
          if (login && !login.isDestroyed()) login.destroy();
          await site.clearStorageData();
          await site.clearCache();
          return "未登录";
        case "bili-search":
          return searchVideos(args.query);
        case "bili-uploader-search":
          return searchUploaders(args.query);
        case "bili-resolve":
          return resolveVideo(args.bvid, args.page);
        case "quit":
          app.quit();
          return;
        case "close":
          main.close();
          return;
        case "maximize":
          main.isMaximized() ? main.unmaximize() : main.maximize();
          break;
        case "minimize":
          main.minimize();
          break;
        case "folder":
          return (
            (
              await dialog.showOpenDialog(main, {
                properties: ["openDirectory", "createDirectory"],
              })
            ).filePaths[0] || null
          );
        case "files":
          return (
            await dialog.showOpenDialog(main, {
              properties: ["openFile", "multiSelections"],
              filters: [
                {
                  name: "音视频",
                  extensions: [
                    "mp4",
                    "mkv",
                    "avi",
                    "mov",
                    "m4v",
                    "webm",
                    "flv",
                    "ts",
                    "mpg",
                    "mpeg",
                    "wmv",
                    "m2ts",
                    "aac",
                    "wav",
                    "mp3",
                    "flac",
                    "m4a",
                    "ogg",
                    "opus",
                  ],
                },
                { name: "全部文件", extensions: ["*"] },
              ],
            })
          ).filePaths;
      }
      return main.isMaximized();
    });
    main.once("ready-to-show", () => {
      if (initial.maximized) main.maximize();
      if (!process.env.SUMI_DIAG) main.show();
    });
    await main.loadURL(address);
  })
  .catch((error) => {
    console.error(error.message);
    app.exit(1);
  });
