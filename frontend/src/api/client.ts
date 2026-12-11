import type {
  BatchCuePatch,
  BeatGridMarker,
  BrightnessAutomationLanes,
  CueSuggestion,
  FolderTreeNode,
  TimeCue,
  TimeCueActions,
  TrackDetail,
  TrackScene,
  TrackStructure,
  TrackSummary,
  WaveformColorMode,
  WaveformHDData,
} from "../types/faria";

async function jsonRequest<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, init);
  const data = await resp.json();
  if (!resp.ok || data.ok === false) {
    throw new Error(data.error || `Erro HTTP ${resp.status}`);
  }
  return data as T;
}

export function parseWaveformBinary(buffer: ArrayBuffer): WaveformHDData {
  if (buffer.byteLength < 20) {
    throw new Error("Payload de waveform HD inválido.");
  }
  const view = new DataView(buffer);
  const magic = String.fromCharCode(
    view.getUint8(0),
    view.getUint8(1),
    view.getUint8(2),
    view.getUint8(3),
  );
  if (magic !== "FFXW") {
    throw new Error("Assinatura FFXW inválida.");
  }
  const version = view.getUint8(4);
  const channels = view.getUint8(5);
  const bins_per_sec = view.getUint16(6, true);
  const sample_rate = view.getUint32(8, true);
  const duration_ms = view.getUint32(12, true);
  const bin_count = view.getUint32(16, true);
  const data = new Uint8Array(buffer, 20, bin_count * channels);
  return { version, channels, bins_per_sec, sample_rate, duration_ms, bin_count, data };
}

