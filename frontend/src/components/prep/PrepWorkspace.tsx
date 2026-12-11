import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Trash2, X } from "lucide-react";
import { api } from "../../api/client";
import type {
  AnchorMode,
  AutomationLaneKey,
  BatchCuePatch,
  BeatGridMarker,
  BrightnessAutomationLanes,
  BrightnessAutomationPoint,
  CueSuggestion,
  FolderTreeNode,
  TimeCue,
  TimeCueActions,
  TrackDetail,
  TrackScene,
  TrackSummary,
  WaveformColorMode,
  WaveformHDData,
} from "../../types/faria";
import {
  EMPTY_AUTOMATION_LANES,
  beatToTimeMs,
  formatBeatToBars,
  formatMsToTimecode,
  normalizeAutomationLanes,
  normalizeAutomationPoints,
  snapBeat,
  timeMsToBeat,
} from "../../utils/music";
import { FolderTreePanel } from "./FolderTreePanel";
import { LibraryTable } from "./LibraryTable";
import { TimeCueListPanel } from "./TimeCueListPanel";
import { TimeCueRack } from "./TimeCueRack";
import { TrackPreview } from "./TrackPreview";

interface CopiedCueEntry {
  offsetBeats: number;
  offsetMs: number;
  anchor_mode: AnchorMode;
  label: string;
  cue_type: string;
  enabled: boolean;
  actions: TimeCueActions;
  sourceBarLabel: string;
}

type CopiedStudioItem =
  | {
      kind: "cues";
      items: CopiedCueEntry[];
      sourceTrackTitle: string;
      sourceRangeLabel: string;
    }
  | {
      kind: "scene";
      label: string;
      scene_mode: string;
      step_beats: number;
      exit_mode: "restore" | "hold_until_cue";
      enabled: boolean;
      durationBeats: number;
      sourceRangeLabel: string;
    };

function cloneCueActions(actions: TimeCueActions): TimeCueActions {
  const cloned: TimeCueActions = {};
  if (actions.stick) {
    cloned.stick = {
      ...actions.stick,
      color: [...actions.stick.color] as [number, number, number],
    };
  }
  if (actions.beam) {
    cloned.beam = {
      ...actions.beam,
      color: [...actions.beam.color] as [number, number, number],
    };
  }
  return cloned;
}

const MAX_STUDIO_HISTORY = 50;

interface ResolvedSuggestionSnapshot {
  id: number;
  status: "accepted" | "edited" | "rejected";
  accepted_beat_pos?: number | null;
  accepted_actions?: TimeCueActions | null;
}

interface TrackStudioSnapshot {
  timecues: TimeCue[];
  scenes: TrackScene[];
  brightnessAutomation: BrightnessAutomationLanes;
  pendingSuggestions: CueSuggestion[];
  resolvedSuggestions?: ResolvedSuggestionSnapshot[];
}

interface StudioSelectionState {
  selectedCueIds: number[];
  selectedSceneId: number | null;
  selectedSuggestionId: number | null;
}

interface StudioHistoryEntry {
  label: string;
  before: TrackStudioSnapshot;
  after: TrackStudioSnapshot;
  beforeSelection: StudioSelectionState;
  afterSelection: StudioSelectionState;
}

function cloneSuggestionSnapshot(sug: CueSuggestion): CueSuggestion {
  return {
    ...sug,
    actions: cloneCueActions(sug.actions),
    features: sug.features ? { ...sug.features } : undefined,
  };
}

function captureTrackSnapshot(
  track: TrackDetail,
  resolvedSuggestions?: ResolvedSuggestionSnapshot[],
): TrackStudioSnapshot {
  return {
    timecues: track.timecues.map((c) => ({
      ...c,
      actions: cloneCueActions(c.actions),
    })),
    scenes: (track.scenes ?? []).map((s) => ({ ...s })),
    brightnessAutomation: normalizeAutomationLanes(track.brightness_automation),
    pendingSuggestions: (track.suggestions ?? []).map(cloneSuggestionSnapshot),
    ...(resolvedSuggestions && resolvedSuggestions.length > 0
      ? {
          resolvedSuggestions: resolvedSuggestions.map((rs) => ({
            ...rs,
            accepted_actions: rs.accepted_actions ? cloneCueActions(rs.accepted_actions) : rs.accepted_actions,
          })),
        }
      : {}),
  };
}

interface PrepWorkspaceProps {
  isVisible: boolean;
  colorMode: WaveformColorMode;
  showStructureStrip: boolean;
  confirmDeleteCue: boolean;
  customColors: [number, number, number][];
  liveArmed: boolean;
  vdjTrackId: number;
  vdjTrackName: string;
  vdjPlaying: boolean;
  vdjLive: boolean;
  vdjPositionMs: number;
  vdjPitch: number;
  vdjLengthMs: number;
  vdjMasterDeck: number;
  onToggleColorMode: (mode: WaveformColorMode) => void;
  onToggleStructureStrip: (show: boolean) => void;
  onSetConfirmDeleteCue: (confirm: boolean) => void;
  onUpdateCustomColors: (colors: [number, number, number][]) => void;
  onSendWsCommand: (payload: Record<string, unknown>) => void;
  onNotify: (msg: string, isError?: boolean) => void;
}

