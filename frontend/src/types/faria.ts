export type AppViewMode = "studio" | "live";
export type WaveformColorMode = "rgb" | "mono";
export type AnchorMode = "beat" | "time";

export interface DeviceAction {
  enabled: boolean;
  effect: string;
  color: [number, number, number];
  brightness: number | null;
  speed: number | null;
  backlight?: boolean | null;
}

export interface TimeCueActions {
  stick?: DeviceAction;
  beam?: DeviceAction;
}

export interface DeviceActionPatch {
  enabled?: boolean;
  effect?: string;
  color?: [number, number, number];
  brightness?: number | null;
  speed?: number | null;
  backlight?: boolean | null;
}

export interface BatchCuePatch {
  anchor_mode?: AnchorMode;
  label?: string;
  cue_type?: string;
  enabled?: boolean;
  beat_delta?: number;
  stick_patch?: DeviceActionPatch | null;
  beam_patch?: DeviceActionPatch | null;
}

export interface BeatGridMarker {
  time_ms: number;
  bpm: number;
  beat_pos: number;
  source?: string;
}

export interface TimeCue {
  id: number;
  track_id: number;
  beat_pos: number;
  bar_label: string;
  time_ms: number;
  timecode: string;
  anchor_mode: AnchorMode;
  label: string;
  cue_type: string;
  actions: TimeCueActions;
  enabled: boolean;
  source: string;
}

export type SceneExitMode = "restore" | "hold_until_cue";

export type AutomationLaneKey = "global" | "stick" | "beam";

export interface BrightnessAutomationPoint {
  beat_pos: number;
  value: number;
  curve: number;
}

export interface BrightnessAutomationLanes {
  global: BrightnessAutomationPoint[];
  stick: BrightnessAutomationPoint[];
  beam: BrightnessAutomationPoint[];
}

export interface TrackScene {
  id: number;
  track_id: number;
  start_beat: number;
  end_beat: number;
  start_bar_label: string;
  end_bar_label: string;
  start_ms: number;
  end_ms: number;
  start_timecode: string;
  end_timecode: string;
  label: string;
  scene_mode: string;
  step_beats: number;
  exit_mode?: SceneExitMode;
  enabled: boolean;
}

export interface VdjPoi {
  type: string;
  name: string;
  pos_ms: number;
  num: string;
}

export interface CueSuggestion {
  id: number;
  track_id: number;
  beat_pos: number;
  bar_label?: string;
  time_ms: number;
  label: string;
  cue_type: string;
  event_type: string;
  actions: TimeCueActions;
  confidence: number;
  downbeat_offset_ms: number;
  is_ambiguous: boolean;
  reason: string;
  status: string;
  model_version: string;
  features?: Record<string, number>;
}

export interface StructureSegment {
  index: number;
  label: string;
  source_label: string | null;
  start: number;
  end: number;
  start_ms: number;
  end_ms: number;
  start_beat: number;
  end_beat: number;
  start_bar_label: string;
  end_bar_label: string;
  confidence: number;
  is_ambiguous: boolean;
  mean_energy: number;
  mean_tension: number;
}

export interface StructureEvent {
  type: string;
  time: number;
  time_ms: number;
  acoustic_time_ms: number;
  beat_pos: number;
  bar_label: string;
  downbeat_offset_ms: number;
  confidence: number;
  is_ambiguous: boolean;
  segment_index: number;
  evidence: string;
  metrics: Record<string, number>;
}

export interface TrackStructure {
  track_id?: number;
  analysis_version: string;
  bpm_used?: number;
  first_beat_ms_used?: number;
  tempo: {
    bpm: number;
    first_beat_ms: number;
    meter: string;
    confidence: number;
    source: string;
    candidates_bpm: number[];
    half_double_warning: boolean;
  };
  segments: StructureSegment[];
  events: StructureEvent[];
  diagnostics?: Record<string, unknown>;
  updated_at?: number;
}

export const SEGMENT_LABELS_PT: Record<string, string> = {
  intro: "INTRO",
  ambient_intro: "AMBIENT",
  buildup: "BUILDUP",
  breakdown: "BREAKDOWN",
  core: "CORE",
  cooldown: "COOLDOWN",
  bridge: "BRIDGE",
  outro: "OUTRO",
};

export const EVENT_TYPE_LABELS_PT: Record<string, string> = {
  drop_onset: "Drop Onset",
  pre_drop_break: "Pré-Drop",
  buildup_start: "Buildup",
  breakdown_start: "Breakdown",
  cooldown_start: "Cooldown",
  outro_start: "Outro",
};

export interface TrackSummary {
  id: number;
  filename: string;
  title: string;
  artist: string;
  remix: string;
  genre: string;
  rating: number;
  file_path: string;
  folder_path: string;
  file_size: number;
  bpm: number;
  first_beat_ms: number;
  duration_ms: number;
  key_sig: string;
  dynamic_bpm?: boolean;
  beatgrid_count?: number;
  config_version: number;
  timecue_count: number;
  overview_b64?: string | null;
}

