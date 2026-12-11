# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Primary user:** DJs independentes e mobile (festas, bares e eventos particulares) que precisam operar som e iluminação profissional com praticidade, sem equipe técnica dedicada ou mesa DMX complexa.
- **Secondary context:** Operação remota em palco pelo navegador do celular na mesma rede Wi-Fi (`/remote`), para controle rápido com uma mão pelo próprio DJ ou por um operador auxiliar.

## Product Purpose

O **FariaFx** é um sistema comercial (sem assinatura mensal) de controle e automação de iluminação musical para DJs, projetado com conceito plug-and-play e integração direta a softwares de discotecagem.

Ele unifica em um único aplicativo a preparação pré-show — programando sequências de luz sincronizadas com a grade musical de cada faixa (**TimeCues** ancorados em batida) — e a operação manual ao vivo no palco (no desktop local e via controle remoto mobile `/remote`).

**Sucesso significa:** o DJ conecta suas luminárias, sincroniza sua biblioteca sem risco de alterar ou corromper arquivos e executa um show de iluminação coerente com a música, tanto de forma automática (acompanhando mudanças de BPM e pitch ao vivo) quanto assumindo o controle manual instantaneamente quando precisar.

## Positioning

Iluminação plug-and-play sincronizada por batida (`TimeCues`) aliada a controle manual rápido ao vivo, em um produto comercial sem assinatura mensal e sem exigir mesa DMX dedicada — reunindo preparação por faixa, telemetria de DJ em tempo real e controle BLE direto das luminárias em uma única ferramenta.

## Operating Context

- **Preparação pré-show (desktop Windows):** O DJ navega na biblioteca e playlists do software de DJ (somente leitura), inspeciona a waveform HD de cada faixa, ajusta batida/grid, cria ou revisa sugestões de `TimeCues` por equipamento e pode testar as luminárias físicas durante a pré-escuta quando `LIVE ARM` está desligado.
- **Execução ao vivo (cabine escura / eventos):** O FariaFx roda lado a lado com o software de DJ no Windows (janela web desktop limpa em Chromium/Edge `--app` sobre servidor local `aiohttp`), recebendo telemetria em tempo real, alternando rapidamente entre Preparação e Live (`Tab`) e protegendo o show contra disparos acidentais da pré-escuta via `LIVE ARM`.
- **Controle remoto em palco (`/remote`):** Acessado no navegador do celular na rede Wi-Fi local, pareado via QR Code + PIN de sessão de 6 dígitos, expondo apenas os controles essenciais de palco.
- **Terminologia do domínio:** `TimeCue` (gatilho musical ancorado em `beat_pos` / `Bar.Beat` com ações independentes por equipamento), `LIVE ARM` (trava de proteção de palco), `Blackout`, `Dimmer`, `Fila de Cores`, `Follow TimeCues`, `bass_cut`, `Master Deck`, `JBL PartyLight Stick (Par)` e `JBL PartyLight Beam`.

## Capabilities and Constraints

### Implementado hoje (Fase 1)
- **Aplicativo web local unificado (desktop Windows + mobile web `/remote`):** Frontend React + TypeScript + Vite servido por backend Python (`aiohttp` + WebSocket), com motor em tempo real a 50 Hz e `ProcessPoolExecutor` isolado para decodificação de áudio e leitura de biblioteca.
- **Integração VirtualDJ:** Plugin nativo C++ (`FariaFX.dll`, UDP `127.0.0.1:9666` a 30 FPS) para telemetria ao vivo (`Master Deck`, BPM, pitch, posição em batida, `bass_cut`) e leitor somente-leitura de biblioteca, playlists e HotCues (`database.xml`, `.vdjfolder`, `.m3u`).
- **Controle direto BLE (JBL PartyLight):** Pilha GATT `0xAA` com empacotamento/coalescing TLV para **JBL PartyLight Stick (Par)** (30 efeitos + luz traseira) e **JBL PartyLight Beam** (8 efeitos).
- **Preparação de faixas e ML:** Waveform HD em 4 bandas (`22050 Hz`, `100 bins/s`) com cache binário em SQLite, editor de `TimeCues` ancorados em batida, importador somente-leitura do banco legado (`faria_fx.db`) e recomendador pessoal de cues (regressão logística L2 com ciclo de feedback).
- **Proteções técnicas implementadas no código:**
  - Leitura estritamente somente-leitura (`os.O_RDONLY`) de bibliotecas do VirtualDJ, arquivos de áudio e banco legado.
  - Bloqueio estrito de comandos DFU/OTA (`0x25..0x2A`) no protocolo BLE para evitar danos de firmware nas luminárias.
  - Isolamento de rede LAN no middleware: apenas `127.0.0.1` / `::1` acessa biblioteca, áudio, edição de TimeCues e configurações; dispositivos na LAN acessam apenas `/remote` com PIN de sessão.
  - Chave `LIVE ARM` isolando a saída de luzes do player de pré-escuta durante apresentações ao vivo.

