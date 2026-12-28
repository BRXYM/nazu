import { useEffect, useMemo, useRef, useState } from "react";
import { Search } from "lucide-react";
import type { ActionDefinition } from "./actions";

type Props = {
  open: boolean;
  actions: ActionDefinition[];
  onClose: () => void;
};

export function CommandPalette({ open, actions, onClose }: Props) {
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setActive(0);
    const frame = requestAnimationFrame(() => input.current?.focus());
    return () => cancelAnimationFrame(frame);
  }, [open]);

  const results = useMemo(() => {
    const available = actions.filter((action) => action.enabled !== false);
    const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    if (!terms.length) return available;
    const scored = available.map((action, index) => {
      const title = action.title.toLowerCase();
      const haystack = [action.title, action.category, ...(action.keywords || [])].join(" ").toLowerCase();
      if (!terms.every((term) => haystack.includes(term))) return null;
      const score = (title.startsWith(terms[0]) ? 0 : title.includes(terms[0]) ? 1 : 2) * 1000 + index;
      return { action, score };
    }).filter((row): row is { action: ActionDefinition; score: number } => row !== null);
    scored.sort((a, b) => a.score - b.score);
    return scored.map((row) => row.action);
  }, [actions, query]);

  useEffect(() => {
    if (active >= results.length) setActive(Math.max(0, results.length - 1));
  }, [results.length, active]);

  useEffect(() => {
    if (!open) return;
    const node = listRef.current?.querySelector<HTMLElement>(`[data-index="${active}"]`);
    node?.scrollIntoView({ block: "nearest" });
  }, [active, open]);

  if (!open) return null;

  function run(action: ActionDefinition) {
    onClose();
    void action.run();
  }

  return (
    <div
      className="palette-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        className="palette"
        role="dialog"
        aria-modal="true"
        aria-label="命令面板"
        onKeyDown={(event) => {
          if (event.key === "ArrowDown") {
            event.preventDefault();
            if (results.length) setActive((value) => (value + 1) % results.length);
          } else if (event.key === "ArrowUp") {
            event.preventDefault();
            if (results.length) setActive((value) => (value - 1 + results.length) % results.length);
          } else if (event.key === "Enter") {
            event.preventDefault();
            if (results[active]) run(results[active]);
          } else if (event.key === "Escape") {
            event.preventDefault();
            event.stopPropagation();
            onClose();
          } else if (event.key === "Tab") {
            event.preventDefault();
          }
        }}
      >
        <div className="palette-search">
          <Search size={17} />
          <input
            ref={input}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setActive(0);
            }}
            placeholder="输入命令名称，例如：搜索、播放、设置、更新…"
            aria-label="搜索命令"
            autoComplete="off"
            spellCheck={false}
          />
          <kbd>Esc</kbd>
        </div>
        <div className="palette-list" role="listbox" aria-label="可用命令" ref={listRef}>
          {results.length ? results.map((action, index) => (
            <button
              type="button"
              role="option"
              aria-selected={index === active}
              data-index={index}
              key={action.id}
              className={`palette-item ${index === active ? "active" : ""}`}
              onMouseMove={() => setActive(index)}
              onClick={() => run(action)}
            >
              <span className="palette-item-text">
                <b>{action.title}</b>
                <small>{action.category}</small>
              </span>
            </button>
          )) : (
            <div className="palette-empty">没有匹配的命令</div>
          )}
        </div>
        <div className="palette-footer">
          <span><kbd>↑</kbd><kbd>↓</kbd> 选择</span>
          <span><kbd>Enter</kbd> 执行</span>
          <span><kbd>Esc</kbd> 关闭</span>
        </div>
      </div>
    </div>
  );
}
