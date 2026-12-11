import { useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  Contrast,
  Crosshair,
  Flame,
  Layers,
  LocateFixed,
  Palette,
  Pause,
  Play,
  Plus,
  Radio,
  RefreshCw,
  RotateCcw,
  Save,
  Sliders,
  Square,
  Trash2,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import type {
  AutomationLaneKey,
  BeatGridMarker,
  BrightnessAutomationLanes,
  BrightnessAutomationPoint,
  CueSuggestion,
  StructureSegment,
  TimeCue,
  TrackDetail,
  TrackScene,
  WaveformColorMode,
  WaveformHDData,
} from "../../types/faria";
import {
  formatBeatToBars,
  formatMsToTimecode,
  getBpmAtTimeMs,
  normalizeBeatGridMarkers,
  timeMsToBeat,
} from "../../utils/music";
import { OverviewCanvas } from "./OverviewCanvas";
import { WaveformCanvas } from "./WaveformCanvas";

interface TrackPreviewProps {
  track: TrackDetail | null;
  isVdjActiveTrack: boolean;
  vdjTrackId: number;
  vdjTrackName: string;
  vdjPlaying: boolean;
  vdjMasterDeck: number;
  onOpenVdjTrack: (trackId: number) => void;
  waveform: WaveformHDData | null;
  waveformLoading: boolean;
  colorMode: WaveformColorMode;
  showStructureStrip: boolean;
  structureSegments: StructureSegment[];
  automationLanes: BrightnessAutomationLanes;
  activeAutoLane: AutomationLaneKey;
  automationMode: boolean;
  selectedAutoPointIdx: number | null;
  onToggleAutomationMode: () => void;
  onChangeAutoLane: (lane: AutomationLaneKey) => void;
  onClearAutomation: (lane: AutomationLaneKey) => void;
  onSelectAutoPoint: (idx: number | null) => void;
  onPreviewAutomationPoints: (points: BrightnessAutomationPoint[]) => void;
  onCommitAutomationPoints: (points: BrightnessAutomationPoint[]) => void;
  busyAnalysis: boolean;
  onToggleColorMode: (mode: WaveformColorMode) => void;
  onToggleStructureStrip: (show: boolean) => void;
  onRescanWaveform: () => void;
  onAnalyzeTrack: (force?: boolean) => void;
  isPlaying: boolean;
  playheadMs: number;
  cursorBeat: number | null;
  zoomFactor: number;
  viewStartMs: number;
  snapStep: number;
  selectedCueId: number | null;
  selectedCueIds?: number[];
  selectedSceneId: number | null;
  selectedSuggestionId: number | null;
  timecues: TimeCue[];
  scenes: TrackScene[];
  suggestions: CueSuggestion[];
  onTogglePlay: () => void;
  onStop: () => void;
  onEjectOrLoadVdj: () => void;
  onNudgeBeat: (deltaBeats: number) => void;
  onClickWaveformMs: (timeMs: number) => void;
  onPanOverviewStartMs: (startMs: number) => void;
  onOverviewDragChange: (dragging: boolean) => void;
  followPlayhead: boolean;
  onToggleFollowPlayhead: () => void;
  onSelectCue: (cue: TimeCue, multi?: boolean) => void;
  onSelectCues: (cueIds: number[]) => void;
  onPreviewCuePosition: (cueId: number, beatPos: number, timeMs: number) => void;
  onCommitCuePosition: (cueId: number, beatPos: number, timeMs: number) => void;
  onPreviewCuesShift?: (cueIds: number[], beatDelta: number) => void;
  onCommitCuesShift?: (cueIds: number[], beatDelta: number) => void;
  onSelectScene: (scene: TrackScene) => void;
  onPreviewSceneRange: (sceneId: number, startBeat: number, endBeat: number) => void;
  onCommitSceneRange: (sceneId: number, startBeat: number, endBeat: number) => void;
  onSelectSuggestion: (sug: CueSuggestion) => void;
  onWheelZoom: (multiplier: number, anchorMs?: number) => void;
  onResetZoom: () => void;
  onChangeSnapStep: (step: number) => void;
  onSaveGrid: (
    bpm: number,
    firstBeatMs: number,
    options?: { beatgrid?: BeatGridMarker[]; preserveCueTime?: boolean },
  ) => void;
  onCreateCueAtCursor: () => void;
  onCreateSceneAtCursor: () => void;
}

export function TrackPreview({
  track,
  isVdjActiveTrack,
  vdjTrackId,
  vdjTrackName,
  vdjPlaying,
  vdjMasterDeck,
  onOpenVdjTrack,
  waveform,
  waveformLoading,
  colorMode,
  showStructureStrip,
  structureSegments,
  automationLanes,
  activeAutoLane,
  automationMode,
  selectedAutoPointIdx,
  onToggleAutomationMode,
  onChangeAutoLane,
  onClearAutomation,
  onSelectAutoPoint,
  onPreviewAutomationPoints,
  onCommitAutomationPoints,
  busyAnalysis,
  onToggleColorMode,
  onToggleStructureStrip,
  onRescanWaveform,
  onAnalyzeTrack,
  isPlaying,
  playheadMs,
  cursorBeat,
  zoomFactor,
  viewStartMs,
  snapStep,
  selectedCueId,
  selectedCueIds,
  selectedSceneId,
  selectedSuggestionId,
  timecues,
  scenes,
  suggestions,
  onTogglePlay,
  onStop,
  onEjectOrLoadVdj,
  onNudgeBeat,
  onClickWaveformMs,
  onPanOverviewStartMs,
  onOverviewDragChange,
  followPlayhead,
  onToggleFollowPlayhead,
  onSelectCue,
  onSelectCues,
  onPreviewCuePosition,
  onCommitCuePosition,
  onPreviewCuesShift,
  onCommitCuesShift,
  onSelectScene,
  onPreviewSceneRange,
  onCommitSceneRange,
  onSelectSuggestion,
  onWheelZoom,
  onResetZoom,
  onChangeSnapStep,
  onSaveGrid,
  onCreateCueAtCursor,
  onCreateSceneAtCursor,
}: TrackPreviewProps) {
  const [bpmInput, setBpmInput] = useState("120.00");
  const [firstBeatInput, setFirstBeatInput] = useState("0.0");
  const [hoverText, setHoverText] = useState("Clique na waveform");
  const [bpmMenuOpen, setBpmMenuOpen] = useState(false);
  const [markerDraftBpm, setMarkerDraftBpm] = useState("120.00");
  const [preserveCueTime, setPreserveCueTime] = useState(true);
  const [draftMarkers, setDraftMarkers] = useState<BeatGridMarker[]>([]);

  useEffect(() => {
    if (track) {
      setBpmInput((track.bpm > 0 ? track.bpm : 120).toFixed(2));
      setFirstBeatInput((track.first_beat_ms || 0).toFixed(1));
      const existing =
        track.beatgrid && track.beatgrid.length > 0
          ? track.beatgrid
          : normalizeBeatGridMarkers(null, track.bpm > 0 ? track.bpm : 120, track.first_beat_ms || 0);
      setDraftMarkers(existing.map((m) => ({ ...m })));
    } else {
      setBpmMenuOpen(false);
      setDraftMarkers([]);
    }
  }, [track?.id, track?.bpm, track?.first_beat_ms, track?.beatgrid]);

  const durationMs = waveform?.duration_ms || track?.duration_ms || 180000;
  const effBpm = track && track.bpm > 0 ? track.bpm : 120;
  const firstBeatMs = track?.first_beat_ms || 0;
  const trackBeatgrid = track?.beatgrid;
  const activePlayheadBpm = getBpmAtTimeMs(playheadMs, effBpm, trackBeatgrid);
  const playheadBeat = timeMsToBeat(playheadMs, effBpm, firstBeatMs, trackBeatgrid);
  const isDynamicTrack = Boolean(track?.dynamic_bpm || (trackBeatgrid && trackBeatgrid.length > 1));
  const isFollowingVdjPlay = Boolean(isVdjActiveTrack && vdjPlaying && !isPlaying);
  const effectivePlaying = isPlaying || isFollowingVdjPlay;

  useEffect(() => {
    if (!bpmMenuOpen) {
      setMarkerDraftBpm(activePlayheadBpm.toFixed(2));
    }
  }, [bpmMenuOpen, activePlayheadBpm]);

  const handleSaveGridClick = () => {
    const parsedBpm = parseFloat(bpmInput.replace(",", "."));
    const parsedFb = parseFloat(firstBeatInput.replace(",", "."));
    if (!Number.isFinite(parsedBpm) || parsedBpm <= 0) return;
    onSaveGrid(parsedBpm, Number.isFinite(parsedFb) ? parsedFb : 0);
  };

  const handleAddBpmZoneAtPlayhead = () => {
    if (!track) return;
    const newBpm = parseFloat(markerDraftBpm.replace(",", "."));
    if (!Number.isFinite(newBpm) || newBpm <= 0) return;
    const base = normalizeBeatGridMarkers(draftMarkers, effBpm, firstBeatMs);
    const nextList = normalizeBeatGridMarkers(
      [
        ...base,
        {
          time_ms: Math.max(0, Math.round(playheadMs * 10) / 10),
          bpm: newBpm,
          beat_pos: 0,
          source: "manual",
        },
      ],
      effBpm,
      firstBeatMs,
    );
    setDraftMarkers(nextList);
    onSaveGrid(nextList[0].bpm, nextList[0].time_ms, {
      beatgrid: nextList,
      preserveCueTime,
    });
  };

  const handleApplyZones = (nextList: BeatGridMarker[]) => {
    if (!track) return;
    const norm = normalizeBeatGridMarkers(nextList, effBpm, firstBeatMs);
    setDraftMarkers(norm);
    onSaveGrid(norm[0].bpm, norm[0].time_ms, {
      beatgrid: norm,
      preserveCueTime,
    });
  };

  const handleResetFixedBpm = () => {
    if (!track) return;
    const parsedBpm = parseFloat(bpmInput.replace(",", ".")) || effBpm;
    const parsedFb = parseFloat(firstBeatInput.replace(",", ".")) || firstBeatMs;
    onSaveGrid(parsedBpm, parsedFb, { beatgrid: [], preserveCueTime });
    setBpmMenuOpen(false);
  };

  return (
    <section className="track-preview-pane" aria-label="Pré-escuta e waveform da faixa no Modo Studio">
      {/* Cabeçalho da Faixa */}
      <div className="track-preview-bar">
        <div className="track-meta-wrap">
          <div className={`track-meta-title ${track ? "" : "empty"}`}>
            {track
              ? track.artist
                ? `${track.artist} — ${track.title || track.filename}`
                : track.title || track.filename
              : "Nenhuma faixa selecionada"}
          </div>
          {track && (
            <div className="track-meta-sub mono">
              <span>{formatMsToTimecode(playheadMs, true)}</span>
              <span>Bar {formatBeatToBars(playheadBeat)}</span>
              {track.key_sig && <span>{track.key_sig}</span>}
              <span>{activePlayheadBpm.toFixed(2)} BPM</span>
              {isDynamicTrack && (
                <span
                  className="dyn-bpm-pill"
                  title="Faixa com BPM dinâmico por trechos (grade ajustada automaticamente)"
                >
                  DINÂMICO ({trackBeatgrid?.length ?? 2} zonas)
                </span>
              )}
              {!track.file_exists && (
                <span className="track-offline-pill">
                  <AlertTriangle size={10} strokeWidth={2} />
                  Áudio offline
                </span>
              )}
              {isVdjActiveTrack && (
                <span className={`vdj-active-pill ${vdjPlaying ? "playing" : ""}`}>
                  <Radio size={10} strokeWidth={2.2} />
                  {vdjPlaying ? `TOCA NO VDJ (D${vdjMasterDeck})` : `NO VDJ (D${vdjMasterDeck})`}
                </span>
              )}
              {!isVdjActiveTrack && vdjTrackId > 0 && (
                <button
                  type="button"
                  className="vdj-jump-pill"
                  onClick={() => onOpenVdjTrack(vdjTrackId)}
                  title={`Abrir faixa ativa do VirtualDJ: ${vdjTrackName}`}
                >
                  Abrir do VDJ
                </button>
              )}
            </div>
          )}
          {!track && vdjTrackId > 0 && (
            <div className="track-meta-sub mono">
              <button
                type="button"
                className="vdj-jump-pill"
                onClick={() => onOpenVdjTrack(vdjTrackId)}
              >
                Abrir do VDJ: {vdjTrackName}
              </button>
            </div>
          )}
        </div>

        {/* Alternador Colorida / Neutra + Analisar DSP + Novo TimeCue */}
        <div className="track-preview-actions">
          <div
            className="view-switcher subtle"
            role="group"
            aria-label="Modo de cor da waveform"
            title="Alternar waveform entre Colorida (3 bandas) e Neutra"
          >
            <button
              type="button"
              className={`view-switch-btn ${colorMode === "rgb" ? "active" : ""}`}
              aria-pressed={colorMode === "rgb"}
              onClick={() => onToggleColorMode("rgb")}
            >
              <Palette size={12} strokeWidth={1.8} />
              <span>Colorida</span>
            </button>
            <button
              type="button"
              className={`view-switch-btn ${colorMode === "mono" ? "active" : ""}`}
              aria-pressed={colorMode === "mono"}
              onClick={() => onToggleColorMode("mono")}
            >
              <Contrast size={12} strokeWidth={1.8} />
              <span>Neutra</span>
            </button>
          </div>

          <button
            type="button"
            className="btn-sm"
            disabled={!track || waveformLoading}
            onClick={onRescanWaveform}
            title="Forçar reescan completo da Waveform HD a partir do arquivo de áudio"
          >
            <RefreshCw size={12} strokeWidth={1.9} />
            <span>{waveformLoading ? "Escaneando..." : "Reescan"}</span>
          </button>

          <button
            type="button"
            className="btn-sm"
            disabled={!track || !track.file_exists || busyAnalysis}
            onClick={() => onAnalyzeTrack(false)}
            title="Analisar estrutura musical por DSP e sugerir TimeCues editáveis"
          >
            <Activity size={12} strokeWidth={1.9} />
            <span>{busyAnalysis ? "Analisando..." : "DSP"}</span>
          </button>

          {structureSegments.length > 0 && (
            <button
              type="button"
              className={`btn-icon-sm ${showStructureStrip ? "btn-active" : ""}`}
              style={{ width: 26, height: 26 }}
              aria-pressed={showStructureStrip}
              aria-label="Mostrar ou ocultar estrutura musical na waveform"
              onClick={() => onToggleStructureStrip(!showStructureStrip)}
              title="Mostrar ou ocultar a faixa de estrutura musical na waveform"
            >
              <Layers size={12} strokeWidth={1.9} />
            </button>
          )}

          <button
            type="button"
            className={`btn-sm btn-automation ${automationMode ? "active" : ""}`}
            disabled={!track}
            aria-pressed={automationMode}
            onClick={onToggleAutomationMode}
            title="Automação de Brilho sobre a waveform (Ctrl+Shift+A)"
          >
            <svg
              width="12"
              height="12"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.7"
              aria-hidden="true"
            >
              <polyline points="2,11 6.5,5.5 10.5,9 14,3.5" />
              <circle cx="2" cy="11" r="1.4" fill="currentColor" />
              <circle cx="6.5" cy="5.5" r="1.4" fill="currentColor" />
              <circle cx="10.5" cy="9" r="1.4" fill="currentColor" />
              <circle cx="14" cy="3.5" r="1.4" fill="currentColor" />
            </svg>
            <span>Automação</span>
          </button>

          <button
            type="button"
            className="btn-scene"
            disabled={!track}
            onClick={onCreateSceneAtCursor}
            title="Criar Cena Fogueira com duração a partir do cursor atual (arraste as bordas na waveform)"
          >
            <Flame size={12.5} strokeWidth={2.1} />
            <span>Cena</span>
          </button>

          <button
            type="button"
            className="btn-accent"
            disabled={!track}
            onClick={onCreateCueAtCursor}
            title="Criar novo TimeCue na posição atual do cursor"
          >
            <Plus size={13} strokeWidth={2.2} />
            <span>TimeCue</span>
          </button>
        </div>
      </div>

      {/* Corpo: Transporte à Esquerda + Overview & Waveform HD */}
      <div className="track-preview-body">
        <div className="transport-rail">
          <div className="transport-top-stack">
            <button
              type="button"
              className={`transport-play-btn ${effectivePlaying ? "playing" : ""}`}
              disabled={!track?.file_exists && !isFollowingVdjPlay}
              onClick={onTogglePlay}
              aria-label={
                isFollowingVdjPlay
                  ? "Play sincronizado com o VirtualDJ ao vivo"
                  : isPlaying
                    ? "Pausar pré-escuta"
                    : "Reproduzir pré-escuta"
              }
              title={
                isFollowingVdjPlay
                  ? "Acompanhando Play do VirtualDJ (áudio local mudo para evitar som duplo)"
                  : "Reproduzir / Pausar pré-escuta (Espaço)"
              }
            >
              {effectivePlaying ? <Pause size={18} strokeWidth={2.1} /> : <Play size={18} strokeWidth={2.1} />}
            </button>

            <div className="transport-deck-pair">
              <button
                type="button"
                className="btn-sm"
                style={{ flex: 1, height: 26, padding: 0 }}
                disabled={!track?.file_exists}
                onClick={onStop}
                aria-label="Parar e voltar ao início"
                title="Parar e voltar ao início"
              >
                <Square size={11} strokeWidth={2} />
              </button>

              <button
                type="button"
                className={`transport-eject-btn ${track ? "loaded" : vdjTrackId > 0 ? "can-load" : ""}`}
                disabled={!track && vdjTrackId <= 0}
                onClick={onEjectOrLoadVdj}
                aria-label={
                  track
                    ? "Tirar faixa do visualizador (deixar aba livre)"
                    : vdjTrackId > 0
                      ? `Carregar faixa ativa do VirtualDJ (${vdjTrackName})`
                      : "Visualizador vazio"
                }
                title={
                  track
                    ? "Tirar faixa do visualizador (deixar aba livre)"
                    : vdjTrackId > 0
                      ? `Carregar faixa ativa do VirtualDJ: ${vdjTrackName}`
                      : "Visualizador vazio"
                }
              >
                <svg width="12" height="12" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
                  <polygon points="8,2.5 13.5,9 2.5,9" />
                  <rect x="2.5" y="11" width="11" height="2.4" rx="0.6" />
                </svg>
              </button>
            </div>

            <div className="transport-mini-row">
              <button
                type="button"
                disabled={!track}
                onClick={() => onNudgeBeat(-1)}
                aria-label="Recuar 1 batida"
                title="Recuar 1 batida (Seta Esquerda)"
              >
                <ChevronLeft size={13} strokeWidth={2} />
              </button>
              <button
                type="button"
                disabled={!track}
                onClick={() => onNudgeBeat(1)}
                aria-label="Avançar 1 batida"
                title="Avançar 1 batida (Seta Direita)"
              >
                <ChevronRight size={13} strokeWidth={2} />
              </button>
            </div>
          </div>

          <div className="transport-mini-row">
            <button
              type="button"
              disabled={!track}
              onClick={() => onWheelZoom(0.7)}
              aria-label="Diminuir zoom da waveform"
              title="Zoom Out"
            >
              <ZoomOut size={12} strokeWidth={1.8} />
            </button>
            <button
              type="button"
              disabled={!track}
              onClick={() => onWheelZoom(1.4)}
              aria-label="Aumentar zoom da waveform"
              title="Zoom In"
            >
              <ZoomIn size={12} strokeWidth={1.8} />
            </button>
          </div>
        </div>

        <div className="waveform-stack">
          <OverviewCanvas
            waveform={waveform}
            colorMode={colorMode}
            durationMs={durationMs}
            bpm={effBpm}
            firstBeatMs={firstBeatMs}
            beatgrid={trackBeatgrid}
            viewStartMs={viewStartMs}
            zoomFactor={zoomFactor}
            playheadMs={playheadMs}
            timecues={timecues}
            scenes={scenes}
            onPanViewStartMs={onPanOverviewStartMs}
            onDragStateChange={onOverviewDragChange}
            onWheelZoom={(mult, anchor) => onWheelZoom(mult, anchor)}
          />

          {automationMode && track && (
            <div className="automation-strip">
              <div className="automation-strip-left">
                <span className="automation-strip-label">Brilho</span>
                <div
                  className="automation-lane-tabs"
                  role="group"
                  aria-label="Camada de automação de brilho"
                >
                  {(
                    [
                      { key: "global", label: "Global", color: "#fb7185" },
                      { key: "stick", label: "Stick", color: "#c084fc" },
                      { key: "beam", label: "Beam", color: "#38bdf8" },
                    ] as const
                  ).map((item) => {
                    const hasPts = (automationLanes[item.key]?.length ?? 0) > 0;
                    const isAct = activeAutoLane === item.key;
                    return (
                      <button
                        key={item.key}
                        type="button"
                        className={`automation-lane-tab lane-${item.key} ${isAct ? "active" : ""}`}
                        aria-pressed={isAct}
                        onClick={() => onChangeAutoLane(item.key)}
                        title={
                          item.key === "global"
                            ? "Automação Global (multiplica Stick e Beam por cima)"
                            : `Automação exclusiva do JBL ${item.label}`
                        }
                      >
                        <span
                          className="automation-lane-dot"
                          style={{
                            background: item.color,
                            opacity: hasPts ? 1 : 0.28,
                          }}
                          aria-hidden="true"
                        />
                        <span>{item.label}</span>
                      </button>
                    );
                  })}
                </div>

                {(automationLanes[activeAutoLane]?.length ?? 0) > 0 && (
                  <button
                    type="button"
                    className="btn-icon-sm"
                    style={{ width: 22, height: 22 }}
                    onClick={() => onClearAutomation(activeAutoLane)}
                    title={`Limpar apenas a curva ${activeAutoLane === "global" ? "Global" : activeAutoLane === "stick" ? "Stick" : "Beam"}`}
                    aria-label="Limpar camada de automação ativa"
                  >
                    <Trash2 size={11} strokeWidth={1.9} />
                  </button>
                )}
              </div>

              <span className="automation-strip-hint mono">
                {activeAutoLane === "global"
                  ? "Multiplica Stick + Beam · Clique/arraste: ponto · Shift: fino · Alt+Arraste: curva"
                  : automationLanes.global.length > 0
                    ? "Multiplicada pelo Global (linha pontilhada = saída real) · Alt+Arraste: curva"
                    : "Curva individual (Global 100%) · Shift: fino · Alt+Arraste: curva"}
              </span>
            </div>
          )}

          <WaveformCanvas
            waveform={waveform}
            waveformLoading={waveformLoading}
            hasTrack={Boolean(track)}
            fileExists={track?.file_exists ?? true}
            colorMode={colorMode}
            showStructureStrip={showStructureStrip}
            structureSegments={structureSegments}
            durationMs={durationMs}
            bpm={effBpm}
            firstBeatMs={firstBeatMs}
            beatgrid={trackBeatgrid}
            viewStartMs={viewStartMs}
            zoomFactor={zoomFactor}
            playheadMs={playheadMs}
            cursorBeat={cursorBeat}
            timecues={timecues}
            scenes={scenes}
            selectedCueId={selectedCueId}
            selectedCueIds={selectedCueIds}
            selectedSceneId={selectedSceneId}
            selectedSuggestionId={selectedSuggestionId}
            snapStep={snapStep}
            vdjPois={track?.vdj_pois ?? []}
            suggestions={suggestions}
            automationLanes={automationLanes}
            activeAutoLane={activeAutoLane}
            automationMode={automationMode}
            selectedAutoPointIdx={selectedAutoPointIdx}
            onSelectAutoPoint={onSelectAutoPoint}
            onPreviewAutomationPoints={onPreviewAutomationPoints}
            onCommitAutomationPoints={onCommitAutomationPoints}
            onClickTimeMs={onClickWaveformMs}
            onSelectCue={onSelectCue}
            onSelectCues={onSelectCues}
            onPreviewCuePosition={onPreviewCuePosition}
            onCommitCuePosition={onCommitCuePosition}
            onPreviewCuesShift={onPreviewCuesShift}
            onCommitCuesShift={onCommitCuesShift}
            onSelectScene={onSelectScene}
            onPreviewSceneRange={onPreviewSceneRange}
            onCommitSceneRange={onCommitSceneRange}
            onSelectSuggestion={onSelectSuggestion}
            onHoverInfo={setHoverText}
            onWheelZoom={(mult, anchor) => onWheelZoom(mult, anchor)}
          />

          {/* Barra Inferior da Waveform: linha única sem cortes */}
          <div className="waveform-footer">
            <div className="waveform-footer-group">
              <span className="wf-field-label">Snap</span>
              <select
                aria-label="Subdivisão de Snap"
                className="grid-inline-select"
                value={String(snapStep)}
                onChange={(e) => onChangeSnapStep(parseFloat(e.target.value))}
              >
                <option value="0.5">1/2 Beat</option>
                <option value="1">1 Beat</option>
                <option value="4">1 Bar</option>
              </select>

              <span className="wf-field-label" style={{ marginLeft: 4 }}>
                BPM
              </span>
              <input
                type="text"
                inputMode="decimal"
                aria-label="BPM da faixa"
                className="grid-inline-input mono"
                value={bpmInput}
                disabled={!track}
                onChange={(e) => setBpmInput(e.target.value)}
              />

              <span className="wf-field-label">1ª Beat</span>
              <input
                type="text"
                inputMode="decimal"
                aria-label="Offset da primeira batida em milissegundos"
                className="grid-inline-input wide mono"
                value={firstBeatInput}
                disabled={!track}
                onChange={(e) => setFirstBeatInput(e.target.value)}
              />
              <span className="wf-field-label mono" style={{ fontSize: 10 }}>
                ms
              </span>

              <button
                type="button"
                className="btn-sm"
                disabled={!track}
                onClick={() => {
                  setFirstBeatInput(playheadMs.toFixed(1));
                  onSaveGrid(parseFloat(bpmInput.replace(",", ".")) || effBpm, playheadMs);
                }}
                title="Definir posição do playhead como Bar 1.1"
              >
                <Crosshair size={11} strokeWidth={1.9} />
                <span>Bar 1.1</span>
              </button>

              <button
                type="button"
                className="btn-icon-sm"
                disabled={!track}
                onClick={handleSaveGridClick}
                aria-label="Salvar grade musical"
                title="Salvar grade"
              >
                <Save size={11} strokeWidth={1.9} />
              </button>

              <button
                type="button"
                className={`btn-sm ${bpmMenuOpen || isDynamicTrack ? "btn-active" : ""}`}
                disabled={!track}
                style={{ height: 22, padding: "0 7px", fontSize: 10.5 }}
                onClick={() => setBpmMenuOpen((prev) => !prev)}
                title="Configurar zonas e marcações de BPM dinâmico"
              >
                <Sliders size={11} strokeWidth={1.9} />
                <span>Zonas BPM{isDynamicTrack ? ` (${trackBeatgrid?.length ?? 2})` : ""}</span>
              </button>
            </div>

            <div className="waveform-footer-status mono">
              <span className="waveform-hover-readout" title={hoverText}>
                {hoverText}
              </span>
              <button
                type="button"
                className={`btn-sm ${followPlayhead ? "btn-active" : ""}`}
                disabled={!track}
                style={{ height: 22, padding: "0 7px", fontSize: 10.5 }}
                aria-pressed={followPlayhead}
                onClick={onToggleFollowPlayhead}
                title={
                  followPlayhead
                    ? "Retângulo e waveform seguem o playhead automaticamente (clique para destravar)"
                    : "Retomar acompanhamento automático do playhead"
                }
              >
                <LocateFixed size={11} strokeWidth={1.9} />
                <span>Seguir</span>
              </button>
              <span style={{ color: "var(--text-secondary)", flexShrink: 0 }}>
                {zoomFactor.toFixed(1)}x
              </span>
              <button
                type="button"
                className="btn-icon-sm"
                disabled={!track}
                onClick={onResetZoom}
                aria-label="Resetar zoom"
                title="Resetar zoom (1:1)"
              >
                <RotateCcw size={11} strokeWidth={1.9} />
              </button>
            </div>
          </div>

          {bpmMenuOpen && track && (
            <div className="grid-bpm-popover" role="region" aria-label="Marcações de BPM Dinâmico">
              <div className="grid-bpm-pop-head">
                <span style={{ fontWeight: 700, fontSize: 11.5 }}>
                  Zonas de BPM Dinâmico ({draftMarkers.length})
                </span>
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  {draftMarkers.length > 1 && (
                    <button
                      type="button"
                      className="btn-sm"
                      onClick={handleResetFixedBpm}
                      title="Remover marcações intermediárias e voltar para 1 BPM fixo"
                    >
                      Fixar BPM Único
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn-ghost btn-icon-sm"
                    onClick={() => setBpmMenuOpen(false)}
                    aria-label="Fechar painel de zonas BPM"
                  >
                    <X size={12} strokeWidth={2} />
                  </button>
                </div>
              </div>

              <div className="grid-bpm-add-row">
                <span className="wf-field-label">Na agulha ({formatMsToTimecode(playheadMs, true)}):</span>
                <input
                  type="text"
                  inputMode="decimal"
                  aria-label="BPM da nova zona"
                  className="grid-inline-input mono"
                  value={markerDraftBpm}
                  onChange={(e) => setMarkerDraftBpm(e.target.value)}
                />
                <button
                  type="button"
                  className="btn-sm btn-accent"
                  style={{ height: 22, padding: "0 8px" }}
                  onClick={handleAddBpmZoneAtPlayhead}
                >
                  <Plus size={11} strokeWidth={2.2} />
                  <span>Marcar BPM aqui</span>
                </button>
              </div>

              <div className="grid-bpm-zones-list">
                {draftMarkers.map((m, idx) => (
                  <div key={`${idx}-${m.time_ms}`} className="grid-bpm-zone-row mono">
                    <span className="grid-bpm-bar-tag">
                      Bar {formatBeatToBars(m.beat_pos)}
                    </span>
                    <span style={{ color: "var(--text-muted)", fontSize: 10.5, width: 68 }}>
                      {formatMsToTimecode(m.time_ms, true)}
                    </span>
                    <input
                      type="text"
                      inputMode="decimal"
                      className="grid-inline-input mono"
                      aria-label={`BPM da zona ${idx + 1}`}
                      value={m.bpm.toFixed(2)}
                      onChange={(e) => {
                        const v = parseFloat(e.target.value.replace(",", "."));
                        if (!Number.isFinite(v) || v <= 0) return;
                        setDraftMarkers((prev) =>
                          prev.map((item, i) =>
                            i === idx ? { ...item, bpm: v, source: "manual" } : item,
                          ),
                        );
                      }}
                    />
                    <span style={{ color: "var(--text-muted)", fontSize: 10 }}>BPM</span>
                    {idx > 0 && (
                      <button
                        type="button"
                        className="btn-ghost btn-icon-sm"
                        style={{ marginLeft: "auto" }}
                        onClick={() => handleApplyZones(draftMarkers.filter((_, i) => i !== idx))}
                        aria-label={`Remover zona ${idx + 1}`}
                        title="Remover esta marcação de BPM"
                      >
                        <Trash2 size={11} strokeWidth={2} />
                      </button>
                    )}
                  </div>
                ))}
              </div>

              <div className="grid-bpm-pop-foot">
                <label className="grid-bpm-check">
                  <input
                    type="checkbox"
                    checked={preserveCueTime}
                    onChange={(e) => setPreserveCueTime(e.target.checked)}
                  />
                  <span>Manter TimeCues existentes no ponto exato do áudio</span>
                </label>
                <button
                  type="button"
                  className="btn-sm btn-accent"
                  onClick={() => handleApplyZones(draftMarkers)}
                >
                  <Save size={11} strokeWidth={2} />
                  <span>Aplicar Marcações</span>
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