export interface TrackDetail extends TrackSummary {
  file_exists: boolean;
  beatgrid?: BeatGridMarker[];
  timecues: TimeCue[];
  scenes?: TrackScene[];
  brightness_automation?: BrightnessAutomationLanes;
  suggestions: CueSuggestion[];
  structure?: TrackStructure | null;
  vdj_pois: VdjPoi[];
  waveform_status: {
    track_id: number;
    status: string;
    bin_count?: number;
    bins_per_sec?: number;
    duration_ms?: number;
  };
}

export interface FolderTreeNode {
  id: string;
  label: string;
  kind: "smart" | "group" | "playlist" | "folder" | "history" | "drive";
  count: number;
  query: {
    filter?: string;
    folder_prefix?: string;
    playlist_id?: string;
  };
  children: FolderTreeNode[];
}

export interface WaveformHDData {
  version: number;
  channels: number;
  bins_per_sec: number;
  sample_rate: number;
  duration_ms: number;
  bin_count: number;
  /** Uint8Array intercalado [peak, low, mid, high, ...] */
  data: Uint8Array;
}

export interface DiagnosticItem {
  status: "connected" | "limited" | "waiting" | "disconnected" | "error";
  label: string;
  detail: string;
}

export interface LiveFullState {
  controller: {
    active_look: string;
    stick_effect: string;
    beam_effect: string;
    color: [number, number, number];
    stick_color: [number, number, number];
    beam_color: [number, number, number];
    brightness: number;
    automation_scale?: number | null;
    automation_scales?: { stick: number | null; beam: number | null };
    effective_stick_brightness?: number;
    effective_beam_brightness?: number;
    effective_brightness?: number;
    speed: number;
    color_queue: [number, number, number][];
    is_blackout: boolean;
    backlight_on: boolean;
    sound_reactive_on: boolean;
    is_rescanning: boolean;
    devices: { name: string; address: string; kind: string; connected: boolean }[];
    hardware_summary: {
      sticks_connected: number;
      sticks_total: number;
      beam_connected: number;
      beam_total: number;
    };
  };
  engine: {
    running: boolean;
    live_armed: boolean;
    follow_cues: boolean;
    random_on_track_change: boolean;
    latency_ms: number;
    current_track_id: number;
    current_filename: string;
    config_version: number;
    last_triggered_cue_id: number | null;
    active_scene_id?: number | null;
    last_error: string;
    active_timecues: TimeCue[];
    active_scenes?: TrackScene[];
    active_brightness_automation?: BrightnessAutomationLanes;
  };
  playback: {
    mode: string;
    vdj_live: boolean;
    track: string;
    position_ms: number;
    beat_pos: number;
    bar_label: string;
    is_playing: boolean;
    bpm: number;
    pitch: number;
    length_ms: number;
    master_deck: number;
    bass_cut: boolean;
    decks: Record<string, { track: string; playing: boolean; bpm: number; vol: number }>;
  };
  settings: {
    waveform_color_mode: WaveformColorMode;
    snap_step: number;
    latency_ms: number;
    accent_color: string;
    show_structure_strip?: boolean;
    confirm_timecue_delete?: boolean;
    studio_custom_colors?: [number, number, number][];
  };
  diagnostics: Record<string, DiagnosticItem>;
  remote_clients_count: number;
}

export const STICK_MONO_EFFECTS: readonly string[] = [
  "LOOP",
  "BOUNCE",
  "TRIM",
  "SWITCH",
  "FREEZE",
];

export const STICK_SECONDARY_AUTO_EFFECTS: readonly string[] = [
  "NEON",
  "GLITCH",
  "GRAVITY",
  "LIGHTNING",
];

export const STICK_CONTROLLABLE_EFFECTS: readonly string[] = [
  ...STICK_SECONDARY_AUTO_EFFECTS,
  ...STICK_MONO_EFFECTS,
];

export const STICK_THEMATIC_EFFECTS: readonly string[] = [
  "CAMPFIRE",
  "UNIVERSE",
  "FIREFLY",
  "OCEAN",
  "AURORA",
  "BLOSSOM",
  "BEER",
  "STORM",
  "HOVER",
  "SKY",
];

export const STICK_EFFECTS: readonly string[] = [
  ...STICK_CONTROLLABLE_EFFECTS,
  ...STICK_THEMATIC_EFFECTS,
  "OFF",
];

export const BEAM_EFFECTS: readonly string[] = [
  "NEON",
  "BOUNCE",
  "LOOP",
  "TRIM",
  "SWITCH",
  "FREEZE",
  "OFF",
];

