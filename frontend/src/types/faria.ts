export type AppViewMode = "prep" | "live";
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
  cue_type: string;
  cue_type_label?: string;
  actions: TimeCueActions;
  confidence: number;
  reason: string;
  status: string;
  model_version: string;
}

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
  config_version: number;
  timecue_count: number;
  overview_b64?: string | null;
}

export interface TrackDetail extends TrackSummary {
  file_exists: boolean;
  timecues: TimeCue[];
  suggestions: CueSuggestion[];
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
    last_error: string;
    active_timecues: TimeCue[];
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
  };
  diagnostics: Record<string, DiagnosticItem>;
  remote_clients_count: number;
}

export const STICK_EFFECTS: readonly string[] = [
  "STATIC",
  "NEON",
  "BOUNCE",
  "LOOP",
  "SWITCH",
  "TRIM",
  "FREEZE",
  "FLASH",
  "ROCK",
  "CLUB",
  "FLOW",
  "RIPPLE",
  "CROSS",
  "LIGHTNING",
  "GLITCH",
  "GRAVITY",
  "CAMPFIRE",
  "STORM",
  "AURORA",
  "OCEAN",
  "BLOSSOM",
  "SUNRISE",
  "FIREPLACE",
  "UNIVERSE",
  "FIREFLY",
  "BEER",
  "HOVER",
  "SKY",
  "RANDOM",
  "OFF",
];

export const BEAM_EFFECTS: readonly string[] = [
  "NEON",
  "BOUNCE",
  "LOOP",
  "SWITCH",
  "TRIM",
  "FREEZE",
  "RANDOM",
  "OFF",
];

export const EFFECT_LABELS_PT: Record<string, string> = {
  OFF: "Desligado",
  STATIC: "Cor Sólida",
  NEON: "Neon",
  LOOP: "Loop",
  BOUNCE: "Bounce",
  TRIM: "Trim",
  SWITCH: "Switch",
  FREEZE: "Freeze",
  RANDOM: "Aleatório",
  ROCK: "Rock",
  CLUB: "Club",
  FLOW: "Flow",
  RIPPLE: "Ripple",
  CROSS: "Cross",
  FLASH: "Flash",
  OCEAN: "Oceano",
  AURORA: "Aurora",
  BLOSSOM: "Blossom",
  SUNRISE: "Nascer do Sol",
  FIREPLACE: "Lareira",
  GRAVITY: "Gravidade",
  LIGHTNING: "Relâmpago",
  GLITCH: "Glitch",
  CAMPFIRE: "Fogueira",
  UNIVERSE: "Universo",
  FIREFLY: "Vagalume",
  BEER: "Bolhas",
  STORM: "Tempestade",
  HOVER: "Hover",
  SKY: "Céu",
};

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
