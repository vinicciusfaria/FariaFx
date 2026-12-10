import { useState, useEffect } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Contrast,
  Crosshair,
  Palette,
  Pause,
  Play,
  Plus,
  RotateCcw,
  Save,
  Square,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import type {
  CueSuggestion,
  TimeCue,
  TrackDetail,
  WaveformColorMode,
  WaveformHDData,
} from "../../types/faria";
import { formatBeatToBars, formatMsToTimecode, timeMsToBeat } from "../../utils/music";
import { OverviewCanvas } from "./OverviewCanvas";
import { WaveformCanvas } from "./WaveformCanvas";

interface TrackPreviewProps {
  track: TrackDetail | null;
  waveform: WaveformHDData | null;
  waveformLoading: boolean;
  colorMode: WaveformColorMode;
  onToggleColorMode: (mode: WaveformColorMode) => void;
  isPlaying: boolean;
  playheadMs: number;
  cursorBeat: number | null;
  zoomFactor: number;
  viewStartMs: number;
  snapStep: number;
  selectedCueId: number | null;
  timecues: TimeCue[];
  suggestions: CueSuggestion[];
  onTogglePlay: () => void;
  onStop: () => void;
  onNudgeBeat: (deltaBeats: number) => void;
  onClickWaveformMs: (timeMs: number) => void;
  onSeekOverviewMs: (centerMs: number) => void;
  onSelectCue: (cue: TimeCue) => void;
  onWheelZoom: (multiplier: number, anchorMs?: number) => void;
  onResetZoom: () => void;
  onChangeSnapStep: (step: number) => void;
  onSaveGrid: (bpm: number, firstBeatMs: number) => void;
  onCreateCueAtCursor: () => void;
}

