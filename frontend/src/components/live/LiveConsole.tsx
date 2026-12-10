import { Flame, Layers, Radio, Smartphone, Zap } from "lucide-react";
import {
  BEAM_EFFECTS,
  EFFECT_LABELS_PT,
  QUICK_SWATCHES,
  STICK_EFFECTS,
  type LiveFullState,
} from "../../types/faria";
import { hexToRgb, rgbToHex } from "../../utils/music";
import { ColorQueueBar } from "./ColorQueueBar";
import { MasterStrip } from "./MasterStrip";

interface LiveConsoleProps {
  liveState: LiveFullState | null;
  onSend: (payload: Record<string, unknown>) => void;
  onOpenMobileModal: () => void;
}

const STAGE_LOOKS = [
  { id: "WARMUP", label: "Warmup" },
  { id: "BUILD", label: "Build" },
  { id: "DROP", label: "Drop" },
  { id: "BREAK", label: "Break" },
  { id: "CALM", label: "Calm" },
  { id: "RAVE", label: "Rave" },
  { id: "FUEGO", label: "Fuego" },
  { id: "STROBO", label: "Strobo" },
  { id: "SOLID", label: "Cor Sólida" },
] as const;

const STICK_QUICK_CLIPS = [
  "STATIC",
  "NEON",
  "BOUNCE",
  "LOOP",
  "SWITCH",
  "TRIM",
  "FREEZE",
  "FLASH",
  "ROCK",
  "CAMPFIRE",
  "LIGHTNING",
  "GLITCH",
] as const;

