<div align="center">

<img src="assets/driftweb-optimizer.png" alt="Driftweb Optimizer" width="96" height="96" />

# Driftweb Optimizer

**Utilitário desktop moderno de limpeza, análise e otimização para Windows 10 e Windows 11**

[![Windows](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D6?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/endrigocostaluiz/Driftweb-Optimizer/releases/latest)
[![Python 3.12](https://img.shields.io/badge/Python-3.12%20Stdlib-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/Runtime-Zero%20Depend%C3%AAncias-10B981?style=for-the-badge)](#arquitetura-e-como-funciona)
[![Latest Release](https://img.shields.io/github/v/release/endrigocostaluiz/Driftweb-Optimizer?style=for-the-badge&color=38BDF8&label=Download%20Release)](https://github.com/endrigocostaluiz/Driftweb-Optimizer/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-F59E0B?style=for-the-badge)](LICENSE)

<br /><br />

<a href="https://github.com/endrigocostaluiz/Driftweb-Optimizer/releases/latest/download/Driftweb-Optimizer-Portable.zip">
  <img src="assets/download-button.svg" alt="Baixar Driftweb Optimizer (.zip) — Última Versão Portátil" width="440" />
</a>

<br />

[Baixar Portátil (.zip)](https://github.com/endrigocostaluiz/Driftweb-Optimizer/releases/latest/download/Driftweb-Optimizer-Portable.zip) · [Baixar Instalador (.exe)](https://github.com/endrigocostaluiz/Driftweb-Optimizer/releases/latest/download/Driftweb-Optimizer-Setup.exe) · [Ver todas as Releases e SHA-256](https://github.com/endrigocostaluiz/Driftweb-Optimizer/releases/latest) · [O que é](#-o-que-é-e-para-que-serve) · [Módulos (27)](#-módulos-disponíveis-27) · [Como funciona](#-arquitetura-e-como-funciona) · [Como usar](#-como-baixar-e-usar)

</div>

---

![Preview da interface do Driftweb Optimizer](docs/preview.png)

---

## 🎯 O que é e para que serve

O **Driftweb Optimizer** nasceu para transformar o script de linha de comando [`LIMPA.BAT`](LIMPA.BAT) em um aplicativo desktop completo, transparente e seguro para manutenção do Windows.

Em vez de responder `S/N` às cegas em um terminal preto, você tem um painel visual moderno que:
1. **Analisa o PC antes de apagar qualquer coisa** — mede quanto espaço está preso em caches gráficos, temporários, dumps de erro, Windows Update, Lixeira e entradas órfãs do Registro.
2. **Explica o ganho de cada opção** — cada módulo traz descrição curta + bloco **"O que melhora"** para que você saiba exatamente o porquê de cada limpeza ou ajuste.
3. **Permite ligar/desligar individualmente** qualquer uma das **27 ferramentas**, ou aplicar **Perfis Rápidos** em um clique.
4. **Executa com segurança e transparência** — transmite progresso em `%` ao vivo, exibe barra estilo CMD no Console, monitora Top 5 processos de RAM, gerencia inicialização/energia e cria backup `.reg` automático antes de limpar erros do Registro.

---

## ✨ Principais recursos

- **Análise em tempo real + Score de Saúde (`0–100`)** — monitora Disco `C:`, Memória RAM (**Top 5 processos** ao clicar), Plano de Energia (`Equilibrado`, `Alto`, `Máximo`), pendência de reinício do Windows e fatores do Score.
- **27 módulos em lista por categoria** — separados por cores consistentes em **Limpeza (13)**, **Rede (4)**, **Sistema e Disco (6)** e **Desenvolvedor (4)**, incluindo **Cache de Navegadores** (sem apagar logins/cookies) e **Otimização de Entrega + Miniaturas**.
- **Gerenciador de Inicialização (`StartupApproved\Run`)** — pause ou reative aplicativos do usuário no logon com um clique, 100% reversível no Gerenciador de Tarefas do Windows.
- **Barra de progresso + barra CMD no Console + Pular etapa** — acompanha varredura de pastas grandes (`%TEMP%`), ferramentas nativas (`DISM`, `SFC`, `defrag`) e permite pular etapas lentas sem cancelar o restante.
- **Atualização nativa e verificação no GitHub Releases** — verifica na inicialização (e pelo botão **Atualizações**), valida `MZ` + `SHA-256` e, na versão instalada, aplica a atualização pelo instalador nativo em 1 clique (**Instalar Atualização**).
- **Limpeza segura do Registro (`HKCU`)** — detecta apenas entradas órfãs reais (programas removidos em `Run`, `AppCompatFlags` e `MuiCache`) e gera backup `.reg` reversível obrigatório antes de remover qualquer item.
- **Perfis Rápidos coloridos** — *Limpeza Rápida*, *Rede*, *Completa* e *Desmarcar*, com preferências salvas automaticamente em `config.json`.
- **Administrador por padrão** — o app tenta elevação automática (UAC) ao abrir, com fallback seguro para Modo Padrão caso o UAC seja recusado.
- **Saúde do PC** — consultas só de leitura: estado dos SSDs/HDs e tempo de inicialização do Windows.
- **Itens opcionais** — instalação antiga, drivers, hibernação, sugestões e caches de desenvolvedor vêm desligados, ficam fora do score de saúde e do perfil *Completa*.
- **Antes e depois** — após otimizar, compara temporários, espaço livre em `C:`, score de saúde e o tamanho de cada módulo.
- **Pacote sem empacotador próprio** — distribui o Python embeddable oficial, cujo executável é assinado pela Python Software Foundation (o ícone e o nome exibidos no UAC são os do Python).
- **Zero dependências externas em execução** — escrito 100% com a biblioteca padrão do Python 3.12 e renderizado via Microsoft Edge nativo do Windows em modo janela independente (`--app`).

---

## 🧩 Módulos disponíveis (27)

### 🟢 Limpeza (13)
| Módulo | Alvo / Comando | O que melhora | Admin |
| :--- | :--- | :--- | :---: |
| **Cache de Shaders NVIDIA** | `%LOCALAPPDATA%\NVIDIA\DXCache` e `GLCache` | Evita travamentos (*stuttering*) em jogos após atualizar driver e libera espaço. | Não |
| **Cache de Shaders DirectX e AMD** | `%LOCALAPPDATA%\D3DSCache`, `AMD\DxCache`, `GLCache` | Reduz engasgos gráficos e remove arquivos antigos de renderização. | Não |
| **Temporários do Usuário** | `%TEMP%` | Recupera gigabytes ocupados por instaladores sem risco aos arquivos pessoais. | Não |
| **Temporários do Windows** | `%SYSTEMROOT%\Temp` | Libera espaço extra no disco principal e mantém o sistema enxuto. | Sim |
| **Relatórios de Erro e Dumps** | `%LOCALAPPDATA%\CrashDumps` e pastas `WER` | Elimina arquivos pesados gerados por travamentos antigos de aplicativos. | Não |
| **Cache do Windows Update** | `%SYSTEMROOT%\SoftwareDistribution\Download` | Recupera vários GB no disco `C:` e destrava atualizações pendentes (pausa e reinicia `wuauserv`). | Sim |
| **Esvaziar Lixeira** | API nativa Windows (`SHQueryRecycleBinW` / `SHEmptyRecycleBinW`) | Devolve espaço real ao disco imediatamente com um único clique. | Não |
| **Cache de Navegadores** | Chrome, Edge, Brave, Opera e Firefox (`Cache`, `Code Cache`, `GPUCache`, `cache2`) | Libera centenas de MB a vários GB sem apagar senhas, cookies ou histórico. | Não |
| **Otimização de Entrega e Miniaturas** | `DeliveryOptimization\Cache` + Explorer `thumbcache_*.db` / `iconcache_*.db` | Recupera GB presos pelo Windows Update P2P e corrige miniaturas travadas. | Não |
| **Cache de Aplicativos** | Discord, Teams, Slack, Spotify, Steam, VS Code (`Cache`, `Code Cache`, `GPUCache`) | Libera espaço sem apagar logins, conversas ou músicas baixadas. | Não |
| **Instalação Antiga do Windows** | `Windows.old` via `cleanmgr` | Libera vários GB após atualização grande *(permanente)*. | Sim |
| **Reduzir Arquivo de Hibernação** | `powercfg /h /type reduced` | Devolve alguns GB; perde a opção *Hibernar* *(pode ser desfeito)*. | Sim |
| **Drivers Antigos** | `pnputil /delete-driver` (sem `/force`) | Remove versões superadas; pacotes usados por dispositivo ou serviço são mantidos. | Sim |

### 🔵 Rede (4)
| Módulo | Comando | O que melhora | Admin |
| :--- | :--- | :--- | :---: |
| **Limpar Cache DNS** | `ipconfig /flushdns` | Corrige sites que não carregam ou apontam para servidores desatualizados. | Não |
| **Limpar Cache ARP de Rede** | `netsh interface ip delete arpcache` | Resolve conflitos de IP na rede local e melhora o roteamento no Wi-Fi/cabo. | Sim |
| **Renovar Endereço IP** | `ipconfig /release` -> `ipconfig /renew` | Restabelece conexão instável, quedas rápidas ou conflito de IP. | Sim |
| **Resetar Catálogo Winsock** | `netsh winsock reset` | Resolve falhas profundas de conexão causadas por VPNs ou proxies antigos *(requer reinício)*. | Sim |

### 🟣 Sistema e Disco (6)
| Módulo | Comando / Escopo | O que melhora | Admin |
| :--- | :--- | :--- | :---: |
| **Limpar Componentes Antigos (WinSxS)** | `DISM /online /cleanup-image /startcomponentcleanup` | Reduz o tamanho do Windows em `C:` sem afetar atualizações instaladas. | Sim |
| **Reparar Imagem do Windows (DISM)** | `DISM /online /cleanup-image /restorehealth` | Corrige erros ocultos do Windows Update e falhas estruturais do sistema. | Sim |
| **Verificar Arquivos do Sistema (SFC)** | `sfc /scannow` | Previne telas azuis, travamentos e erros em recursos nativos. | Sim |
| **Otimizar Unidades de Disco** | `defrag /C /O` | Executa TRIM automático em SSDs e desfragmentação inteligente em HDs. | Sim |
| **Limpar Erros do Registro (Seguro)** | `HKCU` (`Run`, `AppCompat`, `MuiCache`) | Elimina buscas por programas inexistentes no login e no Explorer, com backup `.reg` automático. | Não |
| **Desligar Sugestões e Anúncios** | `HKCU` (`ContentDeliveryManager`, `Explorer`, `AdvertisingInfo`) | Menos propaganda no Windows *(pode ser desfeito)*. | Não |

### 🟠 Desenvolvedor (4)
| Módulo | Alvo | O que melhora | Admin |
| :--- | :--- | :--- | :---: |
| **Cache do npm** | `%LOCALAPPDATA%\npm-cache\_cacache` | Recupera espaço de projetos Node. | Não |
| **Cache do pip** | `%LOCALAPPDATA%\pip\cache` | Recupera espaço de projetos Python. | Não |
| **Pacotes do NuGet** | `%USERPROFILE%\.nuget\packages` | Recupera espaço de projetos .NET. | Não |
| **Cache do Gradle** | `%USERPROFILE%\.gradle\caches` | Recupera espaço de projetos Java/Android. | Não |

---

## 🏗 Arquitetura e como funciona

```text
Driftweb Optimizer.pyw / .exe
  ├── optimizer/runtime.py    -> Detecta se roda pelo pacote distribuído
  ├── optimizer/comparison.py -> Resumo antes/depois da otimização
  ├── optimizer/driver_store.py -> Identifica drivers superados e não usados
  ├── optimizer/tweaks.py     -> Ajustes reversíveis (hibernação e sugestões)
  ├── optimizer/health.py     -> Consultas de saúde de disco e inicialização
  └── optimizer/app.py         -> Elevação UAC opcional + abre Microsoft Edge em modo --app
        ├── optimizer/server.py           -> Servidor HTTP loopback (127.0.0.1) + SSE em tempo real
        ├── optimizer/controller.py       -> Estado thread-safe, perfis, stream de progresso % e logs
        ├── optimizer/tasks.py            -> Varredura, limpeza segura e execução de comandos Windows
        ├── optimizer/updater.py          -> Verificação de atualizações e instalador nativo
        ├── optimizer/registry_cleaner.py -> Scanner HKCU conservador + backup .reg UTF-16LE
        ├── optimizer/system_info.py      -> Telemetria Windows (RAM, Disco, Lixeira, Pending Reboot)
        └── optimizer/web/                -> Interface Midnight Slate Liquid Glass (HTML/CSS/JS local)
```

### Garantias de segurança implementadas
- **Isolamento local:** o servidor escuta exclusivamente em `127.0.0.1` com porta efêmera e exige token aleatório por sessão (`X-Auth-Token` / `?t=`) em todas as rotas.
- **Proteção de diretórios:** nunca apaga as pastas-raiz (`%TEMP%`, `C:\Windows\Temp`, etc.) e ignora symlinks/junctions (`FILE_ATTRIBUTE_REPARSE_POINT`).
- **Segurança na rede:** em *Renovar Endereço IP*, o comando `ipconfig /renew` é sempre executado após `ipconfig /release`, mesmo em cancelamento.
- **Segurança no Registro:** varre apenas `HKEY_CURRENT_USER`, exige unidade local montada (`X:\`), bloqueia `%SYSTEMROOT%` e caminhos UNC, e **aborta** se o backup `.reg` em `%LOCALAPPDATA%\DriftwebOptimizer\backups\` não puder ser gravado.
- **Script original preservado:** [`LIMPA.BAT`](LIMPA.BAT) permanece intacto no repositório.

---

## 🚀 Como baixar e usar

### Opção 1 — Pacote portátil `.zip` (Recomendado) ou Instalador Windows

<a href="https://github.com/endrigocostaluiz/Driftweb-Optimizer/releases/latest/download/Driftweb-Optimizer-Portable.zip">
  <img src="assets/download-button.svg" alt="Baixar Driftweb Optimizer (.zip) — Última Versão Portátil" width="440" />
</a>

1. Clique no botão acima para baixar **`Driftweb-Optimizer-Portable.zip`** *(ou escolha o instalador **`Driftweb-Optimizer-Setup.exe`** / `SHA256SUMS.txt` em [Releases](https://github.com/endrigocostaluiz/Driftweb-Optimizer/releases/latest))*.
2. Extraia a pasta **`Driftweb Optimizer`** e abra **`Driftweb Optimizer.exe`**, aceitando o prompt do UAC para executar como Administrador *(ou execute **`Driftweb-Optimizer-Setup.exe`** caso prefira instalar em `Program Files\Driftweb Optimizer`)*.
3. Na versão instalada, novas versões exibem o botão **Instalar Atualização** direto no aplicativo, baixam com validação `MZ` + `SHA-256` e atualizam pelo setup nativo do Windows; no portátil `.zip`, o painel exibe aviso com o link direto da Release.

### Opção 2 — Executar direto do código-fonte (Python 3.12+)
```powershell
git clone https://github.com/endrigocostaluiz/Driftweb-Optimizer.git
cd Driftweb-Optimizer
python "Driftweb Optimizer.pyw"
```
Ou dê um duplo clique em `Abrir Driftweb Optimizer.bat`.

### Gerar o pacote portátil localmente
```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_portable.ps1 -Zip
```
Baixa o Python embeddable de python.org (SHA-256 fixado no script), monta `dist_portable\Driftweb Optimizer\` e gera o `.zip` em `dist\`. O instalador é compilado em seguida com o Inno Setup (`scripts\installer.iss`).

---

## 🧪 Testes automatizados

```powershell
python -m unittest discover -s tests -v
```

Os testes cobrem persistência resiliente do `config.json`, cálculo de saúde, decodificação UTF-16LE/UTF-8/CP850, varredura e limpeza segura preservando diretórios-raiz, validações do `RegistryCleaner` (incluindo formato `.reg` UTF-16LE), autenticação HTTP do servidor local e elevação UAC inicial.

---

## Build & Privacy

- **Team roles:**
  - **Committers / Authors / Reviewers / Approvers:** `@endrigocostaluiz` (project maintainer, with GitHub 2FA enabled).
- **Build & release process:** Official binaries are built automatically from tagged commits via GitHub Actions ([`.github/workflows/release.yml`](.github/workflows/release.yml)) with published `SHA256SUMS.txt`.
- **Privacy policy:** This program will not transfer any information to other networked systems unless specifically requested by the user or the person installing or operating it (specifically, checking the GitHub Releases API for application updates). Zero telemetry, zero analytics, and zero adware.

---

## 📄 Licença

Este projeto é distribuído sob a [Licença MIT](LICENSE).
