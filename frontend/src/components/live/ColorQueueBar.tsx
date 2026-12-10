import { useState } from "react";
import { ArrowRight, Plus, Shuffle, Sparkles } from "lucide-react";
import { QUICK_SWATCHES, type LiveFullState } from "../../types/faria";
import { hexToRgb, rgbToHex } from "../../utils/music";

interface ColorQueueBarProps {
  liveState: LiveFullState | null;
  onSend: (payload: Record<string, unknown>) => void;
}

export function ColorQueueBar({ liveState, onSend }: ColorQueueBarProps) {
  const [pickColor, setPickColor] = useState("#900ce5");
  const queue = liveState?.controller.color_queue ?? [];
  const followCues = liveState?.engine.follow_cues ?? true;
  const randomOnTrack = liveState?.engine.random_on_track_change ?? false;
  const latencyMs = liveState?.engine.latency_ms ?? 0;

  return (
    <div className="live-bottom-bar">
      {/* Fila de Cores */}
      <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
        <div>
          <div className="session-section-label">Fila de Cores ({queue.length})</div>
          <div className="queue-strip">
            <input
              type="color"
              value={pickColor}
              onChange={(e) => setPickColor(e.target.value)}
              style={{
                width: 26,
                height: 24,
                padding: 1,
                background: "#141519",
                border: "1px solid var(--border-strong)",
                cursor: "pointer",
              }}
            />
            <button
              type="button"
              onClick={() => onSend({ action: "add_color_queue", color: hexToRgb(pickColor) })}
            >
              <Plus size={12} strokeWidth={2} />
              <span>Na Fila</span>
            </button>
            <button
              type="button"
              className="btn-accent"
              disabled={queue.length === 0}
              onClick={() => onSend({ action: "next_color" })}
            >
              <ArrowRight size={12} strokeWidth={2} />
              <span>Próxima</span>
            </button>

            <div style={{ display: "flex", gap: 4, marginLeft: 6 }}>
              {queue.length === 0 ? (
                <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                  Adicione cores para disparar em sequência
                </span>
              ) : (
                queue.map((rgb, idx) => (
                  <div
                    key={`${idx}-${rgb.join("-")}`}
                    className="queue-chip"
                    style={{ background: rgbToHex(rgb) }}
                    title="Clique para remover da fila"
                    onClick={() => onSend({ action: "remove_color_queue", index: idx })}
                  />
                ))
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Paleta Rápida Global (Stick + Beam juntos) */}
      <div>
        <div className="session-section-label">Cor Rápida (Todos)</div>
        <div className="swatch-strip">
          {QUICK_SWATCHES.map((sw) => {
            const hex = rgbToHex(sw);
            return (
              <button
                key={hex}
                type="button"
                className="color-swatch-btn"
                style={{ width: 22, height: 22, background: hex }}
                onClick={() => onSend({ action: "set_color", color: [...sw] })}
                title={`Aplicar ${hex} em todas as luminárias`}
              />
            );
          })}
        </div>
      </div>

      {/* Automação & Latência BLE */}
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0 }}>
        <button
          type="button"
          className={followCues ? "btn-active" : ""}
          onClick={() => onSend({ action: "set_follow_cues", value: !followCues })}
        >
          <Sparkles size={12} strokeWidth={1.8} />
          <span>Seguir TimeCues: {followCues ? "ON" : "OFF"}</span>
        </button>

        <button
          type="button"
          className={randomOnTrack ? "btn-active" : ""}
          onClick={() => onSend({ action: "set_random_on_track_change", value: !randomOnTrack })}
          title="Trocar cor e efeito automaticamente ao mudar de música"
        >
          <Shuffle size={12} strokeWidth={1.8} />
          <span>Auto Troca: {randomOnTrack ? "ON" : "OFF"}</span>
        </button>

        <label style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 11, color: "var(--text-secondary)" }}>
          <span>Latência BLE</span>
          <input
            type="number"
            min={-500}
            max={500}
            step={10}
            value={latencyMs}
            onChange={(e) => onSend({ action: "set_latency_ms", value: Number(e.target.value) })}
            className="mono"
            style={{ width: 64, textAlign: "right" }}
          />
          <span>ms</span>
        </label>
      </div>
    </div>
  );
}
