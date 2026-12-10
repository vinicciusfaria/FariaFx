import { useEffect, useRef } from "react";
import type {
  CueSuggestion,
  TimeCue,
  VdjPoi,
  WaveformColorMode,
  WaveformHDData,
} from "../../types/faria";
import {
  beatToTimeMs,
  formatBeatToBars,
  rgbToHex,
  spectralBandsToCss,
  timeMsToBeat,
} from "../../utils/music";

interface WaveformCanvasProps {
  waveform: WaveformHDData | null;
  waveformLoading: boolean;
  colorMode: WaveformColorMode;
  durationMs: number;
  bpm: number;
  firstBeatMs: number;
  viewStartMs: number;
  zoomFactor: number;
  playheadMs: number;
  cursorBeat: number | null;
  timecues: TimeCue[];
  selectedCueId: number | null;
  vdjPois: VdjPoi[];
  suggestions: CueSuggestion[];
  onClickTimeMs: (timeMs: number) => void;
  onSelectCue: (cue: TimeCue) => void;
  onHoverInfo: (info: string) => void;
  onWheelZoom: (multiplier: number, anchorTimeMs: number) => void;
}

function cuePrimaryColor(cue: TimeCue): { stickHex: string; beamHex: string } {
  const sc = cue.actions.stick?.color ?? cue.actions.beam?.color ?? [144, 12, 229];
  const bc = cue.actions.beam?.color ?? sc;
  return { stickHex: rgbToHex(sc), beamHex: rgbToHex(bc) };
}