export const EFFECT_LABELS_PT: Record<string, string> = {
  OFF: "Desligado",
  NEON: "Neon",
  GLITCH: "Falha",
  LIGHTNING: "Relâmpago",
  GRAVITY: "Gravidade",
  BOUNCE: "Salto",
  TRIM: "Ajuste",
  LOOP: "Repetição",
  SWITCH: "Mudança",
  FREEZE: "Congelar",
  STATIC: "Congelar",
  CAMPFIRE: "Fogueira",
  UNIVERSE: "Universo",
  FIREFLY: "Vagalume",
  OCEAN: "Mar",
  AURORA: "Aurora",
  BLOSSOM: "Florada",
  BEER: "Cerveja",
  STORM: "Tempestade",
  HOVER: "Flutuar",
  SKY: "Céu",
};

export const STICK_EFFECT_DESCRIPTIONS: Record<string, string> = {
  NEON: "Feixe colorido com múltiplas cores que desce muito rápido no acelero (RGB na cor primária; secundária automática).",
  GLITCH: "Luz desce e acelera até virar estrobo nos graves fortes (RGB no principal; feixe secundário automático).",
  GRAVITY: "Luz desce quicando e alterna entre a cor escolhida e branco no buildup (luz secundária automática).",
  LIGHTNING: "Divide a barra em 2 ondas sonoras do centro às pontas (RGB no principal; secundária surge nos picos).",
  LOOP: "Cor única subindo e descendo em direções alternadas; no acelero, só desce piscando (sem luz secundária).",
  BOUNCE: "Cor única subindo e descendo com variação de velocidade; no acelero, fixa a base e move o topo.",
  TRIM: "Cor única estilo pinça em 2 partes se encontrando; no acelero, divide em 4 partes com o mesmo efeito.",
  SWITCH: "Piscadas suaves em cor única que aceleram e ficam pulsando no momento de acelero musical.",
  FREEZE: "Cor sólida estática em toda a barra, sem reação à música.",
  CAMPFIRE: "Simula chama subindo de baixo para cima — ideal para disparos Fire (paleta fixa, RGB ignorado).",
  UNIVERSE: "Efeito estilo aurora boreal em azul, roxo e toque laranja (paleta fixa de fábrica, RGB ignorado).",
  FIREFLY: "Vários pontos verdes piscando suavemente pela barra (cor verde fixa, RGB ignorado).",
  OCEAN: "Simula ondas do mar em tons de azul e branco (paleta fixa de fábrica, RGB ignorado).",
  AURORA: "Movimento contínuo em verde estilo Repetição, sem reação à música (cor verde fixa, RGB ignorado).",
  BLOSSOM: "Simula flor de lótus em tons de rosa e laranja (paleta fixa de fábrica, RGB ignorado).",
  BEER: "Movimento fluido estilo Mar em tons dourados de cerveja (paleta fixa de fábrica, RGB ignorado).",
  STORM: "Feixes brancos e azuis surgindo lentamente em clima de tempestade (paleta fixa, RGB ignorado).",
  HOVER: "Movimento contínuo estilo líquido multicolorido de luminária (paleta fixa de fábrica, RGB ignorado).",
  SKY: "Ondulação suave em tons de céu, estilo efeito Mar (paleta fixa de fábrica, RGB ignorado).",
  OFF: "Zera o brilho da Stick mantendo a luminária conectada em espera.",
};

export const BEAM_EFFECT_DESCRIPTIONS: Record<string, string> = {
  NEON: "Junta Repetição e Salto; no drop intenso pisca multicolorido (ótimo para drops melódicos).",
  BOUNCE: "Mantém a cor principal e a luz branca secundária sempre ativas juntas em movimento.",
  LOOP: "Alterna a cor principal e a luz branca secundária, podendo atuar só uma ou as duas juntas.",
  TRIM: "Altera apenas a intensidade da cor principal, sem acionar a luz branca secundária.",
  SWITCH: "Aciona apenas a luz branca secundária (ótimo para pré-drop e tensão antes de grande energia).",
  FREEZE: "Cor sólida estática sem variação dinâmica.",
  OFF: "Zera o brilho da Beam mantendo a luminária conectada em espera.",
};

export function normalizeUiEffect(effect: string | undefined | null): string {
  const up = (effect ?? "NEON").toUpperCase().trim();
  return up === "STATIC" ? "FREEZE" : up;
}

export function getEffectDescription(device: "stick" | "beam", effect: string | undefined | null): string {
  const key = normalizeUiEffect(effect);
  const map = device === "stick" ? STICK_EFFECT_DESCRIPTIONS : BEAM_EFFECT_DESCRIPTIONS;
  return map[key] ?? "";
}

export const QUICK_SWATCHES: readonly [number, number, number][] = [
  [144, 12, 229],
  [255, 0, 0],
  [255, 80, 0],
  [255, 210, 0],
  [0, 230, 118],
  [0, 229, 255],
  [0, 110, 255],
  [255, 0, 150],
  [255, 255, 255],
];
