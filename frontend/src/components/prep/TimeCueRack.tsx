import { useEffect, useState } from "react";
import {
  Activity,
  Check,
  ChevronLeft,
  ChevronRight,
  Flame,
  Link2,
  Pencil,
  Play,
  Plus,
  Power,
  RefreshCw,
  Save,
  Sliders,
  Trash2,
  X,
} from "lucide-react";
import {
  BEAM_EFFECTS,
  EFFECT_LABELS_PT,
  EVENT_TYPE_LABELS_PT,
  QUICK_SWATCHES,
  STICK_CONTROLLABLE_EFFECTS,
  STICK_MONO_EFFECTS,
  STICK_SECONDARY_AUTO_EFFECTS,
  STICK_THEMATIC_EFFECTS,
  getEffectDescription,
  normalizeUiEffect,
  type AnchorMode,
  type BatchCuePatch,
  type CueSuggestion,
  type DeviceAction,
  type DeviceActionPatch,
  type SceneExitMode,
  type TimeCue,
  type TimeCueActions,
  type TrackDetail,
  type TrackScene,
  type TrackStructure,
} from "../../types/faria";
import {
  beatToTimeMs,
  formatBeatToBars,
  formatDurationInBars,
  formatMsToTimecode,
  hexToRgb,
  parseBarsToBeat,
  rgbToHex,
} from "../../utils/music";

interface TimeCueRackProps {
  track: TrackDetail | null;
  selectedCue: TimeCue | null;
  selectedCues?: TimeCue[];
  selectedScene?: TrackScene | null;
  selectedSuggestion: CueSuggestion | null;
  structure: TrackStructure | null;
  cursorBeat: number;
  liveArmed: boolean;
  customColors?: [number, number, number][];
  suggestions: CueSuggestion[];
  busyAnalysis: boolean;
  onAddCustomColor?: (rgb: [number, number, number]) => void;
  onRemoveCustomColor?: (rgb: [number, number, number]) => void;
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
  onBatchSaveCues?: (cueIds: number[], patch: BatchCuePatch) => void;
  onSaveScene?: (payload: {
    id: number;
    start_beat: number;
    end_beat: number;
    label: string;
    step_beats: number;
    exit_mode: SceneExitMode;
    enabled: boolean;
  }) => void;
  onSaveSuggestion: (payload: {
    id: number;
    beat_pos: number;
    time_ms: number;
    label: string;
    cue_type: string;
    actions: TimeCueActions;
  }) => void;
  onDeleteCue: (cueId: number) => void;
  onDeleteCues?: (cueIds: number[]) => void;
  onDeleteScene?: (sceneId: number) => void;
  onNudgeCursor: (deltaBeats: number) => void;
  onTestCueLights: (actions: TimeCueActions) => void;
  onTestScenePulse?: () => void;
  onAnalyzeTrack: (force?: boolean) => void;
  onSelectSuggestion: (sug: CueSuggestion) => void;
  onAcceptSuggestion: (
    sug: CueSuggestion,
    overrides?: {
      beat_pos: number;
      time_ms: number;
      label: string;
      cue_type: string;
      actions: TimeCueActions;
    },
  ) => void;
  onRejectSuggestion: (sug: CueSuggestion) => void;
}

