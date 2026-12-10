import { useEffect, useRef } from "react";
import type { TimeCue, WaveformColorMode, WaveformHDData } from "../../types/faria";
import { beatToTimeMs, rgbToHex, spectralBandsToCss } from "../../utils/music";

interface OverviewCanvasProps {
  waveform: WaveformHDData | null;
  colorMode: WaveformColorMode;
  durationMs: number;
  bpm: number;
  firstBeatMs: number;
  viewStartMs: number;
  zoomFactor: number;
  playheadMs: number;
  timecues: TimeCue[];
  onSeekViewMs: (centerMs: number) => void;
}

export function OverviewCanvas({
  waveform,
  colorMode,
  durationMs,
  bpm,
  firstBeatMs,
  viewStartMs,
  zoomFactor,
  playheadMs,
  timecues,
  onSeekViewMs,
}: OverviewCanvasProps) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const wrap = wrapRef.current;
    const canvas = canvasRef.current;
    if (!wrap || !canvas) return;

    const draw = () => {
      const rect = wrap.getBoundingClientRect();
      const width = Math.max(80, Math.floor(rect.width));
      const height = Math.max(24, Math.floor(rect.height));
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
      ctx.fillStyle = "#131418";
      ctx.fillRect(0, 0, width, height);

      const totalDur = Math.max(1000, durationMs);
      const midY = height / 2;

      if (waveform && waveform.bin_count > 0) {
        const { data, bin_count, channels } = waveform;
        for (let x = 0; x < width; x++) {
          const idx = Math.min(bin_count - 1, Math.floor((x / width) * bin_count));
          const off = idx * channels;
          const amp = data[off] / 255;
          const barH = Math.max(1, amp * (height * 0.82));
          ctx.fillStyle =
            colorMode === "rgb"
              ? spectralBandsToCss(data[off + 1], data[off + 2], data[off + 3], 0.85)
              : "#7a8294";
          ctx.fillRect(x, midY - barH / 2, 1, barH);
        }
      }

      // Marcadores de TimeCues no overview
      const effBpm = bpm > 0 ? bpm : 120;
      for (const cue of timecues) {
        const cueMs =
          cue.anchor_mode === "time"
            ? cue.time_ms
            : beatToTimeMs(cue.beat_pos, effBpm, firstBeatMs);
        const x = (cueMs / totalDur) * width;
        const color = cue.actions.stick?.color ?? cue.actions.beam?.color ?? [144, 12, 229];
        ctx.fillStyle = cue.enabled ? rgbToHex(color) : "#555966";
        ctx.fillRect(x - 1, 0, 2, height);
      }

      // Janela visível atual (viewport)
      const viewDur = totalDur / Math.max(1, zoomFactor);
      const vx = (viewStartMs / totalDur) * width;
      const vw = Math.max(6, (viewDur / totalDur) * width);
      ctx.fillStyle = "rgba(144, 12, 229, 0.14)";
      ctx.fillRect(vx, 0.5, vw, height - 1);
      ctx.strokeStyle = "rgba(165, 43, 245, 0.85)";
      ctx.lineWidth = 1;
      ctx.strokeRect(vx + 0.5, 0.5, Math.max(4, vw - 1), height - 1);

      // Playhead
      const px = (playheadMs / totalDur) * width;
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(px - 0.5, 0, 1.5, height);

      ctx.restore();
    };

    draw();
    const ro = new ResizeObserver(draw);
    ro.observe(wrap);
    return () => ro.disconnect();
  }, [waveform, colorMode, durationMs, bpm, firstBeatMs, viewStartMs, zoomFactor, playheadMs, timecues]);

  const handlePointer = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0) return;
    const rel = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    onSeekViewMs(rel * Math.max(1000, durationMs));
  };

  return (
    <div className="overview-strip" ref={wrapRef}>
      <canvas ref={canvasRef} onMouseDown={handlePointer} />
    </div>
  );
}
