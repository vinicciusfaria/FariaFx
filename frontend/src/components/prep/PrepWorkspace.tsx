import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import type {
  AnchorMode,
  CueSuggestion,
  FolderTreeNode,
  TimeCue,
  TimeCueActions,
  TrackDetail,
  TrackSummary,
  WaveformColorMode,
  WaveformHDData,
} from "../../types/faria";
import { beatToTimeMs, snapBeat, timeMsToBeat } from "../../utils/music";
import { FolderTreePanel } from "./FolderTreePanel";
import { LibraryTable } from "./LibraryTable";
import { TimeCueListPanel } from "./TimeCueListPanel";
import { TimeCueRack } from "./TimeCueRack";
import { TrackPreview } from "./TrackPreview";

interface PrepWorkspaceProps {
  colorMode: WaveformColorMode;
  liveArmed: boolean;
  onToggleColorMode: (mode: WaveformColorMode) => void;
  onSendWsCommand: (payload: Record<string, unknown>) => void;
  onNotify: (msg: string, isError?: boolean) => void;
}

export function PrepWorkspace({
  colorMode,
  liveArmed,
  onToggleColorMode,
  onSendWsCommand,
  onNotify,
}: PrepWorkspaceProps) {
  const [tree, setTree] = useState<FolderTreeNode[]>([]);
  const [selectedNode, setSelectedNode] = useState<FolderTreeNode>({
    id: "all",
    label: "Todas as Faixas",
    kind: "smart",
    count: 0,
    query: { filter: "all" },
    children: [],
  });
  const [tracks, setTracks] = useState<TrackSummary[]>([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [busySync, setBusySync] = useState(false);

  const [activeTrack, setActiveTrack] = useState<TrackDetail | null>(null);
  const [waveform, setWaveform] = useState<WaveformHDData | null>(null);
  const [waveformLoading, setWaveformLoading] = useState(false);
  const [selectedCueId, setSelectedCueId] = useState<number | null>(null);
  const [cursorBeat, setCursorBeat] = useState<number>(0);
  const [snapStep, setSnapStep] = useState<number>(1.0);
  const [zoomFactor, setZoomFactor] = useState<number>(4.0);
  const [viewStartMs, setViewStartMs] = useState<number>(0);
  const [isPlaying, setIsPlaying] = useState<boolean>(false);
  const [playheadMs, setPlayheadMs] = useState<number>(0);
  const [busyMl, setBusyMl] = useState<boolean>(false);

  const audioRef = useRef<HTMLAudioElement | null>(null);
  const lastPreviewSyncRef = useRef<number>(0);

  const loadTree = useCallback(async () => {
    try {
      const res = await api.getFolderTree();
      setTree(res.tree);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao carregar árvore", true);
    }
  }, [onNotify]);

  const loadLibrary = useCallback(
    async (node: FolderTreeNode, search: string) => {
      try {
        const res = await api.getLibrary({
          search,
          filter: node.query.filter,
          folder_prefix: node.query.folder_prefix,
          playlist_id: node.query.playlist_id,
        });
        setTracks(res.tracks);
      } catch (err) {
        onNotify(err instanceof Error ? err.message : "Erro ao carregar biblioteca", true);
      }
    },
    [onNotify],
  );

  useEffect(() => {
    loadTree();
  }, [loadTree]);

  useEffect(() => {
    if (!searchQuery.trim()) {
      loadLibrary(selectedNode, "");
      return;
    }
    const t = window.setTimeout(() => loadLibrary(selectedNode, searchQuery), 140);
    return () => window.clearTimeout(t);
  }, [selectedNode, searchQuery, loadLibrary]);

  // Loop suave do Playhead + Preview Sync (quando LIVE ARM = OFF)
  useEffect(() => {
    let rafId = 0;
    const tick = () => {
      const audio = audioRef.current;
      if (audio && !audio.paused && activeTrack) {
        const posMs = audio.currentTime * 1000;
        setPlayheadMs(posMs);

        const totalDur = waveform?.duration_ms || activeTrack.duration_ms || 180000;
        const viewDur = totalDur / Math.max(1, zoomFactor);
        setViewStartMs((prev) => {
          if (posMs > prev + viewDur * 0.88 || posMs < prev) {
            return Math.max(0, Math.min(totalDur - viewDur, posMs - viewDur * 0.15));
          }
          return prev;
        });

        const now = performance.now();
        if (!liveArmed && now - lastPreviewSyncRef.current > 60) {
          lastPreviewSyncRef.current = now;
          onSendWsCommand({
            action: "preview_sync",
            track_id: activeTrack.id,
            position_ms: Math.round(posMs),
            is_playing: true,
          });
        }
      }
      rafId = window.requestAnimationFrame(tick);
    };
    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [activeTrack, waveform?.duration_ms, zoomFactor, liveArmed, onSendWsCommand]);

  const stopAudio = useCallback(() => {
    const audio = audioRef.current;
    if (audio) {
      audio.pause();
      audio.currentTime = 0;
    }
    setIsPlaying(false);
    setPlayheadMs(0);
    setViewStartMs(0);
  }, []);

  const handleSelectTrack = useCallback(
    async (trackId: number) => {
      stopAudio();
      setSelectedCueId(null);
      setCursorBeat(0);
      setWaveform(null);

      try {
        const { track } = await api.getTrack(trackId);
        setActiveTrack(track);

        if (audioRef.current) {
          if (track.file_exists) {
            audioRef.current.src = `/api/audio/${track.id}`;
            audioRef.current.load();
          } else {
            audioRef.current.removeAttribute("src");
          }
        }

        if (track.file_exists) {
          setWaveformLoading(true);
          api
            .fetchWaveformHD(track.id)
            .then((wf) => {
              setWaveform(wf);
              // Atualiza overview na tabela da biblioteca depois de gerar no worker
              loadLibrary(selectedNode, searchQuery);
            })
            .catch(() => setWaveform(null))
            .finally(() => setWaveformLoading(false));
        }
      } catch (err) {
        onNotify(err instanceof Error ? err.message : "Erro ao abrir faixa", true);
      }
    },
    [stopAudio, loadLibrary, selectedNode, searchQuery, onNotify],
  );

  const handleTogglePlay = useCallback(() => {
    const audio = audioRef.current;
    if (!audio || !activeTrack?.file_exists) return;
    if (audio.paused) {
      audio.currentTime = Math.max(0, playheadMs / 1000);
      audio.play().then(() => setIsPlaying(true)).catch(() => setIsPlaying(false));
    } else {
      audio.pause();
      setIsPlaying(false);
    }
  }, [activeTrack?.file_exists, playheadMs]);

  const handleNudgeBeat = useCallback(
    (deltaBeats: number) => {
      if (!activeTrack) return;
      const effBpm = activeTrack.bpm > 0 ? activeTrack.bpm : 120;
      const nextBeat = cursorBeat + deltaBeats;
      setCursorBeat(nextBeat);
      const nextMs = Math.max(0, beatToTimeMs(nextBeat, effBpm, activeTrack.first_beat_ms));
      setPlayheadMs(nextMs);
      if (audioRef.current && activeTrack.file_exists) {
        audioRef.current.currentTime = nextMs / 1000;
      }
    },
    [activeTrack, cursorBeat],
  );

  // Atalhos de teclado da Preparação (Espaço, Setas, Shift+Setas)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;
      if (e.code === "Space" && activeTrack?.file_exists) {
        e.preventDefault();
        handleTogglePlay();
      } else if (e.key === "ArrowLeft" && activeTrack) {
        e.preventDefault();
        handleNudgeBeat(e.shiftKey ? -4 : -1);
      } else if (e.key === "ArrowRight" && activeTrack) {
        e.preventDefault();
        handleNudgeBeat(e.shiftKey ? 4 : 1);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [activeTrack, handleTogglePlay, handleNudgeBeat]);

  const handleClickWaveformMs = (timeMs: number) => {
    if (!activeTrack) return;
    const effBpm = activeTrack.bpm > 0 ? activeTrack.bpm : 120;
    const rawBeat = timeMsToBeat(timeMs, effBpm, activeTrack.first_beat_ms);
    const snapped = snapBeat(rawBeat, snapStep);
    const snappedMs = Math.max(0, beatToTimeMs(snapped, effBpm, activeTrack.first_beat_ms));
    setSelectedCueId(null);
    setCursorBeat(snapped);
    setPlayheadMs(snappedMs);
    if (audioRef.current && activeTrack.file_exists) {
      audioRef.current.currentTime = snappedMs / 1000;
    }
  };

  const handleWheelZoom = (multiplier: number, anchorMs?: number) => {
    const totalDur = waveform?.duration_ms || activeTrack?.duration_ms || 180000;
    const oldViewDur = totalDur / Math.max(1, zoomFactor);
    const anchor = anchorMs !== undefined ? anchorMs : viewStartMs + oldViewDur * 0.5;
    const rel = (anchor - viewStartMs) / oldViewDur;

    const nextZoom = Math.max(1, Math.min(64, zoomFactor * multiplier));
    const nextViewDur = totalDur / nextZoom;
    const nextStart = Math.max(0, Math.min(totalDur - nextViewDur, anchor - rel * nextViewDur));
    setZoomFactor(nextZoom);
    setViewStartMs(nextStart);
  };

  const handleSeekOverviewMs = (centerMs: number) => {
    const totalDur = waveform?.duration_ms || activeTrack?.duration_ms || 180000;
    const viewDur = totalDur / Math.max(1, zoomFactor);
    setViewStartMs(Math.max(0, Math.min(totalDur - viewDur, centerMs - viewDur * 0.5)));
    setPlayheadMs(centerMs);
    if (audioRef.current && activeTrack?.file_exists) {
      audioRef.current.currentTime = centerMs / 1000;
    }
  };

  const handleSaveGrid = async (bpm: number, firstBeatMs: number) => {
    if (!activeTrack) return;
    try {
      const { track } = await api.updateTrackGrid(activeTrack.id, { bpm, first_beat_ms: firstBeatMs });
      setActiveTrack((prev) =>
        prev ? { ...prev, bpm: track.bpm, first_beat_ms: track.first_beat_ms, timecues: track.timecues } : prev,
      );
      onNotify(`Grade salva: ${bpm.toFixed(2)} BPM`);
      loadLibrary(selectedNode, searchQuery);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao salvar grade", true);
    }
  };

  const handleSaveCue = async (payload: {
    id: number | null;
    beat_pos: number;
    time_ms: number;
    anchor_mode: AnchorMode;
    label: string;
    cue_type: string;
    enabled: boolean;
    actions: TimeCueActions;
  }) => {
    if (!activeTrack) return;
    try {
      const res =
        payload.id !== null
          ? await api.updateTimeCue(payload.id, payload)
          : await api.addTimeCue(activeTrack.id, payload);
      setActiveTrack((prev) => (prev ? { ...prev, timecues: res.timecues } : prev));
      setSelectedCueId(res.timecue.id);
      onNotify(payload.id ? "TimeCue atualizado" : "TimeCue criado");
      loadTree();
      loadLibrary(selectedNode, searchQuery);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao salvar TimeCue", true);
    }
  };

  const handleToggleCueEnabled = async (cue: TimeCue) => {
    try {
      const res = await api.updateTimeCue(cue.id, { enabled: !cue.enabled });
      setActiveTrack((prev) => (prev ? { ...prev, timecues: res.timecues } : prev));
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao alternar TimeCue", true);
    }
  };

  const handleDeleteCue = async (cueId: number) => {
    try {
      const res = await api.deleteTimeCue(cueId);
      setActiveTrack((prev) => (prev ? { ...prev, timecues: res.timecues } : prev));
      if (selectedCueId === cueId) setSelectedCueId(null);
      onNotify("TimeCue removido");
      loadTree();
      loadLibrary(selectedNode, searchQuery);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao excluir TimeCue", true);
    }
  };

  const handleSyncVirtualDJ = async () => {
    setBusySync(true);
    try {
      const res = await api.syncVirtualDJ();
      onNotify(
        `VirtualDJ sincronizado: ${res.vdj_tracks_parsed} faixas, ${res.playlists_count} playlists.`,
      );
      await loadTree();
      await loadLibrary(selectedNode, searchQuery);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao sincronizar VirtualDJ", true);
    } finally {
      setBusySync(false);
    }
  };

  const handleImportLegacy = async () => {
    setBusySync(true);
    try {
      const res = await api.importLegacyDb();
      onNotify(
        `Importação concluída: ${res.tracks_imported} faixas novas, ${res.timecues_imported} TimeCues migrados.`,
      );
      await loadTree();
      await loadLibrary(selectedNode, searchQuery);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao importar banco legado", true);
    } finally {
      setBusySync(false);
    }
  };

  const handleLocateMissing = async () => {
    setBusySync(true);
    try {
      const res = await api.locateMissingAudio();
      onNotify(`Localização concluída: ${res.resolved_count} de ${res.checked} áudios encontrados.`);
      await loadLibrary(selectedNode, searchQuery);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao localizar áudios", true);
    } finally {
      setBusySync(false);
    }
  };

  const handleGenerateSuggestions = async () => {
    if (!activeTrack) return;
    setBusyMl(true);
    try {
      const res = await api.generateSuggestions(activeTrack.id);
      setActiveTrack((prev) => (prev ? { ...prev, suggestions: res.suggestions } : prev));
      onNotify(`${res.suggestions.length} sugestões geradas (${res.mode}).`);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao gerar sugestões", true);
    } finally {
      setBusyMl(false);
    }
  };

  const handleSuggestionDecision = async (sug: CueSuggestion, decision: "accepted" | "rejected") => {
    try {
      const res = await api.sendSuggestionFeedback(sug.id, { decision });
      setActiveTrack((prev) =>
        prev ? { ...prev, timecues: res.timecues, suggestions: res.suggestions } : prev,
      );
      onNotify(decision === "accepted" ? "Sugestão convertida em TimeCue" : "Sugestão rejeitada");
      loadTree();
      loadLibrary(selectedNode, searchQuery);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao enviar feedback", true);
    }
  };

  const selectedCue =
    activeTrack?.timecues.find((c) => c.id === selectedCueId) ?? null;

  return (
    <main className="prep-layout">
      <audio ref={audioRef} onEnded={() => setIsPlaying(false)} preload="metadata" />

      {/* Topo: Track Preview (Esquerda/Centro) + Lista de TimeCues (Direita) */}
      <div className="prep-top-row">
        <TrackPreview
          track={activeTrack}
          waveform={waveform}
          waveformLoading={waveformLoading}
          colorMode={colorMode}
          onToggleColorMode={onToggleColorMode}
          isPlaying={isPlaying}
          playheadMs={playheadMs}
          cursorBeat={cursorBeat}
          zoomFactor={zoomFactor}
          viewStartMs={viewStartMs}
          snapStep={snapStep}
          selectedCueId={selectedCueId}
          timecues={activeTrack?.timecues ?? []}
          suggestions={activeTrack?.suggestions ?? []}
          onTogglePlay={handleTogglePlay}
          onStop={stopAudio}
          onNudgeBeat={handleNudgeBeat}
          onClickWaveformMs={handleClickWaveformMs}
          onSeekOverviewMs={handleSeekOverviewMs}
          onSelectCue={(cue) => {
            setSelectedCueId(cue.id);
            setCursorBeat(cue.beat_pos);
            setPlayheadMs(cue.time_ms);
            if (audioRef.current && activeTrack?.file_exists) {
              audioRef.current.currentTime = cue.time_ms / 1000;
            }
          }}
          onWheelZoom={handleWheelZoom}
          onResetZoom={() => {
            setZoomFactor(1.0);
            setViewStartMs(0);
          }}
          onChangeSnapStep={setSnapStep}
          onSaveGrid={handleSaveGrid}
          onCreateCueAtCursor={() => setSelectedCueId(null)}
        />

        <TimeCueListPanel
          timecues={activeTrack?.timecues ?? []}
          selectedCueId={selectedCueId}
          onSelectCue={(cue) => {
            setSelectedCueId(cue.id);
            setCursorBeat(cue.beat_pos);
            setPlayheadMs(cue.time_ms);
            const totalDur = waveform?.duration_ms || activeTrack?.duration_ms || 180000;
            const viewDur = totalDur / Math.max(1, zoomFactor);
            setViewStartMs(Math.max(0, Math.min(totalDur - viewDur, cue.time_ms - viewDur * 0.35)));
            if (audioRef.current && activeTrack?.file_exists) {
              audioRef.current.currentTime = cue.time_ms / 1000;
            }
          }}
          onToggleEnabled={handleToggleCueEnabled}
          onDeleteCue={handleDeleteCue}
        />
      </div>

      {/* Centro: Navegar Pastas (Esquerda) + Biblioteca (Direita) */}
      <div className="prep-mid-row">
        <FolderTreePanel
          tree={tree}
          selectedNodeId={selectedNode.id}
          onSelectNode={setSelectedNode}
        />

        <LibraryTable
          tracks={tracks}
          activeTrackId={activeTrack?.id ?? null}
          searchQuery={searchQuery}
          colorMode={colorMode}
          busySync={busySync}
          activeFolderLabel={selectedNode.label}
          onSearchChange={setSearchQuery}
          onSelectTrack={handleSelectTrack}
          onSyncVirtualDJ={handleSyncVirtualDJ}
          onLocateMissing={handleLocateMissing}
          onImportLegacy={handleImportLegacy}
        />
      </div>

      {/* Base: Rack Inferior estilo Ableton Live 12 */}
      <TimeCueRack
        track={activeTrack}
        selectedCue={selectedCue}
        cursorBeat={cursorBeat}
        liveArmed={liveArmed}
        suggestions={activeTrack?.suggestions ?? []}
        busyMl={busyMl}
        onSaveCue={handleSaveCue}
        onDeleteCue={handleDeleteCue}
        onNudgeCursor={handleNudgeBeat}
        onTestCueLights={(actions) =>
          onSendWsCommand({ action: "apply_timecue_actions", actions })
        }
        onGenerateSuggestions={handleGenerateSuggestions}
        onAcceptSuggestion={(s) => handleSuggestionDecision(s, "accepted")}
        onRejectSuggestion={(s) => handleSuggestionDecision(s, "rejected")}
      />
    </main>
  );
}
