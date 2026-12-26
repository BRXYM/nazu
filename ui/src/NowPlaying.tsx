import { useState, useRef, useEffect } from "react";
import { motion, useReducedMotion } from "motion/react";
import { ChevronDown, SlidersHorizontal, Disc3 } from "lucide-react";

export type Appearance = {
  background: string;
  mode: string;
  strength: number;
  blur: number;
};
const defaults: Appearance = {
  background: "auto",
  mode: "bars",
  strength: 55,
  blur: 34,
};

export function useEmbedded(token: string, key?: string, action = "cover") {
  const [cover, setCover] = useState("");
  useEffect(() => {
    setCover("");
    if (!key) return;
    const controller = new AbortController();
    let url = "";
    async function load() {
      const res = await fetch("/rpc", {
        method: "POST",
        headers: { Authorization: token, "Content-Type": "application/json" },
        body: JSON.stringify({ action }),
        signal: controller.signal,
      });
      if (res.status !== 200) return;
      const blob = await res.blob();
      if (controller.signal.aborted) return;
      url = URL.createObjectURL(blob);
      setCover(url);
    }
    load().catch(() => { if (!controller.signal.aborted) setCover(""); });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [key, token, action]);
  return cover;
}

function Spectrum({
  mode,
  strength,
  playing,
}: {
  mode: string;
  strength: number;
  playing: boolean;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const el = canvas.current!;
    const ctx = el.getContext("2d")!;
    const width = el.width,
      height = el.height;
    ctx.clearRect(0, 0, width, height);
    if (!playing || mode === "off") return;
    const levels = new Float32Array(48);
    const detach = window.desktopWindow.spectrum((bins) => {
      ctx.clearRect(0, 0, width, height);
      ctx.fillStyle = ctx.strokeStyle = getComputedStyle(el).color;
      ctx.lineWidth = 4;
      ctx.beginPath();
      for (let i = 0; i < levels.length; i++) {
        const from = Math.floor(160 * (i / 48) ** 1.7);
        const to = Math.max(from + 1, Math.floor(160 * ((i + 1) / 48) ** 1.7));
        const peak = Math.max(...bins.slice(from, to)) / 255;
        levels[i] = levels[i] * 0.42 + peak * 0.58;
        const h = Math.max(
          3,
          Math.min(height - 6, (levels[i] ** 2 * height * strength) / 44),
        );
        const x = (i * width) / 48 + width / 96;
        if (mode === "bars") ctx.roundRect(x - 4, (height - h) / 2, 8, h, 4);
        else ctx.lineTo(x, height - 3 - h);
      }
      if (mode === "bars") ctx.fill();
      else ctx.stroke();
    });
    return detach;
  }, [playing, mode, strength]);
  return <canvas className="spectrum" width="768" height="160" ref={canvas} />;
}

type Props = {
  title: string;
  artist: string;
  source: string;
  video?: string;
  audio: string;
  playing: boolean;
  initial?: Appearance;
  save: (v: Appearance) => void;
  close: () => void;
};
export function NowPlaying({
  title,
  artist,
  source,
  video,
  audio,
  playing,
  initial,
  save,
  close,
}: Props) {
  const [prefs, setPrefs] = useState(initial ?? defaults);
  const [editing, settings] = useState(false);
  const reduced = useReducedMotion();
  const [failed, fail] = useState("");
  const art = audio || video;
  const background = (
    { plain: "", auto: art, video, audio } as Record<string, string | undefined>
  )[prefs.background];
  const visible = background && background !== failed;
  function change(update: Partial<Appearance>) {
    const next = { ...prefs, ...update };
    setPrefs(next);
    save(next);
  }
  useEffect(() => {
    function escape(e: KeyboardEvent) {
      if (e.key === "Escape") {
        if (editing) settings(false);
        else close();
      }
    }
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [editing, close]);
  return (
    <motion.div
      className={"nowPlaying " + (visible ? "artwork" : "")}
      initial={{ y: reduced ? 0 : "100%", opacity: 0 }}
      animate={{ y: 0, opacity: 1 }}
      exit={{ y: reduced ? 0 : "100%", opacity: 0 }}
      transition={{ duration: reduced ? 0 : 0.32, ease: [0.22, 0.8, 0.24, 1] }}
    >
      {visible && (
        <img
          className="backdrop"
          src={background}
          referrerPolicy="no-referrer"
          style={{ filter: "blur(" + prefs.blur + "px)" }}
          onError={() => fail(background)}
          alt=""
        />
      )}
      <div className="flex justify-between items-center">
        <button title="收起播放页 (Esc)" onClick={close}>
          <ChevronDown />
          收起
        </button>
        <button onClick={() => settings(!editing)}>
          <SlidersHorizontal size={17} />
          播放效果
        </button>
      </div>
      <div className="npContent">
        <div className="sleeve">
          {art && art !== failed ? (
            <img
              src={art}
              referrerPolicy="no-referrer"
              onError={() => fail(art)}
              alt="歌曲封面"
            />
          ) : (
            <Disc3 size="48%" strokeWidth={1} />
          )}
        </div>
        <div className="min-w-0">
          <div className="opacity-70 mb-4">{source}</div>
          <h2 className="line-clamp-3" title={title}>
            {title}
          </h2>
          <div className="mt-4 opacity-80 truncate">{artist}</div>
          <Spectrum
            mode={prefs.mode}
            strength={prefs.strength}
            playing={playing}
          />
        </div>
      </div>
      {editing && (
        <div className="effects">
          <label>
            背景
            <select
              value={prefs.background}
              onChange={(e) => change({ background: e.target.value })}
            >
              <option value="auto">自动选择封面</option>
              <option value="video">视频封面</option>
              <option value="audio">音频内嵌封面</option>
              <option value="plain">纯色</option>
            </select>
          </label>
          {!visible && prefs.background !== "plain" && (
            <small>当前曲目缺少所选封面，使用纯色。</small>
          )}
          <label>
            模糊
            <input
              type="range"
              min={0}
              max={60}
              disabled={!visible}
              value={prefs.blur}
              onChange={(e) => setPrefs({ ...prefs, blur: +e.target.value })}
              onPointerUp={(e) => change({ blur: +e.currentTarget.value })}
              onKeyUp={(e) => change({ blur: +e.currentTarget.value })}
            />
          </label>
          <label>
            频谱
            <select
              value={prefs.mode}
              onChange={(e) => change({ mode: e.target.value })}
            >
              <option value="bars">对称柱形</option>
              <option value="line">频谱线</option>
              <option value="off">关闭</option>
            </select>
          </label>
          <label>
            强度
            <input
              type="range"
              disabled={prefs.mode === "off"}
              min={1}
              max={100}
              value={prefs.strength}
              onChange={(e) =>
                setPrefs({ ...prefs, strength: +e.target.value })
              }
              onPointerUp={(e) => change({ strength: +e.currentTarget.value })}
              onKeyUp={(e) => change({ strength: +e.currentTarget.value })}
            />
          </label>
        </div>
      )}
    </motion.div>
  );
}