export function WaveformCanvas({
  waveform,
  waveformLoading,
  colorMode,
  durationMs,
  bpm,
  firstBeatMs,
  viewStartMs,
  zoomFactor,
  playheadMs,
  cursorBeat,
  timecues,
  selectedCueId,
  vdjPois,
  suggestions,
  onClickTimeMs,
  onSelectCue,
  onHoverInfo,
  onWheelZoom,
}: WaveformCanvasProps) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const wrap = wrapRef.current;
    const canvas = canvasRef.current;
    if (!wrap || !canvas) return;

    const draw = () => {
      const rect = wrap.getBoundingClientRect();
      const width = Math.max(100, Math.floor(rect.width));
      const height = Math.max(80, Math.floor(rect.height));
      const dpr = Math.min(2, window.devicePixelRatio || 1);

      if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
        canvas.width = Math.round(width * dpr);
        canvas.height = Math.round(height * dpr);
        canvas.style.width = `${width}px`;
        canvas.style.height = `${height}px`;
      }

      const ctx = canvas.getContext("2d");
      if (!ctx) return;

      ctx.save();
      ctx.scale(dpr, dpr);

      // Fundo neutro escuro de alta legibilidade
      ctx.fillStyle = "#101114";
      ctx.fillRect(0, 0, width, height);

      const midY = Math.round(height * 0.56);
      ctx.strokeStyle = "#1d2028";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, midY + 0.5);
      ctx.lineTo(width, midY + 0.5);
      ctx.stroke();

      const totalDur = Math.max(1000, durationMs);
      const viewDur = totalDur / Math.max(1, zoomFactor);
      const viewEndMs = viewStartMs + viewDur;

      // 1. Renderização HD da Waveform (Colorida RGB 3-bandas ou Neutra/Monocromática)
      if (waveform && waveform.bin_count > 0) {
        const { data, bin_count, channels } = waveform;
        const maxHalfH = height * 0.37;
        const msPerPixel = viewDur / width;

        for (let x = 0; x < width; x++) {
          const t0 = viewStartMs + x * msPerPixel;
          const t1 = t0 + msPerPixel;
          if (t1 < 0 || t0 > totalDur) continue;

          const i0 = Math.max(0, Math.min(bin_count - 1, Math.floor((t0 / totalDur) * bin_count)));
          const i1 = Math.max(i0 + 1, Math.min(bin_count, Math.ceil((t1 / totalDur) * bin_count)));

          // Agrega todos os bins dentro deste pixel (pico máximo + média das bandas)
          let maxPeak = 0;
          let sumLow = 0;
          let sumMid = 0;
          let sumHigh = 0;
          const count = i1 - i0;

          for (let i = i0; i < i1; i++) {
            const off = i * channels;
            const p = data[off];
            if (p > maxPeak) maxPeak = p;
            sumLow += data[off + 1];
            sumMid += data[off + 2];
            sumHigh += data[off + 3];
          }

          const amp = Math.pow(maxPeak / 255, 0.92);
          const halfH = Math.max(1, amp * maxHalfH);
          const avgLow = sumLow / count;
          const avgMid = sumMid / count;
          const avgHigh = sumHigh / count;

          if (colorMode === "rgb") {
            // Corpo espectral RGB 3-bandas (estilo Rekordbox)
            ctx.fillStyle = spectralBandsToCss(avgLow, avgMid, avgHigh, 0.92);
            ctx.fillRect(x, midY - halfH, 1, halfH * 2);

            // Núcleo mais luminoso representando densidade interna
            const coreH = Math.max(1, halfH * 0.42);
            ctx.fillStyle = "rgba(255, 255, 255, 0.14)";
            ctx.fillRect(x, midY - coreH, 1, coreH * 2);
          } else {
            // Modo Neutro / Monocromático (estilo Ableton Live 12)
            ctx.fillStyle = "#8a92a4";
            ctx.fillRect(x, midY - halfH, 1, halfH * 2);

            const rmsProxy = Math.min(1, ((avgLow + avgMid + avgHigh) / (3 * 255)) * 1.15);
            const coreH = Math.max(1, rmsProxy * halfH);
            ctx.fillStyle = "#d8dee9";
            ctx.fillRect(x, midY - coreH, 1, coreH * 2);
          }
        }
      } else {
        ctx.fillStyle = "#666c7a";
        ctx.font = "12px 'Segoe UI', sans-serif";
        ctx.textAlign = "center";
        ctx.fillText(
          waveformLoading
            ? "Analisando waveform HD em segundo plano..."
            : "Selecione uma faixa com áudio disponível para visualizar a waveform HD",
          width / 2,
          midY - 6,
        );
        ctx.textAlign = "left";
      }

      // 2. Grade Musical (Bars & Beats)
      const effBpm = bpm > 0 ? bpm : 120;
      const msPerBeat = 60000 / effBpm;
      const firstBeat = Math.floor((viewStartMs - firstBeatMs) / msPerBeat);
      const lastBeat = Math.ceil((viewEndMs - firstBeatMs) / msPerBeat);
      const visibleBeats = lastBeat - firstBeat;
      const drawSubBeats = visibleBeats <= 140;
      const barStep = visibleBeats > 320 ? 4 : 1;

      ctx.font = "600 10px Consolas, monospace";
      for (let b = firstBeat; b <= lastBeat; b++) {
        const isDownbeat = ((b % 4) + 4) % 4 === 0;
        if (!isDownbeat && !drawSubBeats) continue;

        const beatTime = firstBeatMs + b * msPerBeat;
        const x = Math.round(((beatTime - viewStartMs) / viewDur) * width) + 0.5;
        if (x < -10 || x > width + 10) continue;

        if (isDownbeat) {
          const barIdx = Math.floor(b / 4);
          if (Math.abs(barIdx) % barStep !== 0) continue;
          ctx.strokeStyle = b === 0 ? "rgba(144, 12, 229, 0.85)" : "rgba(255, 255, 255, 0.22)";
          ctx.lineWidth = b === 0 ? 1.5 : 1;
          ctx.beginPath();
          ctx.moveTo(x, 18);
          ctx.lineTo(x, height);
          ctx.stroke();

          ctx.fillStyle = b === 0 ? "#c886ff" : "#808796";
          ctx.fillText(formatBeatToBars(b), x + 3, 28);
        } else {
          ctx.strokeStyle = "rgba(255, 255, 255, 0.06)";
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(x, 30);
          ctx.lineTo(x, height);
          ctx.stroke();
        }
      }

      // 3. Guias discretos de HotCues/POIs do VirtualDJ (somente leitura)
      for (const poi of vdjPois) {
        const x = ((poi.pos_ms - viewStartMs) / viewDur) * width;
        if (x < -20 || x > width + 20) continue;
        ctx.fillStyle = "rgba(152, 158, 171, 0.65)";
        ctx.beginPath();
        ctx.moveTo(x, height - 10);
        ctx.lineTo(x - 4, height - 2);
        ctx.lineTo(x + 4, height - 2);
        ctx.closePath();
        ctx.fill();
      }

      // 4. Cursor Snapped do Editor
      if (cursorBeat !== null) {
        const targetMs = beatToTimeMs(cursorBeat, effBpm, firstBeatMs);
        const tx = Math.round(((targetMs - viewStartMs) / viewDur) * width) + 0.5;
        if (tx >= 0 && tx <= width) {
          ctx.strokeStyle = "rgba(200, 134, 255, 0.85)";
          ctx.setLineDash([4, 3]);
          ctx.lineWidth = 1.25;
          ctx.beginPath();
          ctx.moveTo(tx, 0);
          ctx.lineTo(tx, height);
          ctx.stroke();
          ctx.setLineDash([]);
        }
      }

      // 5. Sugestões Pendentes do ML (discretas na base)
      for (const sug of suggestions) {
        const sugMs = beatToTimeMs(sug.beat_pos, effBpm, firstBeatMs);
        const x = ((sugMs - viewStartMs) / viewDur) * width;
        if (x < -60 || x > width + 60) continue;
        ctx.strokeStyle = "rgba(144, 12, 229, 0.55)";
        ctx.setLineDash([3, 3]);
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, height);
        ctx.stroke();
        ctx.setLineDash([]);

        ctx.fillStyle = "rgba(25, 26, 30, 0.9)";
        ctx.fillRect(x, height - 19, 64, 16);
        ctx.strokeStyle = "rgba(144, 12, 229, 0.7)";
        ctx.strokeRect(x + 0.5, height - 18.5, 63, 15);
        ctx.fillStyle = "#d5a7ff";
        ctx.font = "600 9px Consolas, monospace";
        ctx.fillText(`ML ${formatBeatToBars(sug.beat_pos)}`, x + 5, height - 8);
      }

      // 6. Bandeiras de TimeCues
      for (const cue of timecues) {
        const cueMs =
          cue.anchor_mode === "time"
            ? cue.time_ms
            : beatToTimeMs(cue.beat_pos, effBpm, firstBeatMs);
        const x = ((cueMs - viewStartMs) / viewDur) * width;
        if (x < -80 || x > width + 80) continue;

        const isSelected = cue.id === selectedCueId;
        const { stickHex, beamHex } = cuePrimaryColor(cue);

        ctx.strokeStyle = isSelected ? "#ffffff" : cue.enabled ? stickHex : "#555966";
        ctx.lineWidth = isSelected ? 2 : 1.4;
        if (!cue.enabled) ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, height);
        ctx.stroke();
        ctx.setLineDash([]);

        const flagW = 66;
        const flagH = 18;
        ctx.fillStyle = isSelected ? "#900ce5" : "#1c1e24";
        ctx.fillRect(x, 2, flagW, flagH);
        ctx.strokeStyle = isSelected ? "#d8a8ff" : stickHex;
        ctx.lineWidth = 1;
        ctx.strokeRect(x + 0.5, 2.5, flagW - 1, flagH - 1);

        // Micro amostras Stick / Beam
        ctx.fillStyle = stickHex;
        ctx.fillRect(x + 2, 4, 4, 6);
        ctx.fillStyle = beamHex;
        ctx.fillRect(x + 2, 11, 4, 6);

        ctx.fillStyle = isSelected ? "#ffffff" : cue.enabled ? "#e8eaef" : "#777c8a";
        ctx.font = "600 9.5px Consolas, monospace";
        ctx.fillText(cue.bar_label, x + 9, 14);
      }

      // 7. Playhead
      const px = ((playheadMs - viewStartMs) / viewDur) * width;
      if (px >= 0 && px <= width) {
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.moveTo(px, 0);
        ctx.lineTo(px, height);
        ctx.stroke();

        ctx.fillStyle = "#900ce5";
        ctx.beginPath();
        ctx.moveTo(px - 5, 0);
        ctx.lineTo(px + 5, 0);
        ctx.lineTo(px, 7);
        ctx.closePath();
        ctx.fill();
      }

      ctx.restore();
    };

    draw();
    const ro = new ResizeObserver(draw);
    ro.observe(wrap);
    return () => ro.disconnect();
  }, [
    waveform,
    waveformLoading,
    colorMode,
    durationMs,
    bpm,
    firstBeatMs,
    viewStartMs,
    zoomFactor,
    playheadMs,
    cursorBeat,
    timecues,
    selectedCueId,
    vdjPois,
    suggestions,
  ]);

  const xToTimeMs = (clientX: number): number => {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0) return viewStartMs;
    const rel = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    const viewDur = Math.max(1000, durationMs) / Math.max(1, zoomFactor);
    return Math.max(0, Math.min(durationMs, viewStartMs + rel * viewDur));
  };

  const handleMouseDown = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect) return;
    const clickX = e.clientX - rect.left;
    const clickY = e.clientY - rect.top;
    const viewDur = Math.max(1000, durationMs) / Math.max(1, zoomFactor);
    const effBpm = bpm > 0 ? bpm : 120;

    // Permite clicar direto na bandeira do TimeCue no topo
    if (clickY <= 24) {
      for (const cue of timecues) {
        const cueMs =
          cue.anchor_mode === "time"
            ? cue.time_ms
            : beatToTimeMs(cue.beat_pos, effBpm, firstBeatMs);
        const flagX = ((cueMs - viewStartMs) / viewDur) * rect.width;
        if (clickX >= flagX - 4 && clickX <= flagX + 68) {
          onSelectCue(cue);
          return;
        }
      }
    }

    onClickTimeMs(xToTimeMs(e.clientX));
  };

  const handleMouseMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const tMs = xToTimeMs(e.clientX);
    const beat = timeMsToBeat(tMs, bpm > 0 ? bpm : 120, firstBeatMs);
    onHoverInfo(`Bar ${formatBeatToBars(beat)}`);
  };

  const handleWheel = (e: React.WheelEvent<HTMLCanvasElement>) => {
    e.preventDefault();
    const anchorMs = xToTimeMs(e.clientX);
    onWheelZoom(e.deltaY < 0 ? 1.35 : 0.74, anchorMs);
  };

  return (
    <div className="main-waveform-wrap" ref={wrapRef}>
      <canvas
        ref={canvasRef}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onWheel={handleWheel}
      />
    </div>
  );
}