export const api = {
  async getLibrary(params: {
    search?: string;
    filter?: string;
    folder_prefix?: string;
    playlist_id?: string;
  }): Promise<{ tracks: TrackSummary[]; total: number }> {
    const q = new URLSearchParams();
    if (params.search) q.set("search", params.search);
    if (params.filter) q.set("filter", params.filter);
    if (params.folder_prefix) q.set("folder_prefix", params.folder_prefix);
    if (params.playlist_id) q.set("playlist_id", params.playlist_id);
    q.set("include_overview", "1");
    return jsonRequest(`/api/library?${q.toString()}`);
  },

  async getFolderTree(): Promise<{ tree: FolderTreeNode[] }> {
    return jsonRequest("/api/library/tree");
  },

  async syncVirtualDJ(): Promise<{
    vdj_tracks_parsed: number;
    playlists_count: number;
    stats: { imported: number; updated: number; bpm_updated: number };
  }> {
    return jsonRequest("/api/library/sync", { method: "POST", body: "{}" });
  },

  async importLegacyDb(legacyPath?: string): Promise<{
    tracks_imported: number;
    timecues_imported: number;
    timecues_skipped_duplicate: number;
  }> {
    return jsonRequest("/api/library/import-legacy", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(legacyPath ? { legacy_db_path: legacyPath } : {}),
    });
  },

  async locateMissingAudio(): Promise<{ checked: number; resolved_count: number }> {
    return jsonRequest("/api/library/locate-missing", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ include_external_drives: true }),
    });
  },

  async getTrack(trackId: number): Promise<{ track: TrackDetail }> {
    return jsonRequest(`/api/tracks/${trackId}`);
  },

  async updateTrackGrid(
    trackId: number,
    payload: {
      bpm?: number;
      first_beat_ms?: number;
      duration_ms?: number;
      beatgrid?: BeatGridMarker[];
      preserve_cue_time?: boolean;
    },
  ): Promise<{ track: TrackDetail }> {
    return jsonRequest(`/api/tracks/${trackId}/grid`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  async ensureWaveform(
    trackId: number,
    force = false,
  ): Promise<{
    status: string;
    bin_count?: number;
    bins_per_sec?: number;
    duration_ms?: number;
  }> {
    return jsonRequest(`/api/waveform/${trackId}/ensure`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ force }),
    });
  },

  async fetchWaveformHD(trackId: number): Promise<WaveformHDData | null> {
    const resp = await fetch(`/api/waveform/${trackId}/hd`, { cache: "no-store" });
    if (resp.status === 404) return null;
    if (!resp.ok) {
      throw new Error(`Falha ao carregar waveform (${resp.status})`);
    }
    const buf = await resp.arrayBuffer();
    return parseWaveformBinary(buf);
  },

  async addTimeCue(
    trackId: number,
    payload: {
      beat_pos?: number;
      bar_str?: string;
      time_ms?: number;
      anchor_mode?: "beat" | "time";
      label?: string;
      cue_type?: string;
      enabled?: boolean;
      actions: TimeCueActions;
    },
  ): Promise<{ timecue: TimeCue; timecues: TimeCue[] }> {
    return jsonRequest(`/api/tracks/${trackId}/timecues`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  async updateTimeCue(
    cueId: number,
    payload: {
      beat_pos?: number;
      time_ms?: number;
      anchor_mode?: "beat" | "time";
      label?: string;
      cue_type?: string;
      enabled?: boolean;
      actions?: TimeCueActions;
    },
  ): Promise<{ timecue: TimeCue; timecues: TimeCue[] }> {
    return jsonRequest(`/api/timecues/${cueId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  async deleteTimeCue(cueId: number): Promise<{ deleted_id: number; timecues: TimeCue[] }> {
    return jsonRequest(`/api/timecues/${cueId}`, { method: "DELETE" });
  },

  async batchUpdateTimeCues(
    trackId: number,
    cueIds: number[],
    patch: BatchCuePatch,
  ): Promise<{ updated_count: number; timecues: TimeCue[] }> {
    return jsonRequest(`/api/tracks/${trackId}/timecues/batch`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cue_ids: cueIds, patch }),
    });
  },

  async batchDeleteTimeCues(
    trackId: number,
    cueIds: number[],
  ): Promise<{ deleted_count: number; timecues: TimeCue[] }> {
    return jsonRequest(`/api/tracks/${trackId}/timecues/batch-delete`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cue_ids: cueIds }),
    });
  },

  async batchAddTimeCues(
    trackId: number,
    items: Array<{
      beat_pos: number;
      time_ms?: number;
      anchor_mode?: "beat" | "time";
      label?: string;
      cue_type?: string;
      enabled?: boolean;
      actions: TimeCueActions;
    }>,
  ): Promise<{ created: TimeCue[]; timecues: TimeCue[] }> {
    return jsonRequest(`/api/tracks/${trackId}/timecues/batch-add`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items }),
    });
  },

  async addTrackScene(
    trackId: number,
    payload: {
      start_beat?: number;
      start_bar_str?: string;
      end_beat?: number;
      end_bar_str?: string;
      label?: string;
      scene_mode?: string;
      step_beats?: number;
      exit_mode?: TrackScene["exit_mode"];
      enabled?: boolean;
    },
  ): Promise<{ scene: TrackScene; scenes: TrackScene[] }> {
    return jsonRequest(`/api/tracks/${trackId}/scenes`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  async updateTrackScene(
    sceneId: number,
    payload: {
      start_beat?: number;
      start_bar_str?: string;
      end_beat?: number;
      end_bar_str?: string;
      label?: string;
      scene_mode?: string;
      step_beats?: number;
      exit_mode?: TrackScene["exit_mode"];
      enabled?: boolean;
    },
  ): Promise<{ scene: TrackScene; scenes: TrackScene[] }> {
    return jsonRequest(`/api/scenes/${sceneId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  async deleteTrackScene(sceneId: number): Promise<{ deleted_id: number; scenes: TrackScene[] }> {
    return jsonRequest(`/api/scenes/${sceneId}`, { method: "DELETE" });
  },

  async analyzeTrackStructure(
    trackId: number,
    options?: { force?: boolean; generate_suggestions?: boolean },
  ): Promise<{
    mode: string;
    analysis_version: string;
    from_cache: boolean;
    structure: TrackStructure;
    suggestions: CueSuggestion[];
  }> {
    return jsonRequest(`/api/tracks/${trackId}/analyze`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        force: options?.force ?? false,
        generate_suggestions: options?.generate_suggestions ?? true,
      }),
    });
  },

  async updateSuggestion(
    suggestionId: number,
    payload: {
      beat_pos?: number;
      time_ms?: number;
      label?: string;
      cue_type?: string;
      actions?: TimeCueActions;
    },
  ): Promise<{ suggestion: CueSuggestion; suggestions: CueSuggestion[] }> {
    return jsonRequest(`/api/suggestions/${suggestionId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  async sendSuggestionFeedback(
    suggestionId: number,
    payload: {
      decision: "accepted" | "edited" | "rejected";
      beat_pos?: number;
      time_ms?: number;
      label?: string;
      cue_type?: string;
      actions?: TimeCueActions;
    },
  ): Promise<{
    timecues: TimeCue[];
    suggestions: CueSuggestion[];
    status?: "accepted" | "edited" | "rejected";
    beat_pos?: number;
    actions?: TimeCueActions;
  }> {
    return jsonRequest(`/api/suggestions/${suggestionId}/feedback`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  async updateBrightnessAutomation(
    trackId: number,
    lanes: BrightnessAutomationLanes,
  ): Promise<{
    track_id: number;
    brightness_automation: BrightnessAutomationLanes;
    config_version: number;
  }> {
    return jsonRequest(`/api/tracks/${trackId}/automation`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ lanes }),
    });
  },

  async restoreTrackStudioSnapshot(
    trackId: number,
    payload: {
      timecues: TimeCue[];
      scenes: TrackScene[];
      brightness_automation?: BrightnessAutomationLanes;
      pending_suggestions?: CueSuggestion[];
      resolved_suggestions?: Array<{
        id: number;
        status: "accepted" | "edited" | "rejected";
        accepted_beat_pos?: number | null;
        accepted_actions?: TimeCueActions | null;
      }>;
    },
  ): Promise<{
    track_id: number;
    timecues: TimeCue[];
    scenes: TrackScene[];
    brightness_automation?: BrightnessAutomationLanes;
    suggestions: CueSuggestion[];
    config_version: number;
  }> {
    return jsonRequest(`/api/tracks/${trackId}/studio-snapshot`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  async updateSettings(payload: {
    waveform_color_mode?: WaveformColorMode;
    snap_step?: number;
    latency_ms?: number;
    accent_color?: string;
    show_structure_strip?: boolean;
    confirm_timecue_delete?: boolean;
    studio_custom_colors?: [number, number, number][];
  }): Promise<{ settings: Record<string, unknown> }> {
    return jsonRequest("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  async getRemoteQr(): Promise<{
    lan_ip: string;
    port: number;
    pin: string;
    url: string;
    qr_svg: string;
    connected_remotes: number;
  }> {
    return jsonRequest("/api/remote/qr");
  },

  async regenerateRemotePin(): Promise<{
    lan_ip: string;
    port: number;
    pin: string;
    url: string;
    qr_svg: string;
    connected_remotes: number;
  }> {
    return jsonRequest("/api/remote/regenerate-pin", { method: "POST" });
  },
};