const DEFAULT_STICK: DeviceAction = {
  enabled: true,
  effect: "FREEZE",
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

const MIXED_SENTINEL = "__MIXED__";

function resolveUniform<T>(
  items: T[],
  equals: (a: T, b: T) => boolean = (a, b) => a === b,
): { mixed: boolean; value: T | null } {
  if (items.length === 0) return { mixed: false, value: null };
  const first = items[0];
  for (let i = 1; i < items.length; i++) {
    if (!equals(first, items[i])) {
      return { mixed: true, value: null };
    }
  }
  return { mixed: false, value: first };
}

function summarizeDeviceSelection(
  cues: TimeCue[],
  deviceKey: "stick" | "beam",
  fallback: DeviceAction,
): {
  action: DeviceAction | null;
  mixedKeys: string[];
} {
  const devs = cues.map((c) => c.actions[deviceKey]);
  const present = devs.filter((d): d is DeviceAction => Boolean(d));
  if (present.length === 0) {
    return { action: null, mixedKeys: [] };
  }
  const allPresent = present.length === devs.length;
  const mixedKeys: string[] = [];

  const enU = resolveUniform(present.map((d) => d.enabled));
  const effU = resolveUniform(present.map((d) => normalizeUiEffect(d.effect)));
  const colU = resolveUniform(
    present.map((d) => d.color),
    (a, b) => a[0] === b[0] && a[1] === b[1] && a[2] === b[2],
  );

  if (!allPresent || enU.mixed) mixedKeys.push(`${deviceKey}.enabled`);
  if (!allPresent || effU.mixed) mixedKeys.push(`${deviceKey}.effect`);
  if (!allPresent || colU.mixed) mixedKeys.push(`${deviceKey}.color`);

  let backlight: boolean | null = fallback.backlight ?? null;
  let brightness: number | null = fallback.brightness;
  let speed: number | null = fallback.speed;

  if (deviceKey === "stick") {
    const blU = resolveUniform(present.map((d) => d.backlight ?? null));
    if (!allPresent || blU.mixed) mixedKeys.push("stick.backlight");
    else backlight = blU.value;
  } else {
    const brU = resolveUniform(present.map((d) => d.brightness ?? null));
    const spU = resolveUniform(present.map((d) => d.speed ?? null));
    if (!allPresent || brU.mixed) mixedKeys.push("beam.brightness");
    else brightness = brU.value;
    if (!allPresent || spU.mixed) mixedKeys.push("beam.speed");
    else speed = spU.value;
  }

  return {
    action: {
      enabled: !enU.mixed && enU.value !== null ? enU.value : fallback.enabled,
      effect: !effU.mixed && effU.value !== null ? effU.value : fallback.effect,
      color: !colU.mixed && colU.value !== null ? [...colU.value] : [...fallback.color],
      brightness,
      speed,
      ...(deviceKey === "stick" ? { backlight } : {}),
    },
    mixedKeys,
  };
}

function buildDevicePatch(
  deviceKey: "stick" | "beam",
  current: DeviceAction | null,
  dirtyFields: Set<string>,
): DeviceActionPatch | null | undefined {
  if (dirtyFields.has(`${deviceKey}.removed`)) return null;
  if (dirtyFields.has(`${deviceKey}.added`) && current) {
    return deviceKey === "stick"
      ? {
          enabled: current.enabled,
          effect: current.effect,
          color: current.color,
          backlight: current.backlight ?? null,
        }
      : {
          enabled: current.enabled,
          effect: current.effect,
          color: current.color,
          brightness: current.brightness,
          speed: current.speed,
        };
  }
  if (!current) return undefined;
  const out: DeviceActionPatch = {};
  if (dirtyFields.has(`${deviceKey}.enabled`)) out.enabled = current.enabled;
  if (dirtyFields.has(`${deviceKey}.effect`)) out.effect = current.effect;
  if (dirtyFields.has(`${deviceKey}.color`)) out.color = current.color;
  if (deviceKey === "stick" && dirtyFields.has("stick.backlight")) {
    out.backlight = current.backlight ?? null;
  }
  if (deviceKey === "beam" && dirtyFields.has("beam.brightness")) {
    out.brightness = current.brightness;
  }
  if (deviceKey === "beam" && dirtyFields.has("beam.speed")) {
    out.speed = current.speed;
  }
  return Object.keys(out).length > 0 ? out : undefined;
}

export function TimeCueRack({
  track,
  selectedCue,
  selectedCues = [],
  selectedScene = null,
  selectedSuggestion,
  structure,
  cursorBeat,
  liveArmed,
  customColors = [],
  suggestions,
  busyAnalysis,
  onAddCustomColor,
  onRemoveCustomColor,
  onSaveCue,
  onBatchSaveCues,
  onSaveScene,
  onSaveSuggestion,
  onDeleteCue,
  onDeleteCues,
  onDeleteScene,
  onNudgeCursor,
  onTestCueLights,
  onTestScenePulse,
  onAnalyzeTrack,
  onSelectSuggestion,
  onAcceptSuggestion,
  onRejectSuggestion,
}: TimeCueRackProps) {
  const [rackTab, setRackTab] = useState<"rack" | "dsp">("rack");
  const [barText, setBarText] = useState("1.1");
  const [anchorMode, setAnchorMode] = useState<AnchorMode>("beat");
  const [label, setLabel] = useState("");
  const [cueType, setCueType] = useState("DROP");
  const [enabled, setEnabled] = useState(true);
  const [linkColors, setLinkColors] = useState(true);
  const [stick, setStick] = useState<DeviceAction | null>({ ...DEFAULT_STICK });
  const [beam, setBeam] = useState<DeviceAction | null>({ ...DEFAULT_BEAM });
  const [mixedFields, setMixedFields] = useState<Set<string>>(() => new Set());
  const [dirtyFields, setDirtyFields] = useState<Set<string>>(() => new Set());

  const [sceneLabel, setSceneLabel] = useState("Fogueira");
  const [sceneStartBar, setSceneStartBar] = useState("1.1");
  const [sceneEndBar, setSceneEndBar] = useState("5.1");
  const [sceneStepBeats, setSceneStepBeats] = useState<number>(4);
  const [sceneExitMode, setSceneExitMode] = useState<SceneExitMode>("restore");
  const [sceneEnabled, setSceneEnabled] = useState(true);

  const editingSuggestion = selectedSuggestion !== null;
  const editingScene = selectedScene !== null && !editingSuggestion;
  const isMultiCue = !editingSuggestion && !editingScene && selectedCues.length > 1;
  const multiIdsKey = selectedCues.map((c) => c.id).join(",");

  const isMixed = (field: string) => isMultiCue && mixedFields.has(field);

  const markBatchEdited = (...fields: string[]) => {
    if (!isMultiCue) return;
    setMixedFields((prev) => {
      const next = new Set(prev);
      for (const f of fields) next.delete(f);
      return next;
    });
    setDirtyFields((prev) => {
      const next = new Set(prev);
      for (const f of fields) next.add(f);
      return next;
    });
  };

  // Sincroniza formulário quando seleciona Sugestão DSP, múltiplos TimeCues (Ctrl+Clique) ou TimeCue único
  useEffect(() => {
    setDirtyFields(new Set());
    if (selectedSuggestion) {
      setMixedFields(new Set());
      setRackTab("rack");
      setBarText(selectedSuggestion.bar_label ?? formatBeatToBars(selectedSuggestion.beat_pos));
      setAnchorMode("beat");
      setLabel(selectedSuggestion.label || "");
      setCueType(selectedSuggestion.cue_type || "DROP");
      setEnabled(true);
      setStick(
        selectedSuggestion.actions.stick
          ? {
              ...selectedSuggestion.actions.stick,
              effect: normalizeUiEffect(selectedSuggestion.actions.stick.effect),
            }
          : null,
      );
      setBeam(
        selectedSuggestion.actions.beam
          ? {
              ...selectedSuggestion.actions.beam,
              effect: normalizeUiEffect(selectedSuggestion.actions.beam.effect),
            }
          : null,
      );
      const sc = selectedSuggestion.actions.stick?.color;
      const bc = selectedSuggestion.actions.beam?.color;
      setLinkColors(Boolean(sc && bc && sc[0] === bc[0] && sc[1] === bc[1] && sc[2] === bc[2]));
    } else if (selectedCues.length > 1 && !selectedScene) {
      setRackTab("rack");
      const nextMixed = new Set<string>();
      const lblU = resolveUniform(selectedCues.map((c) => c.label));
      const typU = resolveUniform(selectedCues.map((c) => c.cue_type || ""));
      const ancU = resolveUniform(selectedCues.map((c) => c.anchor_mode));
      const enU = resolveUniform(selectedCues.map((c) => c.enabled));

      if (lblU.mixed) nextMixed.add("label");
      if (typU.mixed) nextMixed.add("cue_type");
      if (ancU.mixed) nextMixed.add("anchor_mode");
      if (enU.mixed) nextMixed.add("enabled");

      const stickSum = summarizeDeviceSelection(selectedCues, "stick", DEFAULT_STICK);
      const beamSum = summarizeDeviceSelection(selectedCues, "beam", DEFAULT_BEAM);
      for (const k of stickSum.mixedKeys) nextMixed.add(k);
      for (const k of beamSum.mixedKeys) nextMixed.add(k);

      setMixedFields(nextMixed);
      setBarText("*");
      setLabel(!lblU.mixed && lblU.value !== null ? lblU.value : "");
      setCueType(!typU.mixed && typU.value !== null ? typU.value : "");
      setAnchorMode(!ancU.mixed && ancU.value !== null ? ancU.value : "beat");
      setEnabled(!enU.mixed && enU.value !== null ? enU.value : true);
      setStick(stickSum.action);
      setBeam(beamSum.action);
      const sc = stickSum.action?.color;
      const bc = beamSum.action?.color;
      setLinkColors(
        Boolean(
          sc &&
            bc &&
            !nextMixed.has("stick.color") &&
            !nextMixed.has("beam.color") &&
            sc[0] === bc[0] &&
            sc[1] === bc[1] &&
            sc[2] === bc[2],
        ),
      );
    } else if (selectedCue) {
      setMixedFields(new Set());
      setRackTab("rack");
      setBarText(selectedCue.bar_label);
      setAnchorMode(selectedCue.anchor_mode);
      setLabel(selectedCue.label);
      setCueType(selectedCue.cue_type || "");
      setEnabled(selectedCue.enabled);
      setStick(
        selectedCue.actions.stick
          ? { ...selectedCue.actions.stick, effect: normalizeUiEffect(selectedCue.actions.stick.effect) }
          : null,
      );
      setBeam(
        selectedCue.actions.beam
          ? { ...selectedCue.actions.beam, effect: normalizeUiEffect(selectedCue.actions.beam.effect) }
          : null,
      );
      const sc = selectedCue.actions.stick?.color;
      const bc = selectedCue.actions.beam?.color;
      setLinkColors(Boolean(sc && bc && sc[0] === bc[0] && sc[1] === bc[1] && sc[2] === bc[2]));
    } else {
      setMixedFields(new Set());
      setBarText(formatBeatToBars(cursorBeat));
      setAnchorMode("beat");
      setLabel("");
      setCueType("DROP");
      setEnabled(true);
      setStick({ ...DEFAULT_STICK });
      setBeam({ ...DEFAULT_BEAM });
    }
  }, [selectedCue?.id, multiIdsKey, selectedSuggestion?.id, selectedScene?.id]);

  useEffect(() => {
    if (!isMultiCue && selectedCue && !selectedSuggestion) {
      setBarText(selectedCue.bar_label);
    }
  }, [isMultiCue, selectedCue?.id, selectedCue?.bar_label, selectedSuggestion]);

  useEffect(() => {
    if (!selectedCue && !isMultiCue && !selectedSuggestion && !selectedScene) {
      setBarText(formatBeatToBars(cursorBeat));
    }
  }, [cursorBeat, selectedCue, isMultiCue, selectedSuggestion, selectedScene]);

  useEffect(() => {
    if (selectedScene && !selectedSuggestion) {
      setRackTab("rack");
      setSceneLabel(selectedScene.label || "Fogueira");
      setSceneStartBar(selectedScene.start_bar_label || formatBeatToBars(selectedScene.start_beat));
      setSceneEndBar(selectedScene.end_bar_label || formatBeatToBars(selectedScene.end_beat));
      setSceneStepBeats(selectedScene.step_beats || 4);
      setSceneExitMode(selectedScene.exit_mode === "hold_until_cue" ? "hold_until_cue" : "restore");
      setSceneEnabled(selectedScene.enabled);
    }
  }, [
    selectedScene?.id,
    selectedScene?.start_beat,
    selectedScene?.end_beat,
    selectedScene?.label,
    selectedScene?.step_beats,
    selectedScene?.exit_mode,
    selectedScene?.enabled,
    selectedSuggestion,
  ]);

  const effBpm = track && track.bpm > 0 ? track.bpm : 120;
  const firstBeatMs = track?.first_beat_ms || 0;
  const trackBeatgrid = track?.beatgrid;
  const fallbackBeat = selectedSuggestion
    ? selectedSuggestion.beat_pos
    : selectedCue
      ? selectedCue.beat_pos
      : cursorBeat;
  const activeBeat = parseBarsToBeat(barText) ?? fallbackBeat;
  const activeTimeMs = Math.max(0, beatToTimeMs(activeBeat, effBpm, firstBeatMs, trackBeatgrid));

  const parsedSceneStart = parseBarsToBeat(sceneStartBar) ?? selectedScene?.start_beat ?? 0;
  const parsedSceneEndRaw = parseBarsToBeat(sceneEndBar) ?? selectedScene?.end_beat ?? parsedSceneStart + 16;
  const parsedSceneEnd = Math.max(parsedSceneStart + 0.5, parsedSceneEndRaw);
  const sceneStartMs = Math.max(0, beatToTimeMs(parsedSceneStart, effBpm, firstBeatMs, trackBeatgrid));
  const sceneEndMs = Math.max(sceneStartMs + 50, beatToTimeMs(parsedSceneEnd, effBpm, firstBeatMs, trackBeatgrid));

  const nudgeSceneBoundary = (which: "start" | "end", deltaBeats: number) => {
    if (which === "start") {
      const next = Math.max(-64, Math.min(parsedSceneEnd - 0.5, parsedSceneStart + deltaBeats));
      setSceneStartBar(formatBeatToBars(next));
      return;
    }
    const next = Math.max(parsedSceneStart + 0.5, parsedSceneEnd + deltaBeats);
    setSceneEndBar(formatBeatToBars(next));
  };

  const handleSaveSceneClick = () => {
    if (!selectedScene || !onSaveScene) return;
    onSaveScene({
      id: selectedScene.id,
      start_beat: parsedSceneStart,
      end_beat: parsedSceneEnd,
      label: sceneLabel.trim() || "Fogueira",
      step_beats: sceneStepBeats,
      exit_mode: sceneExitMode,
      enabled: sceneEnabled,
    });
  };

  const buildCurrentActions = (): TimeCueActions => {
    const actions: TimeCueActions = {};
    if (stick) actions.stick = stick;
    if (beam) actions.beam = beam;
    return actions;
  };

  const nudgeEditedBar = (deltaBeats: number) => {
    if (selectedCue || selectedSuggestion) {
      const next = activeBeat + deltaBeats;
      setBarText(formatBeatToBars(next));
    }
    onNudgeCursor(deltaBeats);
  };

  const updateStickColor = (rgb: [number, number, number]) => {
    setStick((prev) => (prev ? { ...prev, color: rgb } : null));
    if (linkColors) {
      setBeam((prev) => (prev ? { ...prev, color: rgb } : null));
      markBatchEdited("stick.color", "beam.color");
    } else {
      markBatchEdited("stick.color");
    }
  };

  const updateBeamColor = (rgb: [number, number, number]) => {
    setBeam((prev) => (prev ? { ...prev, color: rgb } : null));
    if (linkColors) {
      setStick((prev) => (prev ? { ...prev, color: rgb } : null));
      markBatchEdited("beam.color", "stick.color");
    } else {
      markBatchEdited("beam.color");
    }
  };

  const renderColorRow = (
    deviceName: "Stick" | "Beam",
    currentColor: [number, number, number],
    mixedField: string,
    onPick: (rgb: [number, number, number]) => void,
  ) => {
    const activeHex = rgbToHex(currentColor);
    const isMixedColor = isMixed(mixedField);
    const mergedPresets = QUICK_SWATCHES.map((sw) => ({ rgb: [...sw] as [number, number, number], custom: false }));
    const presetHexes = new Set(mergedPresets.map((p) => rgbToHex(p.rgb)));
    for (const cw of customColors) {
      const hex = rgbToHex(cw);
      if (!presetHexes.has(hex)) {
        mergedPresets.push({ rgb: [...cw] as [number, number, number], custom: true });
      }
    }

    return (
      <div className="device-row" style={{ alignItems: "flex-start" }}>
        <span className="device-label" style={{ paddingTop: 5 }}>
          Cor RGB
        </span>
        <input
          type="color"
          aria-label={`Cor RGB do JBL ${deviceName}`}
          className="color-well"
          style={{ width: 28, flexShrink: 0 }}
          value={activeHex}
          onChange={(e) => onPick(hexToRgb(e.target.value))}
          title="Escolher qualquer cor personalizada"
        />
        <div className="swatch-strip" style={{ flexWrap: "wrap", flex: 1 }}>
          {mergedPresets.map(({ rgb, custom }) => {
            const hex = rgbToHex(rgb);
            return (
              <button
                key={`${custom ? "c" : "p"}-${hex}`}
                type="button"
                className={`color-swatch-btn ${custom ? "custom" : ""} ${!isMixedColor && activeHex === hex ? "active" : ""}`}
                style={{ background: hex }}
                aria-label={`Selecionar cor ${hex} para ${deviceName}`}
                title={
                  custom
                    ? `Cor salva ${hex.toUpperCase()} (clique para aplicar · botão direito remove)`
                    : `Selecionar ${hex.toUpperCase()}`
                }
                onClick={() => onPick([...rgb])}
                onContextMenu={
                  custom && onRemoveCustomColor
                    ? (e) => {
                        e.preventDefault();
                        onRemoveCustomColor([...rgb]);
                      }
                    : undefined
                }
              />
            );
          })}
          {onAddCustomColor && (
            <button
              type="button"
              className="color-add-btn"
              onClick={() => onAddCustomColor([...currentColor])}
              aria-label={`Adicionar cor ${activeHex.toUpperCase()} à paleta do Studio`}
              title={`Adicionar cor atual (${activeHex.toUpperCase()}) à paleta do Studio`}
            >
              <Plus size={10} strokeWidth={2.4} />
              <span>Cor</span>
            </button>
          )}
        </div>
      </div>
    );
  };

  const handleSave = () => {
    if (isMultiCue && onBatchSaveCues) {
      const patch: BatchCuePatch = {};
      if (dirtyFields.has("label")) patch.label = label;
      if (dirtyFields.has("cue_type")) patch.cue_type = cueType;
      if (dirtyFields.has("anchor_mode")) patch.anchor_mode = anchorMode;
      if (dirtyFields.has("enabled")) patch.enabled = enabled;
      const sPatch = buildDevicePatch("stick", stick, dirtyFields);
      const bPatch = buildDevicePatch("beam", beam, dirtyFields);
      if (sPatch !== undefined) patch.stick_patch = sPatch;
      if (bPatch !== undefined) patch.beam_patch = bPatch;
      if (Object.keys(patch).length === 0) return;
      onBatchSaveCues(
        selectedCues.map((c) => c.id),
        patch,
      );
      setDirtyFields(new Set());
      return;
    }

    const actions = buildCurrentActions();
    if (!actions.stick && !actions.beam) return;

    if (selectedSuggestion) {
      onSaveSuggestion({
        id: selectedSuggestion.id,
        beat_pos: activeBeat,
        time_ms: activeTimeMs,
        label,
        cue_type: cueType || "DROP",
        actions,
      });
      return;
    }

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

  const handleAcceptEditedSuggestion = () => {
    if (!selectedSuggestion) return;
    const actions = buildCurrentActions();
    if (!actions.stick && !actions.beam) return;
    onAcceptSuggestion(selectedSuggestion, {
      beat_pos: activeBeat,
      time_ms: activeTimeMs,
      label,
      cue_type: cueType || "DROP",
      actions,
    });
  };

  const rackTabLabel = selectedSuggestion
    ? `Sugestão — Bar ${formatBeatToBars(activeBeat)} · ${Math.round(selectedSuggestion.confidence * 100)}%`
    : editingScene
      ? `Cena — Bar ${formatBeatToBars(parsedSceneStart)} - ${formatBeatToBars(parsedSceneEnd)}`
      : isMultiCue
        ? `Edição em Lote — ${selectedCues.length} TimeCues`
        : selectedCue
          ? `Rack do TimeCue — Bar ${selectedCue.bar_label}`
          : `Novo TimeCue — Bar ${formatBeatToBars(activeBeat)}`;

  const hasMixedTestFields =
    isMultiCue &&
    (isMixed("stick.effect") ||
      isMixed("stick.color") ||
      isMixed("beam.effect") ||
      isMixed("beam.color"));

  return (
    <section className="prep-bottom-rack" aria-label="Rack de efeitos e análise DSP do Modo Studio">
      <div className="rack-header">
        <div className="rack-tabs" role="tablist" aria-label="Abas do rack de efeitos">
          <button
            type="button"
            role="tab"
            aria-selected={rackTab === "rack"}
            className={`rack-tab-btn ${rackTab === "rack" ? "active" : ""} ${editingSuggestion ? "editing-suggestion" : ""}`}
            onClick={() => setRackTab("rack")}
          >
            {editingScene ? <Flame size={12} strokeWidth={1.85} /> : <Sliders size={12} strokeWidth={1.85} />}
            <span>{rackTabLabel}</span>
            {editingSuggestion && <span className="suggestion-mode-pill">PENDENTE</span>}
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={rackTab === "dsp"}
            className={`rack-tab-btn ${rackTab === "dsp" ? "active" : ""}`}
            onClick={() => setRackTab("dsp")}
          >
            <Activity size={12} strokeWidth={1.85} />
            <span>Análise DSP</span>
            <span className="pane-count-pill">{suggestions.length}</span>
          </button>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          {rackTab === "rack" ? (
            editingScene && selectedScene ? (
              <>
                <button
                  type="button"
                  className="btn-sm"
                  disabled={!track || liveArmed || !onTestScenePulse}
                  onClick={() => onTestScenePulse?.()}
                  title={
                    liveArmed
                      ? "Desative LIVE ARM no topo para testar o pulso da cena no Stick"
                      : "Disparar um pulso de Fogueira no JBL Stick agora"
                  }
                >
                  <Play size={12} strokeWidth={1.9} />
                  <span>Testar Pulso</span>
                </button>
                {onDeleteScene && (
                  <button
                    type="button"
                    className="btn-sm btn-danger"
                    onClick={() => onDeleteScene(selectedScene.id)}
                  >
                    <Trash2 size={12} strokeWidth={1.9} />
                    <span>Excluir</span>
                  </button>
                )}
                <button
                  type="button"
                  className="btn-sm btn-scene"
                  disabled={!track || !onSaveScene}
                  onClick={handleSaveSceneClick}
                >
                  <Save size={12} strokeWidth={1.9} />
                  <span>Atualizar Cena</span>
                </button>
              </>
            ) : (
              <>
                {!stick && (
                  <button
                    type="button"
                    className="btn-sm"
                    onClick={() => {
                      setStick({ ...DEFAULT_STICK });
                      if (isMultiCue) {
                        setDirtyFields((prev) => {
                          const next = new Set(prev);
                          next.delete("stick.removed");
                          next.add("stick.added");
                          return next;
                        });
                        setMixedFields((prev) => {
                          const next = new Set(prev);
                          next.delete("stick.enabled");
                          next.delete("stick.effect");
                          next.delete("stick.color");
                          next.delete("stick.backlight");
                          return next;
                        });
                      }
                    }}
                  >
                    <Plus size={12} strokeWidth={2} />
                    <span>JBL Stick</span>
                  </button>
                )}
                {!beam && (
                  <button
                    type="button"
                    className="btn-sm"
                    onClick={() => {
                      setBeam({ ...DEFAULT_BEAM });
                      if (isMultiCue) {
                        setDirtyFields((prev) => {
                          const next = new Set(prev);
                          next.delete("beam.removed");
                          next.add("beam.added");
                          return next;
                        });
                        setMixedFields((prev) => {
                          const next = new Set(prev);
                          next.delete("beam.enabled");
                          next.delete("beam.effect");
                          next.delete("beam.color");
                          next.delete("beam.brightness");
                          next.delete("beam.speed");
                          return next;
                        });
                      }
                    }}
                  >
                    <Plus size={12} strokeWidth={2} />
                    <span>JBL Beam</span>
                  </button>
                )}
                <button
                  type="button"
                  className="btn-sm"
                  disabled={!track || liveArmed || (!stick && !beam) || hasMixedTestFields}
                  onClick={() => onTestCueLights(buildCurrentActions())}
                  title={
                    liveArmed
                      ? "Desative LIVE ARM no topo para testar efeitos nas luminárias físicas"
                      : hasMixedTestFields
                        ? "Defina os campos mistos (*) antes de testar nas luminárias"
                        : "Enviar esta configuração para as luminárias agora"
                  }
                >
                  <Play size={12} strokeWidth={1.9} />
                  <span>Testar Luzes</span>
                </button>

                {selectedSuggestion ? (
                  <>
                    <button
                      type="button"
                      className="btn-sm btn-danger"
                      onClick={() => onRejectSuggestion(selectedSuggestion)}
                      title="Descartar esta sugestão"
                    >
                      <X size={12} strokeWidth={2} />
                      <span>Rejeitar</span>
                    </button>
                    <button
                      type="button"
                      className="btn-sm"
                      disabled={!track || (!stick && !beam)}
                      onClick={handleSave}
                      title="Salvar alterações de cor, efeito e posição mantendo como sugestão pendente"
                    >
                      <Save size={12} strokeWidth={1.9} />
                      <span>Salvar Sugestão</span>
                    </button>
                    <button
                      type="button"
                      className="btn-sm btn-accent"
                      disabled={!track || (!stick && !beam)}
                      onClick={handleAcceptEditedSuggestion}
                      title="Converter esta sugestão em TimeCue oficial com as cores e efeitos atuais"
                    >
                      <Check size={12} strokeWidth={2.2} />
                      <span>Aceitar TimeCue</span>
                    </button>
                  </>
                ) : (
                  <>
                    {(selectedCue || isMultiCue) && (
                      <button
                        type="button"
                        className="btn-sm btn-danger"
                        onClick={() => {
                          if (isMultiCue && onDeleteCues) {
                            onDeleteCues(selectedCues.map((c) => c.id));
                          } else if (selectedCue) {
                            onDeleteCue(selectedCue.id);
                          }
                        }}
                      >
                        <Trash2 size={12} strokeWidth={1.9} />
                        <span>{isMultiCue ? `Excluir (${selectedCues.length})` : "Excluir"}</span>
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn-sm btn-accent"
                      disabled={!track || (!stick && !beam) || (isMultiCue && dirtyFields.size === 0)}
                      onClick={handleSave}
                    >
                      <Save size={12} strokeWidth={1.9} />
                      <span>
                        {isMultiCue
                          ? `Atualizar ${selectedCues.length} TimeCues`
                          : selectedCue
                            ? "Atualizar TimeCue"
                            : "Salvar TimeCue"}
                      </span>
                    </button>
                  </>
                )}
              </>
            )
          ) : (
            <>
              {structure && (
                <span className="mono" style={{ fontSize: 10.5, color: "var(--text-muted)", marginRight: 4 }}>
                  {structure.segments.length} seções · {structure.tempo.bpm.toFixed(1)} BPM
                </span>
              )}
              {structure && (
                <button
                  type="button"
                  className="btn-sm"
                  disabled={!track || !track.file_exists || busyAnalysis}
                  onClick={() => onAnalyzeTrack(true)}
                  title="Reprocessar o áudio do zero (útil após ajustar BPM ou 1ª Beat)"
                >
                  <RefreshCw size={11} strokeWidth={1.9} />
                  <span>Reanalisar</span>
                </button>
              )}
              <button
                type="button"
                className="btn-sm btn-accent"
                disabled={!track || !track.file_exists || busyAnalysis}
                onClick={() => onAnalyzeTrack(false)}
              >
                <Activity size={12} strokeWidth={1.9} />
                <span>{busyAnalysis ? "Analisando áudio..." : "Analisar Faixa (DSP)"}</span>
              </button>
            </>
          )}
        </div>
      </div>

      {!track ? (
        <div className="rack-body">
          <div className="rack-empty">
            <Sliders size={15} strokeWidth={1.75} color="var(--text-muted)" />
            <span>Selecione uma faixa na biblioteca acima para programar TimeCues ou analisar o áudio no Modo Studio.</span>
          </div>
        </div>
      ) : rackTab === "dsp" ? (
        <div className="rack-body">
          {suggestions.length === 0 ? (
            <div className="rack-empty">
              <Activity size={15} strokeWidth={1.75} color="var(--text-muted)" />
              <span>
                {!track.file_exists
                  ? "Áudio offline — conecte a unidade da faixa ou clique em Localizar para analisar por DSP."
                  : "Nenhuma sugestão pendente. Clique em Analisar Faixa (DSP) para detectar estrutura (Intro, Buildup, Breakdown, Core, Outro) e sugerir TimeCues editáveis."}
              </span>
            </div>
          ) : (
            suggestions.map((sug) => {
              const sEff = sug.actions.stick?.effect ?? "—";
              const bEff = sug.actions.beam?.effect ?? "—";
              const sHex = rgbToHex(sug.actions.stick?.color ?? [144, 12, 229]);
              const bHex = rgbToHex(sug.actions.beam?.color ?? sug.actions.stick?.color ?? [144, 12, 229]);
              const isSelected = selectedSuggestion?.id === sug.id;
              const eventTag = EVENT_TYPE_LABELS_PT[sug.event_type] ?? sug.cue_type;

              return (
                <div
                  key={sug.id}
                  className={`device-module suggestion-card ${isSelected ? "selected" : ""}`}
                  style={{ flex: "0 0 288px", minWidth: 276 }}
                >
                  <div className="device-module-head">
                    <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                      <span className="mono" style={{ fontWeight: 700 }}>
                        Bar {sug.bar_label ?? formatBeatToBars(sug.beat_pos)}
                      </span>
                      <span
                        style={{
                          color: "var(--text-secondary)",
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {sug.label || eventTag}
                      </span>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 4, flexShrink: 0 }}>
                      {sug.is_ambiguous && (
                        <span className="suggestion-ambig-pill" title="Fronteira ou evento com menor margem de confiança — revise no Rack">
                          REV
                        </span>
                      )}
                      <span className="pane-count-pill">{Math.round(sug.confidence * 100)}%</span>
                    </div>
                  </div>
                  <div className="device-module-body" style={{ justifyContent: "space-between", gap: 6 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 11, color: "var(--text-secondary)" }}>
                      <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                        <span className="device-live-swatch" style={{ background: sHex }} />
                        <span>Stick: <strong style={{ color: "var(--text-primary)" }}>{EFFECT_LABELS_PT[sEff] ?? sEff}</strong></span>
                      </span>
                      <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                        <span className="device-live-swatch" style={{ background: bHex }} />
                        <span>Beam: <strong style={{ color: "var(--text-primary)" }}>{EFFECT_LABELS_PT[bEff] ?? bEff}</strong></span>
                      </span>
                    </div>

                    <div
                      style={{
                        fontSize: 10.5,
                        color: "var(--text-muted)",
                        lineHeight: 1.32,
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        display: "-webkit-box",
                        WebkitLineClamp: 2,
                        WebkitBoxOrient: "vertical",
                      }}
                      title={sug.reason}
                    >
                      {sug.reason}
                    </div>

                    <div style={{ display: "flex", gap: 5 }}>
                      <button
                        type="button"
                        className="btn-sm"
                        style={{ flex: 1 }}
                        onClick={() => {
                          onSelectSuggestion(sug);
                          setRackTab("rack");
                        }}
                        title="Editar cores, efeitos e posição desta sugestão no Rack"
                      >
                        <Pencil size={11} strokeWidth={2} />
                        <span>Editar</span>
                      </button>
                      <button
                        type="button"
                        className="btn-sm btn-accent"
                        style={{ flex: 1 }}
                        onClick={() => onAcceptSuggestion(sug)}
                      >
                        <Check size={12} strokeWidth={2.2} />
                        <span>Aceitar</span>
                      </button>
                      <button
                        type="button"
                        className="btn-sm btn-icon"
                        onClick={() => onRejectSuggestion(sug)}
                        aria-label="Rejeitar sugestão"
                        title="Rejeitar sugestão"
                      >
                        <X size={12} strokeWidth={2} />
                      </button>
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </div>
      ) : editingScene ? (
        <div className="rack-body">
          {/* Bloco 1: Intervalo e Rótulo da Cena */}
          <div className="rack-meta-card">
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
              <span className="device-label" style={{ width: "auto", color: "#fb923c" }}>
                Intervalo da Cena
              </span>
              <span className="mono" style={{ fontSize: 11, color: "var(--text-secondary)" }}>
                {formatMsToTimecode(sceneStartMs, true)} - {formatMsToTimecode(sceneEndMs, true)}
              </span>
            </div>

            <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
              <span className="device-label" style={{ width: 38 }}>
                Início
              </span>
              <input
                type="text"
                aria-label="Início da Cena em compasso e batida"
                className="mono"
                value={sceneStartBar}
                onChange={(e) => setSceneStartBar(e.target.value)}
                style={{ width: 66, textAlign: "center", fontWeight: 700 }}
              />
              <button
                type="button"
                className="btn-sm"
                style={{ padding: "0 6px" }}
                onClick={() => nudgeSceneBoundary("start", -4)}
                title="Mover início -1 compasso"
              >
                -4
              </button>
              <button
                type="button"
                className="btn-icon-sm"
                onClick={() => nudgeSceneBoundary("start", -1)}
                aria-label="Mover início -1 batida"
                title="Mover início -1 batida"
              >
                <ChevronLeft size={12} strokeWidth={2} />
              </button>
              <button
                type="button"
                className="btn-icon-sm"
                onClick={() => nudgeSceneBoundary("start", 1)}
                aria-label="Mover início +1 batida"
                title="Mover início +1 batida"
              >
                <ChevronRight size={12} strokeWidth={2} />
              </button>
              <button
                type="button"
                className="btn-sm"
                style={{ padding: "0 6px" }}
                onClick={() => nudgeSceneBoundary("start", 4)}
                title="Mover início +1 compasso"
              >
                +4
              </button>
            </div>

            <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
              <span className="device-label" style={{ width: 38 }}>
                Fim
              </span>
              <input
                type="text"
                aria-label="Fim da Cena em compasso e batida"
                className="mono"
                value={sceneEndBar}
                onChange={(e) => setSceneEndBar(e.target.value)}
                style={{ width: 66, textAlign: "center", fontWeight: 700 }}
              />
              <button
                type="button"
                className="btn-sm"
                style={{ padding: "0 6px" }}
                onClick={() => nudgeSceneBoundary("end", -4)}
                title="Mover fim -1 compasso"
              >
                -4
              </button>
              <button
                type="button"
                className="btn-icon-sm"
                onClick={() => nudgeSceneBoundary("end", -1)}
                aria-label="Mover fim -1 batida"
                title="Mover fim -1 batida"
              >
                <ChevronLeft size={12} strokeWidth={2} />
              </button>
              <button
                type="button"
                className="btn-icon-sm"
                onClick={() => nudgeSceneBoundary("end", 1)}
                aria-label="Mover fim +1 batida"
                title="Mover fim +1 batida"
              >
                <ChevronRight size={12} strokeWidth={2} />
              </button>
              <button
                type="button"
                className="btn-sm"
                style={{ padding: "0 6px" }}
                onClick={() => nudgeSceneBoundary("end", 4)}
                title="Mover fim +1 compasso"
              >
                +4
              </button>
            </div>

            <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <input
                type="text"
                aria-label="Rótulo da Cena"
                placeholder="Nome (ex.: Fogueira Drop)"
                value={sceneLabel}
                onChange={(e) => setSceneLabel(e.target.value)}
                style={{ flex: 1, minWidth: 0 }}
              />
              <label style={{ display: "inline-flex", alignItems: "center", gap: 5, cursor: "pointer", fontSize: 11.5, color: "var(--text-secondary)" }}>
                <input
                  type="checkbox"
                  checked={sceneEnabled}
                  onChange={(e) => setSceneEnabled(e.target.checked)}
                />
                <span>Ativa</span>
              </label>
            </div>
          </div>

          {/* Bloco 2: Disparo da Cena Fogueira */}
          <div className={`device-module ${sceneEnabled ? "" : "inactive"}`}>
            <div className="device-module-head">
              <div style={{ display: "flex", alignItems: "center", gap: 7, minWidth: 0 }}>
                <Flame size={13} strokeWidth={2.1} color="#f97316" />
                <span>JBL PartyLight Stick — Cena Fogueira</span>
              </div>
              <span className="pane-count-pill" style={{ color: "#fb923c" }}>
                {formatDurationInBars(parsedSceneStart, parsedSceneEnd)}
              </span>
            </div>

            <div className="device-module-body">
              <div className="device-row">
                <span className="device-label" style={{ width: 64 }}>
                  Cadência
                </span>
                <div style={{ display: "flex", gap: 4, flex: 1 }}>
                  {[
                    { value: 1, label: "1/4 Bar" },
                    { value: 2, label: "1/2 Bar" },
                    { value: 4, label: "1 Bar" },
                    { value: 8, label: "2 Bars" },
                    { value: 16, label: "4 Bars" },
                  ].map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      className={`btn-sm ${Math.abs(sceneStepBeats - opt.value) < 0.01 ? "btn-scene" : ""}`}
                      style={{ flex: 1, justifyContent: "center", padding: "0 6px", whiteSpace: "nowrap" }}
                      onClick={() => setSceneStepBeats(opt.value)}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="field-row">
                <span className="field-label">Ao sair</span>
                <div style={{ display: "flex", gap: 4, flex: 1 }}>
                  <button
                    type="button"
                    className={`btn-sm ${sceneExitMode === "restore" ? "btn-scene" : ""}`}
                    style={{ flex: 1, justifyContent: "center", padding: "0 8px", whiteSpace: "nowrap" }}
                    onClick={() => setSceneExitMode("restore")}
                  >
                    Voltar efeito anterior
                  </button>
                  <button
                    type="button"
                    className={`btn-sm ${sceneExitMode === "hold_until_cue" ? "btn-scene" : ""}`}
                    style={{ flex: 1, justifyContent: "center", padding: "0 8px", whiteSpace: "nowrap" }}
                    onClick={() => setSceneExitMode("hold_until_cue")}
                  >
                    Manter até TimeCue
                  </button>
                </div>
              </div>

              <div
                style={{
                  fontSize: 11,
                  lineHeight: 1.4,
                  color: "var(--text-muted)",
                  paddingTop: 2,
                }}
              >
                Ciclo <strong>Fire</strong> no JBL Stick: o 1º disparo bate exatamente no <strong>Início da Cena</strong> (mesmo em `.2` ou `.3`) e repete na mesma batida conforme a cadência (<strong>1/4 Bar</strong>, <strong>1/2 Bar</strong>, <strong>1 Bar</strong>, <strong>2 Bars</strong> ou <strong>4 Bars</strong>), preparando em <strong>vermelho (15% brilho)</strong> ~60 ms antes de cada disparo.{" "}
                {sceneExitMode === "hold_until_cue" ? (
                  <>
                    Ao sair, mantém a <strong>Fogueira ativa</strong> até chegar ao próximo TimeCue do Stick.
                  </>
                ) : (
                  <>Ao sair, restaura cor, efeito e brilho originais.</>
                )}
              </div>
            </div>
          </div>
        </div>
      ) : (
        <div className="rack-body">
          {/* Bloco 1: Posição e Metadados */}
          <div className={`rack-meta-card ${editingSuggestion ? "suggestion-editing" : ""}`}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
              <span className="device-label" style={{ width: "auto" }}>
                {editingSuggestion
                  ? "Sugestão DSP"
                  : isMultiCue
                    ? `Lote (${selectedCues.length} TimeCues)`
                    : "Posição Musical"}
              </span>
              <span className="mono" style={{ fontSize: 11, color: "var(--text-secondary)" }}>
                {isMultiCue ? "*" : formatMsToTimecode(activeTimeMs, true)}
              </span>
            </div>

            <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
              <input
                type="text"
                aria-label="Compasso e batida"
                className="mono"
                value={isMultiCue ? "*" : barText}
                disabled={isMultiCue}
                onChange={(e) => setBarText(e.target.value)}
                style={{ width: 70, textAlign: "center", fontWeight: 700 }}
              />
              {!isMultiCue && (
                <>
                  <button
                    type="button"
                    className="btn-sm"
                    style={{ padding: "0 6px" }}
                    onClick={() => nudgeEditedBar(-4)}
                    title="-1 Compasso"
                  >
                    -4
                  </button>
                  <button
                    type="button"
                    className="btn-icon-sm"
                    onClick={() => nudgeEditedBar(-1)}
                    aria-label="-1 Batida"
                    title="-1 Batida"
                  >
                    <ChevronLeft size={12} strokeWidth={2} />
                  </button>
                  <button
                    type="button"
                    className="btn-icon-sm"
                    onClick={() => nudgeEditedBar(1)}
                    aria-label="+1 Batida"
                    title="+1 Batida"
                  >
                    <ChevronRight size={12} strokeWidth={2} />
                  </button>
                  <button
                    type="button"
                    className="btn-sm"
                    style={{ padding: "0 6px" }}
                    onClick={() => nudgeEditedBar(4)}
                    title="+1 Compasso"
                  >
                    +4
                  </button>
                </>
              )}
            </div>

            <div style={{ display: "flex", gap: 6 }}>
              <input
                type="text"
                aria-label="Rótulo do TimeCue"
                placeholder={isMixed("label") ? "*" : "Rótulo (ex.: Drop 1)"}
                value={label}
                onChange={(e) => {
                  setLabel(e.target.value);
                  markBatchEdited("label");
                }}
                style={{ flex: 1, minWidth: 0 }}
              />
              <select
                aria-label="Tipo do TimeCue"
                value={isMixed("cue_type") ? MIXED_SENTINEL : cueType}
                onChange={(e) => {
                  if (e.target.value === MIXED_SENTINEL) return;
                  setCueType(e.target.value);
                  markBatchEdited("cue_type");
                }}
                style={{ width: 96, fontSize: 11 }}
              >
                {isMixed("cue_type") && <option value={MIXED_SENTINEL}>*</option>}
                <option value="">Tipo</option>
                <option value="DROP">DROP</option>
                <option value="TRANSICAO">PRÉ-DROP</option>
                <option value="BUILDUP">BUILDUP</option>
                <option value="BREAKDOWN">BREAKDOWN</option>
                <option value="COOLDOWN">COOLDOWN</option>
                <option value="OUTRO">OUTRO</option>
                <option value="INTRO">INTRO</option>
                <option value="BUILD_BREAK">BREAK</option>
                <option value="GROOVE_INTRO">GROOVE</option>
              </select>
            </div>

            {selectedSuggestion ? (
              <div
                className="suggestion-reason-inline"
                title={selectedSuggestion.reason}
              >
                {selectedSuggestion.reason || "Evento estrutural detectado por DSP"}
              </div>
            ) : (
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 11.5 }}>
                <select
                  aria-label="Modo de âncora"
                  value={isMixed("anchor_mode") ? MIXED_SENTINEL : anchorMode}
                  onChange={(e) => {
                    if (e.target.value === MIXED_SENTINEL) return;
                    setAnchorMode(e.target.value as AnchorMode);
                    markBatchEdited("anchor_mode");
                  }}
                  style={{ fontSize: 11, padding: "0 6px", height: 24 }}
                  title="Beat acompanha mudanças de BPM/pitch; Tempo usa milissegundos fixos"
                >
                  {isMixed("anchor_mode") && <option value={MIXED_SENTINEL}>*</option>}
                  <option value="beat">Âncora: Batida (BPM)</option>
                  <option value="time">Âncora: Tempo Fixo</option>
                </select>

                <label style={{ display: "inline-flex", alignItems: "center", gap: 5, cursor: "pointer", color: "var(--text-secondary)" }}>
                  <input
                    type="checkbox"
                    ref={(el) => {
                      if (el) el.indeterminate = isMixed("enabled");
                    }}
                    checked={enabled}
                    onChange={(e) => {
                      setEnabled(e.target.checked);
                      markBatchEdited("enabled");
                    }}
                  />
                  <span>{isMixed("enabled") ? "Ativo (*)" : "Ativo"}</span>
                </label>
              </div>
            )}
          </div>

          {/* Bloco 2: Módulo JBL PartyLight Stick */}
          {stick && (
            <div className={`device-module ${stick.enabled ? "" : "inactive"}`}>
              <div className="device-module-head">
                <div style={{ display: "flex", alignItems: "center", gap: 7, minWidth: 0 }}>
                  <button
                    type="button"
                    className={`device-power-btn ${isMixed("stick.enabled") ? "mixed" : stick.enabled ? "on" : ""}`}
                    aria-pressed={isMixed("stick.enabled") ? "mixed" : stick.enabled}
                    onClick={() => {
                      const nextEnabled = isMixed("stick.enabled") ? true : !stick.enabled;
                      setStick({ ...stick, enabled: nextEnabled });
                      markBatchEdited("stick.enabled");
                    }}
                    aria-label="Ativar ou desativar JBL Stick"
                    title="Ativar/desativar módulo Stick"
                  >
                    <Power size={11} strokeWidth={2.2} />
                  </button>
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    JBL PartyLight Stick (Par)
                  </span>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
                  <span className="device-color-pill">
                    <span
                      className="device-live-swatch"
                      style={{
                        background: isMixed("stick.color") ? "transparent" : rgbToHex(stick.color),
                      }}
                      aria-hidden="true"
                    />
                    <span>{isMixed("stick.color") ? "*" : rgbToHex(stick.color).toUpperCase()}</span>
                  </span>
                  <button
                    type="button"
                    className="btn-ghost btn-icon-sm"
                    onClick={() => {
                      setStick(null);
                      if (isMultiCue) {
                        setDirtyFields((prev) => {
                          const next = new Set(prev);
                          next.delete("stick.added");
                          next.add("stick.removed");
                          return next;
                        });
                      }
                    }}
                    aria-label="Remover módulo Stick"
                    title="Remover módulo Stick"
                  >
                    <X size={12} strokeWidth={2} />
                  </button>
                </div>
              </div>
              <div className="device-module-body">
                <div className="device-row">
                  <span className="device-label">Efeito</span>
                  <select
                    aria-label="Efeito do JBL Stick"
                    style={{ flex: 1 }}
                    value={isMixed("stick.effect") ? MIXED_SENTINEL : normalizeUiEffect(stick.effect)}
                    onChange={(e) => {
                      if (e.target.value === MIXED_SENTINEL) return;
                      setStick({ ...stick, effect: e.target.value });
                      markBatchEdited("stick.effect");
                    }}
                  >
                    {isMixed("stick.effect") && <option value={MIXED_SENTINEL}>*</option>}
                    <optgroup label={`Monocromáticos (${STICK_MONO_EFFECTS.length})`}>
                      {STICK_MONO_EFFECTS.map((eff) => (
                        <option key={eff} value={eff}>
                          {EFFECT_LABELS_PT[eff] ?? eff}
                        </option>
                      ))}
                    </optgroup>
                    <optgroup label={`Cor + Secundária Auto (${STICK_SECONDARY_AUTO_EFFECTS.length})`}>
                      {STICK_SECONDARY_AUTO_EFFECTS.map((eff) => (
                        <option key={eff} value={eff}>
                          {EFFECT_LABELS_PT[eff] ?? eff}
                        </option>
                      ))}
                    </optgroup>
                    <optgroup label={`Temáticos · Cor Fixa (${STICK_THEMATIC_EFFECTS.length})`}>
                      {STICK_THEMATIC_EFFECTS.map((eff) => (
                        <option key={eff} value={eff}>
                          {EFFECT_LABELS_PT[eff] ?? eff}
                        </option>
                      ))}
                    </optgroup>
                    <optgroup label="Controle">
                      <option value="OFF">{EFFECT_LABELS_PT.OFF}</option>
                    </optgroup>
                  </select>
                </div>

                {!isMixed("stick.effect") && getEffectDescription("stick", stick.effect) && (
                  <div className="channel-hint-text" data-testid="stick-effect-description">
                    {getEffectDescription("stick", stick.effect)}
                  </div>
                )}

                {renderColorRow("Stick", stick.color, "stick.color", updateStickColor)}

                <div className="device-row">
                  <span className="device-label">Traseira</span>
                  <select
                    aria-label="Luz traseira do Stick"
                    style={{ flex: 1 }}
                    value={
                      isMixed("stick.backlight")
                        ? MIXED_SENTINEL
                        : stick.backlight === null || stick.backlight === undefined
                          ? "keep"
                          : stick.backlight
                            ? "on"
                            : "off"
                    }
                    onChange={(e) => {
                      const v = e.target.value;
                      if (v === MIXED_SENTINEL) return;
                      setStick({ ...stick, backlight: v === "keep" ? null : v === "on" });
                      markBatchEdited("stick.backlight");
                    }}
                  >
                    {isMixed("stick.backlight") && <option value={MIXED_SENTINEL}>*</option>}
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
                <div style={{ display: "flex", alignItems: "center", gap: 7, minWidth: 0 }}>
                  <button
                    type="button"
                    className={`device-power-btn ${isMixed("beam.enabled") ? "mixed" : beam.enabled ? "on" : ""}`}
                    aria-pressed={isMixed("beam.enabled") ? "mixed" : beam.enabled}
                    onClick={() => {
                      const nextEnabled = isMixed("beam.enabled") ? true : !beam.enabled;
                      setBeam({ ...beam, enabled: nextEnabled });
                      markBatchEdited("beam.enabled");
                    }}
                    aria-label="Ativar ou desativar JBL Beam"
                    title="Ativar/desativar módulo Beam"
                  >
                    <Power size={11} strokeWidth={2.2} />
                  </button>
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    JBL PartyLight Beam
                  </span>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 5, flexShrink: 0 }}>
                  <span className="device-color-pill">
                    <span
                      className="device-live-swatch"
                      style={{
                        background: isMixed("beam.color") ? "transparent" : rgbToHex(beam.color),
                      }}
                      aria-hidden="true"
                    />
                    <span>{isMixed("beam.color") ? "*" : rgbToHex(beam.color).toUpperCase()}</span>
                  </span>
                  <button
                    type="button"
                    className={`btn-sm ${linkColors ? "btn-active" : "btn-ghost"}`}
                    style={{ height: 20, padding: "0 6px", fontSize: 10 }}
                    onClick={() => {
                      const next = !linkColors;
                      setLinkColors(next);
                      if (next && stick && !isMixed("stick.color")) {
                        setBeam({ ...beam, color: [...stick.color] });
                        markBatchEdited("beam.color");
                      }
                    }}
                    title="Vincular cor do Beam à cor do Stick"
                  >
                    <Link2 size={10} strokeWidth={2} />
                    <span>Cor</span>
                  </button>
                  <button
                    type="button"
                    className="btn-ghost btn-icon-sm"
                    onClick={() => {
                      setBeam(null);
                      if (isMultiCue) {
                        setDirtyFields((prev) => {
                          const next = new Set(prev);
                          next.delete("beam.added");
                          next.add("beam.removed");
                          return next;
                        });
                      }
                    }}
                    aria-label="Remover módulo Beam"
                    title="Remover módulo Beam"
                  >
                    <X size={12} strokeWidth={2} />
                  </button>
                </div>
              </div>
              <div className="device-module-body">
                <div className="device-row">
                  <span className="device-label">Efeito</span>
                  <select
                    aria-label="Efeito do JBL Beam"
                    style={{ flex: 1 }}
                    value={isMixed("beam.effect") ? MIXED_SENTINEL : normalizeUiEffect(beam.effect)}
                    onChange={(e) => {
                      if (e.target.value === MIXED_SENTINEL) return;
                      setBeam({ ...beam, effect: e.target.value });
                      markBatchEdited("beam.effect");
                    }}
                  >
                    {isMixed("beam.effect") && <option value={MIXED_SENTINEL}>*</option>}
                    {BEAM_EFFECTS.map((eff) => (
                      <option key={eff} value={eff}>
                        {EFFECT_LABELS_PT[eff] ?? eff}
                      </option>
                    ))}
                  </select>
                </div>

                {!isMixed("beam.effect") && getEffectDescription("beam", beam.effect) && (
                  <div className="channel-hint-text" data-testid="beam-effect-description">
                    {getEffectDescription("beam", beam.effect)}
                  </div>
                )}

                {renderColorRow("Beam", beam.color, "beam.color", updateBeamColor)}

                <div className="device-row" style={{ fontSize: 11, color: "var(--text-secondary)" }}>
                  <span className="device-label">Brilho</span>
                  <input
                    type="number"
                    aria-label="Brilho do Beam"
                    className="mono rack-num-input"
                    min={0}
                    max={100}
                    placeholder={isMixed("beam.brightness") ? "*" : "Master"}
                    value={isMixed("beam.brightness") ? "" : (beam.brightness ?? "")}
                    onChange={(e) => {
                      setBeam({
                        ...beam,
                        brightness: e.target.value === "" ? null : Math.max(0, Math.min(100, Number(e.target.value))),
                      });
                      markBatchEdited("beam.brightness");
                    }}
                    style={{ width: 72 }}
                  />
                  <span className="device-label" style={{ width: "auto", marginLeft: 4 }}>
                    Vel.
                  </span>
                  <input
                    type="number"
                    aria-label="Velocidade do Beam"
                    className="mono rack-num-input"
                    min={0}
                    max={100}
                    placeholder={isMixed("beam.speed") ? "*" : "Master"}
                    value={isMixed("beam.speed") ? "" : (beam.speed ?? "")}
                    onChange={(e) => {
                      setBeam({
                        ...beam,
                        speed: e.target.value === "" ? null : Math.max(0, Math.min(100, Number(e.target.value))),
                      });
                      markBatchEdited("beam.speed");
                    }}
                    style={{ width: 72 }}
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
