import { useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronDown,
  ChevronUp,
  Database,
  FolderSearch,
  Radio,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import type { TrackSummary, WaveformColorMode } from "../../types/faria";
import { MiniWaveform } from "./MiniWaveform";

type SortField = "title" | "artist" | "bpm" | "key_sig" | "genre" | "timecue_count";

interface LibraryTableProps {
  tracks: TrackSummary[];
  activeTrackId: number | null;
  vdjTrackId: number;
  vdjPlaying: boolean;
  searchQuery: string;
  colorMode: WaveformColorMode;
  busySync: boolean;
  activeFolderLabel: string;
  onSearchChange: (q: string) => void;
  onSelectTrack: (trackId: number) => void;
  onSyncVirtualDJ: () => void;
  onLocateMissing: () => void;
  onImportLegacy: () => void;
}

const ROW_HEIGHT = 30;
const OVERSCAN = 12;

export function LibraryTable({
  tracks,
  activeTrackId,
  vdjTrackId,
  vdjPlaying,
  searchQuery,
  colorMode,
  busySync,
  activeFolderLabel,
  onSearchChange,
  onSelectTrack,
  onSyncVirtualDJ,
  onLocateMissing,
  onImportLegacy,
}: LibraryTableProps) {
  const [sortField, setSortField] = useState<SortField>("artist");
  const [sortAsc, setSortAsc] = useState(true);
  const [scrollTop, setScrollTop] = useState(0);
  const [viewportHeight, setViewportHeight] = useState(420);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const updateHeight = () => {
      setViewportHeight(Math.max(180, el.clientHeight));
    };
    updateHeight();
    const ro = new ResizeObserver(updateHeight);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) {
      el.scrollTop = 0;
    }
    setScrollTop(0);
  }, [activeFolderLabel, searchQuery]);

  const handleSort = (field: SortField) => {
    if (sortField === field) {
      setSortAsc(!sortAsc);
    } else {
      setSortField(field);
      setSortAsc(field !== "timecue_count" && field !== "bpm");
    }
  };

  const sortedTracks = useMemo(() => {
    const copy = [...tracks];
    copy.sort((a, b) => {
      const dir = sortAsc ? 1 : -1;
      if (sortField === "bpm" || sortField === "timecue_count") {
        return ((a[sortField] || 0) - (b[sortField] || 0)) * dir;
      }
      const va = String(a[sortField] || a.filename || "").toLowerCase();
      const vb = String(b[sortField] || b.filename || "").toLowerCase();
      return va.localeCompare(vb) * dir;
    });
    return copy;
  }, [tracks, sortField, sortAsc]);

  const totalCount = sortedTracks.length;
  const startIdx = Math.max(0, Math.floor(scrollTop / ROW_HEIGHT) - OVERSCAN);
  const visibleCount = Math.ceil(viewportHeight / ROW_HEIGHT) + OVERSCAN * 2;
  const endIdx = Math.min(totalCount, startIdx + visibleCount);
  const visibleRows = sortedTracks.slice(startIdx, endIdx);
  const topSpacerH = startIdx * ROW_HEIGHT;
  const bottomSpacerH = Math.max(0, (totalCount - endIdx) * ROW_HEIGHT);

  const renderSortIcon = (field: SortField) => {
    if (sortField !== field) return null;
    return sortAsc ? (
      <ChevronUp size={11} strokeWidth={2.2} />
    ) : (
      <ChevronDown size={11} strokeWidth={2.2} />
    );
  };

  return (
    <section className="pane" aria-label="Biblioteca de faixas">
      <div className="library-toolbar">
        <div className="library-toolbar-left">
          <span className="library-folder-heading" title={activeFolderLabel}>
            {activeFolderLabel}
          </span>
          <span className="pane-count-pill">{tracks.length.toLocaleString("pt-BR")}</span>
        </div>

        <div className="library-toolbar-actions">
          {vdjTrackId > 0 && activeTrackId !== vdjTrackId && (
            <button
              type="button"
              className="btn-sm btn-active"
              onClick={() => onSelectTrack(vdjTrackId)}
              title="Abrir a faixa atualmente ativa no VirtualDJ"
            >
              <Radio size={12} strokeWidth={2} />
              <span>Faixa VDJ</span>
            </button>
          )}
          <button
            type="button"
            className="btn-sm"
            disabled={busySync}
            onClick={onSyncVirtualDJ}
            title="Ler database.xml e playlists do VirtualDJ em modo somente-leitura"
          >
            <RefreshCw size={12} strokeWidth={1.85} />
            <span>Sync VDJ</span>
          </button>

          <button
            type="button"
            className="btn-sm"
            disabled={busySync}
            onClick={onLocateMissing}
            title="Procurar arquivos de áudio movidos ou em pen drives"
          >
            <FolderSearch size={12} strokeWidth={1.85} />
            <span>Localizar</span>
          </button>

          <button
            type="button"
            className="btn-sm"
            disabled={busySync}
            onClick={onImportLegacy}
            title="Importar músicas e Cues do antigo JBLController/faria_fx.db (somente-leitura)"
          >
            <Database size={12} strokeWidth={1.85} />
            <span>Legado</span>
          </button>

          <div className="library-search-box">
            <Search size={12} strokeWidth={1.9} color="var(--text-muted)" />
            <input
              type="text"
              aria-label="Buscar na biblioteca"
              placeholder="Buscar faixa, artista..."
              value={searchQuery}
              onChange={(e) => onSearchChange(e.target.value)}
            />
            {searchQuery && (
              <button
                type="button"
                className="btn-ghost btn-icon-sm"
                style={{ width: 18, height: 18 }}
                aria-label="Limpar busca"
                onClick={() => onSearchChange("")}
              >
                <X size={11} strokeWidth={2} />
              </button>
            )}
          </div>
        </div>
      </div>

      <div
        className="library-table-wrap"
        ref={scrollRef}
        onScroll={(e) => setScrollTop(e.currentTarget.scrollTop)}
      >
        <table className="library-table">
          <thead>
            <tr>
              <th className="num" style={{ width: 44 }}>
                #
              </th>
              <th style={{ width: 122 }}>Preview</th>
              <th
                className={`sortable ${sortField === "title" ? "sorted" : ""}`}
                style={{ width: "26%" }}
                onClick={() => handleSort("title")}
              >
                <span className="th-inner">
                  <span>Título</span>
                  {renderSortIcon("title")}
                </span>
              </th>
              <th
                className={`sortable ${sortField === "artist" ? "sorted" : ""}`}
                style={{ width: "19%" }}
                onClick={() => handleSort("artist")}
              >
                <span className="th-inner">
                  <span>Artista</span>
                  {renderSortIcon("artist")}
                </span>
              </th>
              <th style={{ width: "12%" }}>Remix</th>
              <th
                className={`sortable num ${sortField === "bpm" ? "sorted" : ""}`}
                style={{ width: 70 }}
                onClick={() => handleSort("bpm")}
              >
                <span className="th-inner">
                  <span>BPM</span>
                  {renderSortIcon("bpm")}
                </span>
              </th>
              <th
                className={`sortable ${sortField === "key_sig" ? "sorted" : ""}`}
                style={{ width: 52 }}
                onClick={() => handleSort("key_sig")}
              >
                <span className="th-inner">
                  <span>Key</span>
                  {renderSortIcon("key_sig")}
                </span>
              </th>
              <th
                className={`sortable ${sortField === "genre" ? "sorted" : ""}`}
                style={{ width: "13%" }}
                onClick={() => handleSort("genre")}
              >
                <span className="th-inner">
                  <span>Gênero</span>
                  {renderSortIcon("genre")}
                </span>
              </th>
              <th
                className={`sortable num ${sortField === "timecue_count" ? "sorted" : ""}`}
                style={{ width: 64 }}
                onClick={() => handleSort("timecue_count")}
              >
                <span className="th-inner">
                  <span>Cues</span>
                  {renderSortIcon("timecue_count")}
                </span>
              </th>
            </tr>
          </thead>
          <tbody>
            {totalCount === 0 ? (
              <tr>
                <td colSpan={9} style={{ textAlign: "center", padding: 32, color: "var(--text-muted)" }}>
                  Nenhuma faixa nesta visualização. Clique em "Sync VDJ" ou "Legado" para carregar sua biblioteca.
                </td>
              </tr>
            ) : (
              <>
                {topSpacerH > 0 && (
                  <tr aria-hidden="true">
                    <td colSpan={9} style={{ height: topSpacerH, padding: 0, border: "none" }} />
                  </tr>
                )}
                {visibleRows.map((tr, offset) => {
                  const rowIdx = startIdx + offset;
                  const isSelected = tr.id === activeTrackId;
                  const isVdjActive = tr.id === vdjTrackId;
                  return (
                    <tr
                      key={tr.id}
                      className={`track-row ${rowIdx % 2 === 1 ? "alt" : ""} ${isSelected ? "selected" : ""} ${isVdjActive ? "vdj-active" : ""}`}
                      onClick={() => onSelectTrack(tr.id)}
                    >
                      <td className="mono num" style={{ color: "var(--text-muted)" }}>
                        {rowIdx + 1}
                      </td>
                      <td>
                        <MiniWaveform overviewB64={tr.overview_b64} colorMode={colorMode} />
                      </td>
                      <td
                        style={{ fontWeight: isSelected || isVdjActive ? 600 : 500 }}
                        title={tr.title || tr.filename}
                      >
                        <span style={{ display: "inline-flex", alignItems: "center", gap: 6, maxWidth: "100%" }}>
                          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                            {tr.title || tr.filename}
                          </span>
                          {isVdjActive && (
                            <span className={`vdj-row-badge ${vdjPlaying ? "playing" : ""}`}>
                              {vdjPlaying ? "NO AR" : "VDJ"}
                            </span>
                          )}
                        </span>
                      </td>
                      <td style={{ color: "var(--text-secondary)" }} title={tr.artist}>
                        {tr.artist || "—"}
                      </td>
                      <td style={{ color: "var(--text-muted)" }} title={tr.remix}>
                        {tr.remix || ""}
                      </td>
                      <td className="mono num">
                        <span style={{ display: "inline-flex", alignItems: "center", justifyContent: "flex-end", gap: 4 }}>
                          {tr.dynamic_bpm && (
                            <span
                              className="dyn-bpm-badge"
                              title={`BPM Dinâmico (${tr.beatgrid_count ?? 2} zonas detectadas no VirtualDJ)`}
                            >
                              DYN
                            </span>
                          )}
                          <span>{tr.bpm > 0 ? tr.bpm.toFixed(2) : "—"}</span>
                        </span>
                      </td>
                      <td className="mono" style={{ color: "var(--text-secondary)" }}>
                        {tr.key_sig || "—"}
                      </td>
                      <td style={{ color: "var(--text-secondary)" }} title={tr.genre}>
                        {tr.genre || "—"}
                      </td>
                      <td className="num">
                        {tr.timecue_count > 0 ? (
                          <span className="cue-count-badge mono">{tr.timecue_count}</span>
                        ) : (
                          <span className="mono" style={{ color: "var(--text-muted)" }}>
                            0
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
                {bottomSpacerH > 0 && (
                  <tr aria-hidden="true">
                    <td colSpan={9} style={{ height: bottomSpacerH, padding: 0, border: "none" }} />
                  </tr>
                )}
              </>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
