import { useCallback, useEffect, useState } from "react";
import { api } from "./api/client";
import { LiveConsole } from "./components/live/LiveConsole";
import { MobileRemoteModal } from "./components/live/MobileRemoteModal";
import { PrepWorkspace } from "./components/prep/PrepWorkspace";
import { TopBar } from "./components/topbar/TopBar";
import { useLiveSocket } from "./hooks/useLiveSocket";
import type { AppViewMode, WaveformColorMode } from "./types/faria";

export function App() {
  const { liveState, connected, sendCommand } = useLiveSocket();
  const [viewMode, setViewMode] = useState<AppViewMode>("studio");
  const [colorMode, setColorMode] = useState<WaveformColorMode>("rgb");
  const [showStructureStrip, setShowStructureStrip] = useState<boolean>(true);
  const [confirmDeleteCue, setConfirmDeleteCue] = useState<boolean>(true);
  const [customColors, setCustomColors] = useState<[number, number, number][]>([]);
  const [mobileModalOpen, setMobileModalOpen] = useState(false);
  const [toast, setToast] = useState<{ text: string; isError: boolean } | null>(null);

  const notify = useCallback((text: string, isError = false) => {
    setToast({ text, isError });
  }, []);

  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), 3200);
    return () => window.clearTimeout(t);
  }, [toast]);

  // Sincroniza preferências salvas no banco (cor da waveform, faixa de estrutura, confirmação e #900CE5)
  useEffect(() => {
    const mode = liveState?.settings?.waveform_color_mode;
    if (mode === "rgb" || mode === "mono") {
      setColorMode(mode);
    }
    if (typeof liveState?.settings?.show_structure_strip === "boolean") {
      setShowStructureStrip(liveState.settings.show_structure_strip);
    }
    if (typeof liveState?.settings?.confirm_timecue_delete === "boolean") {
      setConfirmDeleteCue(liveState.settings.confirm_timecue_delete);
    }
    if (Array.isArray(liveState?.settings?.studio_custom_colors)) {
      const valid = liveState.settings.studio_custom_colors.filter(
        (c): c is [number, number, number] => Array.isArray(c) && c.length === 3,
      );
      setCustomColors(valid);
    }
    const accent = liveState?.settings?.accent_color;
    if (accent && /^#[0-9a-fA-F]{6}$/.test(accent)) {
      document.documentElement.style.setProperty("--accent", accent);
    }
  }, [
    liveState?.settings?.waveform_color_mode,
    liveState?.settings?.show_structure_strip,
    liveState?.settings?.confirm_timecue_delete,
    liveState?.settings?.studio_custom_colors,
    liveState?.settings?.accent_color,
  ]);

  const handleChangeViewMode = useCallback(
    (nextMode: AppViewMode) => {
      setViewMode(nextMode);
      if (nextMode === "live" && liveState?.engine && !liveState.engine.live_armed) {
        sendCommand({ action: "set_live_armed", value: true });
      }
    },
    [liveState?.engine, sendCommand],
  );

  // Atalho Tab estilo Ableton Live 12 para alternar Studio / Live
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Tab") {
        const tag = (e.target as HTMLElement | null)?.tagName;
        if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;
        e.preventDefault();
        handleChangeViewMode(viewMode === "studio" ? "live" : "studio");
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [viewMode, handleChangeViewMode]);

  const handleToggleColorMode = async (mode: WaveformColorMode) => {
    setColorMode(mode);
    try {
      await api.updateSettings({ waveform_color_mode: mode });
    } catch {
      // Mantém estado local mesmo se a persistência falhar
    }
  };

  const handleToggleStructureStrip = async (show: boolean) => {
    setShowStructureStrip(show);
    try {
      await api.updateSettings({ show_structure_strip: show });
    } catch {
      // Mantém estado local mesmo se a persistência falhar
    }
  };

  const handleSetConfirmDeleteCue = async (confirm: boolean) => {
    setConfirmDeleteCue(confirm);
    try {
      await api.updateSettings({ confirm_timecue_delete: confirm });
    } catch {
      // Mantém preferência em memória mesmo se a persistência falhar
    }
  };

  const handleUpdateCustomColors = useCallback(async (nextColors: [number, number, number][]) => {
    setCustomColors(nextColors);
    try {
      await api.updateSettings({ studio_custom_colors: nextColors });
    } catch {
      // Mantém em memória mesmo se a persistência falhar
    }
  }, []);

  return (
    <div className="app-shell">
      <TopBar
        viewMode={viewMode}
        onChangeView={handleChangeViewMode}
        liveState={liveState}
        wsConnected={connected}
        onToggleLiveArm={(armed) => sendCommand({ action: "set_live_armed", value: armed })}
        onOpenMobileModal={() => setMobileModalOpen(true)}
      />

      <PrepWorkspace
        isVisible={viewMode === "studio"}
        colorMode={colorMode}
        showStructureStrip={showStructureStrip}
        confirmDeleteCue={confirmDeleteCue}
        customColors={customColors}
        liveArmed={liveState?.engine.live_armed ?? true}
        vdjTrackId={liveState?.engine.current_track_id ?? -1}
        vdjTrackName={liveState?.playback.track ?? ""}
        vdjPlaying={Boolean(liveState?.playback.is_playing)}
        vdjLive={Boolean(liveState?.playback.vdj_live)}
        vdjPositionMs={liveState?.playback.position_ms ?? 0}
        vdjPitch={liveState?.playback.pitch ?? 0}
        vdjLengthMs={liveState?.playback.length_ms ?? 0}
        vdjMasterDeck={liveState?.playback.master_deck ?? 1}
        onToggleColorMode={handleToggleColorMode}
        onToggleStructureStrip={handleToggleStructureStrip}
        onSetConfirmDeleteCue={handleSetConfirmDeleteCue}
        onUpdateCustomColors={handleUpdateCustomColors}
        onSendWsCommand={sendCommand}
        onNotify={notify}
      />

      <LiveConsole
        isVisible={viewMode === "live"}
        liveState={liveState}
        onSend={sendCommand}
        onOpenMobileModal={() => setMobileModalOpen(true)}
      />

      <MobileRemoteModal open={mobileModalOpen} onClose={() => setMobileModalOpen(false)} />

      {toast && <div className={`toast-bar ${toast.isError ? "error" : ""}`}>{toast.text}</div>}
    </div>
  );
}
