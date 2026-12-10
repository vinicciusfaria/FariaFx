import {
  AlignJustify,
  Columns3,
  Radio,
  Shield,
  ShieldOff,
  Smartphone,
} from "lucide-react";
import type { AppViewMode, LiveFullState } from "../../types/faria";

interface TopBarProps {
  viewMode: AppViewMode;
  onChangeView: (mode: AppViewMode) => void;
  liveState: LiveFullState | null;
  wsConnected: boolean;
  onToggleLiveArm: (armed: boolean) => void;
  onOpenMobileModal: () => void;
}

export function TopBar({
  viewMode,
  onChangeView,
  liveState,
  wsConnected,
  onToggleLiveArm,
  onOpenMobileModal,
}: TopBarProps) {
  const diag = liveState?.diagnostics;
  const pb = liveState?.playback;
  const liveArmed = liveState?.engine.live_armed ?? true;
  const remoteCount = liveState?.remote_clients_count ?? 0;

  return (
    <header className="topbar">
      {/* Esquerda: Marca e Indicadores Discretos de Hardware/Sistema */}
      <div className="topbar-group">
        <div className="brand-mark">
          <span className="brand-dot" />
          <span>FARIAFX</span>
        </div>

        <div className="status-chip" title={wsConnected ? "Backend conectado" : "Reconectando..."}>
          <span className={`status-dot ${wsConnected ? "connected" : "error"}`} />
          <span>Core</span>
        </div>

        <div className="status-chip" title={diag?.sticks?.detail ?? "JBL Stick"}>
          <span className={`status-dot ${diag?.sticks?.status ?? "disconnected"}`} />
          <span>
            Sticks{" "}
            {liveState
              ? `${liveState.controller.hardware_summary.sticks_connected}/${Math.max(
                  2,
                  liveState.controller.hardware_summary.sticks_total,
                )}`
              : "0/2"}
          </span>
        </div>

        <div className="status-chip" title={diag?.beam?.detail ?? "JBL Beam"}>
          <span className={`status-dot ${diag?.beam?.status ?? "disconnected"}`} />
          <span>Beam</span>
        </div>

        <div className="status-chip" title={diag?.vdj_udp?.detail ?? "VirtualDJ UDP :9666"}>
          <span className={`status-dot ${diag?.vdj_udp?.status ?? "waiting"}`} />
          <span>VirtualDJ</span>
        </div>
      </div>

      {/* Centro: Telemetria Ao Vivo do Master Deck */}
      <div className="live-telemetry-bar">
        <div className="telemetry-metric">
          <Radio size={12} strokeWidth={1.8} color={pb?.vdj_live ? "var(--status-ok)" : "var(--text-muted)"} />
          <span className="telemetry-label">Deck</span>
          <span className="telemetry-val mono">{pb?.master_deck ?? 1}</span>
        </div>
        <div className="telemetry-metric">
          <span className="telemetry-label">BPM</span>
          <span className="telemetry-val mono">{pb && pb.bpm > 0 ? pb.bpm.toFixed(2) : "---.--"}</span>
        </div>
        <div className="telemetry-metric">
          <span className="telemetry-label">Bar</span>
          <span className="telemetry-val mono">{pb?.bar_label ?? "1.1"}</span>
        </div>
        {pb?.bass_cut && (
          <span
            className="mono"
            style={{
              fontSize: 10,
              padding: "1px 5px",
              borderRadius: 2,
              background: "var(--accent-soft)",
              border: "1px solid var(--accent-border)",
              color: "var(--text-primary)",
            }}
          >
            BASS CUT
          </span>
        )}
      </div>

      {/* Direita: LIVE ARM, Mobile Remote e Alternador Estilo Ableton (Tab) */}
      <div className="topbar-group">
        <button
          type="button"
          className={`live-arm-btn ${liveArmed ? "armed" : ""}`}
          onClick={() => onToggleLiveArm(!liveArmed)}
          title={
            liveArmed
              ? "Palco protegido: luzes obedecem apenas ao DJ software e ao Modo Live"
              : "Modo Preparação livre: Play da pré-escuta aciona as luzes físicas para teste"
          }
        >
          {liveArmed ? <Shield size={13} strokeWidth={1.8} /> : <ShieldOff size={13} strokeWidth={1.8} />}
          <span>{liveArmed ? "LIVE ARM" : "PREP TEST"}</span>
        </button>

        <button
          type="button"
          onClick={onOpenMobileModal}
          title="Conectar celular Android via QR Code e PIN"
        >
          <Smartphone size={13} strokeWidth={1.75} />
          <span>Celular{remoteCount > 0 ? ` (${remoteCount})` : ""}</span>
        </button>

        <div className="view-switcher" title="Alternar modo Preparação / Live (Tecla Tab)">
          <button
            type="button"
            className={`view-switch-btn ${viewMode === "prep" ? "active" : ""}`}
            onClick={() => onChangeView("prep")}
          >
            <AlignJustify size={13} strokeWidth={1.8} />
            <span>Preparação</span>
          </button>
          <button
            type="button"
            className={`view-switch-btn ${viewMode === "live" ? "active" : ""}`}
            onClick={() => onChangeView("live")}
          >
            <Columns3 size={13} strokeWidth={1.8} />
            <span>Live</span>
          </button>
        </div>
      </div>
    </header>
  );
}
