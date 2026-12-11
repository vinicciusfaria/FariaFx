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

  const sticksText = liveState
    ? `${liveState.controller.hardware_summary.sticks_connected}/${Math.max(
        2,
        liveState.controller.hardware_summary.sticks_total,
      )}`
    : "0/2";

  return (
    <header className={`topbar ${liveArmed ? "live-armed-bar" : "prep-test-bar"}`}>
      {/* Esquerda: Marca e Tally de Hardware unificado */}
      <div className="topbar-left">
        <div className="brand-mark">
          <span className="brand-emblem" aria-hidden="true">
            <svg width="13" height="13" viewBox="0 0 14 14" fill="none">
              <rect x="2" y="2.5" width="2.4" height="9" rx="1" fill="#ffffff" />
              <rect x="5.8" y="4.5" width="2.4" height="7" rx="1" fill="#eedbff" />
              <rect x="9.6" y="1.5" width="2.4" height="10" rx="1" fill="#ffffff" />
            </svg>
          </span>
          <span>FARIAFX</span>
        </div>

        <div className="hw-status-strip" role="status" aria-label="Status do sistema e hardware">
          <div
            className="status-chip status-chip-core"
            title={wsConnected ? "Servidor local conectado" : "Reconectando ao backend..."}
          >
            <span className={`status-dot ${wsConnected ? "connected" : "error"}`} />
            <span>Core</span>
          </div>

          <div className="status-chip" title={diag?.sticks?.detail ?? "JBL PartyLight Stick (Par)"}>
            <span className={`status-dot ${diag?.sticks?.status ?? "disconnected"}`} />
            <span>
              Sticks <span className="mono">{sticksText}</span>
            </span>
          </div>

          <div className="status-chip" title={diag?.beam?.detail ?? "JBL PartyLight Beam"}>
            <span className={`status-dot ${diag?.beam?.status ?? "disconnected"}`} />
            <span>Beam</span>
          </div>

          <div className="status-chip" title={diag?.vdj_udp?.detail ?? "VirtualDJ UDP :9666"}>
            <span className={`status-dot ${diag?.vdj_udp?.status ?? "waiting"}`} />
            <span>VDJ</span>
          </div>
        </div>
      </div>

      {/* Centro: Telemetria em linha única do Master Deck */}
      <div className="live-telemetry-bar" aria-label="Telemetria ao vivo do Master Deck">
        <div className="telemetry-metric">
          <Radio
            size={12}
            strokeWidth={1.9}
            color={pb?.vdj_live ? "var(--status-ok)" : "var(--text-muted)"}
          />
          <span className="telemetry-label telemetry-label-deck">Deck</span>
          <span className="telemetry-val mono">D{pb?.master_deck ?? 1}</span>
        </div>

        <span className="telemetry-sep" aria-hidden="true" />

        <div className="telemetry-metric">
          <span className="telemetry-label">BPM</span>
          <span className="telemetry-val mono">
            {pb && pb.bpm > 0 ? pb.bpm.toFixed(2) : "---.--"}
          </span>
        </div>

        <span className="telemetry-sep" aria-hidden="true" />

        <div className="telemetry-metric">
          <span className="telemetry-label">Bar</span>
          <span className="telemetry-val mono">{pb?.bar_label ?? "1.1"}</span>
        </div>

        {pb?.bass_cut && <span className="bass-cut-badge mono">BASS CUT</span>}
      </div>

      {/* Direita: LIVE ARM, Mobile Remote e Alternador Studio/Live */}
      <div className="topbar-right">
        <button
          type="button"
          className={`live-arm-btn ${liveArmed ? "armed" : "prep-test"}`}
          aria-pressed={liveArmed}
          onClick={() => onToggleLiveArm(!liveArmed)}
          title={
            liveArmed
              ? "Palco protegido: luzes obedecem apenas ao VirtualDJ e ao Modo Live"
              : "Teste em Studio: pré-escuta aciona as luminárias físicas"
          }
        >
          {liveArmed ? (
            <Shield size={13} strokeWidth={1.9} />
          ) : (
            <ShieldOff size={13} strokeWidth={1.9} />
          )}
          <span>{liveArmed ? "LIVE ARM" : "STUDIO TEST"}</span>
        </button>

        <button
          type="button"
          onClick={onOpenMobileModal}
          title="Conectar celular via QR Code e PIN na rede Wi-Fi"
        >
          <Smartphone size={13} strokeWidth={1.8} />
          <span>Celular</span>
          {remoteCount > 0 && <span className="remote-count-pill mono">{remoteCount}</span>}
        </button>

        <div
          className="view-switcher"
          role="tablist"
          aria-label="Modo do aplicativo"
          title="Alternar Studio / Live (tecla Tab)"
        >
          <button
            type="button"
            role="tab"
            aria-selected={viewMode === "studio"}
            className={`view-switch-btn ${viewMode === "studio" ? "active" : ""}`}
            onClick={() => onChangeView("studio")}
          >
            <AlignJustify size={12} strokeWidth={1.9} />
            <span>Studio</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={viewMode === "live"}
            className={`view-switch-btn ${viewMode === "live" ? "active" : ""}`}
            onClick={() => onChangeView("live")}
          >
            <Columns3 size={12} strokeWidth={1.9} />
            <span>Live</span>
          </button>
          <span className="kbd-hint" aria-hidden="true">
            Tab
          </span>
        </div>
      </div>
    </header>
  );
}