export function LiveConsole({ liveState, onSend, onOpenMobileModal }: LiveConsoleProps) {
  const ctrl = liveState?.controller;
  const pb = liveState?.playback;
  const eng = liveState?.engine;

  const stickColorHex = rgbToHex(ctrl?.stick_color ?? [144, 12, 229]);
  const beamColorHex = rgbToHex(ctrl?.beam_color ?? [144, 12, 229]);
  const stickEffect = ctrl?.stick_effect ?? "NEON";
  const beamEffect = ctrl?.beam_effect ?? "NEON";
  const activeLook = ctrl?.active_look ?? "";

  return (
    <main className="live-layout">
      <div className="live-stage-grid">
        {/* Coluna 1: Canal JBL PartyLight Stick (Par) */}
        <section className="session-channel">
          <div className="session-channel-head">
            <span style={{ fontWeight: 700 }}>1 · JBL STICK (PAR)</span>
            <span className="mono" style={{ fontSize: 10.5, color: "var(--text-secondary)" }}>
              {EFFECT_LABELS_PT[stickEffect] ?? stickEffect}
            </span>
          </div>
          <div className="session-channel-body">
            <div>
              <div className="session-section-label">Cor do Stick</div>
              <div className="live-color-row">
                <input
                  type="color"
                  value={stickColorHex}
                  onChange={(e) => onSend({ action: "set_stick_color", color: hexToRgb(e.target.value) })}
                  style={{
                    width: 36,
                    height: 26,
                    padding: 1,
                    background: "#141519",
                    border: "1px solid var(--border-strong)",
                    cursor: "pointer",
                  }}
                />
                <div className="swatch-strip">
                  {QUICK_SWATCHES.map((sw) => {
                    const hex = rgbToHex(sw);
                    return (
                      <button
                        key={hex}
                        type="button"
                        className={`color-swatch-btn ${stickColorHex === hex ? "active" : ""}`}
                        style={{ background: hex }}
                        onClick={() => onSend({ action: "set_stick_color", color: [...sw] })}
                      />
                    );
                  })}
                </div>
              </div>
            </div>

            <div>
              <div className="session-section-label">Clips de Efeito (Stick)</div>
              <div className="session-clip-grid">
                {STICK_QUICK_CLIPS.map((eff) => (
                  <button
                    key={eff}
                    type="button"
                    className={`session-clip-btn ${stickEffect === eff ? "active" : ""}`}
                    onClick={() => onSend({ action: "set_stick_effect", effect: eff })}
                  >
                    <span>{EFFECT_LABELS_PT[eff] ?? eff}</span>
                  </button>
                ))}
              </div>
            </div>

            <div>
              <div className="session-section-label">Todos os 30 Efeitos Stick</div>
              <select
                style={{ width: "100%" }}
                value={stickEffect}
                onChange={(e) => onSend({ action: "set_stick_effect", effect: e.target.value })}
              >
                {STICK_EFFECTS.map((eff) => (
                  <option key={eff} value={eff}>
                    {EFFECT_LABELS_PT[eff] ?? eff} ({eff})
                  </option>
                ))}
              </select>
            </div>
          </div>
        </section>

        {/* Coluna 2: Canal JBL PartyLight Beam */}
        <section className="session-channel">
          <div className="session-channel-head">
            <span style={{ fontWeight: 700 }}>2 · JBL BEAM</span>
            <span className="mono" style={{ fontSize: 10.5, color: "var(--text-secondary)" }}>
              {EFFECT_LABELS_PT[beamEffect] ?? beamEffect}
            </span>
          </div>
          <div className="session-channel-body">
            <div>
              <div className="session-section-label">Cor do Beam</div>
              <div className="live-color-row">
                <input
                  type="color"
                  value={beamColorHex}
                  onChange={(e) => onSend({ action: "set_beam_color", color: hexToRgb(e.target.value) })}
                  style={{
                    width: 36,
                    height: 26,
                    padding: 1,
                    background: "#141519",
                    border: "1px solid var(--border-strong)",
                    cursor: "pointer",
                  }}
                />
                <div className="swatch-strip">
                  {QUICK_SWATCHES.map((sw) => {
                    const hex = rgbToHex(sw);
                    return (
                      <button
                        key={hex}
                        type="button"
                        className={`color-swatch-btn ${beamColorHex === hex ? "active" : ""}`}
                        style={{ background: hex }}
                        onClick={() => onSend({ action: "set_beam_color", color: [...sw] })}
                      />
                    );
                  })}
                </div>
              </div>
            </div>

            <div>
              <div className="session-section-label">Clips de Efeito (Beam)</div>
              <div className="session-clip-grid">
                {BEAM_EFFECTS.map((eff) => (
                  <button
                    key={eff}
                    type="button"
                    className={`session-clip-btn ${beamEffect === eff ? "active" : ""}`}
                    onClick={() => onSend({ action: "set_beam_effect", effect: eff })}
                  >
                    <span>{EFFECT_LABELS_PT[eff] ?? eff}</span>
                  </button>
                ))}
              </div>
            </div>

            {/* Monitor de Decks Ao Vivo */}
            <div className="live-fader-box" style={{ marginTop: "auto" }}>
              <div className="session-section-label" style={{ display: "flex", alignItems: "center", gap: 5 }}>
                <Radio size={12} strokeWidth={1.8} />
                <span>Decks VirtualDJ</span>
              </div>
              <div style={{ fontSize: 11, color: "var(--text-primary)", fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {pb?.track || "Aguardando faixa no VirtualDJ..."}
              </div>
              <div className="mono" style={{ fontSize: 10.5, color: "var(--text-secondary)" }}>
                Master Deck {pb?.master_deck ?? 1} · {pb?.bar_label ?? "1.1"} ·{" "}
                {eng?.active_timecues.length ?? 0} TimeCues carregados
              </div>
            </div>
          </div>
        </section>

        {/* Coluna 3: Cenas / Looks Manuais (para operar sem TimeCue) */}
        <section className="session-channel">
          <div className="session-channel-head">
            <span style={{ fontWeight: 700, display: "inline-flex", alignItems: "center", gap: 6 }}>
              <Layers size={13} strokeWidth={1.8} />
              <span>3 · CENAS / LOOKS</span>
            </span>
            <button type="button" style={{ padding: "2px 7px", fontSize: 10.5 }} onClick={onOpenMobileModal}>
              <Smartphone size={11} strokeWidth={1.8} />
              <span>QR Celular</span>
            </button>
          </div>
          <div className="session-channel-body">
            <div>
              <div className="session-section-label">Disparo Manual Instantâneo</div>
              <div className="session-clip-grid">
                {STAGE_LOOKS.map((look) => (
                  <button
                    key={look.id}
                    type="button"
                    className={`session-clip-btn ${activeLook === look.id ? "active" : ""}`}
                    onClick={() => onSend({ action: "apply_look", look: look.id })}
                  >
                    {look.id === "FUEGO" && <Flame size={12} strokeWidth={1.8} />}
                    {look.id === "STROBO" && <Zap size={12} strokeWidth={1.8} />}
                    <span>{look.label}</span>
                  </button>
                ))}
              </div>
            </div>

            <div className="live-fader-box" style={{ marginTop: "auto" }}>
              <div className="session-section-label">Controle Remoto Android</div>
              <div style={{ fontSize: 11, color: "var(--text-secondary)", lineHeight: 1.4 }}>
                Ideal para operar cores, cenas e blackout pela pista quando a música atual não possui TimeCues gravados.
              </div>
              <button type="button" className="btn-accent" onClick={onOpenMobileModal}>
                <Smartphone size={13} strokeWidth={1.8} />
                <span>Conectar Celular (QR + PIN)</span>
              </button>
            </div>
          </div>
        </section>

        {/* Coluna 4: Master Strip */}
        <MasterStrip liveState={liveState} onSend={onSend} />
      </div>

      {/* Base: Fila de Cores + Automação + Latência BLE */}
      <ColorQueueBar liveState={liveState} onSend={onSend} />
    </main>
  );
}
