import { ClipboardPaste, Clock, Copy, Eye, EyeOff, Flame, PlusCircle, Trash2 } from "lucide-react";
import { EFFECT_LABELS_PT, type TimeCue, type TrackScene } from "../../types/faria";
import { formatSceneStepBars, rgbToHex } from "../../utils/music";

interface TimeCueListPanelProps {
  timecues: TimeCue[];
  scenes?: TrackScene[];
  selectedCueId: number | null;
  selectedCueIds?: number[];
  selectedSceneId?: number | null;
  copiedItemLabel?: string | null;
  onSelectCue: (cue: TimeCue, multi?: boolean) => void;
  onSelectScene?: (scene: TrackScene) => void;
  onToggleEnabled: (cue: TimeCue) => void;
  onToggleSceneEnabled?: (scene: TrackScene) => void;
  onDeleteCue: (cueId: number) => void;
  onDeleteScene?: (sceneId: number) => void;
  onCopySelectedItem?: () => void;
  onPasteCopiedItem?: () => void;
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
  return parts.length > 0 ? parts.join(" · ") : "Sem ações ativas";
}

export function TimeCueListPanel({
  timecues,
  scenes = [],
  selectedCueId,
  selectedCueIds,
  selectedSceneId = null,
  copiedItemLabel,
  onSelectCue,
  onSelectScene,
  onToggleEnabled,
  onToggleSceneEnabled,
  onDeleteCue,
  onDeleteScene,
  onCopySelectedItem,
  onPasteCopiedItem,
}: TimeCueListPanelProps) {
  const totalItems = timecues.length + scenes.length;
  const selectedCueSet = new Set(
    selectedCueIds && selectedCueIds.length > 0
      ? selectedCueIds
      : selectedCueId !== null
        ? [selectedCueId]
        : [],
  );
  const canCopySelected = selectedSceneId !== null || selectedCueSet.size >= 1;
  return (
    <aside className="pane" aria-label="Lista cronológica de Cenas e TimeCues">
      <div className="pane-header">
        <div className="pane-title">
          <Clock size={12} strokeWidth={1.85} />
          <span>{scenes.length > 0 ? "Cenas e TimeCues" : "TimeCues"}</span>
          <span className="pane-count-pill">{totalItems}</span>
          {selectedCueSet.size > 1 && (
            <span className="pane-count-pill" style={{ color: "#e5c8ff", borderColor: "var(--accent-border)" }}>
              {selectedCueSet.size} sel.
            </span>
          )}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
          {onCopySelectedItem && (
            <button
              type="button"
              className="btn-ghost btn-icon-sm"
              disabled={!canCopySelected}
              onClick={onCopySelectedItem}
              aria-label="Copiar Cena ou TimeCues selecionados (Ctrl+C)"
              title={
                selectedCueSet.size > 1
                  ? `Copiar ${selectedCueSet.size} TimeCues selecionados (Ctrl+C)`
                  : "Copiar TimeCue ou Cena selecionada (Ctrl+C)"
              }
            >
              <Copy size={11} strokeWidth={1.85} />
            </button>
          )}
          {onPasteCopiedItem && (
            <button
              type="button"
              className={`btn-ghost btn-icon-sm ${copiedItemLabel ? "btn-active" : ""}`}
              disabled={!copiedItemLabel}
              onClick={onPasteCopiedItem}
              aria-label="Colar TimeCue ou Cena na agulha atual (Ctrl+V)"
              title={
                copiedItemLabel
                  ? `Colar ${copiedItemLabel} na posição do cursor (Ctrl+V)`
                  : "Copie um TimeCue ou Cena antes com Ctrl+C"
              }
            >
              <ClipboardPaste size={11} strokeWidth={1.85} />
            </button>
          )}
          <span className="mono" style={{ fontSize: 10, color: "var(--text-muted)", marginLeft: 2 }}>
            BAR
          </span>
        </div>
      </div>

      <div className="timecue-list-scroll">
        {totalItems === 0 ? (
          <div className="timecue-empty">
            <PlusCircle size={20} strokeWidth={1.5} color="var(--text-muted)" />
            <span>
              Nenhum TimeCue nesta faixa. Clique na waveform e pressione <strong>+ TimeCue</strong> ou <strong>+ Cena</strong> para começar.
            </span>
          </div>
        ) : (
          <>
            {scenes.length > 0 && (
              <div className="scene-list-group">
                <div className="scene-list-subheader">
                  <Flame size={11} strokeWidth={1.9} />
                  <span>Cenas ({scenes.length})</span>
                </div>
                {scenes.map((scene) => {
                  const isSelected = scene.id === selectedSceneId;
                  const stepLabel = formatSceneStepBars(scene.step_beats);

                  return (
                    <div
                      key={`scene-${scene.id}`}
                      role="button"
                      tabIndex={0}
                      className={`timecue-row scene-row ${isSelected ? "selected" : ""} ${scene.enabled ? "" : "disabled"}`}
                      onClick={() => onSelectScene?.(scene)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          onSelectScene?.(scene);
                        }
                      }}
                    >
                      <div style={{ display: "flex", flexDirection: "column" }}>
                        <span className="mono" style={{ fontSize: 11, fontWeight: 700, color: "#fb923c" }}>
                          {scene.start_bar_label} - {scene.end_bar_label}
                        </span>
                        <span className="mono" style={{ fontSize: 10, color: "var(--text-muted)" }}>
                          {stepLabel}
                        </span>
                      </div>

                      <div className="cue-swatches">
                        <span
                          className="cue-swatch-bar"
                          style={{ background: scene.enabled ? "#f97316" : "transparent" }}
                          title="Cena Fogueira (JBL Stick)"
                        />
                      </div>

                      <div className="timecue-summary">
                        <div className="timecue-summary-main">{scene.label || "Fogueira"}</div>
                        <div className="timecue-summary-sub">
                          Stick: Fogueira · {stepLabel}
                          {scene.exit_mode === "hold_until_cue" ? " · Até TimeCue" : ""}
                        </div>
                      </div>

                      <div style={{ display: "flex", gap: 2 }} onClick={(e) => e.stopPropagation()}>
                        {onToggleSceneEnabled && (
                          <button
                            type="button"
                            className="btn-ghost btn-icon-sm"
                            onClick={() => onToggleSceneEnabled(scene)}
                            aria-label={scene.enabled ? "Desativar Cena" : "Ativar Cena"}
                            title={scene.enabled ? "Desativar Cena" : "Ativar Cena"}
                          >
                            {scene.enabled ? <Eye size={12} strokeWidth={1.8} /> : <EyeOff size={12} strokeWidth={1.8} />}
                          </button>
                        )}
                        {onDeleteScene && (
                          <button
                            type="button"
                            className="btn-ghost btn-icon-sm"
                            onClick={() => onDeleteScene(scene.id)}
                            aria-label="Excluir Cena"
                            title="Excluir Cena"
                          >
                            <Trash2 size={12} strokeWidth={1.8} />
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {timecues.map((cue) => {
              const stickHex = rgbToHex(cue.actions.stick?.color ?? [80, 84, 96]);
              const beamHex = rgbToHex(cue.actions.beam?.color ?? cue.actions.stick?.color ?? [80, 84, 96]);
              const isSelected = selectedCueSet.has(cue.id);

              return (
                <div
                  key={cue.id}
                  role="button"
                  tabIndex={0}
                  className={`timecue-row ${isSelected ? "selected" : ""} ${cue.enabled ? "" : "disabled"}`}
                  onClick={(e) => onSelectCue(cue, e.ctrlKey || e.metaKey)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onSelectCue(cue, e.ctrlKey || e.metaKey);
                    }
                  }}
                >
                  <div style={{ display: "flex", flexDirection: "column" }}>
                    <span className="mono" style={{ fontSize: 11.5, fontWeight: 700, color: "var(--text-primary)" }}>
                      {cue.bar_label}
                    </span>
                    <span className="mono" style={{ fontSize: 10, color: "var(--text-muted)" }}>
                      {cue.timecode}
                    </span>
                  </div>

                  <div className="cue-swatches">
                    <span
                      className="cue-swatch-bar"
                      style={{ background: cue.actions.stick?.enabled ? stickHex : "transparent" }}
                      title="Cor JBL Stick"
                    />
                    <span
                      className="cue-swatch-bar"
                      style={{ background: cue.actions.beam?.enabled ? beamHex : "transparent" }}
                      title="Cor JBL Beam"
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
                      className="btn-ghost btn-icon-sm"
                      onClick={() => onToggleEnabled(cue)}
                      aria-label={cue.enabled ? "Desativar TimeCue" : "Ativar TimeCue"}
                      title={cue.enabled ? "Desativar TimeCue" : "Ativar TimeCue"}
                    >
                      {cue.enabled ? <Eye size={12} strokeWidth={1.8} /> : <EyeOff size={12} strokeWidth={1.8} />}
                    </button>
                    <button
                      type="button"
                      className="btn-ghost btn-icon-sm"
                      onClick={() => onDeleteCue(cue.id)}
                      aria-label="Excluir TimeCue"
                      title="Excluir TimeCue"
                    >
                      <Trash2 size={12} strokeWidth={1.8} />
                    </button>
                  </div>
                </div>
              );
            })}
          </>
        )}
      </div>
    </aside>
  );
}
