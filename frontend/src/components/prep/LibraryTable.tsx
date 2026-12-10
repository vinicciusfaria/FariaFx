import { useMemo, useState } from "react";
import { Database, FolderSearch, RefreshCw, Search } from "lucide-react";
import type { TrackSummary, WaveformColorMode } from "../../types/faria";
import { MiniWaveform } from "./MiniWaveform";

type SortField = "title" | "artist" | "bpm" | "key_sig" | "genre" | "timecue_count";

interface LibraryTableProps {
  tracks: TrackSummary[];
  activeTrackId: number | null;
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

export function LibraryTable({
  tracks,
  activeTrackId,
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

  return (
    <section className="pane">
      <div className="library-toolbar">
        <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
          <span className="pane-title" style={{ color: "var(--text-primary)" }}>
            {activeFolderLabel}
          </span>
          <span className="mono" style={{ fontSize: 10.5, color: "var(--text-muted)" }}>
            ({tracks.length} faixas)
          </span>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <button
            type="button"
            disabled={busySync}
            onClick={onSyncVirtualDJ}
            title="Ler database.xml e playlists do VirtualDJ em modo somente-leitura"
          >
            <RefreshCw size={12} strokeWidth={1.8} />
            <span>Sync VDJ</span>
          </button>

          <button
            type="button"
            disabled={busySync}
            onClick={onLocateMissing}
            title="Procurar arquivos de áudio movidos ou em pen drives"
          >
            <FolderSearch size={12} strokeWidth={1.8} />
            <span>Localizar</span>
          </button>

          <button
            type="button"
            disabled={busySync}
            onClick={onImportLegacy}
            title="Importar músicas e Cues do antigo JBLController/faria_fx.db (somente-leitura)"
          >
            <Database size={12} strokeWidth={1.8} />
            <span>Importar Legado</span>
          </button>

          <div className="library-search-box">
            <Search size={12} strokeWidth={1.8} color="var(--text-muted)" />
            <input
              type="text"
              placeholder="Buscar título, artista, gênero..."
              value={searchQuery}
              onChange={(e) => onSearchChange(e.target.value)}
            />
          </div>
        </div>
      </div>

      <div className="library-table-wrap">
        <table className="library-table">
          <thead>
            <tr>
              <th style={{ width: 42 }}>#</th>
              <th style={{ width: 124 }}>Preview</th>
              <th style={{ width: "26%" }} onClick={() => handleSort("title")}>
                Título
              </th>
              <th style={{ width: "20%" }} onClick={() => handleSort("artist")}>
                Artista
              </th>
              <th style={{ width: "14%" }}>Remix</th>
              <th style={{ width: 68 }} onClick={() => handleSort("bpm")}>
                BPM
              </th>
              <th style={{ width: 52 }} onClick={() => handleSort("key_sig")}>
                Key
              </th>
              <th style={{ width: "12%" }} onClick={() => handleSort("genre")}>
                Gênero
              </th>
              <th style={{ width: 72 }} onClick={() => handleSort("timecue_count")}>
                TimeCues
              </th>
            </tr>
          </thead>
          <tbody>
            {sortedTracks.length === 0 ? (
              <tr>
                <td colSpan={9} style={{ textAlign: "center", padding: 28, color: "var(--text-muted)" }}>
                  Nenhuma faixa nesta visualização. Clique em "Sync VDJ" ou "Importar Legado" para carregar sua biblioteca.
                </td>
              </tr>
            ) : (
              sortedTracks.map((tr, idx) => (
                <tr
                  key={tr.id}
                  className={tr.id === activeTrackId ? "selected" : ""}
                  onClick={() => onSelectTrack(tr.id)}
                >
                  <td className="mono" style={{ color: "var(--text-muted)" }}>
                    {idx + 1}
                  </td>
                  <td>
                    <MiniWaveform overviewB64={tr.overview_b64} colorMode={colorMode} />
                  </td>
                  <td title={tr.title || tr.filename}>{tr.title || tr.filename}</td>
                  <td style={{ color: "var(--text-secondary)" }} title={tr.artist}>
                    {tr.artist || "—"}
                  </td>
                  <td style={{ color: "var(--text-muted)" }} title={tr.remix}>
                    {tr.remix || ""}
                  </td>
                  <td className="mono">{tr.bpm > 0 ? tr.bpm.toFixed(2) : "—"}</td>
                  <td className="mono" style={{ color: "var(--text-secondary)" }}>
                    {tr.key_sig || "—"}
                  </td>
                  <td style={{ color: "var(--text-secondary)" }}>{tr.genre || "—"}</td>
                  <td>
                    {tr.timecue_count > 0 ? (
                      <span className="cue-count-badge mono">{tr.timecue_count}</span>
                    ) : (
                      <span className="mono" style={{ color: "var(--text-muted)" }}>
                        0
                      </span>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
