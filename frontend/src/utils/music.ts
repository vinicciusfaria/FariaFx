import type { BeatGridMarker } from "../types/faria";

export function rgbToHex(rgb: readonly [number, number, number]): string {
  const toHex = (n: number) =>
    Math.max(0, Math.min(255, Math.round(n)))
      .toString(16)
      .padStart(2, "0");
  return `#${toHex(rgb[0])}${toHex(rgb[1])}${toHex(rgb[2])}`;
}

export function hexToRgb(hex: string): [number, number, number] {
  const clean = hex.replace("#", "").trim();
  if (clean.length !== 6) return [144, 12, 229];
  const r = parseInt(clean.slice(0, 2), 16);
  const g = parseInt(clean.slice(2, 4), 16);
  const b = parseInt(clean.slice(4, 6), 16);
  if (Number.isNaN(r) || Number.isNaN(g) || Number.isNaN(b)) return [144, 12, 229];
  return [r, g, b];
}

export function normalizeBeatGridMarkers(
  rawMarkers: readonly Partial<BeatGridMarker>[] | undefined | null,
  fallbackBpm = 120,
  fallbackFirstBeatMs = 0,
): BeatGridMarker[] {
  if (!rawMarkers || rawMarkers.length === 0) {
    const effBpm = fallbackBpm > 0 ? fallbackBpm : 120;
    return [{ time_ms: fallbackFirstBeatMs || 0, bpm: effBpm, beat_pos: 0 }];
  }
  const sorted = rawMarkers
    .filter((m) => m && Number.isFinite(Number(m.time_ms)))
    .map((m) => ({
      time_ms: Number(m.time_ms),
      bpm: Number(m.bpm) > 0 ? Number(m.bpm) : 0,
      beat_pos: 0,
      ...(m.source ? { source: m.source } : {}),
    }))
    .sort((a, b) => a.time_ms - b.time_ms);

  if (sorted.length === 0) {
    const effBpm = fallbackBpm > 0 ? fallbackBpm : 120;
    return [{ time_ms: fallbackFirstBeatMs || 0, bpm: effBpm, beat_pos: 0 }];
  }
  const seedBpm =
    sorted.find((m) => m.bpm > 0)?.bpm ?? (fallbackBpm > 0 ? fallbackBpm : 120);
  let curBpm = seedBpm;
  const deduped: BeatGridMarker[] = [];
  for (const m of sorted) {
    const b = m.bpm > 0 ? m.bpm : curBpm;
    curBpm = b;
    const item: BeatGridMarker = {
      time_ms: Math.round(m.time_ms * 1000) / 1000,
      bpm: b,
      beat_pos: 0,
      ...(m.source ? { source: m.source } : {}),
    };
    if (deduped.length > 0 && Math.abs(item.time_ms - deduped[deduped.length - 1].time_ms) < 15) {
      deduped[deduped.length - 1] = item;
    } else {
      deduped.push(item);
    }
  }
  deduped[0].beat_pos = 0;
  for (let i = 1; i < deduped.length; i++) {
    const prev = deduped[i - 1];
    const dtMs = deduped[i].time_ms - prev.time_ms;
    const elapsed = (dtMs / 60000) * prev.bpm;
    if (elapsed <= 0.5) {
      deduped[i].beat_pos = prev.beat_pos + Math.max(0.01, elapsed);
    } else {
      deduped[i].beat_pos = Math.max(
        Math.round(prev.beat_pos) + 1,
        Math.round(prev.beat_pos + elapsed),
      );
    }
  }
  return deduped;
}

interface BeatGridPiece {
  t0: number;
  t1: number;
  b0: number;
  b1: number;
}

function buildBeatGridPieces(markers: BeatGridMarker[]): BeatGridPiece[] {
  const pieces: BeatGridPiece[] = [];
  for (let i = 0; i < markers.length - 1; i++) {
    const a = markers[i];
    const b = markers[i + 1];
    if (b.time_ms <= a.time_ms) continue;
    if (b.beat_pos - a.beat_pos <= 1.0 + 1e-9 || a.bpm <= 0) {
      pieces.push({ t0: a.time_ms, t1: b.time_ms, b0: a.beat_pos, b1: b.beat_pos });
      continue;
    }
    const pMid = b.beat_pos - 1.0;
    const tMid = a.time_ms + ((pMid - a.beat_pos) * 60000) / a.bpm;
    if (tMid <= a.time_ms + 1e-3 || tMid >= b.time_ms - 1e-3) {
      pieces.push({ t0: a.time_ms, t1: b.time_ms, b0: a.beat_pos, b1: b.beat_pos });
    } else {
      pieces.push({ t0: a.time_ms, t1: tMid, b0: a.beat_pos, b1: pMid });
      pieces.push({ t0: tMid, t1: b.time_ms, b0: pMid, b1: b.beat_pos });
    }
  }
  return pieces;
}

