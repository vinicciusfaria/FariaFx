import { useState } from "react";
import { ArrowRight, Plus, Shuffle, Sparkles, X } from "lucide-react";
import { QUICK_SWATCHES, type LiveFullState } from "../../types/faria";
import { hexToRgb, rgbToHex } from "../../utils/music";

interface ColorQueueBarProps {
  liveState: LiveFullState | null;
  onSend: (payload: Record<string, unknown>) => void;
}

export function ColorQueueBar({ liveState, onSend }: ColorQueueBarProps) {
  const [pickColor, setPickColor] = useState("#900ce5");
  const queue = liveState?.controller.color_queue ?? [];
  const activeGlobalHex = rgbToHex(liveState?.controller.color ?? [144, 12, 229]);
  const followCues = liveState?.engine.follow_cues ?? true;
  const randomOnTrack = liveState?.engine.random_on_track_change ?? false;
  const latencyMs = liveState?.engine.latency_ms ?? 0;

  return (
    <div className="live-bottom-bar" aria-label="Fila de cores e automação">
      {/* Fila de Cores */}
      <div className="live-dock-group">
        <div className="session-section-label">Fila de Cores ({queue.length})</div>
        <div className="queue-strip">
          <input
            type="color"
            aria-label="Escolher cor para adicionar à fila"
            className="color-well"
            value={pickColor}
            onChange={(e) => setPickColor(e.target.value)}
          />
          <button
            type="button"
            className="btn-sm"
            onClick={() => onSend({ action: "add_color_queue", color: hexToRgb(pickColor) })}
          >
            <Plus size={12} strokeWidth={2.1} />
            <span>Na Fila</span>
          </button>
          <button
            type="button"
            className="btn-sm btn-accent"
            disabled={queue.length === 0}
            onClick={() => onSend({ action: "next_color" })}
          >
            <ArrowRight size={12} strokeWidth={2.1} />
            <span>Próxima</span>
          </button>

          <div style={{ display: "flex", alignItems: "center", gap: 5, marginLeft: 4 }}>
            {queue.length === 0 ? (
              <span style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                Adicione cores para disparar em sequência
              </span>
            ) : (
              queue.map((rgb, idx) => {
                const hex = rgbToHex(rgb);
                return (
                  <button
                    key={`${idx}-${rgb.join("-")}`}
                    type="button"
                    className="queue-chip"
                    style={{ background: hex }}
                    aria-label={`Remover cor ${hex} da fila`}
                    title="Clique para remover da fila"
                    onClick={() => onSend({ action: "remove_color_queue", index: idx })}
                  >
                    <span className="queue-chip-remove" aria-hidden="true">
                      <X size={11} strokeWidth={2.4} />
                    </span>
                  </button>
                );
              })
            )}
          </div>
        </div>
      </div>

      {/* Paleta Rápida Global (Stick + Beam juntos) */}
      <div className="live-dock-group">
        <div className="session-section-label">Cor Rápida (Todas)</div>
        <div className="swatch-strip">
          {QUICK_SWATCHES.map((sw) => {
            const hex = rgbToHex(sw);
            return (
              <button
                key={hex}
                type="button"
                className={`color-swatch-btn ${activeGlobalHex === hex ? "active" : ""}`}
                style={{ width: 22, height: 22, background: hex }}
                aria-label={`Aplicar cor ${hex} em todas as luminárias`}
                onClick={() => onSend({ action: "set_color", color: [...sw] })}
                title={`Aplicar ${hex} em todas as luminárias`}
              />
            );
          })}
        </div>
      </div>

      {/* Automação & Latência BLE */}
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0, flexWrap: "wrap" }}>
        <button
          type="button"
          className={`btn-sm ${followCues ? "btn-active" : ""}`}
          aria-pressed={followCues}
          onClick={() => onSend({ action: "set_follow_cues", value: !followCues })}
        >
          <Sparkles size={12} strokeWidth={1.9} />
          <span>TimeCues: {followCues ? "ON" : "OFF"}</span>
        </button>

        <button
          type="button"
          className={`btn-sm ${randomOnTrack ? "btn-active" : ""}`}
          aria-pressed={randomOnTrack}
          onClick={() => onSend({ action: "set_random_on_track_change", value: !randomOnTrack })}
          title="Trocar cor e efeito automaticamente ao mudar de música"
        >
          <Shuffle size={12} strokeWidth={1.9} />
          <span>Auto Troca: {randomOnTrack ? "ON" : "OFF"}</span>
        </button>

        <label
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            fontSize: 11.5,
            color: "var(--text-secondary)",
          }}
        >
          <span>Latência BLE</span>
          <input
            type="number"
            min={-500}
            max={500}
            step={10}
            value={latencyMs}
            onChange={(e) => onSend({ action: "set_latency_ms", value: Number(e.target.value) })}
            className="mono"
            style={{ width: 64, height: 24, textAlign: "right" }}
          />
          <span className="mono" style={{ fontSize: 10.5, color: "var(--text-muted)" }}>
            ms
          </span>
        </label>
      </div>
    </div>
  );
}
