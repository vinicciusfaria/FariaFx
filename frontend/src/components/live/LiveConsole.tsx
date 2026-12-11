import { useEffect, useMemo, useRef, useState } from "react";
import { Clock, Flame, Layers, Pause, Play, Radio, Smartphone } from "lucide-react";
import {
  BEAM_EFFECTS,
  EFFECT_LABELS_PT,
  QUICK_SWATCHES,
  STICK_MONO_EFFECTS,
  STICK_SECONDARY_AUTO_EFFECTS,
  STICK_THEMATIC_EFFECTS,
  normalizeUiEffect,
  type LiveFullState,
} from "../../types/faria";
import {
  formatBeatToBars,
  formatMsToTimecode,
  formatSceneStepBars,
  hexToRgb,
  rgbToHex,
} from "../../utils/music";
import { ColorQueueBar } from "./ColorQueueBar";
import { MasterStrip } from "./MasterStrip";

interface LiveConsoleProps {
  isVisible?: boolean;
  liveState: LiveFullState | null;
  onSend: (payload: Record<string, unknown>) => void;
  onOpenMobileModal: () => void;
}

export function LiveConsole({ isVisible = true, liveState, onSend, onOpenMobileModal }: LiveConsoleProps) {
  const ctrl = liveState?.controller;
  const pb = liveState?.playback;
  const eng = liveState?.engine;

  const [smoothPosMs, setSmoothPosMs] = useState<number>(pb?.position_ms ?? 0);
  const [smoothBeatPos, setSmoothBeatPos] = useState<number>(pb?.beat_pos ?? 0);
  const pbAnchorRef = useRef<{
    posMs: number;
    beatPos: number;
    bpm: number;
    pitch: number;
    lengthMs: number;
    playing: boolean;
    active: boolean;
    recvMono: number;
  }>({
    posMs: 0,
    beatPos: 0,
    bpm: 120,
    pitch: 0,
    lengthMs: 0,
    playing: false,
    active: false,
    recvMono: 0,
  });

  useEffect(() => {
    const posMs = pb?.position_ms ?? 0;
    const beatPos = pb?.beat_pos ?? 0;
    const bpm = pb?.bpm ?? 120;
    const pitch = pb?.pitch ?? 0;
    const lengthMs = pb?.length_ms ?? 0;
    const playing = Boolean(pb?.is_playing);
    const active = Boolean(pb?.vdj_live || pb?.mode === "simulator");

    pbAnchorRef.current = {
      posMs,
      beatPos,
      bpm,
      pitch,
      lengthMs,
      playing,
      active,
      recvMono: performance.now(),
    };
    setSmoothPosMs(posMs);
    setSmoothBeatPos(beatPos);
  }, [pb?.position_ms, pb?.beat_pos, pb?.bpm, pb?.pitch, pb?.length_ms, pb?.is_playing, pb?.vdj_live, pb?.mode]);

  useEffect(() => {
    if (!isVisible || !pb?.is_playing || !(pb?.vdj_live || pb?.mode === "simulator")) return;
    let rafId = 0;
    const tick = () => {
      const a = pbAnchorRef.current;
      if (a.playing && a.active) {
        const elapsedMs = performance.now() - a.recvMono;
        const speedMult = 1 + a.pitch / 100;
        const rawPos = a.posMs + elapsedMs * speedMult;
        const clampedPos = a.lengthMs > 0 ? Math.min(a.lengthMs, Math.max(0, rawPos)) : Math.max(0, rawPos);
        const effBpm = a.bpm > 0 ? a.bpm : 120;
        setSmoothPosMs(clampedPos);
        setSmoothBeatPos(a.beatPos + (elapsedMs * effBpm) / 60000);
      }
      rafId = window.requestAnimationFrame(tick);
    };
    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [isVisible, pb?.is_playing, pb?.vdj_live, pb?.mode]);

  const stickColorHex = rgbToHex(ctrl?.stick_color ?? [144, 12, 229]);
  const beamColorHex = rgbToHex(ctrl?.beam_color ?? [144, 12, 229]);
  const stickEffect = normalizeUiEffect(ctrl?.stick_effect ?? "NEON");
  const beamEffect = normalizeUiEffect(ctrl?.beam_effect ?? "NEON");
  const isStickFixedColor = (STICK_THEMATIC_EFFECTS as readonly string[]).includes(stickEffect);
  const isStickDark = Boolean(ctrl?.is_blackout) || stickEffect === "OFF";
  const isBeamDark = Boolean(ctrl?.is_blackout) || beamEffect === "OFF";
  const isBlackout = ctrl?.is_blackout ?? false;
  const brightness = ctrl?.brightness ?? 80;
  const activeCues = eng?.active_timecues ?? [];
  const activeScenes = eng?.active_scenes ?? [];
  const activeSceneId = eng?.active_scene_id ?? null;
  const lastTriggeredId = eng?.last_triggered_cue_id ?? null;

  const livePlaying = Boolean(pb?.is_playing);
  const liveTrackLenMs = pb?.length_ms ?? 0;
  const liveProgressPct =
    liveTrackLenMs > 0 ? Math.max(0, Math.min(100, (smoothPosMs / liveTrackLenMs) * 100)) : 0;
  const canToggleSimulator = !pb?.vdj_live && pb?.mode === "simulator" && Boolean(pb?.track);

  const { visibleCues, nextCueId } = useMemo(() => {
    if (activeCues.length === 0) {
      return { visibleCues: activeCues, nextCueId: null as number | null };
    }
    const nextIdx = activeCues.findIndex((c) => c.enabled && c.time_ms > smoothPosMs - 80);
    const nextId = nextIdx >= 0 ? activeCues[nextIdx].id : null;
    if (activeCues.length <= 8) {
      return { visibleCues: activeCues, nextCueId: nextId };
    }
    const trigIdx =
      lastTriggeredId !== null ? activeCues.findIndex((c) => c.id === lastTriggeredId) : -1;
    const focusIdx = nextIdx >= 0 ? nextIdx : trigIdx >= 0 ? trigIdx : activeCues.length - 1;
    const start = Math.max(0, Math.min(activeCues.length - 8, focusIdx - 2));
    return { visibleCues: activeCues.slice(start, start + 8), nextCueId: nextId };
  }, [activeCues, smoothPosMs, lastTriggeredId]);

  return (
    <main
      className={`live-layout ${isVisible ? "" : "workspace-hidden"}`}
      aria-label="Console de palco ao vivo"
    >
      <div className="live-stage-grid">
        {/* Canal JBL PartyLight Stick (Par) */}
        <section className="session-channel" aria-label="Canal JBL Stick">
          <div className="session-channel-head">
            <div className="channel-title-group">
              <span
                className="device-live-swatch"
                style={{ background: isStickDark ? "#222631" : stickColorHex }}
                aria-hidden="true"
              />
              <span>JBL Stick (Par)</span>
            </div>
            <span className="channel-state-pill">{EFFECT_LABELS_PT[stickEffect] ?? stickEffect}</span>
          </div>

          <div className="session-channel-body">
            <div className="channel-section">
              <div className="session-section-label">
                <span>Cor do Stick</span>
                <span className="mono">{stickColorHex.toUpperCase()}</span>
              </div>
              <div className="live-color-row">
                <input
                  type="color"
                  aria-label="Cor personalizada do Stick"
                  className="color-well"
                  value={stickColorHex}
                  onChange={(e) => onSend({ action: "set_stick_color", color: hexToRgb(e.target.value) })}
                />
                <div className="swatch-strip">
                  {QUICK_SWATCHES.map((sw) => {
                    const hex = rgbToHex(sw);
                    return (
                      <button
                        key={hex}
                        type="button"
                        className={`color-swatch-btn ${stickColorHex === hex ? "active" : ""}`}
                        style={{ background: hex }}
                        aria-label={`Aplicar cor ${hex} no Stick`}
                        onClick={() => onSend({ action: "set_stick_color", color: [...sw] })}
                      />
                    );
                  })}
                </div>
              </div>
            </div>

            {[
              {
                title: `Monocromáticos (${STICK_MONO_EFFECTS.length})`,
                effects: STICK_MONO_EFFECTS,
                rightHint: isStickFixedColor ? "COR FIXA ATIVA" : null,
                itemTitle: "Cor única controlável sem luz secundária",
              },
              {
                title: `Cor + Secundária Auto (${STICK_SECONDARY_AUTO_EFFECTS.length})`,
                effects: STICK_SECONDARY_AUTO_EFFECTS,
                rightHint: null,
                itemTitle: "Cor primária controlável + luz secundária automática",
              },
            ].map((group) => (
              <div key={group.title} className="channel-section">
                <div className="session-section-label">
                  <span>{group.title}</span>
                  {group.rightHint && <span className="mono">{group.rightHint}</span>}
                </div>
                <div className="session-clip-grid compact-3">
                  {group.effects.map((eff) => {
                    const isActive = stickEffect === eff;
                    return (
                      <button
                        key={eff}
                        type="button"
                        className={`session-clip-btn ${isActive ? "active" : ""}`}
                        aria-pressed={isActive}
                        title={group.itemTitle}
                        onClick={() => onSend({ action: "set_stick_effect", effect: eff })}
                      >
                        <span className="clip-led" aria-hidden="true" />
                        <span className="clip-label">{EFFECT_LABELS_PT[eff] ?? eff}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}

            <div className="channel-section">
              <div className="session-section-label">
                <span>Temáticos · Cor Fixa ({STICK_THEMATIC_EFFECTS.length})</span>
              </div>
              <div className="session-clip-grid compact-3">
                {STICK_THEMATIC_EFFECTS.map((eff) => {
                  const isActive = stickEffect === eff;
                  return (
                    <button
                      key={eff}
                      type="button"
                      className={`session-clip-btn ${isActive ? "active" : ""}`}
                      aria-pressed={isActive}
                      title="Efeito com paleta fixa própria da Stick"
                      onClick={() => onSend({ action: "set_stick_effect", effect: eff })}
                    >
                      <span className="clip-led" aria-hidden="true" />
                      <span className="clip-label">{EFFECT_LABELS_PT[eff] ?? eff}</span>
                    </button>
                  );
                })}
              </div>
              <button
                type="button"
                className={`session-clip-btn ${stickEffect === "OFF" ? "active" : ""}`}
                aria-pressed={stickEffect === "OFF"}
                onClick={() => onSend({ action: "set_stick_effect", effect: "OFF" })}
              >
                <span className="clip-led" aria-hidden="true" />
                <span className="clip-label">{EFFECT_LABELS_PT.OFF}</span>
              </button>
            </div>
          </div>
        </section>

        {/* Canal JBL PartyLight Beam */}
        <section className="session-channel" aria-label="Canal JBL Beam">
          <div className="session-channel-head">
            <div className="channel-title-group">
              <span
                className="device-live-swatch"
                style={{ background: isBeamDark ? "#222631" : beamColorHex }}
                aria-hidden="true"
              />
              <span>JBL Beam</span>
            </div>
            <span className="channel-state-pill">{EFFECT_LABELS_PT[beamEffect] ?? beamEffect}</span>
          </div>

          <div className="session-channel-body">
            <div className="channel-section">
              <div className="session-section-label">
                <span>Cor do Beam</span>
                <span className="mono">{beamColorHex.toUpperCase()}</span>
              </div>
              <div className="live-color-row">
                <input
                  type="color"
                  aria-label="Cor personalizada do Beam"
                  className="color-well"
                  value={beamColorHex}
                  onChange={(e) => onSend({ action: "set_beam_color", color: hexToRgb(e.target.value) })}
                />
                <div className="swatch-strip">
                  {QUICK_SWATCHES.map((sw) => {
                    const hex = rgbToHex(sw);
                    return (
                      <button
                        key={hex}
                        type="button"
                        className={`color-swatch-btn ${beamColorHex === hex ? "active" : ""}`}
                        style={{ background: hex }}
                        aria-label={`Aplicar cor ${hex} no Beam`}
                        onClick={() => onSend({ action: "set_beam_color", color: [...sw] })}
                      />
                    );
                  })}
                </div>
              </div>
            </div>

            <div className="channel-section">
              <div className="session-section-label">Clips de Efeito (Beam)</div>
              <div className="session-clip-grid">
                {BEAM_EFFECTS.map((eff) => {
                  const isActive = beamEffect === eff;
                  return (
                    <button
                      key={eff}
                      type="button"
                      className={`session-clip-btn ${isActive ? "active" : ""}`}
                      aria-pressed={isActive}
                      onClick={() => onSend({ action: "set_beam_effect", effect: eff })}
                    >
                      <span className="clip-led" aria-hidden="true" />
                      <span className="clip-label">{EFFECT_LABELS_PT[eff] ?? eff}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Monitor de Saída das Luminárias */}
            <div className="channel-section">
              <div className="session-section-label">
                <span>Saída Atual do Palco</span>
                <span className="mono">{isBlackout ? "BLACKOUT" : `${brightness}%`}</span>
              </div>
              <div className="stage-monitor-grid">
                <div className="stage-fixture-readout">
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: 10.5 }}>
                    <span style={{ fontWeight: 600, color: "var(--text-secondary)" }}>Stick Par</span>
                    <span className="mono" style={{ color: "var(--text-muted)" }}>
                      {ctrl?.hardware_summary.sticks_connected ?? 0}/{Math.max(2, ctrl?.hardware_summary.sticks_total ?? 2)}
                    </span>
                  </div>
                  <div
                    className="stage-fixture-bar"
                    style={{
                      background: isStickDark ? "#262b38" : stickColorHex,
                      opacity: isStickDark ? 0.45 : Math.max(0.25, brightness / 100),
                    }}
                  />
                  <span className="mono" style={{ fontSize: 10.5, color: "var(--text-primary)" }}>
                    {EFFECT_LABELS_PT[stickEffect] ?? stickEffect}
                  </span>
                </div>

                <div className="stage-fixture-readout">
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: 10.5 }}>
                    <span style={{ fontWeight: 600, color: "var(--text-secondary)" }}>Beam</span>
                    <span className="mono" style={{ color: "var(--text-muted)" }}>
                      {ctrl?.hardware_summary.beam_connected ?? 0}/{Math.max(1, ctrl?.hardware_summary.beam_total ?? 1)}
                    </span>
                  </div>
                  <div
                    className="stage-fixture-bar"
                    style={{
                      background: isBeamDark ? "#262b38" : beamColorHex,
                      opacity: isBeamDark ? 0.45 : Math.max(0.25, brightness / 100),
                    }}
                  />
                  <span className="mono" style={{ fontSize: 10.5, color: "var(--text-primary)" }}>
                    {EFFECT_LABELS_PT[beamEffect] ?? beamEffect}
                  </span>
                </div>
              </div>
            </div>

            {/* Telemetria VirtualDJ */}
            <div className="channel-section">
              <div className="session-section-label">
                <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                  <Radio
                    size={12}
                    strokeWidth={1.9}
                    color={pb?.vdj_live ? "var(--status-ok)" : "var(--text-muted)"}
                  />
                  <span>VirtualDJ Ao Vivo</span>
                </span>
                <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                  <span className={`live-play-pill ${livePlaying ? "playing" : ""}`}>
                    {livePlaying ? "TOCANDO" : pb?.vdj_live ? "PAUSADO" : "STANDBY"}
                  </span>
                  <span className="mono">Deck {pb?.master_deck ?? 1}</span>
                </span>
              </div>

              <div className="live-vdj-transport">
                <button
                  type="button"
                  className={`live-play-indicator ${livePlaying ? "playing" : ""}`}
                  aria-label={
                    livePlaying
                      ? "Reprodução ativa no VirtualDJ"
                      : "Reprodução pausada no VirtualDJ"
                  }
                  title={
                    canToggleSimulator
                      ? livePlaying
                        ? "Pausar simulador ao vivo"
                        : "Reproduzir simulador ao vivo"
                      : livePlaying
                        ? "Play sincronizado com o VirtualDJ ao vivo"
                        : "Aguardando Play no VirtualDJ"
                  }
                  disabled={!canToggleSimulator}
                  onClick={() => {
                    if (canToggleSimulator) {
                      onSend({ action: "simulator_play_pause" });
                    }
                  }}
                >
                  {livePlaying ? <Pause size={14} strokeWidth={2.2} /> : <Play size={14} strokeWidth={2.2} />}
                </button>

                <div style={{ minWidth: 0, flex: 1 }}>
                  <div
                    style={{
                      fontSize: 12,
                      color: pb?.track ? "var(--text-primary)" : "var(--text-secondary)",
                      fontWeight: 600,
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                    }}
                    title={pb?.track || "Aguardando faixa no VirtualDJ"}
                  >
                    {pb?.track || "Aguardando faixa no VirtualDJ..."}
                  </div>
                  <div className="mono" style={{ fontSize: 10.5, color: "var(--text-muted)", marginTop: 2 }}>
                    Bar {formatBeatToBars(smoothBeatPos)} ·{" "}
                    {pb && pb.bpm > 0 ? `${pb.bpm.toFixed(2)} BPM` : "---.-- BPM"} · {activeCues.length} TimeCues
                    {activeScenes.length > 0 ? ` · ${activeScenes.length} Cenas` : ""}
                  </div>
                </div>
              </div>

              <div className="live-progress-wrap">
                <div className="live-progress-rail" aria-label="Progresso da faixa no VirtualDJ">
                  <div className="live-progress-fill" style={{ width: `${liveProgressPct}%` }} />
                  {liveTrackLenMs > 0 &&
                    activeScenes
                      .filter((s) => s.enabled)
                      .map((scene) => {
                        const startPct = Math.max(0, Math.min(100, (scene.start_ms / liveTrackLenMs) * 100));
                        const endPct = Math.max(startPct, Math.min(100, (scene.end_ms / liveTrackLenMs) * 100));
                        const widthPct = Math.max(0.8, endPct - startPct);
                        return (
                          <span
                            key={`rail-scene-${scene.id}`}
                            className={`live-progress-scene-span ${scene.id === activeSceneId ? "active" : ""}`}
                            style={{ left: `${startPct}%`, width: `${widthPct}%` }}
                            title={`Cena ${scene.label || "Fogueira"} (${scene.start_bar_label} - ${scene.end_bar_label})`}
                          />
                        );
                      })}
                  {liveTrackLenMs > 0 &&
                    activeCues.map((cue) => {
                      const pct = Math.max(0, Math.min(100, (cue.time_ms / liveTrackLenMs) * 100));
                      const cHex = rgbToHex(
                        cue.actions.stick?.color ?? cue.actions.beam?.color ?? [144, 12, 229],
                      );
                      return (
                        <span
                          key={cue.id}
                          className={`live-progress-cue-mark ${cue.id === lastTriggeredId ? "active" : ""}`}
                          style={{ left: `${pct}%`, background: cHex }}
                          title={`${cue.bar_label} — ${cue.label || cue.cue_type || "TimeCue"}`}
                        />
                      );
                    })}
                </div>
                <div className="live-progress-times mono">
                  <span>{formatMsToTimecode(smoothPosMs)}</span>
                  <span>
                    {liveTrackLenMs > 0
                      ? `-${formatMsToTimecode(Math.max(0, liveTrackLenMs - smoothPosMs))}`
                      : "--:--.-"}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Canal Cenas & TimeCues da Faixa */}
        <section className="session-channel" aria-label="Cenas e TimeCues">
          <div className="session-channel-head">
            <div className="channel-title-group">
              <Layers size={13} strokeWidth={1.9} color="var(--accent-text)" />
              <span>Cenas & TimeCues</span>
            </div>
            <button type="button" className="btn-sm" onClick={onOpenMobileModal}>
              <Smartphone size={11} strokeWidth={1.9} />
              <span>QR Celular</span>
            </button>
          </div>

          <div className="session-channel-body">
            <div className="channel-section">
              <div className="session-section-label">
                <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                  <Flame size={11} strokeWidth={1.9} color="#f97316" />
                  <span>Cenas na Faixa</span>
                </span>
                <span className="mono">{activeScenes.length}</span>
              </div>
              {activeScenes.length === 0 ? (
                <div className="scenes-empty-box">
                  Nenhuma cena configurada nesta faixa. Crie uma Cena no Modo Studio (+ Cena) para testar pulsos em Bars.
                </div>
              ) : (
                <div className="live-cue-feed">
                  {activeScenes.map((scene) => {
                    const isRunning = scene.id === activeSceneId;
                    const stepLabel = formatSceneStepBars(scene.step_beats);
                    return (
                      <div
                        key={`live-scene-${scene.id}`}
                        className={`live-cue-item live-scene-item ${isRunning ? "active" : ""} ${scene.enabled ? "" : "disabled"}`}
                      >
                        <span className="mono" style={{ fontWeight: 700, color: "#fb923c" }}>
                          {scene.start_bar_label} - {scene.end_bar_label}
                        </span>
                        <span className="cue-swatches">
                          <span
                            className="cue-swatch-bar"
                            style={{ background: scene.enabled ? "#f97316" : "transparent" }}
                            title="Fogueira · JBL Stick"
                          />
                        </span>
                        <span
                          style={{
                            color: isRunning ? "var(--text-primary)" : "var(--text-secondary)",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                          }}
                        >
                          {scene.label || "Fogueira"}
                        </span>
                        <span
                          className="mono"
                          style={{ fontSize: 10, color: isRunning ? "#fdba74" : "var(--text-muted)" }}
                        >
                          {isRunning ? "ATIVO" : stepLabel}
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Feed de TimeCues carregados na faixa ao vivo */}
            <div className="channel-section">
              <div className="session-section-label">
                <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                  <Clock size={11} strokeWidth={1.9} />
                  <span>TimeCues na Faixa</span>
                </span>
                <span className="mono">{activeCues.length}</span>
              </div>

              {activeCues.length === 0 ? (
                <div style={{ fontSize: 11.5, color: "var(--text-muted)", lineHeight: 1.45 }}>
                  Nenhum TimeCue em execução. Carregue uma música programada no VirtualDJ ou dispare cenas acima manualmente.
                </div>
              ) : (
                <div className="live-cue-feed">
                  {visibleCues.map((cue) => {
                    const stickHex = rgbToHex(cue.actions.stick?.color ?? [80, 84, 96]);
                    const beamHex = rgbToHex(cue.actions.beam?.color ?? cue.actions.stick?.color ?? [80, 84, 96]);
                    const isTriggered = cue.id === lastTriggeredId;
                    const isUpcoming = !isTriggered && cue.id === nextCueId;
                    return (
                      <div
                        key={cue.id}
                        className={`live-cue-item ${isTriggered ? "triggered" : isUpcoming ? "upcoming" : ""}`}
                      >
                        <span className="mono" style={{ fontWeight: 700, color: "var(--text-primary)" }}>
                          {cue.bar_label}
                        </span>
                        <span className="cue-swatches">
                          <span
                            className="cue-swatch-bar"
                            style={{ background: cue.actions.stick?.enabled ? stickHex : "transparent" }}
                          />
                          <span
                            className="cue-swatch-bar"
                            style={{ background: cue.actions.beam?.enabled ? beamHex : "transparent" }}
                          />
                        </span>
                        <span
                          style={{
                            color: isTriggered || isUpcoming ? "var(--text-primary)" : "var(--text-secondary)",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                          }}
                        >
                          {cue.label || cue.cue_type || `Cue ${cue.bar_label}`}
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        </section>

        {/* Master Strip */}
        <MasterStrip liveState={liveState} onSend={onSend} />
      </div>

      {/* Base: Fila de Cores + Automação + Latência BLE */}
      <ColorQueueBar liveState={liveState} onSend={onSend} />
    </main>
  );
}
