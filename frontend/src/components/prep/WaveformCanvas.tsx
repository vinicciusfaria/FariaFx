import { useEffect, useRef, useState } from "react";
import {
  SEGMENT_LABELS_PT,
  type AutomationLaneKey,
  type BeatGridMarker,
  type BrightnessAutomationLanes,
  type BrightnessAutomationPoint,
  type CueSuggestion,
  type StructureSegment,
  type TimeCue,
  type TrackScene,
  type VdjPoi,
  type WaveformColorMode,
  type WaveformHDData,
} from "../../types/faria";
import {
  EMPTY_AUTOMATION_LANES,
  beatToTimeMs,
  evaluateBrightnessAutomation,
  evaluateEffectiveDeviceBrightnessPct,
  formatBeatToBars,
  formatMsToTimecode,
  formatSceneStepBars,
  normalizeAutomationPoints,
  rgbToHex,
  snapBeat,
  spectralBandsToCss,
  timeMsToBeat,
} from "../../utils/music";

const AUTO_PAD_TOP = 10;
const AUTO_PAD_BOTTOM = 10;

const AUTO_LANE_STYLES: Record<
  AutomationLaneKey,
  {
    label: string;
    stroke: string;
    softStroke: string;
    fill: string;
    hint: string;
  }
> = {
  global: {
    label: "GLOBAL",
    stroke: "#fb7185",
    softStroke: "rgba(251, 113, 133, 0.40)",
    fill: "rgba(251, 113, 133, 0.11)",
    hint: "rgba(253, 164, 175, 0.80)",
  },
  stick: {
    label: "STICK",
    stroke: "#c084fc",
    softStroke: "rgba(192, 132, 252, 0.42)",
    fill: "rgba(192, 132, 252, 0.11)",
    hint: "rgba(216, 180, 254, 0.82)",
  },
  beam: {
    label: "BEAM",
    stroke: "#38bdf8",
    softStroke: "rgba(56, 189, 248, 0.42)",
    fill: "rgba(56, 189, 248, 0.11)",
    hint: "rgba(125, 211, 252, 0.82)",
  },
};

function valueToAutoY(val: number, autoTop: number, autoBottom: number): number {
  const clamped = Math.max(0, Math.min(100, val));
  return autoBottom - (clamped / 100) * Math.max(1, autoBottom - autoTop);
}

function yToAutoValue(y: number, autoTop: number, autoBottom: number, fine: boolean): number {
  const span = Math.max(1, autoBottom - autoTop);
  const rel = Math.max(0, Math.min(1, (autoBottom - y) / span));
  const pct = rel * 100;
  return fine ? Math.round(pct * 2) / 2 : Math.round(pct);
}

interface WaveformCanvasProps {
  waveform: WaveformHDData | null;
  waveformLoading: boolean;
  hasTrack: boolean;
  fileExists: boolean;
  colorMode: WaveformColorMode;
  showStructureStrip: boolean;
  structureSegments: StructureSegment[];
  durationMs: number;
  bpm: number;
  firstBeatMs: number;
  beatgrid?: BeatGridMarker[];
  viewStartMs: number;
  zoomFactor: number;
  snapStep: number;
  playheadMs: number;
  cursorBeat: number | null;
  timecues: TimeCue[];
  scenes: TrackScene[];
  selectedCueId: number | null;
  selectedCueIds?: number[];
  selectedSceneId: number | null;
  selectedSuggestionId: number | null;
  vdjPois: VdjPoi[];
  suggestions: CueSuggestion[];
  automationLanes?: BrightnessAutomationLanes;
  activeAutoLane?: AutomationLaneKey;
  automationMode?: boolean;
  selectedAutoPointIdx?: number | null;
  onSelectAutoPoint?: (idx: number | null) => void;
  onPreviewAutomationPoints?: (points: BrightnessAutomationPoint[]) => void;
  onCommitAutomationPoints?: (points: BrightnessAutomationPoint[]) => void;
  onClickTimeMs: (timeMs: number) => void;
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
  onHoverInfo: (info: string) => void;
  onWheelZoom: (multiplier: number, anchorTimeMs: number) => void;
}

const RULER_H = 22;
const STRUCT_H = 18;

function actionsPrimaryColors(actions: TimeCue["actions"]): { stickHex: string; beamHex: string } {
  const sc = actions.stick?.color ?? actions.beam?.color ?? [144, 12, 229];
  const bc = actions.beam?.color ?? sc;
  return { stickHex: rgbToHex(sc), beamHex: rgbToHex(bc) };
}

function chooseBarStep(pxPerBar: number): number {
  const steps = [1, 2, 4, 8, 16, 32, 64];
  for (const step of steps) {
    if (pxPerBar * step >= 46) return step;
  }
  return 64;
}

function segmentPalette(label: string): { fill: string; topBorder: string; text: string } {
  switch (label) {
    case "core":
      return {
        fill: "rgba(144, 12, 229, 0.20)",
        topBorder: "#900ce5",
        text: "#e5c8ff",
      };
    case "buildup":
      return {
        fill: "rgba(116, 134, 174, 0.16)",
        topBorder: "#7a8db8",
        text: "#cfd8ee",
      };
    case "breakdown":
      return {
        fill: "rgba(32, 37, 50, 0.85)",
        topBorder: "#4e5872",
        text: "#a5afc7",
      };
    case "cooldown":
    case "bridge":
      return {
        fill: "rgba(42, 46, 60, 0.72)",
        topBorder: "#5b647d",
        text: "#b4bdd4",
      };
    default:
      return {
        fill: "rgba(25, 28, 37, 0.90)",
        topBorder: "#394052",
        text: "#8b93a8",
      };
  }
}

