import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  AudioLines,
  Gauge,
  Lamp,
  Lock,
  Power,
  RefreshCw,
  Sparkles,
  Sun,
} from "lucide-react";
import {
  BEAM_EFFECTS,
  EFFECT_LABELS_PT,
  QUICK_SWATCHES,
  STICK_MONO_EFFECTS,
  STICK_SECONDARY_AUTO_EFFECTS,
  STICK_THEMATIC_EFFECTS,
  normalizeUiEffect,
} from "../../types/faria";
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

function sliderTrackStyle(pct: number): React.CSSProperties {
  const clamped = Math.max(0, Math.min(100, pct));
  return {
    background: `linear-gradient(90deg, var(--accent) 0%, var(--accent) ${clamped}%, var(--bg-well) ${clamped}%, var(--bg-well) 100%)`,
  };
}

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
        setAuthError(data.error || "PIN inválido. Confira os 6 dígitos no Modo Live do computador.");
        return;
      }
      setToken(data.token);
    } catch {
      setAuthError("Sem conexão com o FariaFx na rede Wi-Fi. Verifique se o computador e o celular estão na mesma rede.");
    } finally {
      setAuthenticating(false);
    }
  }, []);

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
          // Ignora pacotes inválidos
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
      <div className="remote-viewport" style={{ background: "var(--bg-app)" }}>
        <main className="remote-shell remote-auth-shell">
          <form
            className="remote-auth-card"
            onSubmit={(e) => {
              e.preventDefault();
              if (!authenticating && pinInput.trim()) authenticate(pinInput);
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <span className="brand-emblem" aria-hidden="true">
                <svg width="13" height="13" viewBox="0 0 14 14" fill="none">
                  <rect x="2" y="2.5" width="2.4" height="9" rx="1" fill="#ffffff" />
                  <rect x="5.8" y="4.5" width="2.4" height="7" rx="1" fill="#eedbff" />
                  <rect x="9.6" y="1.5" width="2.4" height="10" rx="1" fill="#ffffff" />
                </svg>
              </span>
              <div>
                <div style={{ fontSize: 15, fontWeight: 700, letterSpacing: "0.04em" }}>
                  FARIAFX REMOTE
                </div>
                <div style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                  Controle de palco via Wi-Fi LAN
                </div>
              </div>
            </div>

            <div style={{ fontSize: 12.5, color: "var(--text-secondary)", lineHeight: 1.45 }}>
              Digite o PIN de 6 dígitos exibido no Modo Live do computador ou escaneie o QR Code.
            </div>

            <input
              type="text"
              aria-label="PIN de 6 dígitos"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              placeholder="------"
              value={pinInput}
              onChange={(e) => setPinInput(e.target.value.replace(/\D/g, ""))}
              className="mono remote-pin-input"
            />

            {authError && (
              <div
                role="alert"
                style={{
                  color: "#ffb0b7",
                  background: "var(--status-err-soft)",
                  border: "1px solid rgba(239, 83, 96, 0.45)",
                  borderRadius: "var(--radius-xs)",
                  padding: "8px 10px",
                  fontSize: 12,
                  lineHeight: 1.4,
                }}
              >
                {authError}
              </div>
            )}

            <button
              type="submit"
              className="btn-accent remote-touch-btn"
              disabled={authenticating || pinInput.trim().length < 4}
            >
              <Lock size={15} strokeWidth={2} />
              <span>{authenticating ? "Conectando..." : "Conectar ao Palco"}</span>
            </button>
          </form>
        </main>
      </div>
    );
  }

  const ctrl = state?.controller;
  const pb = state?.playback;
  const eng = state?.engine;
  const brightness = ctrl?.brightness ?? 80;
  const speed = ctrl?.speed ?? 75;
  const globalColorHex = rgbToHex(ctrl?.color ?? [144, 12, 229]);
  const queueLen = ctrl?.color_queue.length ?? 0;

  return (
    <div className="remote-viewport">
      <main className="remote-shell" aria-label="Controle remoto de palco FariaFx">
        {/* Cabeçalho fixo edge-to-edge alinhado ao console desktop */}
        <header className="remote-header-band">
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700, fontSize: 13, letterSpacing: "0.06em" }}>
              <span className="brand-emblem" style={{ width: 20, height: 20 }} aria-hidden="true">
                <svg width="11" height="11" viewBox="0 0 14 14" fill="none">
                  <rect x="2" y="2.5" width="2.4" height="9" rx="1" fill="#ffffff" />
                  <rect x="5.8" y="4.5" width="2.4" height="7" rx="1" fill="#eedbff" />
                  <rect x="9.6" y="1.5" width="2.4" height="10" rx="1" fill="#ffffff" />
                </svg>
              </span>
              <span>FARIAFX REMOTE</span>
            </div>
            <div className="status-chip" style={{ background: "var(--bg-well)", border: "1px solid var(--border-subtle)" }}>
              <span className={`status-dot ${connected ? "connected" : "error"}`} />
              <span>{connected ? "Conectado" : "Reconectando"}</span>
            </div>
          </div>

          <div
            style={{
              fontSize: 12,
              color: pb?.track ? "var(--text-primary)" : "var(--text-secondary)",
              fontWeight: 500,
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
            }}
          >
            {pb?.track || "Modo manual (sem faixa no VirtualDJ)"}
          </div>

          <div
            className="mono"
            style={{
              fontSize: 11,
              color: "var(--text-muted)",
              display: "flex",
              justifyContent: "space-between",
              gap: 8,
            }}
          >
            <span>
              Sticks {ctrl?.hardware_summary.sticks_connected ?? 0} · Beam{" "}
              {ctrl?.hardware_summary.beam_connected ?? 0}
            </span>
            <span>
              {pb && pb.bpm > 0 ? `${pb.bpm.toFixed(1)} BPM · Bar ${pb.bar_label}` : "Manual"}
            </span>
          </div>
        </header>

        {/* Faixa 1: Blackout & Faders Calibrados */}
        <section className="remote-band" aria-label="Master e Blackout">
          <button
            type="button"
            className={`blackout-btn ${ctrl?.is_blackout ? "active" : ""}`}
            style={{ height: 54, fontSize: 14 }}
            aria-pressed={Boolean(ctrl?.is_blackout)}
            onClick={() => send({ action: "toggle_blackout" })}
          >
            <Power size={18} strokeWidth={2.3} />
            <span>{ctrl?.is_blackout ? "BLACKOUT ATIVO" : "BLACKOUT"}</span>
          </button>

          <div className="fader-block">
            <div className="live-fader-head">
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <Sun size={14} strokeWidth={1.85} />
                <span>Brilho Geral</span>
              </span>
              <span className="fader-value">{brightness}%</span>
            </div>
            <input
              type="range"
              aria-label="Brilho geral"
              className="daw-slider"
              style={sliderTrackStyle(brightness)}
              min={0}
              max={100}
              value={brightness}
              onChange={(e) => send({ action: "set_brightness", level: Number(e.target.value) })}
            />
            <div className="fader-scale" aria-hidden="true">
              <span>0</span>
              <span>25</span>
              <span>50</span>
              <span>75</span>
              <span>100</span>
            </div>
          </div>

          <div className="fader-block">
            <div className="live-fader-head">
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <Gauge size={14} strokeWidth={1.85} />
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
              onChange={(e) => send({ action: "set_speed", level: Number(e.target.value) })}
            />
            <div className="fader-scale" aria-hidden="true">
              <span>0</span>
              <span>25</span>
              <span>50</span>
              <span>75</span>
              <span>100</span>
            </div>
          </div>
        </section>

        {/* Faixa 2: Cor Global (9 presets + seletor livre no 10º slot) */}
        <section className="remote-band" aria-label="Cor Global">
          <div className="session-section-label">
            <span>Cor Global</span>
            <span className="mono">{globalColorHex.toUpperCase()}</span>
          </div>
          <div className="remote-swatch-grid">
            {QUICK_SWATCHES.map((sw) => {
              const hex = rgbToHex(sw);
              return (
                <button
                  key={hex}
                  type="button"
                  className={`remote-swatch-btn ${globalColorHex === hex ? "active" : ""}`}
                  style={{ background: hex }}
                  aria-label={`Aplicar cor ${hex}`}
                  onClick={() => send({ action: "set_color", color: [...sw] })}
                />
              );
            })}
            <input
              type="color"
              aria-label="Escolher cor personalizada"
              title="Cor personalizada"
              className="remote-color-tile"
              value={globalColorHex}
              onChange={(e) => send({ action: "set_color", color: hexToRgb(e.target.value) })}
            />
          </div>

          {queueLen > 0 && (
            <button
              type="button"
              className="btn-accent remote-touch-btn"
              onClick={() => send({ action: "next_color" })}
            >
              <ArrowRight size={15} strokeWidth={2.2} />
              <span>Próxima cor da fila ({queueLen})</span>
            </button>
          )}
        </section>

        {/* Faixa 3: Efeitos Stick & Beam padronizados (JBL One) */}
        <section className="remote-band" aria-label="Efeitos Stick e Beam">
          <div className="session-section-label">
            <span>Stick · Monocromáticos ({STICK_MONO_EFFECTS.length})</span>
            <span className="mono">
              {EFFECT_LABELS_PT[normalizeUiEffect(ctrl?.stick_effect)] ?? ctrl?.stick_effect ?? "—"}
            </span>
          </div>
          <div className="remote-effects-grid">
            {STICK_MONO_EFFECTS.map((eff) => {
              const isActive = normalizeUiEffect(ctrl?.stick_effect) === eff;
              return (
                <button
                  key={eff}
                  type="button"
                  className={`remote-effect-btn ${isActive ? "btn-active" : ""}`}
                  aria-pressed={isActive}
                  onClick={() => send({ action: "set_stick_effect", effect: eff })}
                >
                  <span>{EFFECT_LABELS_PT[eff] ?? eff}</span>
                </button>
              );
            })}
          </div>

          <div
            className="session-section-label"
            style={{ paddingTop: 10, borderTop: "1px solid var(--border-subtle)" }}
          >
            <span>Stick · Cor + Secundária Auto ({STICK_SECONDARY_AUTO_EFFECTS.length})</span>
          </div>
          <div className="remote-effects-grid">
            {STICK_SECONDARY_AUTO_EFFECTS.map((eff) => {
              const isActive = normalizeUiEffect(ctrl?.stick_effect) === eff;
              return (
                <button
                  key={eff}
                  type="button"
                  className={`remote-effect-btn ${isActive ? "btn-active" : ""}`}
                  aria-pressed={isActive}
                  onClick={() => send({ action: "set_stick_effect", effect: eff })}
                >
                  <span>{EFFECT_LABELS_PT[eff] ?? eff}</span>
                </button>
              );
            })}
          </div>

          <div
            className="session-section-label"
            style={{ paddingTop: 10, borderTop: "1px solid var(--border-subtle)" }}
          >
            <span>Stick · Temáticos / Cor Fixa ({STICK_THEMATIC_EFFECTS.length})</span>
          </div>
          <div className="remote-effects-grid">
            {STICK_THEMATIC_EFFECTS.map((eff) => {
              const isActive = normalizeUiEffect(ctrl?.stick_effect) === eff;
              return (
                <button
                  key={eff}
                  type="button"
                  className={`remote-effect-btn ${isActive ? "btn-active" : ""}`}
                  aria-pressed={isActive}
                  onClick={() => send({ action: "set_stick_effect", effect: eff })}
                >
                  <span>{EFFECT_LABELS_PT[eff] ?? eff}</span>
                </button>
              );
            })}
            <button
              type="button"
              className={`remote-effect-btn ${ctrl?.stick_effect === "OFF" ? "btn-active" : ""}`}
              aria-pressed={ctrl?.stick_effect === "OFF"}
              onClick={() => send({ action: "set_stick_effect", effect: "OFF" })}
            >
              <span>{EFFECT_LABELS_PT.OFF}</span>
            </button>
          </div>

          <div
            className="session-section-label"
            style={{ paddingTop: 10, borderTop: "1px solid var(--border-subtle)" }}
          >
            <span>Efeito Beam ({BEAM_EFFECTS.length})</span>
            <span className="mono">
              {EFFECT_LABELS_PT[normalizeUiEffect(ctrl?.beam_effect)] ?? ctrl?.beam_effect ?? "—"}
            </span>
          </div>
          <div className="remote-touch-grid">
            {BEAM_EFFECTS.map((eff) => {
              const isActive = normalizeUiEffect(ctrl?.beam_effect) === eff;
              return (
                <button
                  key={eff}
                  type="button"
                  className={`remote-touch-btn ${isActive ? "btn-active" : ""}`}
                  aria-pressed={isActive}
                  onClick={() => send({ action: "set_beam_effect", effect: eff })}
                >
                  <span>{EFFECT_LABELS_PT[eff] ?? eff}</span>
                </button>
              );
            })}
          </div>
        </section>

        {/* Faixa 5: Controles de Palco */}
        <section className="remote-band" style={{ borderBottom: "none", paddingBottom: 24 }} aria-label="Opções de Palco">
          <div className="session-section-label">Controles de Palco</div>
          <div className="remote-touch-grid">
            <button
              type="button"
              className={`remote-touch-btn ${eng?.follow_cues ? "btn-active" : ""}`}
              aria-pressed={Boolean(eng?.follow_cues)}
              onClick={() => send({ action: "set_follow_cues", value: !(eng?.follow_cues ?? true) })}
            >
              <Sparkles size={15} strokeWidth={1.9} />
              <span>TimeCues: {eng?.follow_cues ? "ON" : "OFF"}</span>
            </button>
            <button
              type="button"
              className={`remote-touch-btn ${(ctrl?.backlight_on ?? true) ? "btn-active" : ""}`}
              aria-pressed={Boolean(ctrl?.backlight_on ?? true)}
              onClick={() => send({ action: "toggle_backlight" })}
            >
              <Lamp size={15} strokeWidth={1.9} />
              <span>Traseira: {(ctrl?.backlight_on ?? true) ? "ON" : "OFF"}</span>
            </button>
            <button
              type="button"
              className={`remote-touch-btn ${ctrl?.sound_reactive_on ? "btn-active" : ""}`}
              aria-pressed={Boolean(ctrl?.sound_reactive_on)}
              onClick={() => send({ action: "toggle_sound_reactive" })}
            >
              <AudioLines size={15} strokeWidth={1.9} />
              <span>Som: {ctrl?.sound_reactive_on ? "ON" : "OFF"}</span>
            </button>
            <button
              type="button"
              className="remote-touch-btn"
              disabled={ctrl?.is_rescanning}
              onClick={() => send({ action: "rescan_devices" })}
            >
              <RefreshCw size={15} strokeWidth={1.9} />
              <span>{ctrl?.is_rescanning ? "Buscando..." : "Buscar BLE"}</span>
            </button>
          </div>
        </section>
      </main>
    </div>
  );
}