export function TrackPreview({
  track,
  waveform,
  waveformLoading,
  colorMode,
  onToggleColorMode,
  isPlaying,
  playheadMs,
  cursorBeat,
  zoomFactor,
  viewStartMs,
  snapStep,
  selectedCueId,
  timecues,
  suggestions,
  onTogglePlay,
  onStop,
  onNudgeBeat,
  onClickWaveformMs,
  onSeekOverviewMs,
  onSelectCue,
  onWheelZoom,
  onResetZoom,
  onChangeSnapStep,
  onSaveGrid,
  onCreateCueAtCursor,
}: TrackPreviewProps) {
  const [bpmInput, setBpmInput] = useState("120.00");
  const [firstBeatInput, setFirstBeatInput] = useState("0.0");
  const [hoverText, setHoverText] = useState("Clique na waveform para posicionar");

  useEffect(() => {
    if (track) {
      setBpmInput((track.bpm > 0 ? track.bpm : 120).toFixed(2));
      setFirstBeatInput((track.first_beat_ms || 0).toFixed(1));
    }
  }, [track?.id, track?.bpm, track?.first_beat_ms]);

  const durationMs = waveform?.duration_ms || track?.duration_ms || 180000;
  const effBpm = track && track.bpm > 0 ? track.bpm : 120;
  const firstBeatMs = track?.first_beat_ms || 0;
  const playheadBeat = timeMsToBeat(playheadMs, effBpm, firstBeatMs);

  const handleSaveGridClick = () => {
    const parsedBpm = parseFloat(bpmInput);
    const parsedFb = parseFloat(firstBeatInput);
    if (!Number.isFinite(parsedBpm) || parsedBpm <= 0) return;
    onSaveGrid(parsedBpm, Number.isFinite(parsedFb) ? parsedFb : 0);
  };

  return (
    <section className="track-preview-pane">
      {/* Cabeçalho da Faixa */}
      <div className="track-preview-bar">
        <div style={{ minWidth: 0, flex: 1 }}>
          <div className="track-meta-title">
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
              <span>{effBpm.toFixed(2)} BPM</span>
              {!track.file_exists && (
                <span style={{ color: "var(--status-warn)" }}>Áudio offline</span>
              )}
            </div>
          )}
        </div>

        {/* Alternador Colorida (RGB) vs Neutra (Mono) + Botão Novo TimeCue */}
        <div className="waveform-footer-group">
          <div className="view-switcher" title="Alternar aparência da waveform entre Colorida (3 bandas) e Neutra">
            <button
              type="button"
              className={`view-switch-btn ${colorMode === "rgb" ? "active" : ""}`}
              onClick={() => onToggleColorMode("rgb")}
            >
              <Palette size={12} strokeWidth={1.8} />
              <span>Colorida</span>
            </button>
            <button
              type="button"
              className={`view-switch-btn ${colorMode === "mono" ? "active" : ""}`}
              onClick={() => onToggleColorMode("mono")}
            >
              <Contrast size={12} strokeWidth={1.8} />
              <span>Neutra</span>
            </button>
          </div>

          <button
            type="button"
            className="btn-accent"
            disabled={!track}
            onClick={onCreateCueAtCursor}
            title="Criar novo TimeCue na posição atual do cursor"
          >
            <Plus size={13} strokeWidth={2} />
            <span>TimeCue</span>
          </button>
        </div>
      </div>

      {/* Corpo: Transporte à Esquerda + Overview & Waveform HD */}
      <div className="track-preview-body">
        <div className="transport-rail">
          <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 6, width: "100%" }}>
            <button
              type="button"
              className={`transport-play-btn ${isPlaying ? "playing" : ""}`}
              disabled={!track?.file_exists}
              onClick={onTogglePlay}
              title="Reproduzir / Pausar pré-escuta (Espaço)"
            >
              {isPlaying ? <Pause size={18} strokeWidth={2} /> : <Play size={18} strokeWidth={2} />}
            </button>

            <button
              type="button"
              style={{ width: "100%" }}
              disabled={!track?.file_exists}
              onClick={onStop}
              title="Parar e voltar ao início"
            >
              <Square size={12} strokeWidth={1.9} />
            </button>

            <div className="transport-mini-row">
              <button
                type="button"
                disabled={!track}
                onClick={() => onNudgeBeat(-1)}
                title="Recuar 1 batida (Seta Esquerda)"
              >
                <ChevronLeft size={13} strokeWidth={2} />
              </button>
              <button
                type="button"
                disabled={!track}
                onClick={() => onNudgeBeat(1)}
                title="Avançar 1 batida (Seta Direita)"
              >
                <ChevronRight size={13} strokeWidth={2} />
              </button>
            </div>
          </div>

          <div className="transport-mini-row">
            <button type="button" disabled={!track} onClick={() => onWheelZoom(0.7)} title="Zoom Out">
              <ZoomOut size={12} strokeWidth={1.8} />
            </button>
            <button type="button" disabled={!track} onClick={() => onWheelZoom(1.4)} title="Zoom In">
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
            viewStartMs={viewStartMs}
            zoomFactor={zoomFactor}
            playheadMs={playheadMs}
            timecues={timecues}
            onSeekViewMs={onSeekOverviewMs}
          />

          <WaveformCanvas
            waveform={waveform}
            waveformLoading={waveformLoading}
            colorMode={colorMode}
            durationMs={durationMs}
            bpm={effBpm}
            firstBeatMs={firstBeatMs}
            viewStartMs={viewStartMs}
            zoomFactor={zoomFactor}
            playheadMs={playheadMs}
            cursorBeat={cursorBeat}
            timecues={timecues}
            selectedCueId={selectedCueId}
            vdjPois={track?.vdj_pois ?? []}
            suggestions={suggestions}
            onClickTimeMs={onClickWaveformMs}
            onSelectCue={onSelectCue}
            onHoverInfo={setHoverText}
            onWheelZoom={(mult, anchor) => onWheelZoom(mult, anchor)}
          />

          {/* Barra Inferior da Waveform: Grid + Snap + Zoom */}
          <div className="waveform-footer">
            <div className="waveform-footer-group">
              <span>Snap</span>
              <select
                value={String(snapStep)}
                onChange={(e) => onChangeSnapStep(parseFloat(e.target.value))}
                style={{ padding: "2px 5px", fontSize: 11 }}
              >
                <option value="0.5">1/2 Beat</option>
                <option value="1">1 Beat</option>
                <option value="4">1 Bar</option>
              </select>

              <span style={{ marginLeft: 6 }}>BPM</span>
              <input
                type="number"
                step="0.01"
                className="grid-inline-input mono"
                value={bpmInput}
                disabled={!track}
                onChange={(e) => setBpmInput(e.target.value)}
              />

              <span>1ª Beat (ms)</span>
              <input
                type="number"
                step="0.5"
                className="grid-inline-input mono"
                value={firstBeatInput}
                disabled={!track}
                onChange={(e) => setFirstBeatInput(e.target.value)}
              />

              <button
                type="button"
                disabled={!track}
                onClick={() => {
                  setFirstBeatInput(playheadMs.toFixed(1));
                  onSaveGrid(parseFloat(bpmInput) || effBpm, playheadMs);
                }}
                title="Definir posição do playhead como Bar 1.1"
              >
                <Crosshair size={12} strokeWidth={1.8} />
                <span>Bar 1.1</span>
              </button>

              <button type="button" disabled={!track} onClick={handleSaveGridClick} title="Salvar grade">
                <Save size={12} strokeWidth={1.8} />
              </button>
            </div>

            <div className="waveform-footer-group mono" style={{ fontSize: 10.5 }}>
              <span>{hoverText}</span>
              <span>{zoomFactor.toFixed(1)}x</span>
              <button type="button" disabled={!track} onClick={onResetZoom} title="Resetar zoom (1:1)">
                <RotateCcw size={11} strokeWidth={1.8} />
              </button>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