export function WaveformCanvas({
  waveform,
  waveformLoading,
  hasTrack,
  fileExists,
  colorMode,
  showStructureStrip,
  structureSegments,
  durationMs,
  bpm,
  firstBeatMs,
  beatgrid,
  viewStartMs,
  zoomFactor,
  snapStep,
  playheadMs,
  cursorBeat,
  timecues,
  scenes,
  selectedCueId,
  selectedCueIds,
  selectedSceneId,
  selectedSuggestionId,
  vdjPois,
  suggestions,
  automationLanes = EMPTY_AUTOMATION_LANES,
  activeAutoLane = "global",
  automationMode = false,
  selectedAutoPointIdx = null,
  onSelectAutoPoint,
  onPreviewAutomationPoints,
  onCommitAutomationPoints,
  onClickTimeMs,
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
  onHoverInfo,
  onWheelZoom,
}: WaveformCanvasProps) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const cueRectsRef = useRef<
    {
      cue: TimeCue;
      xLine: number;
      xFlag: number;
      yFlag: number;
      wFlag: number;
      hFlag: number;
      isSelected: boolean;
    }[]
  >([]);
  const sugRectsRef = useRef<{ sug: CueSuggestion; x: number; y: number; w: number; h: number }[]>([]);
  const sceneRectsRef = useRef<
    { scene: TrackScene; xStart: number; xEnd: number; y: number; h: number; isSelected: boolean }[]
  >([]);
  const autoGeomRef = useRef<{
    autoTop: number;
    autoBottom: number;
    width: number;
    points: { idx: number; x: number; y: number; point: BrightnessAutomationPoint }[];
    segments: {
      segIdx: number;
      x0: number;
      y0: number;
      x1: number;
      y1: number;
      p0: BrightnessAutomationPoint;
      p1: BrightnessAutomationPoint;
    }[];
  }>({
    autoTop: 32,
    autoBottom: 180,
    width: 100,
    points: [],
    segments: [],
  });
  const [hoveredAuto, setHoveredAuto] = useState<
    | { kind: "point"; idx: number }
    | { kind: "segment"; segIdx: number; alt: boolean }
    | { kind: "ext-left" | "ext-right" }
    | null
  >(null);
  const dragCleanupRef = useRef<(() => void) | null>(null);
  const isDraggingRef = useRef(false);
  const [marqueeBox, setMarqueeBox] = useState<{
    left: number;
    top: number;
    width: number;
    height: number;
  } | null>(null);

  const brightnessAutomation = automationLanes[activeAutoLane] ?? [];
  const laneStyle = AUTO_LANE_STYLES[activeAutoLane] ?? AUTO_LANE_STYLES.global;

  useEffect(() => {
    return () => {
      dragCleanupRef.current?.();
    };
  }, []);

  useEffect(() => {
    if (!automationMode) {
      setHoveredAuto(null);
    }
  }, [automationMode, activeAutoLane]);

  const hasStrip = showStructureStrip && structureSegments.length > 0;
  const headerH = hasStrip ? RULER_H + STRUCT_H : RULER_H;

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

      // Fundo obsidian-slate da waveform
      ctx.fillStyle = "#0b0c10";
      ctx.fillRect(0, 0, width, height);

      // Régua de compassos
      ctx.fillStyle = "#12141b";
      ctx.fillRect(0, 0, width, RULER_H);
      ctx.strokeStyle = "#242834";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, RULER_H + 0.5);
      ctx.lineTo(width, RULER_H + 0.5);
      ctx.stroke();

      const totalDur = Math.max(1000, durationMs);
      const viewDur = totalDur / Math.max(1, zoomFactor);
      const viewEndMs = viewStartMs + viewDur;

      // Faixa discreta de Estrutura Musical DSP (logo abaixo da régua)
      if (hasStrip) {
        ctx.fillStyle = "#101218";
        ctx.fillRect(0, RULER_H + 1, width, STRUCT_H - 1);

        ctx.font = '600 9.5px "JetBrains Mono", Consolas, monospace';
        for (const seg of structureSegments) {
          const x0 = Math.max(0, ((seg.start_ms - viewStartMs) / viewDur) * width);
          const x1 = Math.min(width, ((seg.end_ms - viewStartMs) / viewDur) * width);
          const segW = x1 - x0;
          if (segW <= 1) continue;

          const pal = segmentPalette(seg.label);
          ctx.fillStyle = pal.fill;
          ctx.fillRect(x0, RULER_H + 1, segW, STRUCT_H - 1);

          // Destaque superior sutil de 1.5px
          ctx.fillStyle = pal.topBorder;
          ctx.fillRect(x0, RULER_H + 1, segW, seg.label === "core" ? 1.5 : 1);

          // Divisória vertical sutil entre seções
          ctx.strokeStyle = "rgba(255, 255, 255, 0.08)";
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(Math.round(x0) + 0.5, RULER_H + 1);
          ctx.lineTo(Math.round(x0) + 0.5, RULER_H + STRUCT_H);
          ctx.stroke();

          const labelTxt = SEGMENT_LABELS_PT[seg.label] ?? seg.label.toUpperCase();
          const fullTxt = seg.is_ambiguous ? `${labelTxt}?` : labelTxt;
          const tw = ctx.measureText(fullTxt).width;
          if (segW >= tw + 10) {
            ctx.fillStyle = pal.text;
            ctx.fillText(fullTxt, x0 + 5, RULER_H + 13);
          }
        }

        ctx.strokeStyle = "#222633";
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(0, headerH + 0.5);
        ctx.lineTo(width, headerH + 0.5);
        ctx.stroke();
      }

      const bodyH = Math.max(40, height - headerH);
      const midY = Math.round(headerH + bodyH * 0.50);

      // Linha central sutil
      ctx.strokeStyle = "#1b1f29";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, midY + 0.5);
      ctx.lineTo(width, midY + 0.5);
      ctx.stroke();

      // 1. Grade Musical (Bars & Beats) — compatível com BPM fixo e BPM dinâmico por trechos
      const effBpm = bpm > 0 ? bpm : 120;
      const startVisBeat = Math.floor(timeMsToBeat(viewStartMs, effBpm, firstBeatMs, beatgrid)) - 1;
      const endVisBeat = Math.ceil(timeMsToBeat(viewEndMs, effBpm, firstBeatMs, beatgrid)) + 1;
      const beatSpan = Math.max(1, endVisBeat - startVisBeat);
      const beatStepIter = beatSpan > 600 ? 4 : 1;
      const alignStart =
        beatStepIter === 4 ? Math.floor(startVisBeat / 4) * 4 : startVisBeat;

      ctx.font = '600 10px "JetBrains Mono", Consolas, monospace';
      let lastLabelRight = -100;

      for (let b = alignStart; b <= endVisBeat; b += beatStepIter) {
        const isDownbeat = ((b % 4) + 4) % 4 === 0;
        const beatTime = beatToTimeMs(b, effBpm, firstBeatMs, beatgrid);
        const nextBeatTime = beatToTimeMs(b + 1, effBpm, firstBeatMs, beatgrid);
        const localPxPerBeat = (Math.max(40, nextBeatTime - beatTime) / viewDur) * width;
        const drawSubBeats = localPxPerBeat >= 12;
        if (!isDownbeat && !drawSubBeats) continue;

        const barStep = chooseBarStep(localPxPerBeat * 4);
        const x = Math.round(((beatTime - viewStartMs) / viewDur) * width) + 0.5;
        if (x < -10 || x > width + 10) continue;

        if (isDownbeat) {
          const barIdx = Math.floor(b / 4);
          const showLabel = Math.abs(barIdx) % barStep === 0;

          ctx.strokeStyle =
            b === 0
              ? "rgba(166, 44, 247, 0.85)"
              : showLabel
                ? "rgba(255, 255, 255, 0.14)"
                : "rgba(255, 255, 255, 0.06)";
          ctx.lineWidth = b === 0 ? 1.5 : 1;
          ctx.beginPath();
          ctx.moveTo(x, showLabel ? 0 : headerH);
          ctx.lineTo(x, height);
          ctx.stroke();

          if (showLabel && x + 4 > lastLabelRight) {
            const txt = formatBeatToBars(b);
            const tw = ctx.measureText(txt).width;
            if (x + 4 + tw <= width - 4) {
              ctx.fillStyle = b === 0 ? "#d39eff" : "#8b93a8";
              ctx.fillText(txt, x + 4, 14);
              lastLabelRight = x + 4 + tw + 10;
            }
          }
        } else {
          ctx.strokeStyle = "rgba(255, 255, 255, 0.045)";
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(x, headerH + 1);
          ctx.lineTo(x, height);
          ctx.stroke();
        }
      }

      // Marcadores visuais de mudança de BPM dinâmico (a partir da 2ª zona)
      if (beatgrid && beatgrid.length > 1) {
        ctx.font = '700 9.5px "JetBrains Mono", Consolas, monospace';
        for (let mIdx = 1; mIdx < beatgrid.length; mIdx++) {
          const marker = beatgrid[mIdx];
          const mx = ((marker.time_ms - viewStartMs) / viewDur) * width;
          if (mx < -60 || mx > width + 60) continue;
          const xLine = Math.round(mx) + 0.5;
          ctx.strokeStyle = "rgba(166, 44, 247, 0.72)";
          ctx.setLineDash([2, 2]);
          ctx.lineWidth = 1.2;
          ctx.beginPath();
          ctx.moveTo(xLine, RULER_H);
          ctx.lineTo(xLine, height);
          ctx.stroke();
          ctx.setLineDash([]);

          const bpmBadge = `${marker.bpm.toFixed(1)} BPM`;
          const bw = ctx.measureText(bpmBadge).width + 8;
          ctx.fillStyle = "rgba(25, 16, 40, 0.92)";
          ctx.fillRect(xLine + 2, headerH + 2, bw, 15);
          ctx.strokeStyle = "#900ce5";
          ctx.lineWidth = 1;
          ctx.strokeRect(xLine + 2.5, headerH + 2.5, bw - 1, 14);
          ctx.fillStyle = "#e5c8ff";
          ctx.fillText(bpmBadge, xLine + 6, headerH + 12.5);
        }
      }

      // 2. Renderização HD da Waveform (Colorida RGB 3-bandas ou Neutra/Monocromática)
      if (waveform && waveform.bin_count > 0) {
        const { data, bin_count, channels } = waveform;
        const maxHalfH = bodyH * 0.42;
        const msPerPixel = viewDur / width;

        for (let x = 0; x < width; x++) {
          const t0 = viewStartMs + x * msPerPixel;
          const t1 = t0 + msPerPixel;
          if (t1 < 0 || t0 > totalDur) continue;

          const i0 = Math.max(0, Math.min(bin_count - 1, Math.floor((t0 / totalDur) * bin_count)));
          const i1 = Math.max(i0 + 1, Math.min(bin_count, Math.ceil((t1 / totalDur) * bin_count)));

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
            ctx.fillStyle = spectralBandsToCss(avgLow, avgMid, avgHigh, 0.94);
            ctx.fillRect(x, midY - halfH, 1, halfH * 2);

            const coreH = Math.max(1, halfH * 0.4);
            ctx.fillStyle = "rgba(255, 255, 255, 0.14)";
            ctx.fillRect(x, midY - coreH, 1, coreH * 2);
          } else {
            ctx.fillStyle = "#7e879c";
            ctx.fillRect(x, midY - halfH, 1, halfH * 2);

            const rmsProxy = Math.min(1, ((avgLow + avgMid + avgHigh) / (3 * 255)) * 1.15);
            const coreH = Math.max(1, rmsProxy * halfH);
            ctx.fillStyle = "#d9dfec";
            ctx.fillRect(x, midY - coreH, 1, coreH * 2);
          }
        }
      } else {
        ctx.fillStyle = "#8b93a8";
        ctx.font = '500 12.5px "Barlow", "Segoe UI", sans-serif';
        ctx.textAlign = "center";
        ctx.fillText(
          waveformLoading
            ? "Analisando waveform HD em segundo plano..."
            : hasTrack && !fileExists
              ? "Áudio offline — conecte a unidade da faixa ou clique em Localizar para ver a waveform HD"
              : "Selecione uma faixa na biblioteca para visualizar a waveform HD",
          width / 2,
          midY + 4,
        );
        ctx.textAlign = "left";
      }

      // 3. Guias discretos de HotCues/POIs do VirtualDJ (somente leitura)
      for (const poi of vdjPois) {
        const x = ((poi.pos_ms - viewStartMs) / viewDur) * width;
        if (x < -20 || x > width + 20) continue;
        ctx.fillStyle = "rgba(178, 184, 201, 0.72)";
        ctx.beginPath();
        ctx.moveTo(x, height - 10);
        ctx.lineTo(x - 4, height - 2);
        ctx.lineTo(x + 4, height - 2);
        ctx.closePath();
        ctx.fill();
      }

      // 4. Cursor Snapped do Editor
      if (cursorBeat !== null) {
        const targetMs = beatToTimeMs(cursorBeat, effBpm, firstBeatMs, beatgrid);
        const tx = Math.round(((targetMs - viewStartMs) / viewDur) * width) + 0.5;
        if (tx >= 0 && tx <= width) {
          ctx.strokeStyle = "rgba(211, 158, 255, 0.85)";
          ctx.setLineDash([4, 3]);
          ctx.lineWidth = 1.25;
          ctx.beginPath();
          ctx.moveTo(tx, headerH);
          ctx.lineTo(tx, height);
          ctx.stroke();
          ctx.setLineDash([]);
        }
      }

      // 4b. Cenas com duração (ex.: Fogueira por Beat na Stick)
      const sceneBarY = headerH + 3;
      const sceneBarH = 18;
      const nextSceneRects: {
        scene: TrackScene;
        xStart: number;
        xEnd: number;
        y: number;
        h: number;
        isSelected: boolean;
      }[] = [];

      for (const scene of scenes) {
        const sMs = beatToTimeMs(scene.start_beat, effBpm, firstBeatMs, beatgrid);
        const eMs = beatToTimeMs(scene.end_beat, effBpm, firstBeatMs, beatgrid);
        const xStart = ((sMs - viewStartMs) / viewDur) * width;
        const xEnd = ((eMs - viewStartMs) / viewDur) * width;
        if (xEnd < -30 || xStart > width + 30) continue;

        const isSel = scene.id === selectedSceneId;
        const spanW = Math.max(12, xEnd - xStart);
        const drawX = Math.max(0, xStart);
        const drawRight = Math.min(width, xStart + spanW);
        const drawW = Math.max(0, drawRight - drawX);

        nextSceneRects.push({
          scene,
          xStart,
          xEnd: xStart + spanW,
          y: sceneBarY,
          h: sceneBarH,
          isSelected: isSel,
        });

        // Sombra translúcida ao longo do corpo da waveform indicando o trecho da Cena
        if (drawW > 0) {
          ctx.fillStyle = isSel
            ? "rgba(249, 115, 22, 0.14)"
            : scene.enabled
              ? "rgba(249, 115, 22, 0.08)"
              : "rgba(104, 112, 133, 0.07)";
          ctx.fillRect(drawX, headerH, drawW, height - headerH);
        }

        // Linhas verticais de início e fim da Cena
        ctx.strokeStyle = isSel ? "#ffffff" : scene.enabled ? "#f97316" : "#5c6478";
        ctx.lineWidth = isSel ? 1.8 : 1.25;
        if (!scene.enabled) ctx.setLineDash([3, 3]);
        for (const edgeX of [xStart, xEnd]) {
          if (edgeX >= 0 && edgeX <= width) {
            ctx.beginPath();
            ctx.moveTo(Math.round(edgeX) + 0.5, headerH);
            ctx.lineTo(Math.round(edgeX) + 0.5, height);
            ctx.stroke();
          }
        }
        ctx.setLineDash([]);

        // Barra superior da Cena com marcações de pulso por beat e alças nas extremidades
        ctx.fillStyle = isSel
          ? "rgba(234, 88, 12, 0.92)"
          : scene.enabled
            ? "rgba(32, 24, 19, 0.92)"
            : "rgba(22, 24, 31, 0.88)";
        ctx.fillRect(xStart, sceneBarY, spanW, sceneBarH);

        ctx.strokeStyle = isSel ? "#ffffff" : scene.enabled ? "#fb923c" : "#5c6478";
        ctx.lineWidth = 1;
        ctx.strokeRect(xStart + 0.5, sceneBarY + 0.5, Math.max(4, spanW - 1), sceneBarH - 1);

        // Pontos de disparo dentro da Cena (inclusive o 1º disparo exato no início) conforme cadência em Bars
        if (scene.enabled) {
          const step = Math.max(0.25, scene.step_beats || 4);
          ctx.fillStyle = isSel ? "#fff7ed" : "#fdba74";
          for (let b = scene.start_beat; b < scene.end_beat - 1e-6; b += step) {
            const bMs = beatToTimeMs(b, effBpm, firstBeatMs, beatgrid);
            const bx = ((bMs - viewStartMs) / viewDur) * width;
            if (bx >= xStart - 1 && bx <= xEnd + 1 && bx >= 0 && bx <= width) {
              const tickX = Math.max(Math.round(xStart) + 1, Math.min(Math.round(xEnd) - 3, Math.round(bx) - 1));
              ctx.fillRect(tickX, sceneBarY + sceneBarH - 4, 2, 3);
            }
          }
        }

        // Alças esquerda/direita de arraste
        ctx.fillStyle = isSel ? "#ffffff" : scene.enabled ? "#fb923c" : "#78829c";
        ctx.fillRect(xStart, sceneBarY, 4, sceneBarH);
        ctx.fillRect(xStart + spanW - 4, sceneBarY, 4, sceneBarH);

        const stepLabel = formatSceneStepBars(scene.step_beats);
        const sceneTitle = `${scene.label || "Cena"} · ${scene.start_bar_label} - ${scene.end_bar_label} (${stepLabel})`;
        ctx.font = '600 9.5px "JetBrains Mono", Consolas, monospace';
        const labelPadX = 8;
        if (spanW >= 34) {
          ctx.save();
          ctx.beginPath();
          ctx.rect(xStart + 5, sceneBarY, Math.max(0, spanW - 10), sceneBarH);
          ctx.clip();
          ctx.fillStyle = isSel ? "#ffffff" : scene.enabled ? "#fed7aa" : "#8b93a8";
          ctx.fillText(sceneTitle, xStart + labelPadX, sceneBarY + 12);
          ctx.restore();
        }
      }
      sceneRectsRef.current = nextSceneRects;

      // 5. Sugestões Pendentes DSP (clicáveis, refletindo cores Stick/Beam e sem sobreposição)
      let lastSugBottomRight = -1000;
      const sugRects: { sug: CueSuggestion; x: number; y: number; w: number; h: number }[] = [];
      for (const sug of suggestions) {
        const sugMs = beatToTimeMs(sug.beat_pos, effBpm, firstBeatMs, beatgrid);
        const x = ((sugMs - viewStartMs) / viewDur) * width;
        if (x < -80 || x > width + 80) continue;

        const isSel = sug.id === selectedSuggestionId;
        const { stickHex, beamHex } = actionsPrimaryColors(sug.actions);

        const flagW = 74;
        const flagH = 18;
        const overlapBottom = x < lastSugBottomRight + 2;
        const flagY = overlapBottom ? height - flagH * 2 - 5 : height - flagH - 2;
        if (!overlapBottom) {
          lastSugBottomRight = x + flagW;
        }
        sugRects.push({ sug, x, y: flagY, w: flagW, h: flagH });

        ctx.strokeStyle = isSel ? "#ffffff" : "rgba(166, 44, 247, 0.65)";
        ctx.setLineDash([3, 3]);
        ctx.lineWidth = isSel ? 1.8 : 1.1;
        ctx.beginPath();
        ctx.moveTo(x, headerH);
        ctx.lineTo(x, height);
        ctx.stroke();
        ctx.setLineDash([]);

        ctx.fillStyle = isSel ? "#900ce5" : "rgba(22, 24, 31, 0.94)";
        ctx.fillRect(x, flagY, flagW, flagH);
        ctx.strokeStyle = isSel ? "#e5c8ff" : stickHex;
        ctx.lineWidth = 1;
        ctx.strokeRect(x + 0.5, flagY + 0.5, flagW - 1, flagH - 1);

        // Amostras Stick / Beam da sugestão
        ctx.fillStyle = stickHex;
        ctx.fillRect(x + 3, flagY + 2, 4, 6);
        ctx.fillStyle = beamHex;
        ctx.fillRect(x + 3, flagY + 10, 4, 6);

        ctx.fillStyle = isSel ? "#ffffff" : "#d39eff";
        ctx.font = '600 9.5px "JetBrains Mono", Consolas, monospace';
        ctx.fillText(`SUG ${formatBeatToBars(sug.beat_pos)}`, x + 10, flagY + 12);
      }
      sugRectsRef.current = sugRects;

      // 6. Bandeiras de TimeCues oficiais (ancoradas na régua superior; selecionados por cima)
      const selectedCueSet = new Set(
        selectedCueIds && selectedCueIds.length > 0
          ? selectedCueIds
          : selectedCueId !== null
            ? [selectedCueId]
            : [],
      );
      const orderedCues = [
        ...timecues.filter((c) => !selectedCueSet.has(c.id)),
        ...timecues.filter((c) => selectedCueSet.has(c.id)),
      ];
      const nextCueRects: typeof cueRectsRef.current = [];
      for (const cue of orderedCues) {
        const cueMs =
          cue.anchor_mode === "time"
            ? cue.time_ms
            : beatToTimeMs(cue.beat_pos, effBpm, firstBeatMs, beatgrid);
        const x = ((cueMs - viewStartMs) / viewDur) * width;
        if (x < -80 || x > width + 80) continue;

        const isSelected = selectedCueSet.has(cue.id);
        const { stickHex, beamHex } = actionsPrimaryColors(cue.actions);

        ctx.strokeStyle = isSelected ? "#ffffff" : cue.enabled ? stickHex : "#5c6478";
        ctx.lineWidth = isSelected ? 2 : 1.4;
        if (!cue.enabled) ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, height);
        ctx.stroke();
        ctx.setLineDash([]);

        const flagW = 64;
        const flagH = 18;
        nextCueRects.push({
          cue,
          xLine: x,
          xFlag: x,
          yFlag: 2,
          wFlag: flagW,
          hFlag: flagH,
          isSelected,
        });

        ctx.fillStyle = isSelected ? "#900ce5" : "#1c1f28";
        ctx.fillRect(x, 2, flagW, flagH);
        ctx.strokeStyle = isSelected ? "#d39eff" : stickHex;
        ctx.lineWidth = 1;
        ctx.strokeRect(x + 0.5, 2.5, flagW - 1, flagH - 1);

        ctx.fillStyle = stickHex;
        ctx.fillRect(x + 3, 4, 4, 6);
        ctx.fillStyle = beamHex;
        ctx.fillRect(x + 3, 12, 4, 6);

        ctx.fillStyle = isSelected ? "#ffffff" : cue.enabled ? "#f1f3f8" : "#8b93a8";
        ctx.font = '600 9.5px "JetBrains Mono", Consolas, monospace';
        ctx.fillText(cue.bar_label, x + 10, 14);
      }
      cueRectsRef.current = nextCueRects;

      // 6b. Automação de Brilho em 3 camadas (Global, Stick, Beam) estilo Ableton Live
      const autoTop = headerH + AUTO_PAD_TOP;
      const autoBottom = Math.max(autoTop + 26, height - AUTO_PAD_BOTTOM);
      const mapLaneToScreenPts = (pts: BrightnessAutomationPoint[]) =>
        pts.map((pt, idx) => {
          const ptMs = beatToTimeMs(pt.beat_pos, effBpm, firstBeatMs, beatgrid);
          const pxAuto = ((ptMs - viewStartMs) / viewDur) * width;
          const pyAuto = valueToAutoY(pt.value, autoTop, autoBottom);
          return { idx, x: pxAuto, y: pyAuto, point: pt };
        });

      const autoScreenPts = mapLaneToScreenPts(brightnessAutomation);
      const autoSegments: {
        segIdx: number;
        x0: number;
        y0: number;
        x1: number;
        y1: number;
        p0: BrightnessAutomationPoint;
        p1: BrightnessAutomationPoint;
      }[] = [];
      for (let i = 0; i < autoScreenPts.length - 1; i++) {
        const sp0 = autoScreenPts[i];
        const sp1 = autoScreenPts[i + 1];
        autoSegments.push({
          segIdx: i,
          x0: sp0.x,
          y0: sp0.y,
          x1: sp1.x,
          y1: sp1.y,
          p0: sp0.point,
          p1: sp1.point,
        });
      }
      autoGeomRef.current = {
        autoTop,
        autoBottom,
        width,
        points: autoScreenPts,
        segments: autoSegments,
      };

      const traceLanePolyline = (
        screenPts: { idx: number; x: number; y: number; point: BrightnessAutomationPoint }[],
      ) => {
        ctx.beginPath();
        ctx.moveTo(0, screenPts[0].y);
        ctx.lineTo(screenPts[0].x, screenPts[0].y);
        for (let i = 0; i < screenPts.length - 1; i++) {
          const sp0 = screenPts[i];
          const sp1 = screenPts[i + 1];
          const isVerticalStep = Math.abs(sp1.point.beat_pos - sp0.point.beat_pos) <= 1e-6;
          const isLinear =
            isVerticalStep ||
            Math.abs(sp0.point.curve) < 1e-4 ||
            Math.abs(sp1.point.value - sp0.point.value) < 1e-2;
          if (isLinear) {
            ctx.lineTo(sp1.x, sp1.y);
          } else {
            const spanPx = Math.abs(sp1.x - sp0.x);
            const steps = Math.max(12, Math.min(80, Math.ceil(spanPx / 3)));
            for (let k = 1; k <= steps; k++) {
              const u = k / steps;
              const bSample = sp0.point.beat_pos + (sp1.point.beat_pos - sp0.point.beat_pos) * u;
              const msSample = beatToTimeMs(bSample, effBpm, firstBeatMs, beatgrid);
              const sx = ((msSample - viewStartMs) / viewDur) * width;
              const sv =
                evaluateBrightnessAutomation([sp0.point, sp1.point], bSample) ?? sp1.point.value;
              const sy = valueToAutoY(sv, autoTop, autoBottom);
              ctx.lineTo(sx, sy);
            }
          }
        }
        ctx.lineTo(width, screenPts[screenPts.length - 1].y);
      };

      ctx.save();
      ctx.beginPath();
      ctx.rect(0, headerH, width, Math.max(1, height - headerH));
      ctx.clip();

      // Desenha camadas inativas (ou todas discretas quando Automação está desligada)
      const laneKeys: AutomationLaneKey[] = ["global", "stick", "beam"];
      for (const lk of laneKeys) {
        if (automationMode && lk === activeAutoLane) continue;
        const pts = automationLanes[lk] ?? [];
        if (pts.length === 0) continue;
        const screenPts = mapLaneToScreenPts(pts);
        const st = AUTO_LANE_STYLES[lk];

        traceLanePolyline(screenPts);
        ctx.strokeStyle = st.softStroke;
        ctx.lineWidth = automationMode ? 1.2 : 1.35;
        if (automationMode) ctx.setLineDash([4, 3]);
        ctx.stroke();
        ctx.setLineDash([]);

        if (!automationMode) {
          for (const sp of screenPts) {
            if (sp.x < -6 || sp.x > width + 6) continue;
            ctx.beginPath();
            ctx.arc(sp.x, sp.y, 1.9, 0, Math.PI * 2);
            ctx.fillStyle = st.softStroke;
            ctx.fill();
          }
        }
      }

      // Linha resultante pontilhada (Global x Stick / Global x Beam) quando editando uma barra com Global ativo
      if (
        automationMode &&
        hasTrack &&
        activeAutoLane !== "global" &&
        automationLanes.global.length > 0 &&
        brightnessAutomation.length > 0
      ) {
        const sampleCount = Math.max(24, Math.min(240, Math.floor(width / 5)));
        ctx.beginPath();
        for (let s = 0; s <= sampleCount; s++) {
          const sx = (s / sampleCount) * width;
          const tMs = viewStartMs + (s / sampleCount) * viewDur;
          const b = timeMsToBeat(tMs, effBpm, firstBeatMs, beatgrid);
          const effPct =
            evaluateEffectiveDeviceBrightnessPct(automationLanes, activeAutoLane, b) ?? 100;
          const sy = valueToAutoY(effPct, autoTop, autoBottom);
          if (s === 0) ctx.moveTo(sx, sy);
          else ctx.lineTo(sx, sy);
        }
        ctx.strokeStyle = "rgba(255, 255, 255, 0.34)";
        ctx.lineWidth = 1.15;
        ctx.setLineDash([2, 3]);
        ctx.stroke();
        ctx.setLineDash([]);
      }

      if (automationMode && hasTrack) {
        // Guias sutis de porcentagem no modo Automação
        ctx.strokeStyle = "rgba(255, 255, 255, 0.065)";
        ctx.lineWidth = 1;
        ctx.setLineDash([2, 4]);
        for (const pct of [100, 75, 50, 25, 0]) {
          const gy = Math.round(valueToAutoY(pct, autoTop, autoBottom)) + 0.5;
          ctx.beginPath();
          ctx.moveTo(0, gy);
          ctx.lineTo(width, gy);
          ctx.stroke();
        }
        ctx.setLineDash([]);

        ctx.font = '600 9px "JetBrains Mono", Consolas, monospace';
        ctx.fillStyle = laneStyle.hint;
        ctx.textAlign = "right";
        for (const pct of [100, 50, 0]) {
          const gy = valueToAutoY(pct, autoTop, autoBottom);
          ctx.fillText(`${pct}%`, width - 6, pct === 100 ? gy + 9 : pct === 0 ? gy - 3 : gy - 2);
        }
        ctx.textAlign = "left";
      }

      if (autoScreenPts.length === 0) {
        if (automationMode && hasTrack) {
          const y100 = Math.round(valueToAutoY(100, autoTop, autoBottom)) + 0.5;
          ctx.strokeStyle = laneStyle.softStroke;
          ctx.lineWidth = 1.4;
          ctx.setLineDash([6, 4]);
          ctx.beginPath();
          ctx.moveTo(0, y100);
          ctx.lineTo(width, y100);
          ctx.stroke();
          ctx.setLineDash([]);

          ctx.fillStyle = laneStyle.hint;
          ctx.font = '600 10px "JetBrains Mono", Consolas, monospace';
          ctx.fillText(
            `AUTOMACAO ${laneStyle.label} (100%) · Clique para adicionar ponto`,
            10,
            y100 + 13,
          );
        }
      } else if (automationMode) {
        // Preenchimento discreto sob a curva ativa
        traceLanePolyline(autoScreenPts);
        ctx.lineTo(width, autoBottom);
        ctx.lineTo(0, autoBottom);
        ctx.closePath();
        ctx.fillStyle = laneStyle.fill;
        ctx.fill();

        // Linha principal da envoltória ativa
        traceLanePolyline(autoScreenPts);
        ctx.strokeStyle = laneStyle.stroke;
        ctx.lineWidth = 2;
        ctx.stroke();

        // Destaque de segmento ou extensão em hover quando Automação está ligada
        if (hoveredAuto) {
          if (hoveredAuto.kind === "ext-left") {
            ctx.strokeStyle = "#ffffff";
            ctx.lineWidth = 2.6;
            ctx.beginPath();
            ctx.moveTo(0, autoScreenPts[0].y);
            ctx.lineTo(autoScreenPts[0].x, autoScreenPts[0].y);
            ctx.stroke();
          } else if (hoveredAuto.kind === "ext-right") {
            const lastPt = autoScreenPts[autoScreenPts.length - 1];
            ctx.strokeStyle = "#ffffff";
            ctx.lineWidth = 2.6;
            ctx.beginPath();
            ctx.moveTo(lastPt.x, lastPt.y);
            ctx.lineTo(width, lastPt.y);
            ctx.stroke();
          } else if (
            hoveredAuto.kind === "segment" &&
            hoveredAuto.segIdx >= 0 &&
            hoveredAuto.segIdx < autoScreenPts.length - 1
          ) {
            const sp0 = autoScreenPts[hoveredAuto.segIdx];
            const sp1 = autoScreenPts[hoveredAuto.segIdx + 1];
            ctx.strokeStyle = hoveredAuto.alt ? "#d39eff" : "#ffffff";
            ctx.lineWidth = 2.8;
            ctx.beginPath();
            ctx.moveTo(sp0.x, sp0.y);
            const isVerticalStep = Math.abs(sp1.point.beat_pos - sp0.point.beat_pos) <= 1e-6;
            const isLinear =
              isVerticalStep ||
              Math.abs(sp0.point.curve) < 1e-4 ||
              Math.abs(sp1.point.value - sp0.point.value) < 1e-2;
            if (isLinear) {
              ctx.lineTo(sp1.x, sp1.y);
            } else {
              const steps = Math.max(12, Math.min(80, Math.ceil(Math.abs(sp1.x - sp0.x) / 3)));
              for (let k = 1; k <= steps; k++) {
                const u = k / steps;
                const bSample = sp0.point.beat_pos + (sp1.point.beat_pos - sp0.point.beat_pos) * u;
                const msSample = beatToTimeMs(bSample, effBpm, firstBeatMs, beatgrid);
                const sx = ((msSample - viewStartMs) / viewDur) * width;
                const sv =
                  evaluateBrightnessAutomation([sp0.point, sp1.point], bSample) ?? sp1.point.value;
                ctx.lineTo(sx, valueToAutoY(sv, autoTop, autoBottom));
              }
            }
            ctx.stroke();

            if (!isVerticalStep && (hoveredAuto.alt || Math.abs(sp0.point.curve) >= 1e-3)) {
              const bMid = (sp0.point.beat_pos + sp1.point.beat_pos) / 2;
              const msMid = beatToTimeMs(bMid, effBpm, firstBeatMs, beatgrid);
              const mx = ((msMid - viewStartMs) / viewDur) * width;
              const mv = evaluateBrightnessAutomation([sp0.point, sp1.point], bMid) ?? sp0.point.value;
              const my = valueToAutoY(mv, autoTop, autoBottom);
              ctx.fillStyle = hoveredAuto.alt ? "#d39eff" : "#ffffff";
              ctx.beginPath();
              ctx.arc(mx, my, 3.2, 0, Math.PI * 2);
              ctx.fill();
            }
          }
        }

        // Pontos de quebra (breakpoints) da camada ativa
        for (const sp of autoScreenPts) {
          if (sp.x < -10 || sp.x > width + 10) continue;
          const isSelPt = selectedAutoPointIdx === sp.idx;
          const isHovPt = hoveredAuto?.kind === "point" && hoveredAuto.idx === sp.idx;
          ctx.beginPath();
          ctx.arc(sp.x, sp.y, isSelPt || isHovPt ? 5.2 : 4, 0, Math.PI * 2);
          ctx.fillStyle = isSelPt ? laneStyle.stroke : isHovPt ? "#ffffff" : "#101116";
          ctx.fill();
          ctx.lineWidth = isSelPt ? 2 : 1.75;
          ctx.strokeStyle = isSelPt || isHovPt ? "#ffffff" : laneStyle.stroke;
          ctx.stroke();

          if (isSelPt || isHovPt) {
            const pctLabel = `${Number.isInteger(sp.point.value) ? sp.point.value.toFixed(0) : sp.point.value.toFixed(1)}%`;
            ctx.font = '600 9.5px "JetBrains Mono", Consolas, monospace';
            const tw = ctx.measureText(pctLabel).width + 8;
            const bx = Math.max(4, Math.min(width - tw - 4, sp.x - tw / 2));
            const by = sp.y > autoTop + 20 ? sp.y - 21 : sp.y + 8;
            ctx.fillStyle = "rgba(16, 17, 22, 0.92)";
            ctx.fillRect(bx, by, tw, 15);
            ctx.strokeStyle = laneStyle.stroke;
            ctx.lineWidth = 1;
            ctx.strokeRect(bx + 0.5, by + 0.5, tw - 1, 14);
            ctx.fillStyle = "#ffffff";
            ctx.fillText(pctLabel, bx + 4, by + 11);
          }
        }
      }

      ctx.restore();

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
        ctx.lineTo(px, 8);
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
    hasTrack,
    fileExists,
    colorMode,
    hasStrip,
    headerH,
    structureSegments,
    durationMs,
    bpm,
    firstBeatMs,
    beatgrid,
    viewStartMs,
    zoomFactor,
    playheadMs,
    cursorBeat,
    timecues,
    scenes,
    selectedCueId,
    selectedCueIds,
    selectedSceneId,
    selectedSuggestionId,
    vdjPois,
    suggestions,
    automationLanes,
    activeAutoLane,
    automationMode,
    selectedAutoPointIdx,
    hoveredAuto,
  ]);

  const xToTimeMs = (clientX: number): number => {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0) return viewStartMs;
    const rel = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    const viewDur = Math.max(1000, durationMs) / Math.max(1, zoomFactor);
    return Math.max(0, Math.min(durationMs, viewStartMs + rel * viewDur));
  };

  const hitTestSceneEdge = (
    clickX: number,
    clickY: number,
  ): { scene: TrackScene; edge: "start" | "end" } | null => {
    for (let i = sceneRectsRef.current.length - 1; i >= 0; i--) {
      const r = sceneRectsRef.current[i];
      const inBarBand = clickY >= r.y - 3 && clickY <= r.y + r.h + 4;
      const inBodyBand = r.isSelected && clickY >= headerH;
      if (!inBarBand && !inBodyBand) continue;
      if (Math.abs(clickX - r.xStart) <= 7) {
        return { scene: r.scene, edge: "start" };
      }
      if (Math.abs(clickX - r.xEnd) <= 7) {
        return { scene: r.scene, edge: "end" };
      }
    }
    return null;
  };

  const hitTestTimeCue = (
    clickX: number,
    clickY: number,
  ): { cue: TimeCue; xLine: number; onFlag: boolean } | null => {
    for (let i = cueRectsRef.current.length - 1; i >= 0; i--) {
      const r = cueRectsRef.current[i];
      if (
        clickY <= RULER_H + 3 &&
        clickX >= r.xFlag - 4 &&
        clickX <= r.xFlag + r.wFlag + 2
      ) {
        return { cue: r.cue, xLine: r.xLine, onFlag: true };
      }
      if (r.isSelected && clickY > RULER_H && Math.abs(clickX - r.xLine) <= 5) {
        return { cue: r.cue, xLine: r.xLine, onFlag: false };
      }
    }
    return null;
  };

  const findCuesInMarquee = (rx1: number, ry1: number, rx2: number, ry2: number): number[] => {
    const matched: TimeCue[] = [];
    for (const r of cueRectsRef.current) {
      const hitsLine = r.xLine >= rx1 && r.xLine <= rx2;
      const hitsFlag =
        rx2 >= r.xFlag &&
        rx1 <= r.xFlag + r.wFlag &&
        ry2 >= r.yFlag &&
        ry1 <= r.yFlag + r.hFlag;
      if (hitsLine || hitsFlag) {
        matched.push(r.cue);
      }
    }
    matched.sort((a, b) => a.beat_pos - b.beat_pos || a.time_ms - b.time_ms || a.id - b.id);
    return matched.map((c) => c.id);
  };

  const hitTestSceneBody = (clickX: number, clickY: number): TrackScene | null => {
    for (let i = sceneRectsRef.current.length - 1; i >= 0; i--) {
      const r = sceneRectsRef.current[i];
      if (clickX >= r.xStart && clickX <= r.xEnd && clickY >= r.y - 2 && clickY <= r.y + r.h + 2) {
        return r.scene;
      }
    }
    return null;
  };

  const hitTestSuggestion = (clickX: number, clickY: number): CueSuggestion | null => {
    for (let i = sugRectsRef.current.length - 1; i >= 0; i--) {
      const r = sugRectsRef.current[i];
      if (clickX >= r.x - 3 && clickX <= r.x + r.w + 3 && clickY >= r.y - 2 && clickY <= r.y + r.h + 2) {
        return r.sug;
      }
    }
    return null;
  };

  const hitTestAutoPoint = (clickX: number, clickY: number): number | null => {
    const pts = autoGeomRef.current.points;
    let bestIdx: number | null = null;
    let bestDistSq = 10 * 10;
    for (const sp of pts) {
      const dx = clickX - sp.x;
      const dy = clickY - sp.y;
      const dSq = dx * dx + dy * dy;
      if (dSq <= bestDistSq) {
        bestDistSq = dSq;
        bestIdx = sp.idx;
      }
    }
    return bestIdx;
  };

  type AutoSegHit =
    | { kind: "segment"; segIdx: number }
    | { kind: "ext-left" }
    | { kind: "ext-right" };

  const hitTestAutoSegment = (clickX: number, clickY: number): AutoSegHit | null => {
    const geom = autoGeomRef.current;
    const pts = geom.points;
    if (pts.length === 0) return null;

    if (clickX < pts[0].x - 3) {
      return Math.abs(clickY - pts[0].y) <= 8 ? { kind: "ext-left" } : null;
    }
    const lastPt = pts[pts.length - 1];
    if (clickX > lastPt.x + 3) {
      return Math.abs(clickY - lastPt.y) <= 8 ? { kind: "ext-right" } : null;
    }

    const viewDur = Math.max(1000, durationMs) / Math.max(1, zoomFactor);
    const effBpm = bpm > 0 ? bpm : 120;
    const clickMs = Math.max(
      0,
      Math.min(durationMs, viewStartMs + (clickX / Math.max(1, geom.width)) * viewDur),
    );
    const clickBeat = timeMsToBeat(clickMs, effBpm, firstBeatMs, beatgrid);

    for (const seg of geom.segments) {
      const minX = Math.min(seg.x0, seg.x1);
      const maxX = Math.max(seg.x0, seg.x1);
      if (clickX < minX - 5 || clickX > maxX + 5) continue;

      if (Math.abs(seg.p1.beat_pos - seg.p0.beat_pos) <= 1e-6 || maxX - minX <= 2) {
        const minY = Math.min(seg.y0, seg.y1);
        const maxY = Math.max(seg.y0, seg.y1);
        if (Math.abs(clickX - seg.x0) <= 8 && clickY >= minY - 4 && clickY <= maxY + 4) {
          return { kind: "segment", segIdx: seg.segIdx };
        }
        continue;
      }

      const evalVal = evaluateBrightnessAutomation([seg.p0, seg.p1], clickBeat);
      if (evalVal === null) continue;
      const evalY = valueToAutoY(evalVal, geom.autoTop, geom.autoBottom);
      if (Math.abs(clickY - evalY) <= 8) {
        return { kind: "segment", segIdx: seg.segIdx };
      }
    }
    return null;
  };

  const findCommittedPointIdx = (
    committed: BrightnessAutomationPoint[],
    targetBeat: number,
    targetValue: number,
  ): number | null => {
    let bestIdx: number | null = null;
    let bestScore = Infinity;
    for (let i = 0; i < committed.length; i++) {
      const score =
        Math.abs(committed[i].beat_pos - targetBeat) * 100 +
        Math.abs(committed[i].value - targetValue);
      if (score < bestScore) {
        bestScore = score;
        bestIdx = i;
      }
    }
    return bestIdx;
  };

  const handleMouseDown = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (e.button !== 0) return;
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect) return;
    const clickX = e.clientX - rect.left;
    const clickY = e.clientY - rect.top;
    const effBpm = bpm > 0 ? bpm : 120;

    if (automationMode && hasTrack) {
      const autoGeom = autoGeomRef.current;
      const autoTop = autoGeom.autoTop;
      const autoBottom = autoGeom.autoBottom;
      const minTrackBeat = timeMsToBeat(0, effBpm, firstBeatMs, beatgrid);
      const maxTrackBeat = timeMsToBeat(Math.max(1000, durationMs), effBpm, firstBeatMs, beatgrid);

      const startBreakpointDrag = (
        basePts: BrightnessAutomationPoint[],
        dragIdx: number,
        createdFromBackground: boolean,
      ) => {
        e.preventDefault();
        onSelectAutoPoint?.(dragIdx);
        const startClientX = e.clientX;
        const startClientY = e.clientY;
        const prevBeat = dragIdx > 0 ? basePts[dragIdx - 1].beat_pos : minTrackBeat;
        const nextBeat = dragIdx < basePts.length - 1 ? basePts[dragIdx + 1].beat_pos : maxTrackBeat;
        let moved = false;
        let latestDraft: BrightnessAutomationPoint[] = basePts;
        let latestBeat = basePts[dragIdx].beat_pos;
        let latestVal = basePts[dragIdx].value;

        const updateAt = (ev: MouseEvent) => {
          const liveRect = canvasRef.current?.getBoundingClientRect() ?? rect;
          const tMs = xToTimeMs(ev.clientX);
          const rawBeat = timeMsToBeat(tMs, effBpm, firstBeatMs, beatgrid);
          const candidateBeat = ev.shiftKey
            ? Math.round(rawBeat * 100) / 100
            : snapBeat(rawBeat, snapStep);
          latestBeat = Math.max(prevBeat, Math.min(nextBeat, candidateBeat));
          latestVal = yToAutoValue(ev.clientY - liveRect.top, autoTop, autoBottom, ev.shiftKey);
          latestDraft = basePts.map((pt, i) =>
            i === dragIdx ? { ...pt, beat_pos: latestBeat, value: latestVal } : { ...pt },
          );
          onPreviewAutomationPoints?.(latestDraft);
          onHoverInfo(
            `Automação: Bar ${formatBeatToBars(latestBeat)} · ${ev.shiftKey ? latestVal.toFixed(1) : latestVal.toFixed(0)}%${ev.shiftKey ? " (Ajuste fino)" : ""}`,
          );
        };

        const onWinMove = (ev: MouseEvent) => {
          if (
            !moved &&
            Math.max(Math.abs(ev.clientX - startClientX), Math.abs(ev.clientY - startClientY)) >= 2
          ) {
            moved = true;
            isDraggingRef.current = true;
            document.body.style.cursor = "grabbing";
          }
          if (moved) {
            updateAt(ev);
          }
        };

        const finishPointDrag = () => {
          window.removeEventListener("mousemove", onWinMove);
          window.removeEventListener("mouseup", onWinUp);
          window.removeEventListener("blur", onWinCancel);
          dragCleanupRef.current = null;
          isDraggingRef.current = false;
          document.body.style.cursor = "";
          if (moved || createdFromBackground) {
            const committed = normalizeAutomationPoints(latestDraft);
            const nextSel = findCommittedPointIdx(committed, latestBeat, latestVal);
            onSelectAutoPoint?.(nextSel);
            onCommitAutomationPoints?.(committed);
          }
        };

        const onWinUp = () => finishPointDrag();
        const onWinCancel = () => finishPointDrag();

        dragCleanupRef.current?.();
        window.addEventListener("mousemove", onWinMove);
        window.addEventListener("mouseup", onWinUp);
        window.addEventListener("blur", onWinCancel);
        dragCleanupRef.current = () => {
          window.removeEventListener("mousemove", onWinMove);
          window.removeEventListener("mouseup", onWinUp);
          window.removeEventListener("blur", onWinCancel);
          isDraggingRef.current = false;
          document.body.style.cursor = "";
        };
      };

      const ptHit = hitTestAutoPoint(clickX, clickY);
      if (ptHit !== null) {
        const basePts = brightnessAutomation.map((p) => ({ ...p }));
        startBreakpointDrag(basePts, ptHit, false);
        return;
      }

      // Clique na régua superior sem acertar breakpoint busca playhead como no Ableton Live
      if (clickY <= RULER_H) {
        onSelectAutoPoint?.(null);
        onClickTimeMs(xToTimeMs(e.clientX));
        return;
      }

      const segHit = hitTestAutoSegment(clickX, clickY);
      if (segHit) {
        e.preventDefault();
        const basePts = brightnessAutomation.map((p) => ({ ...p }));
        const startClientX = e.clientX;
        const startClientY = e.clientY;
        const spanPx = Math.max(1, autoBottom - autoTop);
        let moved = false;
        let latestDraft: BrightnessAutomationPoint[] | null = null;

        if (e.altKey && segHit.kind === "segment") {
          const segIdx = segHit.segIdx;
          const origCurve = basePts[segIdx].curve ?? 0;

          const onWinMove = (ev: MouseEvent) => {
            if (!moved && Math.abs(ev.clientY - startClientY) < 2) return;
            moved = true;
            isDraggingRef.current = true;
            document.body.style.cursor = "ns-resize";
            const deltaY = startClientY - ev.clientY;
            const divisor = ev.shiftKey ? 240 : 100;
            const nextCurve = Math.max(
              -1,
              Math.min(1, Math.round((origCurve + deltaY / divisor) * 1000) / 1000),
            );
            latestDraft = basePts.map((pt, i) =>
              i === segIdx ? { ...pt, curve: nextCurve } : { ...pt },
            );
            onPreviewAutomationPoints?.(latestDraft);
            onHoverInfo(
              `Curva do segmento: ${nextCurve > 0 ? "+" : ""}${Math.round(nextCurve * 100)}%`,
            );
          };

          const finishCurve = (wasMoved: boolean) => {
            window.removeEventListener("mousemove", onWinMove);
            window.removeEventListener("mouseup", onWinUp);
            window.removeEventListener("blur", onWinCancel);
            dragCleanupRef.current = null;
            isDraggingRef.current = false;
            document.body.style.cursor = "";
            if (wasMoved && latestDraft) {
              onCommitAutomationPoints?.(normalizeAutomationPoints(latestDraft));
            } else if (!wasMoved) {
              const resetDraft = basePts.map((pt, i) =>
                i === segIdx ? { ...pt, curve: 0 } : { ...pt },
              );
              onCommitAutomationPoints?.(normalizeAutomationPoints(resetDraft));
              onHoverInfo("Curva do segmento resetada (linha reta)");
            }
          };

          const onWinUp = () => finishCurve(moved);
          const onWinCancel = () => finishCurve(false);

          dragCleanupRef.current?.();
          window.addEventListener("mousemove", onWinMove);
          window.addEventListener("mouseup", onWinUp);
          window.addEventListener("blur", onWinCancel);
          dragCleanupRef.current = () => {
            window.removeEventListener("mousemove", onWinMove);
            window.removeEventListener("mouseup", onWinUp);
            window.removeEventListener("blur", onWinCancel);
            isDraggingRef.current = false;
            document.body.style.cursor = "";
          };
          return;
        }

        // Segmento normal: clique cria ponto na linha; arraste move o segmento inteiro na vertical
        const endpointIndices =
          segHit.kind === "segment"
            ? [segHit.segIdx, segHit.segIdx + 1]
            : segHit.kind === "ext-left"
              ? [0]
              : [basePts.length - 1];

        const onWinMove = (ev: MouseEvent) => {
          const dx = ev.clientX - startClientX;
          const dy = ev.clientY - startClientY;
          if (!moved && Math.max(Math.abs(dx), Math.abs(dy)) < 3) return;
          moved = true;
          isDraggingRef.current = true;
          document.body.style.cursor = "ns-resize";
          const rawDeltaPct = ((startClientY - ev.clientY) / spanPx) * 100;
          const deltaPct = ev.shiftKey
            ? Math.round(rawDeltaPct * 2) / 2
            : Math.round(rawDeltaPct);
          latestDraft = basePts.map((pt, i) =>
            endpointIndices.includes(i)
              ? { ...pt, value: Math.max(0, Math.min(100, pt.value + deltaPct)) }
              : { ...pt },
          );
          onPreviewAutomationPoints?.(latestDraft);
          const avg =
            endpointIndices.reduce((acc, idx) => acc + (latestDraft?.[idx]?.value ?? 0), 0) /
            Math.max(1, endpointIndices.length);
          onHoverInfo(`Segmento movido · média ${avg.toFixed(ev.shiftKey ? 1 : 0)}%`);
        };

        const finishSeg = (ev?: MouseEvent) => {
          window.removeEventListener("mousemove", onWinMove);
          window.removeEventListener("mouseup", onWinUp);
          window.removeEventListener("blur", onWinCancel);
          dragCleanupRef.current = null;
          isDraggingRef.current = false;
          document.body.style.cursor = "";
          if (moved && latestDraft) {
            onSelectAutoPoint?.(null);
            onCommitAutomationPoints?.(normalizeAutomationPoints(latestDraft));
            return;
          }
          if (!moved && ev) {
            const rawBeat = timeMsToBeat(xToTimeMs(ev.clientX), effBpm, firstBeatMs, beatgrid);
            const targetBeat = Math.max(
              minTrackBeat,
              Math.min(
                maxTrackBeat,
                ev.shiftKey ? Math.round(rawBeat * 100) / 100 : snapBeat(rawBeat, snapStep),
              ),
            );
            const evalVal = evaluateBrightnessAutomation(basePts, targetBeat) ?? 100;
            const cleanVal = ev.shiftKey
              ? Math.round(evalVal * 2) / 2
              : Math.round(evalVal);
            const committed = normalizeAutomationPoints([
              ...basePts,
              { beat_pos: targetBeat, value: cleanVal, curve: 0 },
            ]);
            const selIdx = findCommittedPointIdx(committed, targetBeat, cleanVal);
            onSelectAutoPoint?.(selIdx);
            onCommitAutomationPoints?.(committed);
          }
        };

        const onWinUp = (ev: MouseEvent) => finishSeg(ev);
        const onWinCancel = () => finishSeg();

        dragCleanupRef.current?.();
        window.addEventListener("mousemove", onWinMove);
        window.addEventListener("mouseup", onWinUp);
        window.addEventListener("blur", onWinCancel);
        dragCleanupRef.current = () => {
          window.removeEventListener("mousemove", onWinMove);
          window.removeEventListener("mouseup", onWinUp);
          window.removeEventListener("blur", onWinCancel);
          isDraggingRef.current = false;
          document.body.style.cursor = "";
        };
        return;
      }

      // Fundo da waveform: clique/arraste cria novo ponto e já permite arrastá-lo no grid
      const rawBeat = timeMsToBeat(xToTimeMs(e.clientX), effBpm, firstBeatMs, beatgrid);
      const initialBeat = Math.max(
        minTrackBeat,
        Math.min(
          maxTrackBeat,
          e.shiftKey ? Math.round(rawBeat * 100) / 100 : snapBeat(rawBeat, snapStep),
        ),
      );
      const initialVal = yToAutoValue(clickY, autoTop, autoBottom, e.shiftKey);
      const withNewPts = normalizeAutomationPoints([
        ...brightnessAutomation,
        { beat_pos: initialBeat, value: initialVal, curve: 0 },
      ]);
      const insertedIdx =
        findCommittedPointIdx(withNewPts, initialBeat, initialVal) ?? Math.max(0, withNewPts.length - 1);
      onPreviewAutomationPoints?.(withNewPts);
      startBreakpointDrag(withNewPts, insertedIdx, true);
      return;
    }

    const cueHit = hitTestTimeCue(clickX, clickY);
    const edgeHit = hitTestSceneEdge(clickX, clickY);
    const sceneBodyHit = hitTestSceneBody(clickX, clickY);
    const sugHit = hitTestSuggestion(clickX, clickY);
    const isMod = e.ctrlKey || e.metaKey;

    // 1. Arrastar com Ctrl/Meta sobre um TimeCue: Ctrl+Clique alterna seleção; Ctrl+Arrastar move todos (ou grupo selecionado) juntos
    if (isMod && cueHit) {
      e.preventDefault();
      const { cue, xLine, onFlag } = cueHit;
      const currentSelected = new Set(
        selectedCueIds && selectedCueIds.length > 0
          ? selectedCueIds
          : selectedCueId !== null
            ? [selectedCueId]
            : [],
      );
      const useSelectedGroup = currentSelected.size >= 2 && currentSelected.has(cue.id);
      const movingCues = useSelectedGroup
        ? timecues.filter((c) => currentSelected.has(c.id))
        : [...timecues];
      const movingIds = movingCues.map((c) => c.id);

      let minBeatVal = Infinity;
      let maxBeatVal = -Infinity;
      let maxOrigMs = durationMs;
      for (const mc of movingCues) {
        if (mc.beat_pos < minBeatVal) minBeatVal = mc.beat_pos;
        if (mc.beat_pos > maxBeatVal) maxBeatVal = mc.beat_pos;
        if (mc.time_ms > maxOrigMs) maxOrigMs = mc.time_ms;
      }
      const minTrackBeat = timeMsToBeat(0, effBpm, firstBeatMs, beatgrid);
      const maxTrackBeat = timeMsToBeat(maxOrigMs, effBpm, firstBeatMs, beatgrid);
      const minDelta = minTrackBeat - minBeatVal;
      const maxDelta = maxTrackBeat - maxBeatVal;

      const startClientX = e.clientX;
      const grabOffsetPx = onFlag ? clickX - xLine : 0;
      let moved = false;
      let latestDelta = 0;

      const onWinMove = (ev: MouseEvent) => {
        if (!moved && Math.abs(ev.clientX - startClientX) < 4) {
          return;
        }
        if (!moved) {
          moved = true;
          isDraggingRef.current = true;
          document.body.style.cursor = "grabbing";
          onSelectCues(movingIds);
        }
        const tMs = xToTimeMs(ev.clientX - grabOffsetPx);
        const rawBeat = timeMsToBeat(tMs, effBpm, firstBeatMs, beatgrid);
        const targetAnchorBeat = ev.shiftKey ? rawBeat : snapBeat(rawBeat, snapStep);
        const rawDelta = targetAnchorBeat - cue.beat_pos;
        latestDelta = Math.max(minDelta, Math.min(maxDelta, rawDelta));
        if (Math.abs(latestDelta) < 1e-6) latestDelta = 0;
        onPreviewCuesShift?.(movingIds, latestDelta);
        onHoverInfo(
          `Movendo ${movingIds.length} TimeCue(s) juntos (${latestDelta >= 0 ? "+" : ""}${latestDelta.toFixed(2)} beats)`,
        );
      };

      const onWinUp = () => {
        document.body.style.cursor = "";
        isDraggingRef.current = false;
        window.removeEventListener("mousemove", onWinMove);
        window.removeEventListener("mouseup", onWinUp);
        dragCleanupRef.current = null;
        if (!moved) {
          onSelectCue(cue, true);
          return;
        }
        if (Math.abs(latestDelta) > 1e-6) {
          onCommitCuesShift?.(movingIds, latestDelta);
        } else {
          onPreviewCuesShift?.([], 0);
        }
      };

      dragCleanupRef.current?.();
      window.addEventListener("mousemove", onWinMove);
      window.addEventListener("mouseup", onWinUp);
      dragCleanupRef.current = () => {
        document.body.style.cursor = "";
        isDraggingRef.current = false;
        window.removeEventListener("mousemove", onWinMove);
        window.removeEventListener("mouseup", onWinUp);
        onPreviewCuesShift?.([], 0);
      };
      return;
    }

    // 1b. Sem Ctrl/Meta: TimeCue (mover), Borda/Corpo de Cena ou Sugestão DSP têm prioridade direta
    if (!isMod) {
      if (cueHit) {
        e.preventDefault();
        const { cue, xLine, onFlag } = cueHit;
        onSelectCue(cue, false);

        const startClientX = e.clientX;
        const grabOffsetPx = onFlag ? clickX - xLine : 0;
        let moved = false;
        let latestBeat = cue.beat_pos;
        let latestMs = cue.time_ms;

        const onWinMove = (ev: MouseEvent) => {
          if (!moved && Math.abs(ev.clientX - startClientX) < 3) {
            return;
          }
          moved = true;
          isDraggingRef.current = true;
          document.body.style.cursor = "grabbing";
          const tMs = xToTimeMs(ev.clientX - grabOffsetPx);
          const rawBeat = timeMsToBeat(tMs, effBpm, firstBeatMs, beatgrid);
          if (ev.shiftKey) {
            latestMs = Math.max(0, Math.round(tMs));
            latestBeat = rawBeat;
          } else {
            latestBeat = snapBeat(rawBeat, snapStep);
            latestMs = Math.max(0, beatToTimeMs(latestBeat, effBpm, firstBeatMs, beatgrid));
          }
          onPreviewCuePosition(cue.id, latestBeat, latestMs);
          onHoverInfo(
            `Movendo TimeCue: Bar ${formatBeatToBars(latestBeat)} (${formatMsToTimecode(latestMs, true)})`,
          );
        };

        const onWinUp = () => {
          document.body.style.cursor = "";
          isDraggingRef.current = false;
          window.removeEventListener("mousemove", onWinMove);
          window.removeEventListener("mouseup", onWinUp);
          dragCleanupRef.current = null;
          if (moved && (latestBeat !== cue.beat_pos || latestMs !== cue.time_ms)) {
            onCommitCuePosition(cue.id, latestBeat, latestMs);
          }
        };

        dragCleanupRef.current?.();
        window.addEventListener("mousemove", onWinMove);
        window.addEventListener("mouseup", onWinUp);
        dragCleanupRef.current = () => {
          document.body.style.cursor = "";
          isDraggingRef.current = false;
          window.removeEventListener("mousemove", onWinMove);
          window.removeEventListener("mouseup", onWinUp);
        };
        return;
      }

      if (edgeHit) {
        e.preventDefault();
        const { scene, edge } = edgeHit;
        onSelectScene(scene);

        let latestStart = scene.start_beat;
        let latestEnd = scene.end_beat;
        const minGap = Math.max(0.5, snapStep);

        const onWinMove = (ev: MouseEvent) => {
          isDraggingRef.current = true;
          const tMs = xToTimeMs(ev.clientX);
          const rawBeat = timeMsToBeat(tMs, effBpm, firstBeatMs, beatgrid);
          const snapped = snapBeat(rawBeat, snapStep);
          if (edge === "start") {
            latestStart = Math.min(latestEnd - minGap, snapped);
          } else {
            latestEnd = Math.max(latestStart + minGap, snapped);
          }
          onPreviewSceneRange(scene.id, latestStart, latestEnd);
          onHoverInfo(
            `${scene.label}: ${formatBeatToBars(latestStart)} - ${formatBeatToBars(latestEnd)}`,
          );
        };

        const onWinUp = () => {
          isDraggingRef.current = false;
          window.removeEventListener("mousemove", onWinMove);
          window.removeEventListener("mouseup", onWinUp);
          dragCleanupRef.current = null;
          if (latestStart !== scene.start_beat || latestEnd !== scene.end_beat) {
            onCommitSceneRange(scene.id, latestStart, latestEnd);
          }
        };

        dragCleanupRef.current?.();
        window.addEventListener("mousemove", onWinMove);
        window.addEventListener("mouseup", onWinUp);
        dragCleanupRef.current = () => {
          isDraggingRef.current = false;
          window.removeEventListener("mousemove", onWinMove);
          window.removeEventListener("mouseup", onWinUp);
        };
        return;
      }

      if (sceneBodyHit) {
        onSelectScene(sceneBodyHit);
        return;
      }

      if (sugHit) {
        onSelectSuggestion(sugHit);
        return;
      }
    }

    if (!hasTrack) {
      onClickTimeMs(xToTimeMs(e.clientX));
      return;
    }

    // 2. Clique+Arrasta em área vazia (ou Ctrl+Arrastar aditivo): abre o retângulo roxo de seleção; clique rápido sem arraste move a agulha
    e.preventDefault();
    const startClientX = e.clientX;
    const startClientY = e.clientY;
    const startX = Math.max(0, Math.min(rect.width, clickX));
    const startY = Math.max(0, Math.min(rect.height, clickY));
    const additiveBaseIds = isMod
      ? selectedCueIds && selectedCueIds.length > 0
        ? [...selectedCueIds]
        : selectedCueId !== null
          ? [selectedCueId]
          : []
      : [];
    const cueOrderById = new Map<number, number>();
    timecues.forEach((c, idx) => cueOrderById.set(c.id, idx));
    let moved = false;
    let lastDispatchedKey: string | null = null;

    const finishMarquee = (ev?: MouseEvent) => {
      window.removeEventListener("mousemove", onWinMove);
      window.removeEventListener("mouseup", onWinUp);
      window.removeEventListener("blur", onWinCancel);
      dragCleanupRef.current = null;
      isDraggingRef.current = false;
      document.body.style.cursor = "";
      setMarqueeBox(null);

      if (!moved && ev) {
        if (isMod && cueHit) {
          onSelectCue(cueHit.cue, true);
          return;
        }
        if (sceneBodyHit) {
          onSelectScene(sceneBodyHit);
          return;
        }
        if (sugHit) {
          onSelectSuggestion(sugHit);
          return;
        }
        onClickTimeMs(xToTimeMs(ev.clientX));
      }
    };

    const onWinMove = (ev: MouseEvent) => {
      const dx = ev.clientX - startClientX;
      const dy = ev.clientY - startClientY;
      if (!moved && Math.max(Math.abs(dx), Math.abs(dy)) < 5) {
        return;
      }
      moved = true;
      isDraggingRef.current = true;
      document.body.style.cursor = "crosshair";

      const liveRect = canvasRef.current?.getBoundingClientRect() ?? rect;
      const curX = Math.max(0, Math.min(liveRect.width, ev.clientX - liveRect.left));
      const curY = Math.max(0, Math.min(liveRect.height, ev.clientY - liveRect.top));
      const rx1 = Math.min(startX, curX);
      const ry1 = Math.min(startY, curY);
      const rx2 = Math.max(startX, curX);
      const ry2 = Math.max(startY, curY);

      setMarqueeBox({
        left: rx1,
        top: ry1,
        width: Math.max(1, rx2 - rx1),
        height: Math.max(1, ry2 - ry1),
      });

      const matchedIds = findCuesInMarquee(rx1, ry1, rx2, ry2);
      const nextIds = isMod
        ? Array.from(new Set([...additiveBaseIds, ...matchedIds])).sort(
            (a, b) => (cueOrderById.get(a) ?? 0) - (cueOrderById.get(b) ?? 0),
          )
        : matchedIds;
      const key = nextIds.join(",");
      if (key !== lastDispatchedKey) {
        lastDispatchedKey = key;
        onSelectCues(nextIds);
      }
      onHoverInfo(
        nextIds.length > 0
          ? `Seleção retangular: ${nextIds.length} TimeCue(s)`
          : "Arraste o retângulo sobre os TimeCues para selecionar",
      );
    };

    const onWinUp = (ev: MouseEvent) => finishMarquee(ev);
    const onWinCancel = () => finishMarquee();

    dragCleanupRef.current?.();
    window.addEventListener("mousemove", onWinMove);
    window.addEventListener("mouseup", onWinUp);
    window.addEventListener("blur", onWinCancel);
    dragCleanupRef.current = () => {
      window.removeEventListener("mousemove", onWinMove);
      window.removeEventListener("mouseup", onWinUp);
      window.removeEventListener("blur", onWinCancel);
      isDraggingRef.current = false;
      document.body.style.cursor = "";
      setMarqueeBox(null);
    };
  };

  const handleDoubleClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!automationMode || !hasTrack) return;
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect) return;
    const clickX = e.clientX - rect.left;
    const clickY = e.clientY - rect.top;
    const ptHit = hitTestAutoPoint(clickX, clickY);
    if (ptHit !== null) {
      e.preventDefault();
      const nextPts = brightnessAutomation.filter((_, i) => i !== ptHit);
      onSelectAutoPoint?.(null);
      setHoveredAuto(null);
      onCommitAutomationPoints?.(normalizeAutomationPoints(nextPts));
    }
  };

  const handleContextMenu = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!automationMode || !hasTrack) return;
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect) return;
    const clickX = e.clientX - rect.left;
    const clickY = e.clientY - rect.top;
    const ptHit = hitTestAutoPoint(clickX, clickY);
    if (ptHit !== null) {
      e.preventDefault();
      const nextPts = brightnessAutomation.filter((_, i) => i !== ptHit);
      onSelectAutoPoint?.(null);
      setHoveredAuto(null);
      onCommitAutomationPoints?.(normalizeAutomationPoints(nextPts));
    }
  };

  const handleMouseMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (isDraggingRef.current) return;
    const rect = canvasRef.current?.getBoundingClientRect();

    if (automationMode && hasTrack && rect && canvasRef.current) {
      const clickX = e.clientX - rect.left;
      const clickY = e.clientY - rect.top;
      const ptHit = hitTestAutoPoint(clickX, clickY);
      if (ptHit !== null) {
        canvasRef.current.style.cursor = "grab";
        if (hoveredAuto?.kind !== "point" || hoveredAuto.idx !== ptHit) {
          setHoveredAuto({ kind: "point", idx: ptHit });
        }
        const pt = brightnessAutomation[ptHit];
        if (pt) {
          onHoverInfo(
            `Ponto Automação · Bar ${formatBeatToBars(pt.beat_pos)} · ${pt.value.toFixed(0)}% (Duplo clique, Dir. ou Delete remove)`,
          );
        }
        return;
      }

      if (clickY > RULER_H) {
        const segHit = hitTestAutoSegment(clickX, clickY);
        if (segHit) {
          canvasRef.current.style.cursor = "ns-resize";
          if (segHit.kind === "segment") {
            if (
              hoveredAuto?.kind !== "segment" ||
              hoveredAuto.segIdx !== segHit.segIdx ||
              hoveredAuto.alt !== e.altKey
            ) {
              setHoveredAuto({ kind: "segment", segIdx: segHit.segIdx, alt: e.altKey });
            }
            onHoverInfo(
              e.altKey
                ? "Alt+Arrastar: curvar segmento (exp/log) · Alt+Clique: resetar reta"
                : "Clique: novo ponto · Arraste vertical: subir/descer segmento · Alt+Arraste: curva",
            );
          } else {
            if (hoveredAuto?.kind !== segHit.kind) {
              setHoveredAuto({ kind: segHit.kind });
            }
            onHoverInfo("Clique: novo ponto · Arraste vertical: mover nível inicial/final");
          }
          return;
        }
      }

      if (hoveredAuto !== null) {
        setHoveredAuto(null);
      }
      canvasRef.current.style.cursor = clickY <= RULER_H ? "pointer" : "crosshair";
      const tMsAuto = xToTimeMs(e.clientX);
      const beatAuto = timeMsToBeat(tMsAuto, bpm > 0 ? bpm : 120, firstBeatMs, beatgrid);
      const autoPct = yToAutoValue(
        clickY,
        autoGeomRef.current.autoTop,
        autoGeomRef.current.autoBottom,
        e.shiftKey,
      );
      onHoverInfo(
        clickY <= RULER_H
          ? `Régua · Bar ${formatBeatToBars(beatAuto)} · Clique para mover playhead`
          : `Automação (A) · Bar ${formatBeatToBars(beatAuto)} · ${autoPct.toFixed(e.shiftKey ? 1 : 0)}% (Clique/arraste: ponto · Shift: fino)`,
      );
      return;
    }

    if (hoveredAuto !== null) {
      setHoveredAuto(null);
    }

    if (rect && canvasRef.current) {
      const clickX = e.clientX - rect.left;
      const clickY = e.clientY - rect.top;
      const cueHit = hitTestTimeCue(clickX, clickY);
      if (cueHit) {
        canvasRef.current.style.cursor = cueHit.onFlag ? "grab" : "ew-resize";
        onHoverInfo(
          `Arraste para mover ${cueHit.cue.label || "TimeCue"} · Ctrl+Arraste move todos juntos (Bar ${cueHit.cue.bar_label})`,
        );
        return;
      }
      const edgeHit = hitTestSceneEdge(clickX, clickY);
      if (edgeHit) {
        canvasRef.current.style.cursor = "ew-resize";
        onHoverInfo(
          `Arraste para ajustar ${edgeHit.edge === "start" ? "início" : "fim"} de ${edgeHit.scene.label}`,
        );
        return;
      }
      const barHit = hitTestSceneBody(clickX, clickY) !== null;
      canvasRef.current.style.cursor = barHit ? "pointer" : "crosshair";
    }

    const tMs = xToTimeMs(e.clientX);
    const beat = timeMsToBeat(tMs, bpm > 0 ? bpm : 120, firstBeatMs, beatgrid);
    const seg = structureSegments.find((s) => tMs >= s.start_ms && tMs < s.end_ms);
    const segPart = seg
      ? ` · ${SEGMENT_LABELS_PT[seg.label] ?? seg.label.toUpperCase()} (${Math.round(seg.confidence * 100)}%)`
      : "";
    const selectPart = hasTrack ? " · Arraste em área vazia: seleção múltipla" : "";
    onHoverInfo(`Bar ${formatBeatToBars(beat)}${segPart}${selectPart}`);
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
        onDoubleClick={handleDoubleClick}
        onContextMenu={handleContextMenu}
        onWheel={handleWheel}
      />
      {marqueeBox && (
        <div
          className="waveform-marquee-box"
          style={{
            left: marqueeBox.left,
            top: marqueeBox.top,
            width: marqueeBox.width,
            height: marqueeBox.height,
          }}
          aria-hidden="true"
        />
      )}
    </div>
  );
}
