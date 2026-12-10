import {
  AudioLines,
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

export function MasterStrip({ liveState, onSend }: MasterStripProps) {
  const ctrl = liveState?.controller;
  const isBlackout = ctrl?.is_blackout ?? false;
  const brightness = ctrl?.brightness ?? 80;
  const speed = ctrl?.speed ?? 75;
  const backlight = ctrl?.backlight_on ?? false;
  const soundReactive = ctrl?.sound_reactive_on ?? false;
  const isRescanning = ctrl?.is_rescanning ?? false;

  return (
    <section className="session-channel">
      <div className="session-channel-head master">
        <span style={{ fontWeight: 700, letterSpacing: "0.05em" }}>MASTER</span>
        <span className="mono" style={{ fontSize: 10.5, color: "var(--text-secondary)" }}>
          {ctrl?.active_look ?? "OFFLINE"}
        </span>
      </div>

      <div className="session-channel-body">
        <button
          type="button"
          className={`blackout-btn ${isBlackout ? "active" : ""}`}
          onClick={() => onSend({ action: "toggle_blackout" })}
        >
          <Power size={15} strokeWidth={2.2} />
          <span>{isBlackout ? "BLACKOUT ATIVO" : "BLACKOUT"}</span>
        </button>

        <div className="live-fader-box">
          <div className="live-fader-head">
            <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
              <Sun size={13} strokeWidth={1.8} />
              <span>Brilho Geral</span>
            </span>
            <span className="mono" style={{ fontWeight: 700, color: "var(--text-primary)" }}>
              {brightness}%
            </span>
          </div>
          <input
            type="range"
            className="daw-slider"
            min={0}
            max={100}
            value={brightness}
            onChange={(e) => onSend({ action: "set_brightness", level: Number(e.target.value) })}
          />
        </div>

        <div className="live-fader-box">
          <div className="live-fader-head">
            <span>Velocidade dos Efeitos</span>
            <span className="mono" style={{ fontWeight: 700, color: "var(--text-primary)" }}>
              {speed}%
            </span>
          </div>
          <input
            type="range"
            className="daw-slider"
            min={0}
            max={100}
            value={speed}
            onChange={(e) => onSend({ action: "set_speed", level: Number(e.target.value) })}
          />
        </div>

        <div>
          <div className="session-section-label">Transições de Set</div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6 }}>
            <button type="button" onClick={() => onSend({ action: "start_set" })}>
              <Sunrise size={13} strokeWidth={1.8} />
              <span>Start Set</span>
            </button>
            <button type="button" onClick={() => onSend({ action: "end_set" })}>
              <Sunset size={13} strokeWidth={1.8} />
              <span>End Set</span>
            </button>
          </div>
        </div>

        <div>
          <div className="session-section-label">Hardware JBL</div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <button
              type="button"
              className={backlight ? "btn-active" : ""}
              style={{ justifyContent: "space-between" }}
              onClick={() => onSend({ action: "toggle_backlight" })}
            >
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <Lamp size={13} strokeWidth={1.8} />
                <span>Luz Traseira (Stick)</span>
              </span>
              <span className="mono" style={{ fontSize: 10.5 }}>
                {backlight ? "ON" : "OFF"}
              </span>
            </button>

            <button
              type="button"
              className={soundReactive ? "btn-active" : ""}
              style={{ justifyContent: "space-between" }}
              onClick={() => onSend({ action: "toggle_sound_reactive" })}
            >
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <AudioLines size={13} strokeWidth={1.8} />
                <span>Reativo ao Som</span>
              </span>
              <span className="mono" style={{ fontSize: 10.5 }}>
                {soundReactive ? "ON" : "OFF"}
              </span>
            </button>

            <button
              type="button"
              disabled={isRescanning}
              onClick={() => onSend({ action: "rescan_devices" })}
            >
              <RefreshCw size={13} strokeWidth={1.8} />
              <span>{isRescanning ? "Buscando BLE..." : "Buscar Luminárias BLE"}</span>
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
