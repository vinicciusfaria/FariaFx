import { useEffect, useRef, useState } from "react";
import type {
  BeatGridMarker,
  TimeCue,
  TrackScene,
  WaveformColorMode,
  WaveformHDData,
} from "../../types/faria";
import { beatToTimeMs, rgbToHex, spectralBandsToCss } from "../../utils/music";

interface OverviewCanvasProps {
  waveform: WaveformHDData | null;
  colorMode: WaveformColorMode;
  durationMs: number;
  bpm: number;
  firstBeatMs: number;
  beatgrid?: BeatGridMarker[];
  viewStartMs: number;
  zoomFactor: number;
  playheadMs: number;
  timecues: TimeCue[];
  scenes?: TrackScene[];
  onPanViewStartMs: (startMs: number) => void;
  onDragStateChange?: (dragging: boolean) => void;
  onWheelZoom?: (multiplier: number, anchorMs?: number) => void;
}

export function OverviewCanvas({
  waveform,
  colorMode,
  durationMs,
  bpm,
  firstBeatMs,
  beatgrid,
  viewStartMs,
  zoomFactor,
  playheadMs,
  timecues,
  scenes = [],
  onPanViewStartMs,
  onDragStateChange,
  onWheelZoom,
}: OverviewCanvasProps) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const dragRef = useRef<{ pointerId: number; grabOffsetMs: number } | null>(null);
  const wheelZoomRef = useRef(onWheelZoom);
  wheelZoomRef.current = onWheelZoom;
  const durationRef = useRef(durationMs);
  durationRef.current = durationMs;

  const [isDragging, setIsDragging] = useState(false);
  const [isHoveringViewport, setIsHoveringViewport] = useState(false);

  const hasWaveform = Boolean(waveform && waveform.bin_count > 0);

  const getViewportMetrics = (width: number) => {
    const totalDur = Math.max(1000, durationMs);
    const viewDur = totalDur / Math.max(1, zoomFactor);
    const maxStartMs = Math.max(0, totalDur - viewDur);
    const clampedStart = Math.max(0, Math.min(maxStartMs, viewStartMs));
    const vw = Math.max(10, Math.min(width, (viewDur / totalDur) * width));
    const rawVx = (clampedStart / totalDur) * width;
    const vx = Math.max(0, Math.min(width - vw, rawVx));
    return { totalDur, viewDur, maxStartMs, clampedStart, vx, vw };
  };

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const handleWheel = (e: WheelEvent) => {
      if (!wheelZoomRef.current) return;
      e.preventDefault();
      const rect = canvas.getBoundingClientRect();
      if (rect.width <= 0) return;
      const rel = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      const anchorMs = rel * Math.max(1000, durationRef.current);
      const mult = e.deltaY < 0 ? 1.25 : 0.8;
      wheelZoomRef.current(mult, anchorMs);
    };
    canvas.addEventListener("wheel", handleWheel, { passive: false });
    return () => canvas.removeEventListener("wheel", handleWheel);
  }, []);

  useEffect(() => {
    return () => {
      if (dragRef.current) {
        dragRef.current = null;
        onDragStateChange?.(false);
      }
    };
  }, [onDragStateChange]);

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
      ctx.fillStyle = "#0e1016";
      ctx.fillRect(0, 0, width, height);

      const totalDur = Math.max(1000, durationMs);
      const midY = height / 2;

      // Linha de base discreta
      ctx.fillStyle = "#1a1d26";
      ctx.fillRect(0, Math.floor(midY), width, 1);

      if (waveform && waveform.bin_count > 0) {
        const { data, bin_count, channels } = waveform;
        for (let x = 0; x < width; x++) {
          const idx = Math.min(bin_count - 1, Math.floor((x / width) * bin_count));
          const off = idx * channels;
          const amp = data[off] / 255;
          const barH = Math.max(1, amp * (height * 0.82));
          ctx.fillStyle =
            colorMode === "rgb"
              ? spectralBandsToCss(data[off + 1], data[off + 2], data[off + 3], 0.88)
              : "#858ea4";
          ctx.fillRect(x, midY - barH / 2, 1, barH);
        }
      }

      // Marcadores de Cenas (duração) no overview
      const effBpm = bpm > 0 ? bpm : 120;
      for (const scene of scenes) {
        const sMs = beatToTimeMs(scene.start_beat, effBpm, firstBeatMs, beatgrid);
        const eMs = beatToTimeMs(scene.end_beat, effBpm, firstBeatMs, beatgrid);
        const sx = (sMs / totalDur) * width;
        const sw = Math.max(3, ((eMs - sMs) / totalDur) * width);
        ctx.fillStyle = scene.enabled ? "rgba(249, 115, 22, 0.24)" : "rgba(92, 100, 120, 0.16)";
        ctx.fillRect(sx, 0, sw, height);
        ctx.fillStyle = scene.enabled ? "#f97316" : "#5c6478";
        ctx.fillRect(sx, height - 2.5, sw, 2.5);
      }

      // Marcadores de TimeCues no overview
      for (const cue of timecues) {
        const cueMs =
          cue.anchor_mode === "time"
            ? cue.time_ms
            : beatToTimeMs(cue.beat_pos, effBpm, firstBeatMs, beatgrid);
        const x = (cueMs / totalDur) * width;
        const color = cue.actions.stick?.color ?? cue.actions.beam?.color ?? [144, 12, 229];
        ctx.fillStyle = cue.enabled ? rgbToHex(color) : "#5c6478";
        ctx.fillRect(x - 1, 0, 2, height);
      }

      // Janela visível (viewport) apenas quando há waveform carregada
      if (waveform && waveform.bin_count > 0) {
        const { vx, vw } = getViewportMetrics(width);
        ctx.fillStyle = isDragging
          ? "rgba(144, 12, 229, 0.26)"
          : isHoveringViewport
            ? "rgba(144, 12, 229, 0.18)"
            : "rgba(144, 12, 229, 0.12)";
        ctx.fillRect(vx, 0.5, vw, height - 1);
        ctx.strokeStyle = isDragging
          ? "rgba(216, 180, 254, 0.95)"
          : isHoveringViewport
            ? "rgba(192, 132, 252, 0.82)"
            : "rgba(166, 44, 247, 0.58)";
        ctx.lineWidth = isDragging ? 1.5 : 1;
        ctx.strokeRect(vx + 0.5, 0.5, Math.max(6, vw - 1), height - 1);
        ctx.fillStyle = isDragging ? "#c084fc" : isHoveringViewport ? "#a855f7" : "#900ce5";
        ctx.fillRect(vx, 0, vw, isDragging ? 2.5 : 2);

        // Playhead
        const px = Math.max(0, Math.min(width - 1.5, (playheadMs / totalDur) * width));
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(px - 0.5, 0, 1.5, height);
      }

      ctx.restore();
    };

    draw();
    const ro = new ResizeObserver(draw);
    ro.observe(wrap);
    return () => ro.disconnect();
  }, [
    waveform,
    colorMode,
    durationMs,
    bpm,
    firstBeatMs,
    beatgrid,
    viewStartMs,
    zoomFactor,
    playheadMs,
    timecues,
    scenes,
    isDragging,
    isHoveringViewport,
  ]);

  const handlePointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (e.button !== 0 || !hasWaveform) return;
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0) return;

    const { totalDur, viewDur, maxStartMs, clampedStart, vx, vw } = getViewportMetrics(rect.width);
    const localX = e.clientX - rect.left;
    const pointerMs = Math.max(0, Math.min(1, localX / rect.width)) * totalDur;
    const hitPad = vw < 24 ? 6 : 2;
    const insideViewport = localX >= vx - hitPad && localX <= vx + vw + hitPad;

    let grabOffsetMs: number;
    if (insideViewport) {
      grabOffsetMs = pointerMs - clampedStart;
    } else {
      const nextStart = Math.max(0, Math.min(maxStartMs, pointerMs - viewDur * 0.5));
      grabOffsetMs = viewDur * 0.5;
      onPanViewStartMs(nextStart);
    }

    dragRef.current = { pointerId: e.pointerId, grabOffsetMs };
    setIsDragging(true);
    setIsHoveringViewport(true);
    onDragStateChange?.(true);
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // Ambiente sem suporte a pointer capture
    }
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0 || !hasWaveform) return;

    const { totalDur, maxStartMs, vx, vw } = getViewportMetrics(rect.width);
    const localX = e.clientX - rect.left;

    if (dragRef.current && dragRef.current.pointerId === e.pointerId) {
      const pointerMs = Math.max(0, Math.min(1, localX / rect.width)) * totalDur;
      const nextStart = Math.max(0, Math.min(maxStartMs, pointerMs - dragRef.current.grabOffsetMs));
      onPanViewStartMs(nextStart);
      return;
    }

    const hitPad = vw < 24 ? 6 : 2;
    const inside = maxStartMs > 0 && localX >= vx - hitPad && localX <= vx + vw + hitPad;
    if (inside !== isHoveringViewport) {
      setIsHoveringViewport(inside);
    }
  };

  const finishDrag = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!dragRef.current || dragRef.current.pointerId !== e.pointerId) return;
    try {
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
    } catch {
      // Ignora caso já liberado
    }
    dragRef.current = null;
    setIsDragging(false);
    onDragStateChange?.(false);
  };

  const handlePointerLeave = () => {
    if (!dragRef.current) {
      setIsHoveringViewport(false);
    }
  };

  const cursor = isDragging
    ? "grabbing"
    : isHoveringViewport
      ? "grab"
      : hasWaveform
        ? "pointer"
        : "default";

  return (
    <div className="overview-strip" ref={wrapRef}>
      <canvas
        ref={canvasRef}
        style={{ cursor, touchAction: "none" }}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={finishDrag}
        onPointerCancel={finishDrag}
        onPointerLeave={handlePointerLeave}
      />
    </div>
  );
}
