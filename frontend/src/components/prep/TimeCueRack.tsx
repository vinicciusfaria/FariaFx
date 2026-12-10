import { useEffect, useState } from "react";
import {
  Check,
  ChevronLeft,
  ChevronRight,
  Link2,
  Play,
  Plus,
  Save,
  Sliders,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import {
  BEAM_EFFECTS,
  EFFECT_LABELS_PT,
  QUICK_SWATCHES,
  STICK_EFFECTS,
  type AnchorMode,
  type CueSuggestion,
  type DeviceAction,
  type TimeCue,
  type TimeCueActions,
  type TrackDetail,
} from "../../types/faria";
import {
  beatToTimeMs,
  formatBeatToBars,
  formatMsToTimecode,
  hexToRgb,
  parseBarsToBeat,
  rgbToHex,
} from "../../utils/music";

interface TimeCueRackProps {
  track: TrackDetail | null;
  selectedCue: TimeCue | null;
  cursorBeat: number;
  liveArmed: boolean;
  suggestions: CueSuggestion[];
  busyMl: boolean;
  onSaveCue: (payload: {
    id: number | null;
    beat_pos: number;
    time_ms: number;
    anchor_mode: AnchorMode;
    label: string;
    cue_type: string;
    enabled: boolean;
    actions: TimeCueActions;
  }) => void;
  onDeleteCue: (cueId: number) => void;
  onNudgeCursor: (deltaBeats: number) => void;
  onTestCueLights: (actions: TimeCueActions) => void;
  onGenerateSuggestions: () => void;
  onAcceptSuggestion: (sug: CueSuggestion) => void;
  onRejectSuggestion: (sug: CueSuggestion) => void;
}

const DEFAULT_STICK: DeviceAction = {
  enabled: true,
  effect: "STATIC",
  color: [144, 12, 229],
  brightness: null,
  speed: null,
  backlight: null,
};

const DEFAULT_BEAM: DeviceAction = {
  enabled: true,
  effect: "BOUNCE",
  color: [144, 12, 229],
  brightness: null,
  speed: null,
};

export function TimeCueRack({
  track,
  selectedCue,
  cursorBeat,
  liveArmed,
  suggestions,
  busyMl,
  onSaveCue,
  onDeleteCue,
  onNudgeCursor,
  onTestCueLights,
  onGenerateSuggestions,
  onAcceptSuggestion,
  onRejectSuggestion,
}: TimeCueRackProps) {
  const [rackTab, setRackTab] = useState<"rack" | "ml">("rack");
  const [barText, setBarText] = useState("1.1");
  const [anchorMode, setAnchorMode] = useState<AnchorMode>("beat");
  const [label, setLabel] = useState("");
  const [cueType, setCueType] = useState("DROP");
  const [enabled, setEnabled] = useState(true);
  const [linkColors, setLinkColors] = useState(true);
  const [stick, setStick] = useState<DeviceAction | null>({ ...DEFAULT_STICK });
  const [beam, setBeam] = useState<DeviceAction | null>({ ...DEFAULT_BEAM });

  useEffect(() => {
    if (selectedCue) {
      setBarText(selectedCue.bar_label);
      setAnchorMode(selectedCue.anchor_mode);
      setLabel(selectedCue.label);
      setCueType(selectedCue.cue_type || "");
      setEnabled(selectedCue.enabled);
      setStick(selectedCue.actions.stick ? { ...selectedCue.actions.stick } : null);
      setBeam(selectedCue.actions.beam ? { ...selectedCue.actions.beam } : null);
      const sc = selectedCue.actions.stick?.color;
      const bc = selectedCue.actions.beam?.color;
      setLinkColors(Boolean(sc && bc && sc[0] === bc[0] && sc[1] === bc[1] && sc[2] === bc[2]));
    } else {
      setBarText(formatBeatToBars(cursorBeat));
      setAnchorMode("beat");
      setLabel("");
      setCueType("DROP");
      setEnabled(true);
      setStick({ ...DEFAULT_STICK });
      setBeam({ ...DEFAULT_BEAM });
    }
  }, [selectedCue?.id]);

  useEffect(() => {
    if (!selectedCue) {
      setBarText(formatBeatToBars(cursorBeat));
    }
  }, [cursorBeat, selectedCue]);

  const effBpm = track && track.bpm > 0 ? track.bpm : 120;
  const firstBeatMs = track?.first_beat_ms || 0;
  const activeBeat = parseBarsToBeat(barText) ?? (selectedCue ? selectedCue.beat_pos : cursorBeat);
  const activeTimeMs = Math.max(0, beatToTimeMs(activeBeat, effBpm, firstBeatMs));

  const buildCurrentActions = (): TimeCueActions => {
    const actions: TimeCueActions = {};
    if (stick) actions.stick = stick;
    if (beam) actions.beam = beam;
    return actions;
  };

  const updateStickColor = (rgb: [number, number, number]) => {
    setStick((prev) => (prev ? { ...prev, color: rgb } : null));
    if (linkColors) {
      setBeam((prev) => (prev ? { ...prev, color: rgb } : null));
    }
  };

  const updateBeamColor = (rgb: [number, number, number]) => {
    setBeam((prev) => (prev ? { ...prev, color: rgb } : null));
    if (linkColors) {
      setStick((prev) => (prev ? { ...prev, color: rgb } : null));
    }
  };

  const handleSave = () => {
    const actions = buildCurrentActions();
    if (!actions.stick && !actions.beam) return;
    onSaveCue({
      id: selectedCue ? selectedCue.id : null,
      beat_pos: activeBeat,
      time_ms: activeTimeMs,
      anchor_mode: anchorMode,
      label,
      cue_type: cueType,
      enabled,
      actions,
    });
  };

  return (
    <section className="prep-bottom-rack">
      <div className="rack-header">
        <div className="rack-tabs">
          <button
            type="button"
            className={`rack-tab-btn ${rackTab === "rack" ? "active" : ""}`}
            onClick={() => setRackTab("rack")}
          >
            <Sliders size={12} strokeWidth={1.8} />
            <span>
              {selectedCue
                ? `Rack do TimeCue — Bar ${selectedCue.bar_label}`
                : `Novo TimeCue — Bar ${formatBeatToBars(activeBeat)}`}
            </span>
          </button>

          <button
            type="button"
            className={`rack-tab-btn ${rackTab === "ml" ? "active" : ""}`}
            onClick={() => setRackTab("ml")}
          >
            <Sparkles size={12} strokeWidth={1.8} />
            <span>Sugestões ML ({suggestions.length})</span>
          </button>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          {rackTab === "rack" ? (
            <>
              {!stick && (
                <button type="button" onClick={() => setStick({ ...DEFAULT_STICK })}>
                  <Plus size={12} strokeWidth={1.8} />
                  <span>JBL Stick</span>
                </button>
              )}
              {!beam && (
                <button type="button" onClick={() => setBeam({ ...DEFAULT_BEAM })}>
                  <Plus size={12} strokeWidth={1.8} />
                  <span>JBL Beam</span>
                </button>
              )}
              <button
                type="button"
                disabled={!track || liveArmed || (!stick && !beam)}
                onClick={() => onTestCueLights(buildCurrentActions())}
                title={
                  liveArmed
                    ? "Desative LIVE ARM no topo para testar efeitos nas luminárias físicas"
                    : "Enviar este TimeCue para as luminárias agora"
                }
              >
                <Play size={12} strokeWidth={1.8} />
                <span>Testar Luzes</span>
              </button>
              {selectedCue && (
                <button
                  type="button"
                  className="btn-danger"
                  onClick={() => onDeleteCue(selectedCue.id)}
                >
                  <Trash2 size={12} strokeWidth={1.8} />
                  <span>Excluir</span>
                </button>
              )}
              <button
                type="button"
                className="btn-accent"
                disabled={!track || (!stick && !beam)}
                onClick={handleSave}
              >
                <Save size={12} strokeWidth={1.8} />
                <span>{selectedCue ? "Atualizar TimeCue" : "Salvar TimeCue"}</span>
              </button>
            </>
          ) : (
            <button
              type="button"
              className="btn-accent"
              disabled={!track || busyMl}
              onClick={onGenerateSuggestions}
            >
              <Sparkles size={12} strokeWidth={1.8} />
              <span>{busyMl ? "Analisando..." : "Gerar Sugestões"}</span>
            </button>
          )}
        </div>
      </div>

      {!track ? (
        <div className="rack-body">
          <div className="rack-empty">
            Selecione uma música na biblioteca para configurar efeitos de TimeCue neste rack.
          </div>
        </div>
      ) : rackTab === "ml" ? (
        <div className="rack-body">
          {suggestions.length === 0 ? (
            <div className="rack-empty">
              Nenhuma sugestão pendente para esta faixa. Clique em "Gerar Sugestões" para analisar compassos e bandas de frequência.
            </div>
          ) : (
            suggestions.map((sug) => {
              const sEff = sug.actions.stick?.effect ?? "—";
              const bEff = sug.actions.beam?.effect ?? "—";
              return (
                <div key={sug.id} className="device-module" style={{ width: 255 }}>
                  <div className="device-module-head">
                    <span className="mono">
                      Bar {sug.bar_label ?? formatBeatToBars(sug.beat_pos)} — {sug.cue_type}
                    </span>
                    <span className="mono" style={{ color: "var(--text-secondary)", fontSize: 10 }}>
                      {Math.round(sug.confidence * 100)}%
                    </span>
                  </div>
                  <div className="device-module-body" style={{ justifyContent: "space-between" }}>
                    <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>
                      Stick: <strong style={{ color: "var(--text-primary)" }}>{sEff}</strong> | Beam:{" "}
                      <strong style={{ color: "var(--text-primary)" }}>{bEff}</strong>
                    </div>
                    <div style={{ fontSize: 10.5, color: "var(--text-muted)", lineHeight: 1.3 }}>
                      {sug.reason}
                    </div>
                    <div style={{ display: "flex", gap: 6 }}>
                      <button
                        type="button"
                        className="btn-accent"
                        style={{ flex: 1 }}
                        onClick={() => onAcceptSuggestion(sug)}
                      >
                        <Check size={12} strokeWidth={2} />
                        <span>Aceitar</span>
                      </button>
                      <button type="button" onClick={() => onRejectSuggestion(sug)} title="Rejeitar sugestão">
                        <X size={12} strokeWidth={2} />
                      </button>
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </div>
      ) : (
        <div className="rack-body">
          {/* Bloco 1: Posição e Metadados do TimeCue */}
          <div className="rack-meta-card">
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
              <span className="device-label" style={{ width: "auto" }}>
                Posição
              </span>
              <span className="mono" style={{ fontSize: 10.5, color: "var(--text-muted)" }}>
                {formatMsToTimecode(activeTimeMs, true)}
              </span>
            </div>

            <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
              <input
                type="text"
                className="mono"
                value={barText}
                onChange={(e) => setBarText(e.target.value)}
                style={{ width: 66, textAlign: "center", fontWeight: 700 }}
              />
              <button type="button" style={{ padding: "3px 5px" }} onClick={() => onNudgeCursor(-4)} title="-1 Compasso">
                -4
              </button>
              <button type="button" style={{ padding: "3px 5px" }} onClick={() => onNudgeCursor(-1)} title="-1 Batida">
                <ChevronLeft size={12} />
              </button>
              <button type="button" style={{ padding: "3px 5px" }} onClick={() => onNudgeCursor(1)} title="+1 Batida">
                <ChevronRight size={12} />
              </button>
              <button type="button" style={{ padding: "3px 5px" }} onClick={() => onNudgeCursor(4)} title="+1 Compasso">
                +4
              </button>
            </div>

            <div style={{ display: "flex", gap: 5 }}>
              <input
                type="text"
                placeholder="Rótulo (ex.: Drop 1)"
                value={label}
                onChange={(e) => setLabel(e.target.value)}
                style={{ flex: 1, minWidth: 0 }}
              />
              <select
                value={cueType}
                onChange={(e) => setCueType(e.target.value)}
                style={{ width: 88, fontSize: 11 }}
              >
                <option value="">Tipo</option>
                <option value="DROP">DROP</option>
                <option value="BUILD_BREAK">BREAK</option>
                <option value="TRANSICAO">VIRADA</option>
                <option value="GROOVE_INTRO">GROOVE</option>
              </select>
            </div>

            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 11 }}>
              <select
                value={anchorMode}
                onChange={(e) => setAnchorMode(e.target.value as AnchorMode)}
                style={{ fontSize: 10.5, padding: "2px 4px" }}
                title="Beat acompanha mudanças de BPM/pitch; Tempo usa milissegundos fixos"
              >
                <option value="beat">Âncora: Batida (BPM)</option>
                <option value="time">Âncora: Tempo Fixo</option>
              </select>

              <label style={{ display: "flex", alignItems: "center", gap: 4, cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={enabled}
                  onChange={(e) => setEnabled(e.target.checked)}
                />
                <span>Ativo</span>
              </label>
            </div>
          </div>

          {/* Bloco 2: Módulo JBL PartyLight Stick */}
          {stick && (
            <div className={`device-module ${stick.enabled ? "" : "inactive"}`}>
              <div className="device-module-head">
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <button
                    type="button"
                    className={`device-power-dot ${stick.enabled ? "on" : ""}`}
                    onClick={() => setStick({ ...stick, enabled: !stick.enabled })}
                    title="Ativar/desativar módulo Stick neste TimeCue"
                  />
                  <span>JBL PartyLight Stick (Par)</span>
                </div>
                <button
                  type="button"
                  className="btn-ghost"
                  style={{ padding: 2 }}
                  onClick={() => setStick(null)}
                  title="Remover módulo Stick deste TimeCue"
                >
                  <X size={12} />
                </button>
              </div>
              <div className="device-module-body">
                <div className="device-row">
                  <span className="device-label">Efeito</span>
                  <select
                    style={{ flex: 1 }}
                    value={stick.effect}
                    onChange={(e) => setStick({ ...stick, effect: e.target.value })}
                  >
                    {STICK_EFFECTS.map((eff) => (
                      <option key={eff} value={eff}>
                        {EFFECT_LABELS_PT[eff] ?? eff} ({eff})
                      </option>
                    ))}
                  </select>
                </div>

                <div className="device-row">
                  <span className="device-label">Cor RGB</span>
                  <input
                    type="color"
                    value={rgbToHex(stick.color)}
                    onChange={(e) => updateStickColor(hexToRgb(e.target.value))}
                    style={{ width: 32, height: 24, padding: 1, background: "#141519", border: "1px solid var(--border-strong)", cursor: "pointer" }}
                  />
                  <div className="swatch-strip">
                    {QUICK_SWATCHES.map((sw) => {
                      const hex = rgbToHex(sw);
                      return (
                        <button
                          key={hex}
                          type="button"
                          className={`color-swatch-btn ${rgbToHex(stick.color) === hex ? "active" : ""}`}
                          style={{ background: hex }}
                          onClick={() => updateStickColor([...sw])}
                        />
                      );
                    })}
                  </div>
                </div>

                <div className="device-row" style={{ justifyContent: "space-between", fontSize: 11 }}>
                  <span className="device-label">Traseira</span>
                  <select
                    style={{ flex: 1, fontSize: 11 }}
                    value={stick.backlight === null || stick.backlight === undefined ? "keep" : stick.backlight ? "on" : "off"}
                    onChange={(e) => {
                      const v = e.target.value;
                      setStick({ ...stick, backlight: v === "keep" ? null : v === "on" });
                    }}
                  >
                    <option value="keep">Manter atual</option>
                    <option value="on">Ligada</option>
                    <option value="off">Desligada</option>
                  </select>
                </div>
              </div>
            </div>
          )}

          {/* Bloco 3: Módulo JBL PartyLight Beam */}
          {beam && (
            <div className={`device-module ${beam.enabled ? "" : "inactive"}`}>
              <div className="device-module-head">
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <button
                    type="button"
                    className={`device-power-dot ${beam.enabled ? "on" : ""}`}
                    onClick={() => setBeam({ ...beam, enabled: !beam.enabled })}
                    title="Ativar/desativar módulo Beam neste TimeCue"
                  />
                  <span>JBL PartyLight Beam</span>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
                  <button
                    type="button"
                    className={linkColors ? "btn-active" : "btn-ghost"}
                    style={{ padding: "2px 5px", fontSize: 10 }}
                    onClick={() => {
                      const next = !linkColors;
                      setLinkColors(next);
                      if (next && stick) setBeam({ ...beam, color: [...stick.color] });
                    }}
                    title="Vincular cor do Beam à cor do Stick"
                  >
                    <Link2 size={11} />
                    <span>Cor</span>
                  </button>
                  <button
                    type="button"
                    className="btn-ghost"
                    style={{ padding: 2 }}
                    onClick={() => setBeam(null)}
                    title="Remover módulo Beam deste TimeCue"
                  >
                    <X size={12} />
                  </button>
                </div>
              </div>
              <div className="device-module-body">
                <div className="device-row">
                  <span className="device-label">Efeito</span>
                  <select
                    style={{ flex: 1 }}
                    value={beam.effect}
                    onChange={(e) => setBeam({ ...beam, effect: e.target.value })}
                  >
                    {BEAM_EFFECTS.map((eff) => (
                      <option key={eff} value={eff}>
                        {EFFECT_LABELS_PT[eff] ?? eff} ({eff})
                      </option>
                    ))}
                  </select>
                </div>

                <div className="device-row">
                  <span className="device-label">Cor RGB</span>
                  <input
                    type="color"
                    value={rgbToHex(beam.color)}
                    onChange={(e) => updateBeamColor(hexToRgb(e.target.value))}
                    style={{ width: 32, height: 24, padding: 1, background: "#141519", border: "1px solid var(--border-strong)", cursor: "pointer" }}
                  />
                  <div className="swatch-strip">
                    {QUICK_SWATCHES.map((sw) => {
                      const hex = rgbToHex(sw);
                      return (
                        <button
                          key={hex}
                          type="button"
                          className={`color-swatch-btn ${rgbToHex(beam.color) === hex ? "active" : ""}`}
                          style={{ background: hex }}
                          onClick={() => updateBeamColor([...sw])}
                        />
                      );
                    })}
                  </div>
                </div>

                <div className="device-row" style={{ fontSize: 10.5, color: "var(--text-muted)" }}>
                  <span className="device-label">Brilho</span>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    placeholder="Master"
                    value={beam.brightness ?? ""}
                    onChange={(e) =>
                      setBeam({
                        ...beam,
                        brightness: e.target.value === "" ? null : Math.max(0, Math.min(100, Number(e.target.value))),
                      })
                    }
                    style={{ width: 70, fontSize: 11 }}
                  />
                  <span style={{ marginLeft: 4 }}>Vel.</span>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    placeholder="Master"
                    value={beam.speed ?? ""}
                    onChange={(e) =>
                      setBeam({
                        ...beam,
                        speed: e.target.value === "" ? null : Math.max(0, Math.min(100, Number(e.target.value))),
                      })
                    }
                    style={{ width: 70, fontSize: 11 }}
                  />
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
