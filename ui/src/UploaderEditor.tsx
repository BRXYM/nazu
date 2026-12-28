import { useRef, useState } from "react";
import { Search, Star, Trash2 } from "lucide-react";
import { Button } from "./button";
import { Alert } from "./ui";
import type { UploaderCandidate, UploaderEntry } from "./types";

export function uploaderKey(name = "") {
  return name.normalize("NFKC").trim().toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
}

export function uploaderLabel(entry: UploaderEntry) {
  return entry.name || `UP 主 ${entry.mid}`;
}

export function mergeUploaderEntry(entries: UploaderEntry[], candidate: UploaderEntry) {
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

export function UploaderEditor({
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
          已选 {entries.length} 个{dirty && " · 未保存"}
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
        <Alert tone="danger" className="uploader-error">{searchError}</Alert>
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
          {names}
        </small>
      </div>
    </div>
  );
}
