import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  AudioLines,
  Flame,
  Lamp,
  Lock,
  Power,
  RefreshCw,
  Sparkles,
  Sun,
  Zap,
} from "lucide-react";
import { BEAM_EFFECTS, EFFECT_LABELS_PT, QUICK_SWATCHES } from "../../types/faria";
import { hexToRgb, rgbToHex } from "../../utils/music";

interface RemoteState {
  controller: {
    active_look: string;
    stick_effect: string;
    beam_effect: string;
    color: [number, number, number];
    stick_color: [number, number, number];
    beam_color: [number, number, number];
    brightness: number;
    speed: number;
    color_queue: [number, number, number][];
    is_blackout: boolean;
    backlight_on: boolean;
    sound_reactive_on: boolean;
    is_rescanning: boolean;
    hardware_summary: {
      sticks_connected: number;
      sticks_total: number;
      beam_connected: number;
      beam_total: number;
    };
  };
  engine: {
    live_armed: boolean;
    follow_cues: boolean;
    random_on_track_change: boolean;
    latency_ms: number;
  };
  playback: {
    vdj_live: boolean;
    track: string;
    bar_label: string;
    is_playing: boolean;
    bpm: number;
    master_deck: number;
    bass_cut: boolean;
  };
  settings: {
    accent_color: string;
  };
}

const MOBILE_LOOKS = ["WARMUP", "BUILD", "DROP", "BREAK", "RAVE", "FUEGO", "STROBO", "SOLID"] as const;
const MOBILE_STICK_EFFECTS = ["STATIC", "NEON", "BOUNCE", "LOOP", "SWITCH", "TRIM", "FREEZE", "FLASH"] as const;

