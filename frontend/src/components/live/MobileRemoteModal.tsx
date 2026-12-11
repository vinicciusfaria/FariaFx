import { useEffect, useState } from "react";
import { RefreshCw, Smartphone, X } from "lucide-react";
import { api } from "../../api/client";

interface MobileRemoteModalProps {
  open: boolean;
  onClose: () => void;
}

export function MobileRemoteModal({ open, onClose }: MobileRemoteModalProps) {
  const [qrData, setQrData] = useState<{
    lan_ip: string;
    port: number;
    pin: string;
    url: string;
    qr_svg: string;
    connected_remotes: number;
  } | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    setError("");
    api
      .getRemoteQr()
      .then(setQrData)
      .catch((err) => setError(err instanceof Error ? err.message : "Erro ao gerar QR Code"))
      .finally(() => setLoading(false));
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const handleRotatePin = async () => {
    setLoading(true);
    try {
      const next = await api.regenerateRemotePin();
      setQrData(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao rotacionar PIN");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="remote-modal-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-head">
          <span
            id="remote-modal-title"
            style={{ display: "inline-flex", alignItems: "center", gap: 8 }}
          >
            <Smartphone size={15} strokeWidth={1.9} color="var(--accent-text)" />
            <span>Conectar Celular (Mobile Remote)</span>
          </span>
          <button
            type="button"
            className="btn-ghost btn-icon-sm"
            aria-label="Fechar janela de pareamento"
            onClick={onClose}
          >
            <X size={14} strokeWidth={2} />
          </button>
        </div>

        <div className="modal-body">
          {error ? (
            <div style={{ color: "var(--status-err)", fontSize: 12.5, textAlign: "center" }}>
              {error}
            </div>
          ) : !qrData ? (
            <div style={{ color: "var(--text-secondary)", padding: 24 }}>Gerando QR Code...</div>
          ) : (
            <>
              <div
                style={{
                  fontSize: 12,
                  color: "var(--text-secondary)",
                  textAlign: "center",
                  lineHeight: 1.5,
                }}
              >
                Conecte o celular na mesma rede Wi-Fi e aponte a câmera para o QR Code. Apenas os controles de palco ficam liberados.
              </div>

              <div className="qr-frame" dangerouslySetInnerHTML={{ __html: qrData.qr_svg }} />

              <div className="pin-display mono" aria-label={`PIN de pareamento ${qrData.pin}`}>
                {qrData.pin}
              </div>

              <div
                className="mono"
                style={{
                  fontSize: 11.5,
                  color: "var(--text-secondary)",
                  wordBreak: "break-all",
                  textAlign: "center",
                  padding: "5px 10px",
                  background: "var(--bg-well)",
                  border: "1px solid var(--border-subtle)",
                  borderRadius: "var(--radius-xs)",
                  width: "100%",
                  userSelect: "text",
                }}
              >
                {qrData.url.split("?")[0]}
              </div>

              <div style={{ display: "flex", gap: 8, width: "100%", marginTop: 2 }}>
                <button
                  type="button"
                  disabled={loading}
                  onClick={handleRotatePin}
                  style={{ flex: 1, height: 32 }}
                >
                  <RefreshCw size={12} strokeWidth={1.9} />
                  <span>Gerar Novo PIN</span>
                </button>
                <button
                  type="button"
                  className="btn-accent"
                  onClick={onClose}
                  style={{ flex: 1, height: 32 }}
                >
                  <span>Concluir</span>
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