### Requisitos confirmados ainda não implementados
- **Internacionalização (i18n):** A interface atual está apenas em **português (`pt-BR`)**; suporte bilíngue em **português (`pt-BR`) e inglês (`en-US`)** é requisito confirmado do produto comercial.

### Decisões em aberto (não inventar)
- **Precificação, licenciamento e distribuição comercial:** Confirmado como produto comercial sem assinatura mensal; valores, formato de licença, ativação, instalador e canais de venda seguem em aberto.
- **Expansões futuras de ecossistema:** O `README.md` menciona como objetivo futuro o suporte a **Rekordbox** e ao protocolo **DMX** (explicitamente fora da Fase 1 atual); prioridade, escopo detalhado e cronograma seguem em aberto.
- **Suporte a outros sistemas operacionais desktop:** A implementação atual mira Windows (WinRT BLE, `FariaFx.bat`, plugin `FariaFX.dll`); suporte a macOS ou Linux segue em aberto.

## Brand Commitments

- **Nome oficial:** FariaFx.
- **Idiomas do produto:** Português do Brasil (`pt-BR`, implementado) e Inglês (`en-US`, planejado).
- **Assinatura de cor vinculante:** Roxo ultravioleta `#900CE5` mantido como marca forte da interface, aplicado com rigor de contraste, superfícies e proporções.
- **Padrão visual de referência (canon escolhido):** Estação de trabalho pro-audio escura na mesma régua de acabamento de **Ableton Live 12**, **Rekordbox Export** e **SoundSwitch** (convenções profissionais abraçadas sem improviso).
- **Ícones de interface (regra vinculante):** Nunca usar emojis ou símbolos Unicode como substitutos de ícones (como ▶, ⏸, ⏯, ⏭, ⏮, ⏩); usar apenas ícones vetoriais profissionais consistentes (atualmente `lucide-react`).
- **Ativos pendentes:** Ainda não existem logotipo final ou manual de identidade comercial fechados.

## Evidence on Hand

- **Protótipo funcional (Fase 1):** Aplicação completa em `FariaFx/` (`backend/`, `frontend/`, `launch_fariafx.py`, `virtualdj_plugin/`).
- **Suíte de testes automatizados:** `FariaFx/tests/` cobrindo protocolo BLE, motor 50 Hz, TimeCues, waveform HD, leitura `O_RDONLY`, recomendador ML e segurança LAN/PIN.
- **Referências internas de estudo:** Duas capturas de referência em `FariaFx/.context/interface/` (`Referencia interface 1.png` e `Referencia interface 2.png`, mantidas fora do Git).
- **Ausências explícitas (nunca fabricar):** Ainda não existem logotipo final, depoimentos de clientes, estudos de caso, menções na imprensa, métricas públicas de adoção, benchmarks comerciais ou tabela de preços definida.

## Product Principles

1. **Segurança de palco e integridade de dados em primeiro lugar:** Nenhuma tarefa de preparação, falha de rede ou comando inesperado deve interromper um show, alterar arquivos de música do DJ ou emitir comandos perigosos ao hardware.
2. **Tempo real sem engasgos:** O disparo das luzes acompanha batida e pitch com baixa latência, isolando processamento pesado (decodificação de áudio e varredura de biblioteca) do loop de palco.
3. **Plug-and-play com controle profissional imediato:** Automação simples via `TimeCues`, sempre combinada com acesso instantâneo a controles manuais confiáveis (Blackout, Dimmer, cenas e cores).
4. **Clareza operacional em cabine escura:** Legibilidade confiável em ambientes com pouca luz, atalhos previsíveis no desktop e ergonomia de uso com uma mão no celular.
5. **Evolução incremental e sustentável:** Manter módulos desacoplados e arquitetura limpa sem complexidade, dependências ou abstrações prematuras.

## Accessibility & Inclusion

- **Operação em cabine escura:** Contraste legível em ambientes de baixa luminosidade e sinalização inequívoca de estados críticos (`LIVE ARM`, `Blackout`, conexões BLE e VirtualDJ).
- **Ergonomia por dispositivo:** Fluxo rápido por teclado no desktop (ex.: `Tab` para alternar modos, setas para avançar batidas/compassos) e alvos táteis confortáveis para operação com uma mão no controle mobile `/remote`.
- **Requisitos formais adicionais:** Nenhum padrão regulatório específico (ex.: nível WCAG formal) foi exigido além das necessidades operacionais acima.
