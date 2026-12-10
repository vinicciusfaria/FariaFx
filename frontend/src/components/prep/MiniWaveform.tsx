import { useEffect, useRef } from "react";
import type { WaveformColorMode } from "../../types/faria";
import { decodeBase64ToUint8, spectralBandsToCss } from "../../utils/music";

interface MiniWaveformProps {
  overviewB64?: string | null;
  colorMode: WaveformColorMode;
}

export function MiniWaveform({ overviewB64, colorMode }: MiniWaveformProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    if (!overviewB64) {
      ctx.fillStyle = "#262932";
      ctx.fillRect(0, Math.floor(h / 2), w, 1);
      return;
    }

    try {
      const bytes = decodeBase64ToUint8(overviewB64);
      const bins = Math.floor(bytes.length / 4);
      if (bins <= 0) return;
      const mid = h / 2;

      for (let x = 0; x < w; x++) {
        const idx = Math.min(bins - 1, Math.floor((x / w) * bins));
        const off = idx * 4;
        const amp = bytes[off] / 255;
        const barH = Math.max(1, amp * (h * 0.88));
        ctx.fillStyle =
          colorMode === "rgb"
            ? spectralBandsToCss(bytes[off + 1], bytes[off + 2], bytes[off + 3], 0.9)
            : "#8e96a8";
        ctx.fillRect(x, mid - barH / 2, 1, barH);
      }
    } catch {
      ctx.fillStyle = "#262932";
      ctx.fillRect(0, Math.floor(h / 2), w, 1);
    }
  }, [overviewB64, colorMode]);

  return (
    <canvas
      ref={canvasRef}
      width={108}
      height={18}
      style={{ display: "block", width: 108, height: 18, borderRadius: 2, background: "#111216" }}
    />
  );
}
