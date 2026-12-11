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
      ctx.fillStyle = "#262b38";
      ctx.fillRect(2, Math.floor(h / 2), w - 4, 1);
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
            ? spectralBandsToCss(bytes[off + 1], bytes[off + 2], bytes[off + 3], 0.92)
            : "#949db3";
        ctx.fillRect(x, mid - barH / 2, 1, barH);
      }
    } catch {
      ctx.fillStyle = "#262b38";
      ctx.fillRect(2, Math.floor(h / 2), w - 4, 1);
    }
  }, [overviewB64, colorMode]);

  return (
    <canvas
      ref={canvasRef}
      width={106}
      height={18}
      style={{
        display: "block",
        width: 106,
        height: 18,
        borderRadius: 3,
        background: "#0e1016",
        border: "1px solid #20242f",
      }}
    />
  );
}
