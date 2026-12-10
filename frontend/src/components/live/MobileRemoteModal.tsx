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
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <span style={{ display: "inline-flex", alignItems: "center", gap: 7 }}>
            <Smartphone size={14} strokeWidth={1.8} />
            <span>Conectar Celular (Mobile Remote)</span>
          </span>
          <button type="button" className="btn-ghost" style={{ padding: 3 }} onClick={onClose}>
            <X size={14} />
          </button>
        </div>

        <div className="modal-body">
          {error ? (
            <div style={{ color: "var(--status-err)", fontSize: 12 }}>{error}</div>
          ) : !qrData ? (
            <div style={{ color: "var(--text-secondary)", padding: 20 }}>Gerando QR Code...</div>
          ) : (
            <>
              <div style={{ fontSize: 11.5, color: "var(--text-secondary)", textAlign: "center" }}>
                Conecte o celular na mesma rede Wi-Fi e aponte a câmera para o QR Code. Apenas os controles de palco ficam liberados.
              </div>

              <div
                className="qr-frame"
                dangerouslySetInnerHTML={{ __html: qrData.qr_svg }}
              />

              <div className="pin-display mono">{qrData.pin}</div>

              <div
                className="mono"
                style={{
                  fontSize: 11,
                  color: "var(--text-secondary)",
                  wordBreak: "break-all",
                  textAlign: "center",
                }}
              >
                {qrData.url.split("?")[0]}
              </div>

              <div style={{ display: "flex", gap: 8, width: "100%", marginTop: 4 }}>
                <button
                  type="button"
                  disabled={loading}
                  onClick={handleRotatePin}
                  style={{ flex: 1 }}
                >
                  <RefreshCw size={12} strokeWidth={1.8} />
                  <span>Gerar Novo PIN</span>
                </button>
                <button type="button" className="btn-accent" onClick={onClose} style={{ flex: 1 }}>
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
