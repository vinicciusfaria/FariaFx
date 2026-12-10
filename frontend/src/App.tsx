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
  const [viewMode, setViewMode] = useState<AppViewMode>("prep");
  const [colorMode, setColorMode] = useState<WaveformColorMode>("rgb");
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

  // Sincroniza preferências salvas no banco (cor da waveform e destaque #900CE5)
  useEffect(() => {
    const mode = liveState?.settings?.waveform_color_mode;
    if (mode === "rgb" || mode === "mono") {
      setColorMode(mode);
    }
    const accent = liveState?.settings?.accent_color;
    if (accent && /^#[0-9a-fA-F]{6}$/.test(accent)) {
      document.documentElement.style.setProperty("--accent", accent);
    }
  }, [liveState?.settings?.waveform_color_mode, liveState?.settings?.accent_color]);

  // Atalho Tab estilo Ableton Live 12 para alternar Preparação / Live
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Tab") {
        const tag = (e.target as HTMLElement | null)?.tagName;
        if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;
        e.preventDefault();
        setViewMode((prev) => (prev === "prep" ? "live" : "prep"));
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const handleToggleColorMode = async (mode: WaveformColorMode) => {
    setColorMode(mode);
    try {
      await api.updateSettings({ waveform_color_mode: mode });
    } catch {
      // Mantém estado local mesmo se a persistência falhar
    }
  };

  return (
    <div className="app-shell">
      <TopBar
        viewMode={viewMode}
        onChangeView={setViewMode}
        liveState={liveState}
        wsConnected={connected}
        onToggleLiveArm={(armed) => sendCommand({ action: "set_live_armed", value: armed })}
        onOpenMobileModal={() => setMobileModalOpen(true)}
      />

      {viewMode === "prep" ? (
        <PrepWorkspace
          colorMode={colorMode}
          liveArmed={liveState?.engine.live_armed ?? true}
          onToggleColorMode={handleToggleColorMode}
          onSendWsCommand={sendCommand}
          onNotify={notify}
        />
      ) : (
        <LiveConsole
          liveState={liveState}
          onSend={sendCommand}
          onOpenMobileModal={() => setMobileModalOpen(true)}
        />
      )}

      <MobileRemoteModal open={mobileModalOpen} onClose={() => setMobileModalOpen(false)} />

      {toast && <div className={`toast-bar ${toast.isError ? "error" : ""}`}>{toast.text}</div>}
    </div>
  );
}
