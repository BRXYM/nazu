const { contextBridge, ipcRenderer } = require("electron");
const invoke = (cmd, args) => ipcRenderer.invoke("sumi:window", cmd, args);
let audio, context, analyser, listener, timer;
// Playback helpers adapted from wood3n/biu, src/store/play-list.ts
// https://github.com/wood3n/biu/blob/7d499206f6b19876c2f2fd2a84580b1cee683101/src/store/play-list.ts
// PolyForm Noncommercial 1.0.0 — see LICENSE-Biu.md
// Required Notice: Copyright (c) 2022–2025 wood3n
const createAudio = () => {
  const audio = new Audio();
  audio.preload = "metadata";
  audio.controls = false;
  audio.crossOrigin = "anonymous";
  return audio;
};

const updatePositionState = () => {
  if (navigator.mediaSession?.setPositionState) {
    const dur = audio.duration;
    if (Number.isFinite(dur) && dur > 0 && audio.src && !audio.ended) {
      navigator.mediaSession.setPositionState({
        duration: dur,
        playbackRate: audio.playbackRate,
        position: Math.max(0, Math.min(dur, audio.currentTime)),
      });
    } else {
      navigator.mediaSession.setPositionState();
    }
  }
};

const updatePlaybackState = () => {
  if ("mediaSession" in navigator) {
    navigator.mediaSession.playbackState = !audio.src || audio.ended || audio.error
      ? "none" : audio.paused ? "paused" : "playing";
  }
  updatePositionState();
};

function stopMeter() {
  clearInterval(timer);
  timer = null;
}
function startMeter() {
  if (!listener || !analyser || timer || audio.paused) return;
  const bins = new Uint8Array(analyser.frequencyBinCount);
  timer = setInterval(() => {
    analyser.getByteFrequencyData(bins);
    listener?.(Array.from(bins.subarray(0, 160)));
  }, 40);
}
contextBridge.exposeInMainWorld("desktopWindow", {
  run: (cmd, args) => invoke(cmd, args),
  subscribe: (callback) => {
    const report = (_, value) => callback(value);
    ipcRenderer.on("sumi:maximized", report);
    return () => ipcRenderer.removeListener("sumi:maximized", report);
  },
  onCommand: (callback) => {
    const report = (_, value) => callback(value);
    ipcRenderer.on("sumi:command", report);
    return () => ipcRenderer.removeListener("sumi:command", report);
  },
  spectrum: (callback) => {
    listener = callback;
    startMeter();
    return () => {
      stopMeter();
      listener = null;
    };
  },
});
function stop() {
  audio.pause();
  audio.removeAttribute("src");
  audio.load();
  if ("mediaSession" in navigator) navigator.mediaSession.metadata = null;
  updatePlaybackState();
}
async function command(cmd, args) {
  switch (cmd) {
    case "ping":
      return 1;
    case "status":
      return {
        state: audio.error
          ? "error"
          : audio.ended
            ? "ended"
            : !audio.src
              ? "idle"
              : audio.paused
                ? "paused"
                : "playing",
        position: audio.currentTime || 0,
        duration: Number.isFinite(audio.duration) ? audio.duration : 0,
      };
    case "play": {
      stop();
      if (!context) {
        context = new AudioContext();
        analyser = context.createAnalyser();
        analyser.fftSize = 512;
        context
          .createMediaElementSource(audio)
          .connect(analyser)
          .connect(context.destination);
      }
      await context.resume();
      const events = new AbortController();
      const waitFor = (name) =>
        new Promise((resolve, reject) => {
          const options = { once: true, signal: events.signal };
          audio.addEventListener(name, resolve, options);
          audio.addEventListener("error", () => reject(Error("无法读取音源")), options);
        });
      async function start() {
        const ready = waitFor("loadedmetadata");
        audio.src = args.url;
        await ready;
        if (args.offset > 0) {
          if (args.offset >= audio.duration) throw Error("定位位置超出音源时长");
          const sought = waitFor("seeked");
          audio.currentTime = args.offset;
          await sought;
          if (Math.abs(audio.currentTime - args.offset) > 0.5)
            throw Error("无法跳转到匹配位置");
        }
        if ("mediaSession" in navigator && typeof MediaMetadata !== "undefined") {
          navigator.mediaSession.metadata = new MediaMetadata({
            title: args.title || "Sumi",
            artist: args.artist || "",
          });
        }
        return audio.play();
      }
      let timeout;
      try {
        await Promise.race([
          start(),
          new Promise((_, reject) => {
            timeout = setTimeout(() => reject(Error("加载音源超时")), 10000);
          }),
        ]);
        return "playing";
      } catch (error) {
        stop();
        throw error;
      } finally {
        events.abort();
        clearTimeout(timeout);
      }
    }
    case "volume":
      audio.volume = Math.min(1, Math.max(0, args.volume));
      break;
    case "seek":
      audio.currentTime = args.position;
      break;
    case "toggle":
      if (audio.paused) await audio.play();
      else audio.pause();
      break;
    case "shutdown":
      stop();
      setTimeout(() => invoke("quit"), 60);
      break;
    case "stop":
      stop();
      break;
    case "bili-search":
    case "bili-uploader-search":
    case "bili-resolve":
    case "bili-login":
    case "bili-status":
    case "bili-logout":
    case "files":
    case "folder":
    case "activate":
    case "notify":
      return invoke(cmd, args);
    default:
      throw Error("未知播放指令");
  }
}
window.addEventListener("DOMContentLoaded", () => {
  audio = createAudio();
  for (const event of ["play", "playing", "pause", "ended", "emptied", "error"]) {
    audio.addEventListener(event, updatePlaybackState);
  }
  for (const event of ["durationchange", "seeked", "ratechange"]) {
    audio.addEventListener(event, updatePositionState);
  }
  audio.volume = 0.5;
  audio.onplaying = startMeter;
  audio.onpause = stopMeter;
  const socket = new WebSocket("ws://" + location.host + "/engine");
  socket.onopen = () => socket.send(location.hash.slice(1));
  socket.onmessage = async (event) => {
    const { id, cmd, args } = JSON.parse(event.data);
    try {
      socket.send(JSON.stringify({ id, data: await command(cmd, args) }));
    } catch (error) {
      socket.send(JSON.stringify({ id, error: error.message }));
    }
  };
});
