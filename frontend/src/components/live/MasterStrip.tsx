import {
  AudioLines,
  Gauge,
  Lamp,
  Power,
  RefreshCw,
  Sun,
  Sunrise,
  Sunset,
} from "lucide-react";
import type { LiveFullState } from "../../types/faria";

interface MasterStripProps {
  liveState: LiveFullState | null;
  onSend: (payload: Record<string, unknown>) => void;
}

function sliderTrackStyle(pct: number): React.CSSProperties {
  const clamped = Math.max(0, Math.min(100, pct));
  return {
    background: `linear-gradient(90deg, var(--accent) 0%, var(--accent) ${clamped}%, var(--bg-well) ${clamped}%, var(--bg-well) 100%)`,
  };
}

export function MasterStrip({ liveState, onSend }: MasterStripProps) {
  const ctrl = liveState?.controller;
  const isBlackout = ctrl?.is_blackout ?? false;
  const brightness = ctrl?.brightness ?? 80;
  const speed = ctrl?.speed ?? 75;
  const backlight = ctrl?.backlight_on ?? true;
  const soundReactive = ctrl?.sound_reactive_on ?? false;
  const isRescanning = ctrl?.is_rescanning ?? false;

  return (
    <section className="session-channel" aria-label="Canal Master">
      <div className="session-channel-head master">
        <div className="channel-title-group">
          <span>Master</span>
        </div>
        <span className="channel-state-pill">{ctrl?.active_look || "MANUAL"}</span>
      </div>

      <div className="session-channel-body">
        <div className="channel-section">
          <button
            type="button"
            className={`blackout-btn ${isBlackout ? "active" : ""}`}
            aria-pressed={isBlackout}
            onClick={() => onSend({ action: "toggle_blackout" })}
          >
            <Power size={15} strokeWidth={2.3} />
            <span>{isBlackout ? "BLACKOUT ATIVO" : "BLACKOUT"}</span>
          </button>
        </div>

        <div className="channel-section">
          <div className="fader-block">
            <div className="live-fader-head">
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <Sun size={13} strokeWidth={1.85} color="var(--text-secondary)" />
                <span>Brilho Geral</span>
              </span>
              <span className="fader-value">{brightness}%</span>
            </div>
            <input
              type="range"
              aria-label="Brilho geral das luminárias"
              className="daw-slider"
              style={sliderTrackStyle(brightness)}
              min={0}
              max={100}
              value={brightness}
              onChange={(e) => onSend({ action: "set_brightness", level: Number(e.target.value) })}
            />
            <div className="fader-scale" aria-hidden="true">
              <span>0</span>
              <span>25</span>
              <span>50</span>
              <span>75</span>
              <span>100</span>
            </div>
          </div>

          <div className="fader-block" style={{ marginTop: 8 }}>
            <div className="live-fader-head">
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <Gauge size={13} strokeWidth={1.85} color="var(--text-secondary)" />
                <span>Velocidade</span>
              </span>
              <span className="fader-value">{speed}%</span>
            </div>
            <input
              type="range"
              aria-label="Velocidade dos efeitos"
              className="daw-slider"
              style={sliderTrackStyle(speed)}
              min={0}
              max={100}
              value={speed}
              onChange={(e) => onSend({ action: "set_speed", level: Number(e.target.value) })}
            />
            <div className="fader-scale" aria-hidden="true">
              <span>0</span>
              <span>25</span>
              <span>50</span>
              <span>75</span>
              <span>100</span>
            </div>
          </div>
        </div>

        <div className="channel-section">
          <div className="session-section-label">Transições de Set</div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6 }}>
            <button type="button" onClick={() => onSend({ action: "start_set" })}>
              <Sunrise size={13} strokeWidth={1.85} />
              <span>Start Set</span>
            </button>
            <button type="button" onClick={() => onSend({ action: "end_set" })}>
              <Sunset size={13} strokeWidth={1.85} />
              <span>End Set</span>
            </button>
          </div>
        </div>

        <div className="channel-section">
          <div className="session-section-label">Hardware JBL</div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <button
              type="button"
              className={`hw-toggle-row ${backlight ? "btn-active" : ""}`}
              aria-pressed={backlight}
              onClick={() => onSend({ action: "toggle_backlight" })}
            >
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <Lamp size={13} strokeWidth={1.85} />
                <span>Luz Traseira (Stick)</span>
              </span>
              <span className={`state-tag ${backlight ? "on" : ""}`}>
                {backlight ? "ON" : "OFF"}
              </span>
            </button>

            <button
              type="button"
              className={`hw-toggle-row ${soundReactive ? "btn-active" : ""}`}
              aria-pressed={soundReactive}
              onClick={() => onSend({ action: "toggle_sound_reactive" })}
            >
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <AudioLines size={13} strokeWidth={1.85} />
                <span>Reativo ao Som</span>
              </span>
              <span className={`state-tag ${soundReactive ? "on" : ""}`}>
                {soundReactive ? "ON" : "OFF"}
              </span>
            </button>

            <button
              type="button"
              style={{ width: "100%", height: 32 }}
              disabled={isRescanning}
              onClick={() => onSend({ action: "rescan_devices" })}
            >
              <RefreshCw size={13} strokeWidth={1.85} />
              <span>{isRescanning ? "Buscando BLE..." : "Buscar Luminárias BLE"}</span>
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
