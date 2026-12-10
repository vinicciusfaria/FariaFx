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

export function timeMsToBeat(timeMs: number, bpm: number, firstBeatMs = 0): number {
  const effBpm = bpm > 0 ? bpm : 120;
  return ((timeMs - (firstBeatMs || 0)) / 60000) * effBpm;
}

export function beatToTimeMs(beatPos: number, bpm: number, firstBeatMs = 0): number {
  const effBpm = bpm > 0 ? bpm : 120;
  return Math.round((firstBeatMs || 0) + (beatPos * 60000) / effBpm);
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