export function getBpmAtTimeMs(
  timeMs: number,
  bpm: number,
  beatgrid?: readonly BeatGridMarker[] | null,
): number {
  const effBpm = bpm > 0 ? bpm : 120;
  if (!beatgrid || beatgrid.length === 0) return effBpm;
  const markers = normalizeBeatGridMarkers(beatgrid, effBpm, beatgrid[0]?.time_ms ?? 0);
  let active = markers[0].bpm;
  for (const m of markers) {
    if (timeMs + 1e-6 >= m.time_ms) {
      active = m.bpm;
    } else {
      break;
    }
  }
  return active;
}

export function timeMsToBeat(
  timeMs: number,
  bpm: number,
  firstBeatMs = 0,
  beatgrid?: readonly BeatGridMarker[] | null,
): number {
  const effBpm = bpm > 0 ? bpm : 120;
  if (!beatgrid || beatgrid.length <= 1) {
    const marker0 = beatgrid && beatgrid.length === 1 ? beatgrid[0] : null;
    const mBpm = marker0 && marker0.bpm > 0 ? marker0.bpm : effBpm;
    const mFb = marker0 ? marker0.time_ms : firstBeatMs || 0;
    return ((timeMs - mFb) / 60000) * mBpm;
  }
  const markers = normalizeBeatGridMarkers(beatgrid, effBpm, firstBeatMs);
  const first = markers[0];
  if (timeMs <= first.time_ms) {
    return first.beat_pos + ((timeMs - first.time_ms) / 60000) * first.bpm;
  }
  const last = markers[markers.length - 1];
  if (timeMs >= last.time_ms) {
    return last.beat_pos + ((timeMs - last.time_ms) / 60000) * last.bpm;
  }
  const pieces = buildBeatGridPieces(markers);
  for (const p of pieces) {
    if (timeMs <= p.t1 + 1e-9) {
      const ratio = (timeMs - p.t0) / Math.max(1e-6, p.t1 - p.t0);
      return p.b0 + ratio * (p.b1 - p.b0);
    }
  }
  return last.beat_pos;
}

export function beatToTimeMs(
  beatPos: number,
  bpm: number,
  firstBeatMs = 0,
  beatgrid?: readonly BeatGridMarker[] | null,
): number {
  const effBpm = bpm > 0 ? bpm : 120;
  if (!beatgrid || beatgrid.length <= 1) {
    const marker0 = beatgrid && beatgrid.length === 1 ? beatgrid[0] : null;
    const mBpm = marker0 && marker0.bpm > 0 ? marker0.bpm : effBpm;
    const mFb = marker0 ? marker0.time_ms : firstBeatMs || 0;
    return Math.round(mFb + (beatPos * 60000) / mBpm);
  }
  const markers = normalizeBeatGridMarkers(beatgrid, effBpm, firstBeatMs);
  const first = markers[0];
  if (beatPos <= first.beat_pos) {
    return Math.round(first.time_ms + ((beatPos - first.beat_pos) * 60000) / first.bpm);
  }
  const last = markers[markers.length - 1];
  if (beatPos >= last.beat_pos) {
    return Math.round(last.time_ms + ((beatPos - last.beat_pos) * 60000) / last.bpm);
  }
  const pieces = buildBeatGridPieces(markers);
  for (const p of pieces) {
    if (beatPos <= p.b1 + 1e-9) {
      const ratio = (beatPos - p.b0) / Math.max(1e-9, p.b1 - p.b0);
      return Math.round(p.t0 + ratio * (p.t1 - p.t0));
    }
  }
  return Math.round(last.time_ms);
}

export function snapBeat(beatPos: number, subdivision = 1): number {
  const step = subdivision > 0 ? subdivision : 1;
  const snapped = Math.round(beatPos / step) * step;
  return Math.abs(snapped) < 1e-9 ? 0 : snapped;
}

export function formatBeatToBars(beatPos: number): string {
  if (!Number.isFinite(beatPos)) return "1.1";
  const isNeg = beatPos < -1e-6;
  const absBeat = Math.abs(Math.round(beatPos));
  const bars = Math.floor(absBeat / 4) + 1;
  const beats = (absBeat % 4) + 1;
  return `${isNeg ? "-" : ""}${bars}.${beats}`;
}

