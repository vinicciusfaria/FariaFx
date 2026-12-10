import { Clock, Eye, EyeOff, Trash2 } from "lucide-react";
import { EFFECT_LABELS_PT, type TimeCue } from "../../types/faria";
import { rgbToHex } from "../../utils/music";

interface TimeCueListPanelProps {
  timecues: TimeCue[];
  selectedCueId: number | null;
  onSelectCue: (cue: TimeCue) => void;
  onToggleEnabled: (cue: TimeCue) => void;
  onDeleteCue: (cueId: number) => void;
}

function summarizeActions(cue: TimeCue): string {
  const parts: string[] = [];
  if (cue.actions.stick?.enabled) {
    const lbl = EFFECT_LABELS_PT[cue.actions.stick.effect] ?? cue.actions.stick.effect;
    parts.push(`Stick: ${lbl}`);
  }
  if (cue.actions.beam?.enabled) {
    const lbl = EFFECT_LABELS_PT[cue.actions.beam.effect] ?? cue.actions.beam.effect;
    parts.push(`Beam: ${lbl}`);
  }
  return parts.length > 0 ? parts.join(" | ") : "Sem ações ativas";
}

export function TimeCueListPanel({
  timecues,
  selectedCueId,
  onSelectCue,
  onToggleEnabled,
  onDeleteCue,
}: TimeCueListPanelProps) {
  return (
    <aside className="pane">
      <div className="pane-header">
        <div className="pane-title">
          <Clock size={12} strokeWidth={1.8} />
          <span>TimeCues ({timecues.length})</span>
        </div>
        <span className="mono" style={{ fontSize: 10, color: "var(--text-muted)" }}>
          BAR / AÇÕES
        </span>
      </div>

      <div className="timecue-list-scroll">
        {timecues.length === 0 ? (
          <div
            style={{
              padding: "24px 12px",
              textAlign: "center",
              color: "var(--text-muted)",
              fontSize: 11,
            }}
          >
            Nenhum TimeCue nesta faixa. Clique na waveform e pressione "+ TimeCue" para criar.
          </div>
        ) : (
          timecues.map((cue) => {
            const stickHex = rgbToHex(cue.actions.stick?.color ?? [80, 84, 96]);
            const beamHex = rgbToHex(cue.actions.beam?.color ?? cue.actions.stick?.color ?? [80, 84, 96]);
            const isSelected = cue.id === selectedCueId;

            return (
              <div
                key={cue.id}
                role="button"
                tabIndex={0}
                className={`timecue-row ${isSelected ? "selected" : ""} ${cue.enabled ? "" : "disabled"}`}
                onClick={() => onSelectCue(cue)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onSelectCue(cue);
                  }
                }}
              >
                <div style={{ display: "flex", flexDirection: "column" }}>
                  <span className="mono" style={{ fontSize: 11.5, fontWeight: 700 }}>
                    {cue.bar_label}
                  </span>
                  <span className="mono" style={{ fontSize: 9.5, color: "var(--text-muted)" }}>
                    {cue.timecode}
                  </span>
                </div>

                <div className="cue-swatches">
                  <span
                    className="cue-swatch-bar"
                    style={{ background: cue.actions.stick?.enabled ? stickHex : "transparent" }}
                    title="Cor Stick"
                  />
                  <span
                    className="cue-swatch-bar"
                    style={{ background: cue.actions.beam?.enabled ? beamHex : "transparent" }}
                    title="Cor Beam"
                  />
                </div>

                <div className="timecue-summary">
                  <div className="timecue-summary-main">
                    {cue.label || cue.cue_type || `TimeCue ${cue.bar_label}`}
                  </div>
                  <div className="timecue-summary-sub">{summarizeActions(cue)}</div>
                </div>

                <div style={{ display: "flex", gap: 2 }} onClick={(e) => e.stopPropagation()}>
                  <button
                    type="button"
                    className="btn-ghost"
                    style={{ padding: 3 }}
                    onClick={() => onToggleEnabled(cue)}
                    title={cue.enabled ? "Desativar TimeCue" : "Ativar TimeCue"}
                  >
                    {cue.enabled ? <Eye size={12} strokeWidth={1.75} /> : <EyeOff size={12} strokeWidth={1.75} />}
                  </button>
                  <button
                    type="button"
                    className="btn-ghost"
                    style={{ padding: 3 }}
                    onClick={() => onDeleteCue(cue.id)}
                    title="Excluir TimeCue"
                  >
                    <Trash2 size={12} strokeWidth={1.75} />
                  </button>
                </div>
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
}