export function MobileRemoteApp() {
  const [pinInput, setPinInput] = useState(() => {
    const p = new URLSearchParams(window.location.search).get("pin");
    return p ? p.trim() : "";
  });
  const [token, setToken] = useState<string>("");
  const [authenticating, setAuthenticating] = useState<boolean>(() => {
    const p = new URLSearchParams(window.location.search).get("pin");
    return Boolean(p && p.trim().length >= 4);
  });
  const [authError, setAuthError] = useState<string>("");
  const [connected, setConnected] = useState(false);
  const [state, setState] = useState<RemoteState | null>(null);
  const wsRef = useRef<WebSocket | null>(null);

  const authenticate = useCallback(async (pin: string) => {
    setAuthError("");
    setAuthenticating(true);
    try {
      const resp = await fetch("/api/remote/auth", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pin: pin.trim() }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        setAuthError(data.error || "PIN inválido");
        return;
      }
      setToken(data.token);
    } catch {
      setAuthError("Sem conexão com o FariaFx na rede Wi-Fi");
    } finally {
      setAuthenticating(false);
    }
  }, []);

  // Auto-autentica quando o celular escaneia o QR Code (?pin=XXXXXX)
  useEffect(() => {
    const initialPin = new URLSearchParams(window.location.search).get("pin");
    if (initialPin && initialPin.trim().length >= 4) {
      authenticate(initialPin);
    }
  }, [authenticate]);

  useEffect(() => {
    if (!token) return;
    let closed = false;
    let timer: number | null = null;

    const connect = () => {
      if (closed) return;
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(`${proto}//${window.location.host}/ws/remote?token=${encodeURIComponent(token)}`);
      wsRef.current = ws;

      ws.onopen = () => setConnected(true);
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === "state" && msg.state) {
            const next = msg.state as RemoteState;
            setState(next);
            if (next.settings?.accent_color) {
              document.documentElement.style.setProperty("--accent", next.settings.accent_color);
            }
          }
        } catch {
          // Ignora
        }
      };
      ws.onclose = (ev) => {
        setConnected(false);
        if (ev.code === 4001) {
          setToken("");
          setAuthError("PIN alterado no computador. Escaneie o novo QR Code.");
          return;
        }
        if (!closed) {
          timer = window.setTimeout(connect, 1800);
        }
      };
      ws.onerror = () => ws.close();
    };

    connect();
    return () => {
      closed = true;
      if (timer !== null) window.clearTimeout(timer);
      wsRef.current?.close();
    };
  }, [token]);

  const send = (payload: Record<string, unknown>) => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(payload));
    }
  };

  if (!token) {
    return (
      <div className="remote-shell" style={{ justifyContent: "center" }}>
        <div className="remote-card" style={{ padding: 20 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 15, fontWeight: 700 }}>
            <Lock size={16} strokeWidth={1.8} color="var(--accent)" />
            <span>FariaFx Remote</span>
          </div>
          <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
            Digite o PIN de 6 dígitos exibido no Modo Live do computador ou escaneie o QR Code.
          </div>
          <input
            type="text"
            inputMode="numeric"
            maxLength={6}
            placeholder="000000"
            value={pinInput}
            onChange={(e) => setPinInput(e.target.value)}
            className="mono"
            style={{ fontSize: 22, textAlign: "center", letterSpacing: "0.25em", padding: 10 }}
          />
          {authError && <div style={{ color: "var(--status-err)", fontSize: 12 }}>{authError}</div>}
          <button
            type="button"
            className="btn-accent remote-touch-btn"
            disabled={authenticating}
            onClick={() => authenticate(pinInput)}
          >
            <span>{authenticating ? "Conectando..." : "Conectar ao Palco"}</span>
          </button>
        </div>
      </div>
    );
  }

  const ctrl = state?.controller;
  const pb = state?.playback;
  const eng = state?.engine;

  return (
    <div className="remote-shell">
      {/* Cabeçalho compacto */}
      <div className="remote-card" style={{ gap: 6 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 7, fontWeight: 700, fontSize: 13 }}>
            <span className="brand-dot" />
            <span>FARIAFX REMOTE</span>
          </div>
          <div className="status-chip">
            <span className={`status-dot ${connected ? "connected" : "error"}`} />
            <span>{connected ? "Conectado" : "Reconectando"}</span>
          </div>
        </div>
        <div style={{ fontSize: 11.5, color: "var(--text-secondary)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
          {pb?.track || "Modo manual (sem faixa no VirtualDJ)"}
        </div>
        <div className="mono" style={{ fontSize: 11, color: "var(--text-muted)", display: "flex", justifyContent: "space-between" }}>
          <span>
            Sticks: {ctrl?.hardware_summary.sticks_connected ?? 0} | Beam: {ctrl?.hardware_summary.beam_connected ?? 0}
          </span>
          <span>
            {pb && pb.bpm > 0 ? `${pb.bpm.toFixed(1)} BPM · Bar ${pb.bar_label}` : "Manual"}
          </span>
        </div>
      </div>

      {/* Blackout & Dimmer */}
      <div className="remote-card">
        <button
          type="button"
          className={`blackout-btn ${ctrl?.is_blackout ? "active" : ""}`}
          style={{ height: 54 }}
          onClick={() => send({ action: "toggle_blackout" })}
        >
          <Power size={16} strokeWidth={2.2} />
          <span>{ctrl?.is_blackout ? "BLACKOUT ATIVO" : "BLACKOUT"}</span>
        </button>

        <div className="live-fader-box">
          <div className="live-fader-head">
            <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
              <Sun size={13} />
              <span>Brilho</span>
            </span>
            <span className="mono">{ctrl?.brightness ?? 80}%</span>
          </div>
          <input
            type="range"
            className="daw-slider"
            min={0}
            max={100}
            value={ctrl?.brightness ?? 80}
            onChange={(e) => send({ action: "set_brightness", level: Number(e.target.value) })}
          />
        </div>

        <div className="live-fader-box">
          <div className="live-fader-head">
            <span>Velocidade</span>
            <span className="mono">{ctrl?.speed ?? 75}%</span>
          </div>
          <input
            type="range"
            className="daw-slider"
            min={0}
            max={100}
            value={ctrl?.speed ?? 75}
            onChange={(e) => send({ action: "set_speed", level: Number(e.target.value) })}
          />
        </div>
      </div>

      {/* Cores Rápidas */}
      <div className="remote-card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <span className="session-section-label" style={{ margin: 0 }}>Cor Global</span>
          <input
            type="color"
            value={rgbToHex(ctrl?.color ?? [144, 12, 229])}
            onChange={(e) => send({ action: "set_color", color: hexToRgb(e.target.value) })}
            style={{ width: 42, height: 28, padding: 1, background: "#141519", border: "1px solid var(--border-strong)" }}
          />
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(5, 1fr)", gap: 8 }}>
          {QUICK_SWATCHES.map((sw) => {
            const hex = rgbToHex(sw);
            return (
              <button
                key={hex}
                type="button"
                style={{
                  height: 36,
                  background: hex,
                  border: "1px solid rgba(255,255,255,0.28)",
                  borderRadius: 4,
                }}
                onClick={() => send({ action: "set_color", color: [...sw] })}
              />
            );
          })}
          <button
            type="button"
            className="btn-accent"
            style={{ height: 36 }}
            disabled={(ctrl?.color_queue.length ?? 0) === 0}
            onClick={() => send({ action: "next_color" })}
            title="Próxima cor da fila"
          >
            <ArrowRight size={15} />
          </button>
        </div>
      </div>

      {/* Looks Rápidos */}
      <div className="remote-card">
        <div className="session-section-label" style={{ margin: 0 }}>Cenas / Looks</div>
        <div className="remote-touch-grid">
          {MOBILE_LOOKS.map((look) => (
            <button
              key={look}
              type="button"
              className={`remote-touch-btn ${ctrl?.active_look === look ? "btn-active" : ""}`}
              onClick={() => send({ action: "apply_look", look })}
            >
              {look === "FUEGO" && <Flame size={14} />}
              {look === "STROBO" && <Zap size={14} />}
              <span>{look}</span>
            </button>
          ))}
        </div>
      </div>

      {/* Efeitos Stick & Beam */}
      <div className="remote-card">
        <div className="session-section-label" style={{ margin: 0 }}>Efeito Stick</div>
        <div className="remote-touch-grid">
          {MOBILE_STICK_EFFECTS.map((eff) => (
            <button
              key={eff}
              type="button"
              className={`remote-touch-btn ${ctrl?.stick_effect === eff ? "btn-active" : ""}`}
              onClick={() => send({ action: "set_stick_effect", effect: eff })}
            >
              <span>{EFFECT_LABELS_PT[eff] ?? eff}</span>
            </button>
          ))}
        </div>

        <div className="session-section-label" style={{ margin: "6px 0 0" }}>Efeito Beam</div>
        <div className="remote-touch-grid">
          {BEAM_EFFECTS.map((eff) => (
            <button
              key={eff}
              type="button"
              className={`remote-touch-btn ${ctrl?.beam_effect === eff ? "btn-active" : ""}`}
              onClick={() => send({ action: "set_beam_effect", effect: eff })}
            >
              <span>{EFFECT_LABELS_PT[eff] ?? eff}</span>
            </button>
          ))}
        </div>
      </div>

      {/* Opções Rápidas */}
      <div className="remote-card">
        <div className="remote-touch-grid">
          <button
            type="button"
            className={`remote-touch-btn ${eng?.follow_cues ? "btn-active" : ""}`}
            onClick={() => send({ action: "set_follow_cues", value: !(eng?.follow_cues ?? true) })}
          >
            <Sparkles size={14} />
            <span>TimeCues: {eng?.follow_cues ? "ON" : "OFF"}</span>
          </button>
          <button
            type="button"
            className={`remote-touch-btn ${ctrl?.backlight_on ? "btn-active" : ""}`}
            onClick={() => send({ action: "toggle_backlight" })}
          >
            <Lamp size={14} />
            <span>Traseira: {ctrl?.backlight_on ? "ON" : "OFF"}</span>
          </button>
          <button
            type="button"
            className={`remote-touch-btn ${ctrl?.sound_reactive_on ? "btn-active" : ""}`}
            onClick={() => send({ action: "toggle_sound_reactive" })}
          >
            <AudioLines size={14} />
            <span>Som: {ctrl?.sound_reactive_on ? "ON" : "OFF"}</span>
          </button>
          <button
            type="button"
            className="remote-touch-btn"
            disabled={ctrl?.is_rescanning}
            onClick={() => send({ action: "rescan_devices" })}
          >
            <RefreshCw size={14} />
            <span>Buscar BLE</span>
          </button>
        </div>
      </div>
    </div>
  );
}