export function parseBarsToBeat(barStr: string): number | null {
  const s = barStr.trim();
  if (!s) return null;
  if (!s.includes(".")) {
    const val = Number(s);
    return Number.isFinite(val) ? val : null;
  }
  const isNeg = s.startsWith("-");
  const cleaned = isNeg ? s.slice(1).trim() : s;
  const parts = cleaned.split(".");
  if (parts.length !== 2) return null;
  const bars = parseInt(parts[0], 10);
  const beats = parseInt(parts[1], 10);
  if (Number.isNaN(bars) || Number.isNaN(beats) || bars < 1 || beats < 1 || beats > 4) {
    return null;
  }
  const total = (bars - 1) * 4 + (beats - 1);
  return isNeg ? -total : total;
}

export function formatSceneStepBars(stepBeats: number): string {
  const safe = Number.isFinite(stepBeats) && stepBeats > 0 ? stepBeats : 4;
  const bars = safe / 4;
  if (Math.abs(bars - 1) < 0.01) return "1 Bar";
  if (Math.abs(bars - Math.round(bars)) < 0.01) {
    return `${Math.round(bars)} Bars`;
  }
  if (Math.abs(bars - 0.5) < 0.01) return "1/2 Bar";
  if (Math.abs(bars - 0.25) < 0.01) return "1/4 Bar";
  if (Math.abs(bars - 0.125) < 0.01) return "1/8 Bar";
  return `${Number(bars.toFixed(2))} Bar`;
}

export function formatDurationInBars(startBeat: number, endBeat: number): string {
  const bars = Math.max(0, (endBeat - startBeat) / 4);
  const rounded =
    Math.abs(bars - Math.round(bars)) < 0.01 ? Math.round(bars) : Number(bars.toFixed(2));
  return `${rounded} ${rounded === 1 ? "Bar" : "Bars"}`;
}

export function formatMsToTimecode(ms: number, includeMs = false): string {
  const safe = Math.max(0, Math.round(ms));
  const totalSec = Math.floor(safe / 1000);
  const remMs = safe % 1000;
  const minutes = Math.floor(totalSec / 60);
  const seconds = totalSec % 60;
  const mm = String(minutes).padStart(2, "0");
  const ss = String(seconds).padStart(2, "0");
  if (includeMs) {
    return `${mm}:${ss}.${String(remMs).padStart(3, "0")}`;
  }
  return `${mm}:${ss}.${Math.floor(remMs / 100)}`;
}

/**
 * Converte as 3 bandas espectrais [low, mid, high] (0..255) em cor RGB estilo Rekordbox:
 * - Low (graves/kick): vermelho/laranja quente
 * - Mid (vocais/synths/caixa): verde/âmbar vivo
 * - High (hi-hats/brilho): azul-ciano/branco nítido
 */
export function spectralBandsToCss(low: number, mid: number, high: number, alpha = 1): string {
  const l = Math.pow(low / 255, 0.85);
  const m = Math.pow(mid / 255, 0.9);
  const h = Math.pow(high / 255, 0.95);
  const sum = l + m + h + 0.0001;

  const wl = l / sum;
  const wm = m / sum;
  const wh = h / sum;

  // Paleta espectral equilibrada de alta legibilidade sobre fundo escuro
  const r = Math.min(255, Math.round(wl * 245 + wm * 165 + wh * 95));
  const g = Math.min(255, Math.round(wl * 72 + wm * 225 + wh * 205));
  const b = Math.min(255, Math.round(wl * 42 + wm * 92 + wh * 255));

  return alpha >= 0.99 ? `rgb(${r},${g},${b})` : `rgba(${r},${g},${b},${alpha.toFixed(2)})`;
}

export function decodeBase64ToUint8(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) {
    out[i] = bin.charCodeAt(i);
  }
  return out;
}

export interface AutomationPointLike {
  beat_pos: number;
  value: number;
  curve: number;
}

export interface AutomationLanesLike<T extends AutomationPointLike = { beat_pos: number; value: number; curve: number }> {
  global: T[];
  stick: T[];
  beam: T[];
}

export const EMPTY_AUTOMATION_LANES: AutomationLanesLike = {
  global: [],
  stick: [],
  beam: [],
};

export function normalizeAutomationLanes(
  raw: AutomationLanesLike | readonly AutomationPointLike[] | undefined | null,
): AutomationLanesLike {
  if (!raw) {
    return { global: [], stick: [], beam: [] };
  }
  if (Array.isArray(raw)) {
    return {
      global: normalizeAutomationPoints(raw),
      stick: [],
      beam: [],
    };
  }
  const obj = raw as Partial<AutomationLanesLike>;
  return {
    global: normalizeAutomationPoints(obj.global),
    stick: normalizeAutomationPoints(obj.stick),
    beam: normalizeAutomationPoints(obj.beam),
  };
}

