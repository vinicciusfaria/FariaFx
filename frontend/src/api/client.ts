import type {
  CueSuggestion,
  FolderTreeNode,
  TimeCue,
  TimeCueActions,
  TrackDetail,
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
    payload: { bpm?: number; first_beat_ms?: number; duration_ms?: number },
  ): Promise<{ track: TrackDetail }> {
    return jsonRequest(`/api/tracks/${trackId}/grid`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  async fetchWaveformHD(trackId: number): Promise<WaveformHDData | null> {
    const resp = await fetch(`/api/waveform/${trackId}/hd`);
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

  async generateSuggestions(trackId: number): Promise<{
    mode: string;
    suggestions: CueSuggestion[];
  }> {
    return jsonRequest(`/api/tracks/${trackId}/suggestions/generate`, { method: "POST" });
  },

  async sendSuggestionFeedback(
    suggestionId: number,
    payload: {
      decision: "accepted" | "edited" | "rejected";
      beat_pos?: number;
      time_ms?: number;
      actions?: TimeCueActions;
    },
  ): Promise<{ timecues: TimeCue[]; suggestions: CueSuggestion[] }> {
    return jsonRequest(`/api/suggestions/${suggestionId}/feedback`, {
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
