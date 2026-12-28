import { useState, useEffect, useRef, type ReactNode } from "react";
import { Command, Copy, Minus, Square, X, PanelLeft, Settings, Star } from "lucide-react";
import { motion, AnimatePresence } from "motion/react";

declare global {
  interface Window {
    desktopWindow: {
      spectrum(callback: (bins: number[]) => void): () => void;
      run(command: "status"): Promise<boolean>;
      run(command: "minimize" | "maximize" | "close" | "quit"): Promise<void>;
      run(command: string, args?: Record<string, unknown>): Promise<unknown>;
      subscribe(fn: (max: boolean) => void): () => void;
      onCommand(fn: (command: string) => void): () => void;
    };
  }
}
type MenuItem = [string, () => void];
type Props = {
  children: ReactNode;
  menus: Record<string, MenuItem[]>;
  collapse: () => void;
  compact: boolean;
  commands: () => void;
  settings: () => void;
  uploaders: () => void;
  uploaderCount: number;
};
export function TitleBar({
  children,
  menus,
  collapse,
  compact,
  commands,
  settings,
  uploaders,
  uploaderCount,
}: Props) {
  const [open, setOpen] = useState("");
  const [max, setMax] = useState(false);
  const menu = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const dismiss = (e: PointerEvent) => {
      if (!menu.current?.contains(e.target as Node)) setOpen("");
    };
    const escape = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen("");
    };
    const blur = () => setOpen("");
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("keydown", escape);
    window.addEventListener("blur", blur);
    window.desktopWindow.run("status").then(setMax);
    const off = window.desktopWindow.subscribe(setMax);
    return () => {
      off();
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("keydown", escape);
      window.removeEventListener("blur", blur);
    };
  }, []);
  return (
    <div className="titlebar">
      <div className="brand">
        <img src="/assets/mark.png" width={26} alt="" />
        Sumi
      </div>
      <button title={compact ? "展开侧栏" : "收起侧栏"} onClick={collapse}>
        <PanelLeft size={17} />
      </button>
      <div className="menus" ref={menu}>
        {Object.entries(menus).map(([title, items]) => (
          <div key={title} className="relative">
            <button
              aria-expanded={open === title}
              onMouseEnter={() => open && setOpen(title)}
              onClick={() => setOpen(open === title ? "" : title)}
            >
              {title}
            </button>
            <AnimatePresence>
              {open === title && (
                <motion.div
                  className="popup"
                  initial={{ opacity: 0, y: -4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0 }}
                  transition={{ duration: 0.12 }}
                >
                  {items.map(([label, run]) => (
                    <button
                      key={label}
                      onClick={() => {
                        setOpen("");
                        run();
                      }}
                    >
                      {label}
                    </button>
                  ))}
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        ))}
      </div>
      {children}
      <div className="tools">
        <button
          type="button"
          className="command-tool"
          title="打开命令面板"
          aria-label="打开命令面板"
          onClick={commands}
        >
          <Command size={14} />
          <span>命令</span>
        </button>
        <button
          type="button"
          className="uploader-tool"
          title={`优先 UP 主（已选 ${uploaderCount} 个）`}
          onClick={uploaders}
        >
          <Star size={15} />
          <span>优先 UP 主</span>
          {uploaderCount > 0 && <i>{uploaderCount}</i>}
        </button>
        <button title="设置" onClick={settings}>
          <Settings size={17} />
        </button>
      </div>
      <div className="windowButtons">
        {(
          [
            ["minimize", "最小化", Minus],
            ["maximize", max ? "还原" : "最大化", max ? Copy : Square],
            ["close", "关闭", X],
          ] as const
        ).map(([cmd, title, Icon]) => (
          <button
            key={cmd}
            className={cmd}
            title={title}
            aria-label={title}
            onClick={() => window.desktopWindow.run(cmd)}
          >
            <motion.span
              key={title}
              initial={{ scale: 0.76, opacity: 0 }}
              animate={{ scale: 1, opacity: 1 }}
              transition={{ duration: 0.16 }}
            >
              <Icon size={cmd === "maximize" ? 13 : 17} strokeWidth={1.65} />
            </motion.span>
          </button>
        ))}
      </div>
    </div>
  );
}