export function evaluateEffectiveDeviceBrightnessPct(
  lanes: AutomationLanesLike | undefined | null,
  device: "stick" | "beam",
  beatPos: number,
): number | null {
  if (!lanes) return null;
  const gVal = lanes.global.length > 0 ? evaluateBrightnessAutomation(lanes.global, beatPos) : null;
  const dPts = device === "stick" ? lanes.stick : lanes.beam;
  const dVal = dPts.length > 0 ? evaluateBrightnessAutomation(dPts, beatPos) : null;
  if (gVal === null && dVal === null) return null;
  const gFactor = gVal !== null ? gVal / 100 : 1;
  const dFactor = dVal !== null ? dVal / 100 : 1;
  return Math.max(0, Math.min(100, gFactor * dFactor * 100));
}

/**
 * Normaliza pontos de automação de brilho (0..100%, curve -1..1),
 * mantendo ordenação estável por beat_pos e até 2 pontos no mesmo beat (degrau vertical).
 */
export function normalizeAutomationPoints<T extends AutomationPointLike>(
  rawPoints: readonly T[] | undefined | null,
): { beat_pos: number; value: number; curve: number }[] {
  if (!rawPoints || rawPoints.length === 0) return [];
  const parsed: { beat_pos: number; idx: number; value: number; curve: number }[] = [];
  for (let i = 0; i < rawPoints.length; i++) {
    const raw = rawPoints[i];
    if (!raw) continue;
    const b = Number(raw.beat_pos);
    const v = Number(raw.value);
    const c = Number(raw.curve ?? 0);
    if (!Number.isFinite(b) || !Number.isFinite(v) || !Number.isFinite(c)) continue;
    const beatClean = Math.abs(b) < 1e-9 ? 0 : Math.round(b * 10000) / 10000;
    const valClean = Math.round(Math.max(0, Math.min(100, v)) * 100) / 100;
    const curveClean = Math.round(Math.max(-1, Math.min(1, c)) * 10000) / 10000;
    parsed.push({ beat_pos: beatClean, idx: i, value: valClean, curve: curveClean });
  }
  parsed.sort((a, b) => a.beat_pos - b.beat_pos || a.idx - b.idx);

  const deduped: { beat_pos: number; value: number; curve: number }[] = [];
  for (const item of parsed) {
    const last = deduped[deduped.length - 1];
    if (
      last &&
      Math.abs(last.beat_pos - item.beat_pos) < 1e-4 &&
      Math.abs(last.value - item.value) < 1e-2
    ) {
      last.curve = item.curve;
      continue;
    }
    const prev2 = deduped[deduped.length - 2];
    if (
      last &&
      prev2 &&
      Math.abs(last.beat_pos - item.beat_pos) < 1e-4 &&
      Math.abs(prev2.beat_pos - item.beat_pos) < 1e-4
    ) {
      deduped[deduped.length - 1] = {
        beat_pos: item.beat_pos,
        value: item.value,
        curve: item.curve,
      };
      continue;
    }
    deduped.push({
      beat_pos: item.beat_pos,
      value: item.value,
      curve: item.curve,
    });
  }
  return deduped;
}

/**
 * Avalia o nível da curva de automação (0..100%) em beatPos.
 * Deve espelhar exatamente models.evaluate_brightness_automation no backend:
 * curve > 0 arqueia visualmente para cima; curve < 0 arqueia para baixo.
 */
export function evaluateBrightnessAutomation(
  points: readonly AutomationPointLike[] | undefined | null,
  beatPos: number,
): number | null {
  if (!points || points.length === 0) return null;
  if (points.length === 1) return points[0].value;
  if (beatPos <= points[0].beat_pos) return points[0].value;
  const last = points[points.length - 1];
  if (beatPos >= last.beat_pos) return last.value;

  for (let i = 0; i < points.length - 1; i++) {
    const p0 = points[i];
    const p1 = points[i + 1];
    const b0 = p0.beat_pos;
    const b1 = p1.beat_pos;
    const v0 = p0.value;
    const v1 = p1.value;
    if (beatPos < b0 - 1e-9) return v0;
    if (Math.abs(b1 - b0) <= 1e-7) {
      if (beatPos <= b1 + 1e-9) continue;
    }
    if (beatPos <= b1 + 1e-9) {
      const u = Math.max(0, Math.min(1, (beatPos - b0) / Math.max(1e-9, b1 - b0)));
      const curve = Math.max(-1, Math.min(1, p0.curve || 0));
      let w: number;
      if (Math.abs(curve) < 1e-4 || Math.abs(v1 - v0) < 1e-6) {
        w = u;
      } else {
        const direction = v1 >= v0 ? 1 : -1;
        const exponent = Math.pow(3.5, -(curve * direction));
        w = Math.pow(u, exponent);
      }
      return Math.max(0, Math.min(100, v0 + (v1 - v0) * w));
    }
  }
  return last.value;
}