export function PrepWorkspace({
  isVisible,
  colorMode,
  showStructureStrip,
  confirmDeleteCue,
  customColors,
  liveArmed,
  vdjTrackId,
  vdjTrackName,
  vdjPlaying,
  vdjLive,
  vdjPositionMs,
  vdjPitch,
  vdjLengthMs,
  vdjMasterDeck,
  onToggleColorMode,
  onToggleStructureStrip,
  onSetConfirmDeleteCue,
  onUpdateCustomColors,
  onSendWsCommand,
  onNotify,
}: PrepWorkspaceProps) {
  const [tree, setTree] = useState<FolderTreeNode[]>([]);
  const [selectedNode, setSelectedNode] = useState<FolderTreeNode>({
    id: "all",
    label: "Todas as Faixas",
    kind: "smart",
    count: 0,
    query: { filter: "all" },
    children: [],
  });
  const [tracks, setTracks] = useState<TrackSummary[]>([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [busySync, setBusySync] = useState(false);

  const [activeTrack, setActiveTrack] = useState<TrackDetail | null>(null);
  const [waveform, setWaveform] = useState<WaveformHDData | null>(null);
  const [waveformLoading, setWaveformLoading] = useState(false);
  const [selectedCueIds, setSelectedCueIds] = useState<number[]>([]);
  const selectedCueId = selectedCueIds.length > 0 ? selectedCueIds[selectedCueIds.length - 1] : null;
  const [selectedSceneId, setSelectedSceneId] = useState<number | null>(null);
  const [sceneDragPreview, setSceneDragPreview] = useState<{
    id: number;
    start_beat: number;
    end_beat: number;
  } | null>(null);
  const [cueDragPreview, setCueDragPreview] = useState<
    | { kind: "single"; id: number; beat_pos: number; time_ms: number }
    | { kind: "shift"; ids: number[]; beatDelta: number }
    | null
  >(null);
  const [selectedSuggestionId, setSelectedSuggestionId] = useState<number | null>(null);
  const [automationMode, setAutomationMode] = useState<boolean>(false);
  const [activeAutoLane, setActiveAutoLane] = useState<AutomationLaneKey>("global");
  const [selectedAutoPointIdx, setSelectedAutoPointIdx] = useState<number | null>(null);
  const [autoDragPreview, setAutoDragPreview] = useState<BrightnessAutomationLanes | null>(null);
  const [cursorBeat, setCursorBeat] = useState<number>(0);
  const [snapStep, setSnapStep] = useState<number>(1.0);
  const [zoomFactor, setZoomFactor] = useState<number>(4.0);
  const [viewStartMs, setViewStartMs] = useState<number>(0);
  const [followPlayhead, setFollowPlayhead] = useState<boolean>(true);
  const [isPlaying, setIsPlaying] = useState<boolean>(false);
  const [playheadMs, setPlayheadMs] = useState<number>(0);
  const [busyAnalysis, setBusyAnalysis] = useState<boolean>(false);
  const [copiedItem, setCopiedItem] = useState<CopiedStudioItem | null>(null);
  const [pendingDeleteCues, setPendingDeleteCues] = useState<TimeCue[]>([]);
  const [dontShowDeleteAgain, setDontShowDeleteAgain] = useState<boolean>(false);

  const audioRef = useRef<HTMLAudioElement | null>(null);
  const zoomFactorRef = useRef<number>(4.0);
  zoomFactorRef.current = zoomFactor;
  const followPlayheadRef = useRef<boolean>(true);
  followPlayheadRef.current = followPlayhead;
  const overviewDraggingRef = useRef<boolean>(false);
  const lastPreviewSyncRef = useRef<number>(0);
  const lastAutoFollowedVdjIdRef = useRef<number>(-1);
  const viewerEjectedRef = useRef<boolean>(false);
  const manualCursorOnVdjRef = useRef<boolean>(false);
  const busyPasteRef = useRef<boolean>(false);
  const busyHistoryRef = useRef<boolean>(false);
  const activeTrackRef = useRef<TrackDetail | null>(null);
  activeTrackRef.current = activeTrack;
  const selectionRef = useRef<StudioSelectionState>({
    selectedCueIds: [],
    selectedSceneId: null,
    selectedSuggestionId: null,
  });
  selectionRef.current = { selectedCueIds, selectedSceneId, selectedSuggestionId };
  const historyByTrackRef = useRef<
    Map<number, { past: StudioHistoryEntry[]; future: StudioHistoryEntry[] }>
  >(new Map());
  const vdjSyncRef = useRef<{
    baseMs: number;
    recvMono: number;
    pitch: number;
    lengthMs: number;
    playing: boolean;
    lastRawMs: number;
    wasPlaying: boolean;
  }>({
    baseMs: 0,
    recvMono: 0,
    pitch: 0,
    lengthMs: 0,
    playing: false,
    lastRawMs: -1,
    wasPlaying: false,
  });

  const loadTree = useCallback(async () => {
    try {
      const res = await api.getFolderTree();
      setTree(res.tree);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao carregar árvore", true);
    }
  }, [onNotify]);

  const loadLibrary = useCallback(
    async (node: FolderTreeNode, search: string) => {
      try {
        const res = await api.getLibrary({
          search,
          filter: node.query.filter,
          folder_prefix: node.query.folder_prefix,
          playlist_id: node.query.playlist_id,
        });
        setTracks(res.tracks);
      } catch (err) {
        onNotify(err instanceof Error ? err.message : "Erro ao carregar biblioteca", true);
      }
    },
    [onNotify],
  );

  const pushHistoryEntry = useCallback((trackId: number, entry: StudioHistoryEntry) => {
    const map = historyByTrackRef.current;
    const existing = map.get(trackId) ?? { past: [], future: [] };
    const nextPast = [...existing.past, entry];
    if (nextPast.length > MAX_STUDIO_HISTORY) {
      nextPast.splice(0, nextPast.length - MAX_STUDIO_HISTORY);
    }
    map.set(trackId, { past: nextPast, future: [] });
  }, []);

  const beginHistoryCapture = useCallback(() => {
    const track = activeTrackRef.current;
    if (!track) return null;
    return {
      track,
      beforeSnap: captureTrackSnapshot(track),
      beforeSelection: {
        selectedCueIds: [...selectionRef.current.selectedCueIds],
        selectedSceneId: selectionRef.current.selectedSceneId,
        selectedSuggestionId: selectionRef.current.selectedSuggestionId,
      },
    };
  }, []);

  const commitHistoryCapture = useCallback(
    (
      captured: {
        track: TrackDetail;
        beforeSnap: TrackStudioSnapshot;
        beforeSelection: StudioSelectionState;
      } | null,
      label: string,
      updates: {
        timecues?: TimeCue[];
        scenes?: TrackScene[];
        brightnessAutomation?: BrightnessAutomationLanes;
        suggestions?: CueSuggestion[];
        resolvedSuggestions?: ResolvedSuggestionSnapshot[];
        afterSelection?: Partial<StudioSelectionState>;
      },
    ) => {
      if (!captured) return;
      const nextTrack: TrackDetail = {
        ...captured.track,
        timecues: updates.timecues ?? captured.track.timecues,
        scenes: updates.scenes ?? captured.track.scenes,
        brightness_automation:
          updates.brightnessAutomation ?? captured.track.brightness_automation,
        suggestions: updates.suggestions ?? captured.track.suggestions,
      };
      const afterSnap = captureTrackSnapshot(nextTrack, updates.resolvedSuggestions);
      const afterSelection: StudioSelectionState = {
        selectedCueIds:
          updates.afterSelection?.selectedCueIds ?? captured.beforeSelection.selectedCueIds,
        selectedSceneId:
          updates.afterSelection?.selectedSceneId !== undefined
            ? updates.afterSelection.selectedSceneId
            : captured.beforeSelection.selectedSceneId,
        selectedSuggestionId:
          updates.afterSelection?.selectedSuggestionId !== undefined
            ? updates.afterSelection.selectedSuggestionId
            : captured.beforeSelection.selectedSuggestionId,
      };
      pushHistoryEntry(captured.track.id, {
        label,
        before: captured.beforeSnap,
        after: afterSnap,
        beforeSelection: captured.beforeSelection,
        afterSelection,
      });
    },
    [pushHistoryEntry],
  );

  const applyHistoryStep = useCallback(
    async (direction: "undo" | "redo") => {
      const track = activeTrackRef.current;
      if (!track || busyHistoryRef.current) return;
      const stack = historyByTrackRef.current.get(track.id);
      const sourceStack = direction === "undo" ? stack?.past : stack?.future;
      if (!stack || !sourceStack || sourceStack.length === 0) {
        onNotify(
          direction === "undo" ? "Nada para desfazer nesta faixa" : "Nada para refazer nesta faixa",
        );
        return;
      }

      const entry = sourceStack[sourceStack.length - 1];
      const targetSnap = direction === "undo" ? entry.before : entry.after;
      const targetSel = direction === "undo" ? entry.beforeSelection : entry.afterSelection;

      busyHistoryRef.current = true;
      try {
        const res = await api.restoreTrackStudioSnapshot(track.id, {
          timecues: targetSnap.timecues,
          scenes: targetSnap.scenes,
          brightness_automation: targetSnap.brightnessAutomation,
          pending_suggestions: targetSnap.pendingSuggestions,
          resolved_suggestions: targetSnap.resolvedSuggestions,
        });
        sourceStack.pop();
        const destStack = direction === "undo" ? stack.future : stack.past;
        destStack.push(entry);
        if (destStack.length > MAX_STUDIO_HISTORY) {
          destStack.splice(0, destStack.length - MAX_STUDIO_HISTORY);
        }

        setCueDragPreview(null);
        setSceneDragPreview(null);
        setAutoDragPreview(null);
        setSelectedAutoPointIdx(null);
        setActiveTrack((prev) =>
          prev && prev.id === track.id
            ? {
                ...prev,
                timecues: res.timecues,
                scenes: res.scenes,
                brightness_automation:
                  res.brightness_automation ?? targetSnap.brightnessAutomation,
                suggestions: res.suggestions,
              }
            : prev,
        );

        const validCueIds = new Set(res.timecues.map((c) => c.id));
        const validSceneIds = new Set(res.scenes.map((s) => s.id));
        const validSugIds = new Set(res.suggestions.map((g) => g.id));
        setSelectedCueIds(targetSel.selectedCueIds.filter((id) => validCueIds.has(id)));
        setSelectedSceneId(
          targetSel.selectedSceneId !== null && validSceneIds.has(targetSel.selectedSceneId)
            ? targetSel.selectedSceneId
            : null,
        );
        setSelectedSuggestionId(
          targetSel.selectedSuggestionId !== null && validSugIds.has(targetSel.selectedSuggestionId)
            ? targetSel.selectedSuggestionId
            : null,
        );

        onNotify(`${direction === "undo" ? "Desfeito" : "Refeito"}: ${entry.label}`);
        loadTree();
        loadLibrary(selectedNode, searchQuery);
      } catch (err) {
        onNotify(
          err instanceof Error ? err.message : "Erro ao desfazer alteração",
          true,
        );
      } finally {
        busyHistoryRef.current = false;
      }
    },
    [onNotify, loadTree, loadLibrary, selectedNode, searchQuery],
  );

  useEffect(() => {
    loadTree();
  }, [loadTree]);

  useEffect(() => {
    if (!searchQuery.trim()) {
      loadLibrary(selectedNode, "");
      return;
    }
    const t = window.setTimeout(() => loadLibrary(selectedNode, searchQuery), 140);
    return () => window.clearTimeout(t);
  }, [selectedNode, searchQuery, loadLibrary]);

  const computeFollowViewStart = useCallback(
    (posMs: number, totalDur: number, zoom: number) => {
      const safeDur = Math.max(1000, totalDur);
      const viewDur = safeDur / Math.max(1, zoom);
      return Math.max(0, Math.min(safeDur - viewDur, posMs - viewDur * 0.5));
    },
    [],
  );

  // Pausa áudio local caso VirtualDJ comece a tocar a mesma faixa (evita som duplo)
  // e mantém âncora de sincronia visual para o playhead do Modo Studio.
  useEffect(() => {
    const isVdjHere = Boolean(activeTrack && activeTrack.id === vdjTrackId);
    const totalDur = waveform?.duration_ms || vdjLengthMs || activeTrack?.duration_ms || 0;
    const prev = vdjSyncRef.current;
    const posChanged = Math.abs(vdjPositionMs - prev.lastRawMs) >= 40;

    if (isVdjHere && vdjPlaying) {
      const audio = audioRef.current;
      if (audio && !audio.paused) {
        audio.pause();
        setIsPlaying(false);
      }
      if (!prev.wasPlaying) {
        followPlayheadRef.current = true;
        setFollowPlayhead(true);
      }
      vdjSyncRef.current = {
        baseMs: vdjPositionMs,
        recvMono: performance.now(),
        pitch: vdjPitch,
        lengthMs: totalDur,
        playing: true,
        lastRawMs: vdjPositionMs,
        wasPlaying: true,
      };
      setPlayheadMs(vdjPositionMs);
      if (followPlayheadRef.current && !overviewDraggingRef.current) {
        const targetStart = computeFollowViewStart(
          vdjPositionMs,
          totalDur || 180000,
          zoomFactorRef.current,
        );
        setViewStartMs((cur) => (Math.abs(cur - targetStart) < 0.5 ? cur : targetStart));
      }
    } else {
      vdjSyncRef.current = {
        baseMs: vdjPositionMs,
        recvMono: performance.now(),
        pitch: vdjPitch,
        lengthMs: totalDur,
        playing: false,
        lastRawMs: vdjPositionMs,
        wasPlaying: false,
      };
      if (isVdjHere && vdjLive && !isPlaying && (prev.wasPlaying || posChanged)) {
        setPlayheadMs(vdjPositionMs);
        if (posChanged && followPlayheadRef.current && !overviewDraggingRef.current) {
          const targetStart = computeFollowViewStart(
            vdjPositionMs,
            totalDur || 180000,
            zoomFactorRef.current,
          );
          setViewStartMs((cur) => (Math.abs(cur - targetStart) < 0.5 ? cur : targetStart));
        }
      }
    }
  }, [
    activeTrack,
    vdjTrackId,
    vdjPlaying,
    vdjLive,
    vdjPositionMs,
    vdjPitch,
    vdjLengthMs,
    waveform?.duration_ms,
    isPlaying,
    computeFollowViewStart,
  ]);

  // Loop suave do Playhead (áudio local OU playhead visual do VirtualDJ sem áudio duplicado)
  useEffect(() => {
    let rafId = 0;
    const tick = () => {
      const audio = audioRef.current;
      if (audio && !audio.paused && activeTrack) {
        const posMs = audio.currentTime * 1000;
        setPlayheadMs(posMs);

        if (followPlayheadRef.current && !overviewDraggingRef.current) {
          const totalDur = waveform?.duration_ms || activeTrack.duration_ms || 180000;
          const targetStart = computeFollowViewStart(posMs, totalDur, zoomFactorRef.current);
          setViewStartMs((prev) => (Math.abs(prev - targetStart) < 0.5 ? prev : targetStart));
        }

        const now = performance.now();
        if (!liveArmed && now - lastPreviewSyncRef.current > 25) {
          lastPreviewSyncRef.current = now;
          onSendWsCommand({
            action: "preview_sync",
            track_id: activeTrack.id,
            position_ms: Math.round(posMs),
            is_playing: true,
          });
        }
      } else if (activeTrack && activeTrack.id === vdjTrackId && vdjSyncRef.current.playing) {
        const s = vdjSyncRef.current;
        const elapsed = performance.now() - s.recvMono;
        const speedMult = 1 + s.pitch / 100;
        const totalDur = waveform?.duration_ms || s.lengthMs || activeTrack.duration_ms || 180000;
        const posMs = Math.min(totalDur, Math.max(0, s.baseMs + elapsed * speedMult));
        setPlayheadMs(posMs);

        if (followPlayheadRef.current && !overviewDraggingRef.current) {
          const targetStart = computeFollowViewStart(posMs, totalDur, zoomFactorRef.current);
          setViewStartMs((prev) => (Math.abs(prev - targetStart) < 0.5 ? prev : targetStart));
        }
      }
      rafId = window.requestAnimationFrame(tick);
    };
    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [activeTrack, vdjTrackId, waveform?.duration_ms, liveArmed, onSendWsCommand, computeFollowViewStart]);

  const stopAudio = useCallback(() => {
    const audio = audioRef.current;
    const wasActive = Boolean(audio && !audio.paused);
    if (audio) {
      audio.pause();
      audio.currentTime = 0;
    }
    setIsPlaying(false);
    setPlayheadMs(0);
    setViewStartMs(0);
    if (wasActive && activeTrack && !liveArmed) {
      onSendWsCommand({
        action: "preview_sync",
        track_id: activeTrack.id,
        position_ms: 0,
        is_playing: false,
      });
    }
  }, [activeTrack, liveArmed, onSendWsCommand]);

  const focusTimelineAt = useCallback(
    (timeMs: number, beatPos: number) => {
      setCursorBeat(beatPos);
      setPlayheadMs(timeMs);
      const totalDur = waveform?.duration_ms || activeTrack?.duration_ms || 180000;
      const viewDur = totalDur / Math.max(1, zoomFactor);
      setViewStartMs(Math.max(0, Math.min(totalDur - viewDur, timeMs - viewDur * 0.35)));
      if (audioRef.current && activeTrack?.file_exists) {
        audioRef.current.currentTime = timeMs / 1000;
      }
    },
    [waveform?.duration_ms, activeTrack?.duration_ms, activeTrack?.file_exists, zoomFactor],
  );

  const handleSelectTrack = useCallback(
    async (trackId: number) => {
      viewerEjectedRef.current = false;
      manualCursorOnVdjRef.current = false;
      followPlayheadRef.current = true;
      setFollowPlayhead(true);
      stopAudio();
      setSelectedCueIds([]);
      setSelectedSceneId(null);
      setSceneDragPreview(null);
      setCueDragPreview(null);
      setAutoDragPreview(null);
      setSelectedAutoPointIdx(null);
      setSelectedSuggestionId(null);
      setCursorBeat(0);
      setWaveform(null);

      try {
        const { track } = await api.getTrack(trackId);
        setActiveTrack(track);

        if (audioRef.current) {
          if (track.file_exists) {
            audioRef.current.src = `/api/audio/${track.id}`;
            audioRef.current.load();
          } else {
            audioRef.current.removeAttribute("src");
          }
        }

        if (track.file_exists) {
          setWaveformLoading(true);
          api
            .fetchWaveformHD(track.id)
            .then((wf) => {
              setWaveform(wf);
              loadLibrary(selectedNode, searchQuery);
            })
            .catch(() => setWaveform(null))
            .finally(() => setWaveformLoading(false));
        }
      } catch (err) {
        onNotify(err instanceof Error ? err.message : "Erro ao abrir faixa", true);
      }
    },
    [stopAudio, loadLibrary, selectedNode, searchQuery, onNotify],
  );

  const handleRescanWaveform = useCallback(async () => {
    if (!activeTrack || waveformLoading) return;
    const targetId = activeTrack.id;
    setWaveformLoading(true);
    try {
      await api.ensureWaveform(targetId, true);
      const wf = await api.fetchWaveformHD(targetId);
      const { track: refreshed } = await api.getTrack(targetId);
      if (activeTrackRef.current?.id === targetId) {
        setWaveform(wf);
        setActiveTrack((prev) =>
          prev && prev.id === targetId
            ? {
                ...prev,
                duration_ms: refreshed.duration_ms,
                file_exists: refreshed.file_exists,
                waveform_status: refreshed.waveform_status,
              }
            : prev,
        );
      }
      loadLibrary(selectedNode, searchQuery);
      onNotify("Waveform reescaneada com sucesso");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao reescanear waveform", true);
    } finally {
      setWaveformLoading(false);
    }
  }, [activeTrack, waveformLoading, loadLibrary, selectedNode, searchQuery, onNotify]);

  const handleTogglePlay = useCallback(() => {
    const audio = audioRef.current;
    if (activeTrack && activeTrack.id === vdjTrackId && vdjPlaying && (!audio || audio.paused)) {
      onNotify("VirtualDJ está tocando esta faixa ao vivo — pré-escuta local mantida em silêncio para evitar som duplo.");
      return;
    }
    if (!audio || !activeTrack?.file_exists) return;
    if (audio.paused) {
      const startPosMs = Math.max(0, playheadMs);
      audio.currentTime = startPosMs / 1000;
      audio
        .play()
        .then(() => {
          setIsPlaying(true);
          followPlayheadRef.current = true;
          setFollowPlayhead(true);
          const totalDur = waveform?.duration_ms || activeTrack.duration_ms || 180000;
          setViewStartMs(computeFollowViewStart(startPosMs, totalDur, zoomFactorRef.current));
          if (!vdjPlaying && liveArmed) {
            onSendWsCommand({ action: "set_live_armed", value: false, auto_rearm: true });
          }
          if (!vdjPlaying || !liveArmed) {
            lastPreviewSyncRef.current = performance.now();
            onSendWsCommand({
              action: "preview_sync",
              track_id: activeTrack.id,
              position_ms: Math.round(startPosMs),
              is_playing: true,
            });
          }
        })
        .catch(() => setIsPlaying(false));
    } else {
      const pausedMs = audio.currentTime * 1000;
      audio.pause();
      setIsPlaying(false);
      setPlayheadMs(pausedMs);
      if (activeTrack) {
        const effBpm = activeTrack.bpm > 0 ? activeTrack.bpm : 120;
        const firstBeatMs = activeTrack.first_beat_ms || 0;
        setCursorBeat(snapBeat(timeMsToBeat(pausedMs, effBpm, firstBeatMs, activeTrack.beatgrid), snapStep));
      }
    }
  }, [
    activeTrack,
    vdjTrackId,
    vdjPlaying,
    playheadMs,
    snapStep,
    liveArmed,
    onSendWsCommand,
    onNotify,
    waveform?.duration_ms,
    computeFollowViewStart,
  ]);

  const handleNudgeBeat = useCallback(
    (deltaBeats: number) => {
      if (!activeTrack) return;
      const effBpm = activeTrack.bpm > 0 ? activeTrack.bpm : 120;
      const nextBeat = cursorBeat + deltaBeats;
      setCursorBeat(nextBeat);
      const nextMs = Math.max(
        0,
        beatToTimeMs(nextBeat, effBpm, activeTrack.first_beat_ms, activeTrack.beatgrid),
      );
      if (activeTrack.id === vdjTrackId && vdjPlaying && !isPlaying) {
        manualCursorOnVdjRef.current = true;
      } else {
        setPlayheadMs(nextMs);
        if (audioRef.current && activeTrack.file_exists) {
          audioRef.current.currentTime = nextMs / 1000;
        }
      }
    },
    [activeTrack, cursorBeat, vdjTrackId, vdjPlaying, isPlaying],
  );

  const handleSelectAllCues = useCallback(() => {
    if (!activeTrack || activeTrack.timecues.length === 0) return;
    const sortedIds = [...activeTrack.timecues]
      .sort((a, b) => a.beat_pos - b.beat_pos || a.time_ms - b.time_ms || a.id - b.id)
      .map((c) => c.id);
    setSelectedSceneId(null);
    setSelectedSuggestionId(null);
    setSelectedCueIds(sortedIds);
    onNotify(`${sortedIds.length} TimeCue(s) selecionados`);
  }, [activeTrack, onNotify]);

  const handleCopySelectedItem = useCallback(() => {
    if (selectedSceneId !== null) {
      const scene = activeTrack?.scenes?.find((s) => s.id === selectedSceneId) ?? null;
      if (!scene) return;
      const rangeLabel = `${scene.start_bar_label} - ${scene.end_bar_label}`;
      setCopiedItem({
        kind: "scene",
        label: scene.label || "Fogueira",
        scene_mode: scene.scene_mode || "stick_campfire_pulse",
        step_beats: scene.step_beats || 4,
        exit_mode: scene.exit_mode === "hold_until_cue" ? "hold_until_cue" : "restore",
        enabled: scene.enabled,
        durationBeats: Math.max(0.5, scene.end_beat - scene.start_beat),
        sourceRangeLabel: rangeLabel,
      });
      onNotify(`Cena (${rangeLabel}) copiada (Ctrl+V para colar)`);
      return;
    }

    if (!activeTrack || selectedCueIds.length === 0) return;
    const idSet = new Set(selectedCueIds);
    const chosen = activeTrack.timecues
      .filter((c) => idSet.has(c.id))
      .sort((a, b) => a.beat_pos - b.beat_pos || a.time_ms - b.time_ms || a.id - b.id);
    if (chosen.length === 0) return;

    const baseBeat = chosen[0].beat_pos;
    const baseMs = chosen[0].time_ms;
    const items: CopiedCueEntry[] = chosen.map((c) => ({
      offsetBeats: c.beat_pos - baseBeat,
      offsetMs: c.time_ms - baseMs,
      anchor_mode: c.anchor_mode,
      label: c.label,
      cue_type: c.cue_type,
      enabled: c.enabled,
      actions: cloneCueActions(c.actions),
      sourceBarLabel: c.bar_label,
    }));
    const sourceRangeLabel =
      chosen.length === 1
        ? chosen[0].bar_label
        : `${chosen[0].bar_label} .. ${chosen[chosen.length - 1].bar_label}`;
    setCopiedItem({
      kind: "cues",
      items,
      sourceTrackTitle: activeTrack.title || activeTrack.filename,
      sourceRangeLabel,
    });
    if (chosen.length === 1) {
      onNotify(`TimeCue Bar ${chosen[0].bar_label} copiado (Ctrl+V cola no ponteiro do play)`);
    } else {
      onNotify(`${chosen.length} TimeCues copiados (${sourceRangeLabel}) — Ctrl+V cola no ponteiro do play`);
    }
  }, [activeTrack, selectedSceneId, selectedCueIds, onNotify]);

  const handlePasteCopiedItem = useCallback(async () => {
    if (!activeTrack) return;
    if (!copiedItem) {
      onNotify("Nada copiado ainda — selecione TimeCues ou Cena e use Ctrl+C", true);
      return;
    }
    if (busyPasteRef.current) return;
    busyPasteRef.current = true;

    const effBpm = activeTrack.bpm > 0 ? activeTrack.bpm : 120;
    const firstBeatMs = activeTrack.first_beat_ms || 0;
    const grid = activeTrack.beatgrid;
    const audio = audioRef.current;
    const isAudioPlaying = Boolean(audio && !audio.paused);
    const isVdjDriving = Boolean(activeTrack.id === vdjTrackId && vdjPlaying && !isPlaying);
    const livePointerMs = isAudioPlaying ? audio!.currentTime * 1000 : playheadMs;
    const pointerBeat = snapBeat(timeMsToBeat(livePointerMs, effBpm, firstBeatMs, grid), snapStep);
    const anchorBeat =
      isVdjDriving && manualCursorOnVdjRef.current ? Number(cursorBeat) : pointerBeat;
    const anchorMs = Math.max(0, beatToTimeMs(anchorBeat, effBpm, firstBeatMs, grid));

    const captured = beginHistoryCapture();
    try {
      if (copiedItem.kind === "scene") {
        const startBeat = anchorBeat;
        const endBeat = startBeat + Math.max(0.5, copiedItem.durationBeats);
        const res = await api.addTrackScene(activeTrack.id, {
          start_beat: startBeat,
          end_beat: endBeat,
          label: copiedItem.label,
          scene_mode: copiedItem.scene_mode,
          step_beats: copiedItem.step_beats,
          exit_mode: copiedItem.exit_mode,
          enabled: copiedItem.enabled,
        });
        setActiveTrack((prev) => (prev ? { ...prev, scenes: res.scenes } : prev));
        setSelectedCueIds([]);
        setSelectedSuggestionId(null);
        setSelectedSceneId(res.scene.id);
        setCursorBeat(startBeat);
        commitHistoryCapture(
          captured,
          `Colar Cena (${res.scene.start_bar_label} - ${res.scene.end_bar_label})`,
          {
            scenes: res.scenes,
            afterSelection: {
              selectedCueIds: [],
              selectedSuggestionId: null,
              selectedSceneId: res.scene.id,
            },
          },
        );
        onNotify(`Cena colada (${res.scene.start_bar_label} - ${res.scene.end_bar_label})`);
        return;
      }

      const totalDur = waveform?.duration_ms || activeTrack.duration_ms || 0;
      const prepared = copiedItem.items.map((item) => {
        if (item.anchor_mode === "time") {
          const targetMs = Math.max(0, Math.round(anchorMs + item.offsetMs));
          const targetBeat = timeMsToBeat(targetMs, effBpm, firstBeatMs, grid);
          return {
            beat_pos: targetBeat,
            time_ms: targetMs,
            anchor_mode: item.anchor_mode,
            label: item.label,
            cue_type: item.cue_type,
            enabled: item.enabled,
            actions: cloneCueActions(item.actions),
          };
        }
        const targetBeat = anchorBeat + item.offsetBeats;
        const targetMs = Math.max(0, beatToTimeMs(targetBeat, effBpm, firstBeatMs, grid));
        return {
          beat_pos: targetBeat,
          time_ms: targetMs,
          anchor_mode: item.anchor_mode,
          label: item.label,
          cue_type: item.cue_type,
          enabled: item.enabled,
          actions: cloneCueActions(item.actions),
        };
      });

      const itemsToPaste =
        totalDur > 0 ? prepared.filter((p) => p.time_ms <= totalDur + 1000) : prepared;
      const skipped = prepared.length - itemsToPaste.length;
      if (itemsToPaste.length === 0) {
        onNotify("Nenhum TimeCue coube após o ponteiro atual da faixa", true);
        return;
      }

      const res = await api.batchAddTimeCues(activeTrack.id, itemsToPaste);
      const createdIds = res.created.map((c) => c.id);
      setActiveTrack((prev) => (prev ? { ...prev, timecues: res.timecues } : prev));
      setSelectedCueIds(createdIds);
      setSelectedSceneId(null);
      setSelectedSuggestionId(null);
      setCursorBeat(anchorBeat);
      const historyLabel =
        createdIds.length === 1
          ? `Colar TimeCue Bar ${res.created[0].bar_label}`
          : `Colar ${createdIds.length} TimeCues a partir de Bar ${res.created[0].bar_label}`;
      commitHistoryCapture(captured, historyLabel, {
        timecues: res.timecues,
        afterSelection: {
          selectedCueIds: createdIds,
          selectedSceneId: null,
          selectedSuggestionId: null,
        },
      });
      const skipNote = skipped > 0 ? ` (${skipped} fora do fim da faixa)` : "";
      onNotify(
        createdIds.length === 1
          ? `TimeCue colado em Bar ${res.created[0].bar_label}`
          : `${createdIds.length} TimeCues colados a partir de Bar ${res.created[0].bar_label}${skipNote}`,
      );
      loadTree();
      loadLibrary(selectedNode, searchQuery);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao colar item", true);
    } finally {
      busyPasteRef.current = false;
    }
  }, [
    activeTrack,
    copiedItem,
    cursorBeat,
    playheadMs,
    snapStep,
    vdjTrackId,
    vdjPlaying,
    isPlaying,
    waveform?.duration_ms,
    beginHistoryCapture,
    commitHistoryCapture,
    loadTree,
    loadLibrary,
    selectedNode,
    searchQuery,
    onNotify,
  ]);

  const performDeleteCues = useCallback(
    async (cueIds: number[]) => {
      if (!activeTrack || cueIds.length === 0) return;
      const captured = beginHistoryCapture();
      const idSet = new Set(cueIds);
      try {
        if (cueIds.length === 1) {
          const cueId = cueIds[0];
          const res = await api.deleteTimeCue(cueId);
          setActiveTrack((prev) => (prev ? { ...prev, timecues: res.timecues } : prev));
          setSelectedCueIds((prev) => prev.filter((id) => id !== cueId));
          commitHistoryCapture(captured, "Excluir TimeCue", {
            timecues: res.timecues,
            afterSelection: {
              selectedCueIds: captured
                ? captured.beforeSelection.selectedCueIds.filter((id) => id !== cueId)
                : [],
            },
          });
          onNotify("TimeCue removido");
        } else {
          const res = await api.batchDeleteTimeCues(activeTrack.id, cueIds);
          setActiveTrack((prev) => (prev ? { ...prev, timecues: res.timecues } : prev));
          setSelectedCueIds((prev) => prev.filter((id) => !idSet.has(id)));
          commitHistoryCapture(captured, `Excluir ${res.deleted_count} TimeCues`, {
            timecues: res.timecues,
            afterSelection: {
              selectedCueIds: captured
                ? captured.beforeSelection.selectedCueIds.filter((id) => !idSet.has(id))
                : [],
            },
          });
          onNotify(`${res.deleted_count} TimeCues removidos`);
        }
        loadTree();
        loadLibrary(selectedNode, searchQuery);
      } catch (err) {
        onNotify(err instanceof Error ? err.message : "Erro ao excluir TimeCue", true);
      }
    },
    [activeTrack, beginHistoryCapture, commitHistoryCapture, loadTree, loadLibrary, selectedNode, searchQuery, onNotify],
  );

  const requestDeleteCues = useCallback(
    (cueIds: number[]) => {
      if (!activeTrack || cueIds.length === 0) return;
      const idSet = new Set(cueIds);
      const targets = activeTrack.timecues.filter((c) => idSet.has(c.id));
      if (targets.length === 0) return;
      if (!confirmDeleteCue) {
        void performDeleteCues(targets.map((c) => c.id));
        return;
      }
      setDontShowDeleteAgain(false);
      setPendingDeleteCues(targets);
    },
    [activeTrack, confirmDeleteCue, performDeleteCues],
  );

  const handleDeleteScene = useCallback(
    async (sceneId: number) => {
      const captured = beginHistoryCapture();
      try {
        const res = await api.deleteTrackScene(sceneId);
        setActiveTrack((prev) => (prev ? { ...prev, scenes: res.scenes } : prev));
        setSelectedSceneId((curr) => (curr === sceneId ? null : curr));
        setSceneDragPreview((curr) => (curr?.id === sceneId ? null : curr));
        commitHistoryCapture(captured, "Excluir Cena Fire", {
          scenes: res.scenes,
          afterSelection: {
            selectedSceneId:
              captured?.beforeSelection.selectedSceneId === sceneId ? null : undefined,
          },
        });
        onNotify("Cena removida");
      } catch (err) {
        onNotify(err instanceof Error ? err.message : "Erro ao excluir cena", true);
      }
    },
    [beginHistoryCapture, commitHistoryCapture, onNotify],
  );

  const handleConfirmDeleteCues = useCallback(() => {
    if (pendingDeleteCues.length === 0) return;
    const ids = pendingDeleteCues.map((c) => c.id);
    if (dontShowDeleteAgain) {
      onSetConfirmDeleteCue(false);
    }
    setPendingDeleteCues([]);
    void performDeleteCues(ids);
  }, [pendingDeleteCues, dontShowDeleteAgain, onSetConfirmDeleteCue, performDeleteCues]);

  const handleEjectOrLoadVdj = useCallback(() => {
    if (activeTrack) {
      viewerEjectedRef.current = true;
      manualCursorOnVdjRef.current = false;
      stopAudio();
      if (audioRef.current) {
        audioRef.current.removeAttribute("src");
      }
      setActiveTrack(null);
      setWaveform(null);
      setSelectedCueIds([]);
      setSelectedSceneId(null);
      setSceneDragPreview(null);
      setCueDragPreview(null);
      setAutoDragPreview(null);
      setSelectedAutoPointIdx(null);
      setSelectedSuggestionId(null);
      setCursorBeat(0);
      setPlayheadMs(0);
      return;
    }
    if (vdjTrackId > 0) {
      viewerEjectedRef.current = false;
      lastAutoFollowedVdjIdRef.current = vdjTrackId;
      void handleSelectTrack(vdjTrackId);
    }
  }, [activeTrack, vdjTrackId, stopAudio, handleSelectTrack]);

  // Escape fecha modal de confirmação de exclusão sem apagar nada
  useEffect(() => {
    if (pendingDeleteCues.length === 0) return;
    const onEsc = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setPendingDeleteCues([]);
      }
    };
    window.addEventListener("keydown", onEsc);
    return () => window.removeEventListener("keydown", onEsc);
  }, [pendingDeleteCues.length]);

  const displayedAutomation = useMemo(
    () =>
      autoDragPreview ??
      (activeTrack?.brightness_automation
        ? normalizeAutomationLanes(activeTrack.brightness_automation)
        : EMPTY_AUTOMATION_LANES),
    [autoDragPreview, activeTrack?.brightness_automation],
  );

  const handleToggleAutomationMode = useCallback(() => {
    setAutomationMode((prev) => !prev);
    setSelectedAutoPointIdx(null);
  }, []);

  const handleChangeAutoLane = useCallback((lane: AutomationLaneKey) => {
    setActiveAutoLane(lane);
    setSelectedAutoPointIdx(null);
  }, []);

  const handlePreviewAutomationPoints = useCallback(
    (points: BrightnessAutomationPoint[]) => {
      const base = activeTrackRef.current?.brightness_automation
        ? normalizeAutomationLanes(activeTrackRef.current.brightness_automation)
        : EMPTY_AUTOMATION_LANES;
      setAutoDragPreview({
        ...base,
        [activeAutoLane]: points,
      });
    },
    [activeAutoLane],
  );

  const handleCommitAutomationPoints = useCallback(
    async (points: BrightnessAutomationPoint[], laneOverride?: AutomationLaneKey) => {
      const captured = beginHistoryCapture();
      if (!captured) {
        setAutoDragPreview(null);
        return;
      }
      const targetLane = laneOverride ?? activeAutoLane;
      const targetTrackId = captured.track.id;
      const base = normalizeAutomationLanes(captured.track.brightness_automation);
      const nextLanes: BrightnessAutomationLanes = {
        ...base,
        [targetLane]: normalizeAutomationPoints(points),
      };
      setAutoDragPreview(nextLanes);
      try {
        const res = await api.updateBrightnessAutomation(targetTrackId, nextLanes);
        setActiveTrack((prev) =>
          prev && prev.id === targetTrackId
            ? {
                ...prev,
                brightness_automation: res.brightness_automation,
                config_version: res.config_version,
              }
            : prev,
        );
        setAutoDragPreview(null);
        const laneLabel =
          targetLane === "global" ? "Global" : targetLane === "stick" ? "Stick" : "Beam";
        const label =
          res.brightness_automation[targetLane].length === 0
            ? `Limpar automação ${laneLabel}`
            : `Editar automação ${laneLabel}`;
        commitHistoryCapture(captured, label, {
          brightnessAutomation: res.brightness_automation,
        });
      } catch (err) {
        setAutoDragPreview(null);
        onNotify(
          err instanceof Error ? err.message : "Erro ao salvar automação de brilho",
          true,
        );
      }
    },
    [activeAutoLane, beginHistoryCapture, commitHistoryCapture, onNotify],
  );

  const handleClearAutomation = useCallback(
    async (lane: AutomationLaneKey) => {
      setSelectedAutoPointIdx(null);
      await handleCommitAutomationPoints([], lane);
      const laneLabel = lane === "global" ? "Global" : lane === "stick" ? "Stick" : "Beam";
      onNotify(`Automação ${laneLabel} restaurada para 100%`);
    },
    [handleCommitAutomationPoints, onNotify],
  );

  // Atalhos de teclado do Modo Studio (ativos somente quando Studio está visível)
  useEffect(() => {
    if (!isVisible || pendingDeleteCues.length > 0) return;
    const onKeyDown = (e: KeyboardEvent) => {
      const targetEl = e.target as HTMLElement | null;
      const tag = targetEl?.tagName ?? "";
      const inputType = tag === "INPUT" ? ((targetEl as HTMLInputElement).type || "").toLowerCase() : "";
      const isNonTextInput =
        tag === "INPUT" &&
        ["checkbox", "radio", "button", "submit", "reset", "range", "color"].includes(inputType);
      const isEditableField =
        tag === "TEXTAREA" ||
        Boolean(targetEl?.isContentEditable) ||
        (tag === "INPUT" && !isNonTextInput);
      const isFormControl = isEditableField || tag === "SELECT";

      const isMod = e.ctrlKey || e.metaKey;
      const lowerKey = e.key.toLowerCase();

      if (isMod && !e.altKey && lowerKey === "z") {
        if (isEditableField) return;
        if (e.repeat || !activeTrack) return;
        e.preventDefault();
        void applyHistoryStep(e.shiftKey ? "redo" : "undo");
        return;
      }

      if (isMod && !e.altKey && !e.shiftKey && lowerKey === "y") {
        if (isEditableField) return;
        if (e.repeat || !activeTrack) return;
        e.preventDefault();
        void applyHistoryStep("redo");
        return;
      }

      if (isFormControl) return;

      if (isMod && !e.altKey && e.shiftKey && lowerKey === "a") {
        if (!e.repeat) {
          e.preventDefault();
          handleToggleAutomationMode();
        }
        return;
      }

      if (
        automationMode &&
        activeTrack &&
        selectedAutoPointIdx !== null &&
        (e.key === "Delete" || e.key === "Backspace")
      ) {
        e.preventDefault();
        const lanePts = displayedAutomation[activeAutoLane] ?? [];
        const nextPts = lanePts.filter((_, i) => i !== selectedAutoPointIdx);
        setSelectedAutoPointIdx(null);
        void handleCommitAutomationPoints(nextPts, activeAutoLane);
        return;
      }

      if (e.key === "Delete" && activeTrack && selectedCueIds.length > 0) {
        e.preventDefault();
        requestDeleteCues(selectedCueIds);
        return;
      }

      if (e.key === "Delete" && activeTrack && selectedSceneId !== null) {
        e.preventDefault();
        void handleDeleteScene(selectedSceneId);
        return;
      }

      if (isMod && !e.altKey && !e.shiftKey && lowerKey === "a") {
        if (activeTrack && activeTrack.timecues.length > 0 && !e.repeat) {
          e.preventDefault();
          handleSelectAllCues();
        }
        return;
      }

      if (isMod && !e.altKey && !e.shiftKey && lowerKey === "c") {
        const textSel = window.getSelection()?.toString() ?? "";
        if (textSel.length > 0) return;
        const canCopyScene = Boolean(
          activeTrack && selectedSceneId !== null && activeTrack.scenes?.some((s) => s.id === selectedSceneId),
        );
        const selSet = new Set(selectedCueIds);
        const canCopyCues = Boolean(
          activeTrack?.timecues.some((c) => selSet.has(c.id)) && selectedCueIds.length > 0,
        );
        if (canCopyScene || canCopyCues) {
          e.preventDefault();
          handleCopySelectedItem();
        }
        return;
      }

      if (isMod && !e.altKey && !e.shiftKey && lowerKey === "v") {
        if (activeTrack && !e.repeat) {
          e.preventDefault();
          void handlePasteCopiedItem();
        }
        return;
      }

      if (e.code === "Space" && activeTrack) {
        e.preventDefault();
        handleTogglePlay();
      } else if (e.key === "ArrowLeft" && activeTrack) {
        e.preventDefault();
        handleNudgeBeat(e.shiftKey ? -4 : -1);
      } else if (e.key === "ArrowRight" && activeTrack) {
        e.preventDefault();
        handleNudgeBeat(e.shiftKey ? 4 : 1);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    isVisible,
    pendingDeleteCues.length,
    activeTrack,
    selectedCueId,
    selectedCueIds,
    selectedSceneId,
    handleTogglePlay,
    handleNudgeBeat,
    handleSelectAllCues,
    handleCopySelectedItem,
    handlePasteCopiedItem,
    requestDeleteCues,
    handleDeleteScene,
    applyHistoryStep,
    automationMode,
    activeAutoLane,
    selectedAutoPointIdx,
    displayedAutomation,
    handleToggleAutomationMode,
    handleCommitAutomationPoints,
  ]);

  // Exibe automaticamente no Studio a track tocando/carregada no VirtualDJ (respeitando Ejetar manual e pré-escuta)
  useEffect(() => {
    if (vdjTrackId <= 0 || viewerEjectedRef.current) return;
    if (activeTrack === null || (!isPlaying && lastAutoFollowedVdjIdRef.current !== vdjTrackId)) {
      lastAutoFollowedVdjIdRef.current = vdjTrackId;
      if (activeTrack?.id !== vdjTrackId) {
        void handleSelectTrack(vdjTrackId);
      }
    }
  }, [vdjTrackId, activeTrack, isPlaying, handleSelectTrack]);

  const handleClickWaveformMs = (timeMs: number) => {
    if (!activeTrack) return;
    const effBpm = activeTrack.bpm > 0 ? activeTrack.bpm : 120;
    const rawBeat = timeMsToBeat(timeMs, effBpm, activeTrack.first_beat_ms, activeTrack.beatgrid);
    const snapped = snapBeat(rawBeat, snapStep);
    const snappedMs = Math.max(
      0,
      beatToTimeMs(snapped, effBpm, activeTrack.first_beat_ms, activeTrack.beatgrid),
    );
    setSelectedCueIds([]);
    setSelectedSceneId(null);
    setSelectedSuggestionId(null);
    setCursorBeat(snapped);
    if (activeTrack.id === vdjTrackId && vdjPlaying && !isPlaying) {
      manualCursorOnVdjRef.current = true;
    } else {
      manualCursorOnVdjRef.current = false;
      setPlayheadMs(snappedMs);
      if (audioRef.current && activeTrack.file_exists) {
        audioRef.current.currentTime = snappedMs / 1000;
      }
    }
  };

  const handleWheelZoom = (multiplier: number, anchorMs?: number) => {
    const totalDur = waveform?.duration_ms || activeTrack?.duration_ms || 180000;
    const oldViewDur = totalDur / Math.max(1, zoomFactor);
    const nextZoom = Math.max(1, Math.min(64, zoomFactor * multiplier));
    const anythingPlaying = Boolean(
      isPlaying || (activeTrack && activeTrack.id === vdjTrackId && vdjPlaying),
    );
    let nextStart: number;
    if (anythingPlaying && followPlayheadRef.current && !overviewDraggingRef.current) {
      nextStart = computeFollowViewStart(playheadMs, totalDur, nextZoom);
    } else {
      const anchor = anchorMs !== undefined ? anchorMs : viewStartMs + oldViewDur * 0.5;
      const rel = (anchor - viewStartMs) / oldViewDur;
      const nextViewDur = totalDur / nextZoom;
      nextStart = Math.max(0, Math.min(totalDur - nextViewDur, anchor - rel * nextViewDur));
    }
    setZoomFactor(nextZoom);
    setViewStartMs(nextStart);
  };

  const handlePanOverviewStartMs = useCallback(
    (nextStartMs: number) => {
      const totalDur = waveform?.duration_ms || activeTrack?.duration_ms || 180000;
      const viewDur = totalDur / Math.max(1, zoomFactorRef.current);
      const clamped = Math.max(0, Math.min(Math.max(0, totalDur - viewDur), nextStartMs));
      const anythingPlaying = Boolean(
        isPlaying || (activeTrack && activeTrack.id === vdjTrackId && vdjPlaying),
      );
      if (anythingPlaying && followPlayheadRef.current) {
        followPlayheadRef.current = false;
        setFollowPlayhead(false);
      }
      setViewStartMs(clamped);
    },
    [waveform?.duration_ms, activeTrack, isPlaying, vdjTrackId, vdjPlaying],
  );

  const handleOverviewDragChange = useCallback((dragging: boolean) => {
    overviewDraggingRef.current = dragging;
  }, []);

  const handleToggleFollowPlayhead = useCallback(() => {
    setFollowPlayhead((prev) => {
      const next = !prev;
      followPlayheadRef.current = next;
      if (next) {
        const totalDur = waveform?.duration_ms || activeTrack?.duration_ms || 180000;
        setViewStartMs(computeFollowViewStart(playheadMs, totalDur, zoomFactorRef.current));
      }
      return next;
    });
  }, [waveform?.duration_ms, activeTrack?.duration_ms, playheadMs, computeFollowViewStart]);

  const handleSaveGrid = async (
    bpm: number,
    firstBeatMs: number,
    options?: { beatgrid?: BeatGridMarker[]; preserveCueTime?: boolean },
  ) => {
    if (!activeTrack) return;
    try {
      const { track } = await api.updateTrackGrid(activeTrack.id, {
        bpm,
        first_beat_ms: firstBeatMs,
        ...(options?.beatgrid !== undefined ? { beatgrid: options.beatgrid } : {}),
        ...(options?.preserveCueTime !== undefined
          ? { preserve_cue_time: options.preserveCueTime }
          : {}),
      });
      setActiveTrack((prev) =>
        prev
          ? {
              ...prev,
              bpm: track.bpm,
              first_beat_ms: track.first_beat_ms,
              beatgrid: track.beatgrid,
              dynamic_bpm: track.dynamic_bpm,
              timecues: track.timecues,
              scenes: track.scenes ?? prev.scenes,
            }
          : prev,
      );
      const zonasCount = track.beatgrid?.length ?? 1;
      onNotify(
        track.dynamic_bpm
          ? `Grade dinâmica salva (${zonasCount} zonas, início ${track.bpm.toFixed(2)} BPM)`
          : `Grade salva: ${track.bpm.toFixed(2)} BPM`,
      );
      loadLibrary(selectedNode, searchQuery);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao salvar grade", true);
    }
  };

  const handleSaveCue = async (payload: {
    id: number | null;
    beat_pos: number;
    time_ms: number;
    anchor_mode: AnchorMode;
    label: string;
    cue_type: string;
    enabled: boolean;
    actions: TimeCueActions;
  }) => {
    if (!activeTrack) return;
    const captured = beginHistoryCapture();
    try {
      const res =
        payload.id !== null
          ? await api.updateTimeCue(payload.id, payload)
          : await api.addTimeCue(activeTrack.id, payload);
      setActiveTrack((prev) => (prev ? { ...prev, timecues: res.timecues } : prev));
      setSelectedCueIds([res.timecue.id]);
      setSelectedSceneId(null);
      setSelectedSuggestionId(null);
      commitHistoryCapture(
        captured,
        payload.id !== null
          ? `Editar TimeCue Bar ${res.timecue.bar_label}`
          : `Criar TimeCue Bar ${res.timecue.bar_label}`,
        {
          timecues: res.timecues,
          afterSelection: {
            selectedCueIds: [res.timecue.id],
            selectedSceneId: null,
            selectedSuggestionId: null,
          },
        },
      );
      onNotify(payload.id ? "TimeCue atualizado" : "TimeCue criado");
      loadTree();
      loadLibrary(selectedNode, searchQuery);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao salvar TimeCue", true);
    }
  };

  const handleBatchSaveCues = async (cueIds: number[], patch: BatchCuePatch) => {
    if (!activeTrack || cueIds.length === 0) return;
    const captured = beginHistoryCapture();
    try {
      const res = await api.batchUpdateTimeCues(activeTrack.id, cueIds, patch);
      setActiveTrack((prev) => (prev ? { ...prev, timecues: res.timecues } : prev));
      commitHistoryCapture(captured, `Editar ${res.updated_count} TimeCues em lote`, {
        timecues: res.timecues,
      });
      onNotify(`${res.updated_count} TimeCues atualizados em lote`);
      loadTree();
      loadLibrary(selectedNode, searchQuery);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao atualizar TimeCues em lote", true);
    }
  };

  const handleCreateSceneAtCursor = async () => {
    if (!activeTrack) return;
    const captured = beginHistoryCapture();
    const effBpm = activeTrack.bpm > 0 ? activeTrack.bpm : 120;
    const totalDur = waveform?.duration_ms || activeTrack.duration_ms || 180000;
    const maxBeat = Math.max(
      cursorBeat + 4,
      timeMsToBeat(totalDur, effBpm, activeTrack.first_beat_ms || 0),
    );
    const startBeat = cursorBeat;
    const endBeat = Math.max(startBeat + 1, Math.min(maxBeat, startBeat + 16));
    try {
      const res = await api.addTrackScene(activeTrack.id, {
        start_beat: startBeat,
        end_beat: endBeat,
        label: "Fogueira",
        scene_mode: "stick_campfire_pulse",
        step_beats: 4.0,
        enabled: true,
      });
      setActiveTrack((prev) => (prev ? { ...prev, scenes: res.scenes } : prev));
      setSelectedCueIds([]);
      setSelectedSuggestionId(null);
      setSelectedSceneId(res.scene.id);
      commitHistoryCapture(
        captured,
        `Criar Cena (${res.scene.start_bar_label} - ${res.scene.end_bar_label})`,
        {
          scenes: res.scenes,
          afterSelection: {
            selectedCueIds: [],
            selectedSuggestionId: null,
            selectedSceneId: res.scene.id,
          },
        },
      );
      onNotify(
        `Cena criada (${res.scene.start_bar_label} - ${res.scene.end_bar_label}). Arraste as bordas na waveform.`,
      );
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao criar cena", true);
    }
  };

  const handleSaveScene = async (payload: {
    id: number;
    start_beat: number;
    end_beat: number;
    label: string;
    step_beats: number;
    exit_mode: "restore" | "hold_until_cue";
    enabled: boolean;
  }) => {
    const captured = beginHistoryCapture();
    try {
      const res = await api.updateTrackScene(payload.id, {
        start_beat: payload.start_beat,
        end_beat: payload.end_beat,
        label: payload.label,
        step_beats: payload.step_beats,
        exit_mode: payload.exit_mode,
        enabled: payload.enabled,
      });
      setSceneDragPreview(null);
      setActiveTrack((prev) => (prev ? { ...prev, scenes: res.scenes } : prev));
      setSelectedSceneId(res.scene.id);
      commitHistoryCapture(captured, "Editar Cena Fire", {
        scenes: res.scenes,
        afterSelection: { selectedSceneId: res.scene.id },
      });
      onNotify("Cena atualizada");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao atualizar cena", true);
    }
  };

  const handlePreviewCuePosition = useCallback(
    (cueId: number, beatPos: number, timeMs: number) => {
      setCueDragPreview({ kind: "single", id: cueId, beat_pos: beatPos, time_ms: timeMs });
    },
    [],
  );

  const handleCommitCuePosition = useCallback(
    async (cueId: number, beatPos: number, timeMs: number) => {
      const captured = beginHistoryCapture();
      setCueDragPreview({ kind: "single", id: cueId, beat_pos: beatPos, time_ms: timeMs });
      try {
        const res = await api.updateTimeCue(cueId, {
          beat_pos: beatPos,
          time_ms: timeMs,
        });
        setActiveTrack((prev) => (prev ? { ...prev, timecues: res.timecues } : prev));
        setCueDragPreview(null);
        setSelectedCueIds([res.timecue.id]);
        setSelectedSceneId(null);
        setSelectedSuggestionId(null);
        setCursorBeat(res.timecue.beat_pos);
        commitHistoryCapture(captured, `Mover TimeCue para Bar ${res.timecue.bar_label}`, {
          timecues: res.timecues,
          afterSelection: {
            selectedCueIds: [res.timecue.id],
            selectedSceneId: null,
            selectedSuggestionId: null,
          },
        });
        onNotify(`TimeCue movido para Bar ${res.timecue.bar_label}`);
      } catch (err) {
        setCueDragPreview(null);
        onNotify(err instanceof Error ? err.message : "Erro ao mover TimeCue", true);
      }
    },
    [beginHistoryCapture, commitHistoryCapture, onNotify],
  );

  const handlePreviewCuesShift = useCallback((cueIds: number[], beatDelta: number) => {
    if (cueIds.length === 0) {
      setCueDragPreview(null);
      return;
    }
    setCueDragPreview({ kind: "shift", ids: cueIds, beatDelta });
  }, []);

  const handleCommitCuesShift = useCallback(
    async (cueIds: number[], beatDelta: number) => {
      const curTrack = activeTrackRef.current;
      if (!curTrack || cueIds.length === 0 || Math.abs(beatDelta) < 1e-6) {
        setCueDragPreview(null);
        return;
      }
      const captured = beginHistoryCapture();
      setCueDragPreview({ kind: "shift", ids: cueIds, beatDelta });
      try {
        const res = await api.batchUpdateTimeCues(curTrack.id, cueIds, { beat_delta: beatDelta });
        setActiveTrack((prev) => (prev ? { ...prev, timecues: res.timecues } : prev));
        setCueDragPreview(null);
        setSelectedCueIds(cueIds);
        setSelectedSceneId(null);
        setSelectedSuggestionId(null);
        commitHistoryCapture(
          captured,
          `Mover ${res.updated_count} TimeCues (${beatDelta >= 0 ? "+" : ""}${beatDelta.toFixed(2)} beats)`,
          {
            timecues: res.timecues,
            afterSelection: {
              selectedCueIds: cueIds,
              selectedSceneId: null,
              selectedSuggestionId: null,
            },
          },
        );
        onNotify(
          `${res.updated_count} TimeCue(s) movidos (${beatDelta >= 0 ? "+" : ""}${beatDelta.toFixed(2)} beats)`,
        );
      } catch (err) {
        setCueDragPreview(null);
        onNotify(err instanceof Error ? err.message : "Erro ao mover TimeCues em lote", true);
      }
    },
    [beginHistoryCapture, commitHistoryCapture, onNotify],
  );

  const handlePreviewSceneRange = useCallback(
    (sceneId: number, startBeat: number, endBeat: number) => {
      setSceneDragPreview({ id: sceneId, start_beat: startBeat, end_beat: endBeat });
    },
    [],
  );

  const handleCommitSceneRange = useCallback(
    async (sceneId: number, startBeat: number, endBeat: number) => {
      const captured = beginHistoryCapture();
      setSceneDragPreview({ id: sceneId, start_beat: startBeat, end_beat: endBeat });
      try {
        const res = await api.updateTrackScene(sceneId, {
          start_beat: startBeat,
          end_beat: endBeat,
        });
        setActiveTrack((prev) => (prev ? { ...prev, scenes: res.scenes } : prev));
        setSceneDragPreview(null);
        setSelectedCueIds([]);
        setSelectedSuggestionId(null);
        setSelectedSceneId(res.scene.id);
        commitHistoryCapture(
          captured,
          `Redimensionar Cena (${res.scene.start_bar_label} - ${res.scene.end_bar_label})`,
          {
            scenes: res.scenes,
            afterSelection: {
              selectedCueIds: [],
              selectedSuggestionId: null,
              selectedSceneId: res.scene.id,
            },
          },
        );
        onNotify(`Intervalo da cena: ${res.scene.start_bar_label} - ${res.scene.end_bar_label}`);
      } catch (err) {
        setSceneDragPreview(null);
        onNotify(err instanceof Error ? err.message : "Erro ao redimensionar cena", true);
      }
    },
    [beginHistoryCapture, commitHistoryCapture, onNotify],
  );

  const handleToggleSceneEnabled = async (scene: TrackScene) => {
    const captured = beginHistoryCapture();
    try {
      const res = await api.updateTrackScene(scene.id, { enabled: !scene.enabled });
      setActiveTrack((prev) => (prev ? { ...prev, scenes: res.scenes } : prev));
      commitHistoryCapture(captured, scene.enabled ? "Desativar Cena Fire" : "Ativar Cena Fire", {
        scenes: res.scenes,
      });
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao alternar cena", true);
    }
  };

  const handleSaveSuggestion = async (payload: {
    id: number;
    beat_pos: number;
    time_ms: number;
    label: string;
    cue_type: string;
    actions: TimeCueActions;
  }) => {
    const captured = beginHistoryCapture();
    try {
      const res = await api.updateSuggestion(payload.id, {
        beat_pos: payload.beat_pos,
        time_ms: payload.time_ms,
        label: payload.label,
        cue_type: payload.cue_type,
        actions: payload.actions,
      });
      setActiveTrack((prev) => (prev ? { ...prev, suggestions: res.suggestions } : prev));
      setSelectedSuggestionId(res.suggestion.id);
      commitHistoryCapture(captured, "Editar sugestão DSP", {
        suggestions: res.suggestions,
        afterSelection: { selectedSuggestionId: res.suggestion.id },
      });
      onNotify("Sugestão atualizada (ainda pendente)");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao atualizar sugestão", true);
    }
  };

  const handleToggleCueEnabled = async (cue: TimeCue) => {
    const captured = beginHistoryCapture();
    try {
      const res = await api.updateTimeCue(cue.id, { enabled: !cue.enabled });
      setActiveTrack((prev) => (prev ? { ...prev, timecues: res.timecues } : prev));
      commitHistoryCapture(captured, cue.enabled ? "Desativar TimeCue" : "Ativar TimeCue", {
        timecues: res.timecues,
      });
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao alternar TimeCue", true);
    }
  };

  const handleSyncVirtualDJ = async () => {
    setBusySync(true);
    try {
      const res = await api.syncVirtualDJ();
      onNotify(
        `VirtualDJ sincronizado: ${res.vdj_tracks_parsed} faixas, ${res.playlists_count} playlists.`,
      );
      await loadTree();
      await loadLibrary(selectedNode, searchQuery);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao sincronizar VirtualDJ", true);
    } finally {
      setBusySync(false);
    }
  };

  const handleImportLegacy = async () => {
    setBusySync(true);
    try {
      const res = await api.importLegacyDb();
      onNotify(
        `Importação concluída: ${res.tracks_imported} faixas novas, ${res.timecues_imported} TimeCues migrados.`,
      );
      await loadTree();
      await loadLibrary(selectedNode, searchQuery);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao importar banco legado", true);
    } finally {
      setBusySync(false);
    }
  };

  const handleLocateMissing = async () => {
    setBusySync(true);
    try {
      const res = await api.locateMissingAudio();
      onNotify(`Localização concluída: ${res.resolved_count} de ${res.checked} áudios encontrados.`);
      await loadLibrary(selectedNode, searchQuery);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao localizar áudios", true);
    } finally {
      setBusySync(false);
    }
  };

  const handleAnalyzeTrack = async (force = false) => {
    if (!activeTrack) return;
    setBusyAnalysis(true);
    try {
      const res = await api.analyzeTrackStructure(activeTrack.id, {
        force,
        generate_suggestions: true,
      });
      const hist = historyByTrackRef.current.get(activeTrack.id);
      if (hist) {
        hist.future = [];
      }
      setSelectedSuggestionId(null);
      setActiveTrack((prev) =>
        prev
          ? {
              ...prev,
              structure: res.structure,
              suggestions: res.suggestions,
            }
          : prev,
      );
      onNotify(
        `Análise DSP: ${res.structure.segments.length} seções e ${res.suggestions.length} sugestões geradas${res.from_cache ? " (cache)" : ""}.`,
      );
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro na análise DSP da faixa", true);
    } finally {
      setBusyAnalysis(false);
    }
  };

  const handleSelectSuggestion = (sug: CueSuggestion) => {
    setSelectedCueIds([]);
    setSelectedSceneId(null);
    setSelectedSuggestionId(sug.id);
    const effBpm = activeTrack && activeTrack.bpm > 0 ? activeTrack.bpm : 120;
    const ms = beatToTimeMs(sug.beat_pos, effBpm, activeTrack?.first_beat_ms || 0, activeTrack?.beatgrid);
    focusTimelineAt(ms, sug.beat_pos);
  };

  const handleAcceptSuggestion = async (
    sug: CueSuggestion,
    overrides?: {
      beat_pos: number;
      time_ms: number;
      label: string;
      cue_type: string;
      actions: TimeCueActions;
    },
  ) => {
    const captured = beginHistoryCapture();
    try {
      const res = await api.sendSuggestionFeedback(sug.id, {
        decision: overrides ? "edited" : "accepted",
        beat_pos: overrides?.beat_pos,
        time_ms: overrides?.time_ms,
        label: overrides?.label,
        cue_type: overrides?.cue_type,
        actions: overrides?.actions,
      });
      if (selectedSuggestionId === sug.id) {
        setSelectedSuggestionId(null);
      }
      setActiveTrack((prev) =>
        prev ? { ...prev, timecues: res.timecues, suggestions: res.suggestions } : prev,
      );
      commitHistoryCapture(captured, "Aceitar sugestão DSP", {
        timecues: res.timecues,
        suggestions: res.suggestions,
        resolvedSuggestions: [
          {
            id: sug.id,
            status: res.status ?? (overrides ? "edited" : "accepted"),
            accepted_beat_pos: res.beat_pos ?? overrides?.beat_pos ?? sug.beat_pos,
            accepted_actions: cloneCueActions(res.actions ?? overrides?.actions ?? sug.actions),
          },
        ],
        afterSelection: {
          selectedSuggestionId:
            captured?.beforeSelection.selectedSuggestionId === sug.id ? null : undefined,
        },
      });
      onNotify("Sugestão convertida em TimeCue");
      loadTree();
      loadLibrary(selectedNode, searchQuery);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao aceitar sugestão", true);
    }
  };

  const handleRejectSuggestion = async (sug: CueSuggestion) => {
    const captured = beginHistoryCapture();
    try {
      const res = await api.sendSuggestionFeedback(sug.id, { decision: "rejected" });
      if (selectedSuggestionId === sug.id) {
        setSelectedSuggestionId(null);
      }
      setActiveTrack((prev) =>
        prev ? { ...prev, timecues: res.timecues, suggestions: res.suggestions } : prev,
      );
      commitHistoryCapture(captured, "Rejeitar sugestão DSP", {
        timecues: res.timecues,
        suggestions: res.suggestions,
        resolvedSuggestions: [{ id: sug.id, status: "rejected" }],
        afterSelection: {
          selectedSuggestionId:
            captured?.beforeSelection.selectedSuggestionId === sug.id ? null : undefined,
        },
      });
      onNotify("Sugestão rejeitada");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Erro ao rejeitar sugestão", true);
    }
  };

  const displayedTimecues = useMemo(() => {
    const baseCues = activeTrack?.timecues ?? [];
    if (!cueDragPreview) return baseCues;
    if (cueDragPreview.kind === "single") {
      return baseCues.map((cue) => {
        if (cue.id !== cueDragPreview.id) return cue;
        return {
          ...cue,
          beat_pos: cueDragPreview.beat_pos,
          time_ms: cueDragPreview.time_ms,
          bar_label: formatBeatToBars(cueDragPreview.beat_pos),
          timecode: formatMsToTimecode(cueDragPreview.time_ms),
        };
      });
    }
    const idSet = new Set(cueDragPreview.ids);
    const effBpm = activeTrack && activeTrack.bpm > 0 ? activeTrack.bpm : 120;
    const fbMs = activeTrack?.first_beat_ms || 0;
    const grid = activeTrack?.beatgrid;
    return baseCues.map((cue) => {
      if (!idSet.has(cue.id)) return cue;
      const rawBeat = cue.beat_pos + cueDragPreview.beatDelta;
      const nextBeat = Math.abs(rawBeat) < 1e-6 ? 0 : rawBeat;
      const nextMs = Math.max(0, beatToTimeMs(nextBeat, effBpm, fbMs, grid));
      return {
        ...cue,
        beat_pos: nextBeat,
        time_ms: nextMs,
        bar_label: formatBeatToBars(nextBeat),
        timecode: formatMsToTimecode(nextMs),
      };
    });
  }, [activeTrack, cueDragPreview]);

  const displayedScenes = useMemo(() => {
    const baseScenes = activeTrack?.scenes ?? [];
    if (!sceneDragPreview || !activeTrack) return baseScenes;
    const effBpm = activeTrack.bpm > 0 ? activeTrack.bpm : 120;
    const firstBeatMs = activeTrack.first_beat_ms || 0;
    return baseScenes.map((scene) => {
      if (scene.id !== sceneDragPreview.id) return scene;
      const sb = sceneDragPreview.start_beat;
      const eb = sceneDragPreview.end_beat;
      return {
        ...scene,
        start_beat: sb,
        end_beat: eb,
        start_ms: Math.max(0, Math.round(beatToTimeMs(sb, effBpm, firstBeatMs, activeTrack.beatgrid))),
        end_ms: Math.max(0, Math.round(beatToTimeMs(eb, effBpm, firstBeatMs, activeTrack.beatgrid))),
        start_bar_label: formatBeatToBars(sb),
        end_bar_label: formatBeatToBars(eb),
      };
    });
  }, [activeTrack, sceneDragPreview]);

  const selectedCue = displayedTimecues.find((c) => c.id === selectedCueId) ?? null;
  const selectedCues = useMemo(() => {
    if (selectedCueIds.length === 0) return [];
    const idSet = new Set(selectedCueIds);
    return displayedTimecues.filter((c) => idSet.has(c.id));
  }, [displayedTimecues, selectedCueIds]);
  const selectedScene = displayedScenes.find((s) => s.id === selectedSceneId) ?? null;
  const selectedSuggestion =
    activeTrack?.suggestions.find((s) => s.id === selectedSuggestionId) ?? null;

  const handleSelectCueFromTimeline = useCallback(
    (cue: TimeCue, multi = false, panToCue = false) => {
      setSelectedSuggestionId(null);
      setSelectedSceneId(null);
      if (multi) {
        setSelectedCueIds((prev) => {
          const exists = prev.includes(cue.id);
          return exists ? prev.filter((id) => id !== cue.id) : [...prev, cue.id];
        });
        setCursorBeat(cue.beat_pos);
        if (activeTrack && activeTrack.id === vdjTrackId && vdjPlaying && !isPlaying) {
          manualCursorOnVdjRef.current = true;
        }
        return;
      }
      setSelectedCueIds([cue.id]);
      if (panToCue) {
        if (activeTrack && activeTrack.id === vdjTrackId && vdjPlaying && !isPlaying) {
          setCursorBeat(cue.beat_pos);
          manualCursorOnVdjRef.current = true;
        } else {
          focusTimelineAt(cue.time_ms, cue.beat_pos);
        }
        return;
      }
      setCursorBeat(cue.beat_pos);
      if (activeTrack && activeTrack.id === vdjTrackId && vdjPlaying && !isPlaying) {
        manualCursorOnVdjRef.current = true;
      } else {
        setPlayheadMs(cue.time_ms);
        if (audioRef.current && activeTrack?.file_exists) {
          audioRef.current.currentTime = cue.time_ms / 1000;
        }
      }
    },
    [activeTrack, vdjTrackId, vdjPlaying, isPlaying, focusTimelineAt],
  );

  const handleSelectCueIdsFromTimeline = useCallback((cueIds: number[]) => {
    setSelectedSuggestionId(null);
    setSelectedSceneId(null);
    setSelectedCueIds(cueIds);
  }, []);

  return (
    <main className={`prep-layout ${isVisible ? "" : "workspace-hidden"}`} aria-label="Modo Studio">
      <audio
        ref={audioRef}
        onEnded={() => {
          const endedMs = audioRef.current ? audioRef.current.currentTime * 1000 : playheadMs;
          setIsPlaying(false);
          setPlayheadMs(endedMs);
          if (activeTrack) {
            const effBpm = activeTrack.bpm > 0 ? activeTrack.bpm : 120;
            const firstBeatMs = activeTrack.first_beat_ms || 0;
            setCursorBeat(snapBeat(timeMsToBeat(endedMs, effBpm, firstBeatMs), snapStep));
          }
          if (activeTrack && !liveArmed) {
            onSendWsCommand({
              action: "preview_sync",
              track_id: activeTrack.id,
              position_ms: Math.round(endedMs),
              is_playing: false,
            });
          }
        }}
        onPause={() =>
          activeTrack &&
          !liveArmed &&
          onSendWsCommand({
            action: "preview_sync",
            track_id: activeTrack.id,
            position_ms: Math.round(playheadMs),
            is_playing: false,
          })
        }
        preload="metadata"
      />

      {/* Topo: Track Preview (Esquerda/Centro) + Lista de TimeCues (Direita) */}
      <div className="prep-top-row">
        <TrackPreview
          track={activeTrack}
          isVdjActiveTrack={Boolean(activeTrack && activeTrack.id === vdjTrackId)}
          vdjTrackId={vdjTrackId}
          vdjTrackName={vdjTrackName}
          vdjPlaying={vdjPlaying}
          vdjMasterDeck={vdjMasterDeck}
          onOpenVdjTrack={handleSelectTrack}
          waveform={waveform}
          waveformLoading={waveformLoading}
          colorMode={colorMode}
          showStructureStrip={showStructureStrip}
          structureSegments={activeTrack?.structure?.segments ?? []}
          automationLanes={displayedAutomation}
          activeAutoLane={activeAutoLane}
          automationMode={automationMode}
          selectedAutoPointIdx={selectedAutoPointIdx}
          onToggleAutomationMode={handleToggleAutomationMode}
          onChangeAutoLane={handleChangeAutoLane}
          onClearAutomation={(lane) => void handleClearAutomation(lane)}
          onSelectAutoPoint={setSelectedAutoPointIdx}
          onPreviewAutomationPoints={handlePreviewAutomationPoints}
          onCommitAutomationPoints={(pts) => {
            void handleCommitAutomationPoints(pts);
          }}
          busyAnalysis={busyAnalysis}
          onToggleColorMode={onToggleColorMode}
          onToggleStructureStrip={onToggleStructureStrip}
          onRescanWaveform={() => void handleRescanWaveform()}
          onAnalyzeTrack={handleAnalyzeTrack}
          isPlaying={isPlaying}
          playheadMs={playheadMs}
          cursorBeat={cursorBeat}
          zoomFactor={zoomFactor}
          viewStartMs={viewStartMs}
          snapStep={snapStep}
          selectedCueId={selectedCueId}
          selectedCueIds={selectedCueIds}
          selectedSceneId={selectedSceneId}
          selectedSuggestionId={selectedSuggestionId}
          timecues={displayedTimecues}
          scenes={displayedScenes}
          suggestions={activeTrack?.suggestions ?? []}
          onTogglePlay={handleTogglePlay}
          onStop={stopAudio}
          onEjectOrLoadVdj={handleEjectOrLoadVdj}
          onNudgeBeat={handleNudgeBeat}
          onClickWaveformMs={handleClickWaveformMs}
          onPanOverviewStartMs={handlePanOverviewStartMs}
          onOverviewDragChange={handleOverviewDragChange}
          followPlayhead={followPlayhead}
          onToggleFollowPlayhead={handleToggleFollowPlayhead}
          onSelectCue={(cue, multi) => handleSelectCueFromTimeline(cue, Boolean(multi), false)}
          onSelectCues={handleSelectCueIdsFromTimeline}
          onPreviewCuePosition={handlePreviewCuePosition}
          onCommitCuePosition={(cueId, beatPos, timeMs) => {
            void handleCommitCuePosition(cueId, beatPos, timeMs);
          }}
          onPreviewCuesShift={handlePreviewCuesShift}
          onCommitCuesShift={(cueIds, beatDelta) => {
            void handleCommitCuesShift(cueIds, beatDelta);
          }}
          onSelectScene={(scene) => {
            setSelectedSuggestionId(null);
            setSelectedCueIds([]);
            setSelectedSceneId(scene.id);
            setCursorBeat(scene.start_beat);
            if (!(activeTrack && activeTrack.id === vdjTrackId && vdjPlaying && !isPlaying)) {
              setPlayheadMs(scene.start_ms);
              if (audioRef.current && activeTrack?.file_exists) {
                audioRef.current.currentTime = scene.start_ms / 1000;
              }
            }
          }}
          onPreviewSceneRange={handlePreviewSceneRange}
          onCommitSceneRange={(sceneId, startBeat, endBeat) => {
            void handleCommitSceneRange(sceneId, startBeat, endBeat);
          }}
          onSelectSuggestion={handleSelectSuggestion}
          onWheelZoom={handleWheelZoom}
          onResetZoom={() => {
            setZoomFactor(1.0);
            setViewStartMs(0);
          }}
          onChangeSnapStep={setSnapStep}
          onSaveGrid={handleSaveGrid}
          onCreateCueAtCursor={() => {
            setSelectedCueIds([]);
            setSelectedSceneId(null);
            setSelectedSuggestionId(null);
          }}
          onCreateSceneAtCursor={() => {
            void handleCreateSceneAtCursor();
          }}
        />

        <TimeCueListPanel
          timecues={displayedTimecues}
          scenes={displayedScenes}
          selectedCueId={selectedCueId}
          selectedCueIds={selectedCueIds}
          selectedSceneId={selectedSceneId}
          copiedItemLabel={
            copiedItem
              ? copiedItem.kind === "scene"
                ? `Cena (${copiedItem.sourceRangeLabel})`
                : copiedItem.items.length === 1
                  ? `TimeCue Bar ${copiedItem.sourceRangeLabel}`
                  : `${copiedItem.items.length} TimeCues (${copiedItem.sourceRangeLabel})`
              : null
          }
          onSelectCue={(cue, multi) => handleSelectCueFromTimeline(cue, Boolean(multi), true)}
          onSelectScene={(scene) => {
            setSelectedSuggestionId(null);
            setSelectedCueIds([]);
            setSelectedSceneId(scene.id);
            if (activeTrack && activeTrack.id === vdjTrackId && vdjPlaying && !isPlaying) {
              setCursorBeat(scene.start_beat);
            } else {
              focusTimelineAt(scene.start_ms, scene.start_beat);
            }
          }}
          onToggleEnabled={handleToggleCueEnabled}
          onToggleSceneEnabled={(scene) => {
            void handleToggleSceneEnabled(scene);
          }}
          onDeleteCue={(cueId) => requestDeleteCues([cueId])}
          onDeleteScene={(sceneId) => {
            void handleDeleteScene(sceneId);
          }}
          onCopySelectedItem={handleCopySelectedItem}
          onPasteCopiedItem={() => void handlePasteCopiedItem()}
        />
      </div>

      {/* Centro: Navegar Pastas (Esquerda) + Biblioteca (Direita) */}
      <div className="prep-mid-row">
        <FolderTreePanel
          tree={tree}
          selectedNodeId={selectedNode.id}
          onSelectNode={setSelectedNode}
        />

        <LibraryTable
          tracks={tracks}
          activeTrackId={activeTrack?.id ?? null}
          vdjTrackId={vdjTrackId}
          vdjPlaying={vdjPlaying}
          searchQuery={searchQuery}
          colorMode={colorMode}
          busySync={busySync}
          activeFolderLabel={selectedNode.label}
          onSearchChange={setSearchQuery}
          onSelectTrack={handleSelectTrack}
          onSyncVirtualDJ={handleSyncVirtualDJ}
          onLocateMissing={handleLocateMissing}
          onImportLegacy={handleImportLegacy}
        />
      </div>

      {/* Base: Rack Inferior estilo Ableton Live 12 */}
      <TimeCueRack
        track={activeTrack}
        selectedCue={selectedCue}
        selectedCues={selectedCues}
        selectedScene={selectedScene}
        selectedSuggestion={selectedSuggestion}
        structure={activeTrack?.structure ?? null}
        cursorBeat={cursorBeat}
        liveArmed={liveArmed}
        customColors={customColors}
        suggestions={activeTrack?.suggestions ?? []}
        busyAnalysis={busyAnalysis}
        onAddCustomColor={(rgb) => {
          const hex = rgb.map((n) => n.toString(16).padStart(2, "0")).join("").toUpperCase();
          const already = customColors.some(
            (c) => c[0] === rgb[0] && c[1] === rgb[1] && c[2] === rgb[2],
          );
          if (already) {
            onNotify(`Cor #${hex} já está na paleta do Studio`);
            return;
          }
          const next = [...customColors, rgb].slice(-16);
          onUpdateCustomColors(next);
          onNotify(`Cor #${hex} adicionada à paleta do Studio`);
        }}
        onRemoveCustomColor={(rgb) => {
          const next = customColors.filter(
            (c) => !(c[0] === rgb[0] && c[1] === rgb[1] && c[2] === rgb[2]),
          );
          onUpdateCustomColors(next);
          onNotify("Cor personalizada removida da paleta");
        }}
        onSaveCue={handleSaveCue}
        onBatchSaveCues={(cueIds, patch) => {
          void handleBatchSaveCues(cueIds, patch);
        }}
        onSaveScene={(payload) => {
          void handleSaveScene(payload);
        }}
        onSaveSuggestion={handleSaveSuggestion}
        onDeleteCue={(cueId) => requestDeleteCues([cueId])}
        onDeleteCues={(cueIds) => requestDeleteCues(cueIds)}
        onDeleteScene={(sceneId) => {
          void handleDeleteScene(sceneId);
        }}
        onNudgeCursor={handleNudgeBeat}
        onTestCueLights={(actions) =>
          onSendWsCommand({ action: "apply_timecue_actions", actions })
        }
        onTestScenePulse={() =>
          onSendWsCommand({ action: "trigger_scene_pulse", effect: "CAMPFIRE" })
        }
        onAnalyzeTrack={handleAnalyzeTrack}
        onSelectSuggestion={handleSelectSuggestion}
        onAcceptSuggestion={handleAcceptSuggestion}
        onRejectSuggestion={handleRejectSuggestion}
      />

      {pendingDeleteCues.length > 0 && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="delete-cue-modal-title"
          onClick={() => setPendingDeleteCues([])}
        >
          <div className="modal-card" style={{ width: 390 }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <div style={{ display: "inline-flex", alignItems: "center", gap: 8, fontWeight: 700 }}>
                <Trash2 size={14} strokeWidth={2} color="var(--status-err)" />
                <span id="delete-cue-modal-title">
                  {pendingDeleteCues.length > 1
                    ? `Excluir ${pendingDeleteCues.length} TimeCues`
                    : "Excluir TimeCue"}
                </span>
              </div>
              <button
                type="button"
                className="btn-ghost btn-icon-sm"
                aria-label="Cancelar exclusão"
                onClick={() => setPendingDeleteCues([])}
              >
                <X size={14} strokeWidth={2} />
              </button>
            </div>

            <div className="modal-body" style={{ alignItems: "stretch" }}>
              <div style={{ fontSize: 13, color: "var(--text-primary)", lineHeight: 1.45 }}>
                {pendingDeleteCues.length > 1 ? (
                  <>
                    Deseja realmente deletar os{" "}
                    <strong>{pendingDeleteCues.length} TimeCues selecionados</strong>?
                  </>
                ) : (
                  <>
                    Deseja realmente deletar o TimeCue{" "}
                    <strong>
                      {pendingDeleteCues[0].label ||
                        pendingDeleteCues[0].cue_type ||
                        `Bar ${pendingDeleteCues[0].bar_label}`}
                    </strong>{" "}
                    <span className="mono" style={{ color: "var(--text-muted)" }}>
                      (Bar {pendingDeleteCues[0].bar_label})
                    </span>
                    ?
                  </>
                )}
              </div>

              <label className="confirm-check-row">
                <input
                  type="checkbox"
                  checked={dontShowDeleteAgain}
                  onChange={(e) => setDontShowDeleteAgain(e.target.checked)}
                />
                <span>Não mostrar esta confirmação novamente</span>
              </label>

              <div className="modal-actions-row">
                <button type="button" onClick={() => setPendingDeleteCues([])}>
                  Cancelar
                </button>
                <button type="button" className="btn-danger" autoFocus onClick={handleConfirmDeleteCues}>
                  {pendingDeleteCues.length > 1
                    ? `Excluir ${pendingDeleteCues.length} TimeCues`
                    : "Excluir TimeCue"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </main>
  );
}
