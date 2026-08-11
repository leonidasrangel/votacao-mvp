# Cadastro de jogadores/times + deploy em produção — o que foi feito

Este documento explica, em detalhe, todas as mudanças de código e as
configurações de infraestrutura feitas para (1) permitir que jogadores e
times sejam cadastrados por uma interface, em vez de ficarem fixos no
código, e (2) colocar a aplicação no ar com HTTPS.

Serve como referência para você continuar o projeto sem precisar reconstruir
esse raciocínio do zero.

---

## 1. Problema de partida

Antes dessas mudanças:

- A lista de jogadores (`JOGADORES`) era uma constante fixa em `app/config.py`.
  Para trocar o elenco, era preciso editar código e reiniciar o servidor.
- Não existia o conceito de "time" em lugar nenhum do sistema.
- A aplicação só rodava localmente, em HTTP puro.

## 2. Visão geral da solução

| Frente | O que mudou |
|---|---|
| Dados | Jogadores e times deixaram de ser fixos e passaram a viver no Redis (o mesmo banco que já guardava os votos), com CRUD completo. |
| Interface | Nova tela `/admin.html`, protegida por senha, para cadastrar/editar/excluir jogadores e times. |
| Segurança do cadastro | Autenticação simples por senha (variável de ambiente `ADMIN_SENHA`), exigida só nos endpoints que alteram dados. |
| Hospedagem | Deploy no Render (plataforma paga/gratuita que roda o backend Python + Redis gerenciado), com HTTPS automático — sem precisar mexer em certificado. |

---

## 3. Por que os dados foram parar no Redis (e não em memória Python)

O `README.md` do projeto já deixava claro que a aplicação roda com **múltiplos
processos Uvicorn** (`--workers 4`) para aproveitar vários núcleos de CPU
(contornando o GIL do Python). Cada worker é um processo separado, com sua
própria memória.

Se a lista de jogadores fosse guardada só em uma variável Python em memória,
cada worker teria a sua própria cópia — um cadastro feito por um worker nunca
apareceria nos outros, dependendo de qual processo atendesse cada requisição.
Por isso os dados de cadastro foram colocados no Redis, que já era a peça
central de sincronização entre workers (era usada para os votos e o
placar). Assim, todo cadastro fica consistente entre processos e também
sobrevive a reinícios do servidor.

---

## 4. Mudanças de código, arquivo por arquivo

### 4.1 `app/config.py`

- A constante `JOGADORES` (lista fixa) virou `JOGADORES_SEED` — ela só é
  usada **uma vez**, para popular o Redis na primeira execução (ver seção
  4.2, `migrar_seed_se_vazio`). Depois disso, o cadastro real vive no Redis
  e `JOGADORES_SEED` nunca mais é lido.
- Nova variável `ADMIN_SENHA = os.getenv("ADMIN_SENHA", "admin123")` — senha
  que protege o cadastro. O padrão `"admin123"` só existe para não quebrar
  se alguém esquecer de configurar; **em produção, sempre defina essa
  variável com uma senha forte** (foi definida durante a criação do
  Blueprint no Render — ver seção 6).
- Novas chaves Redis:
  - `CHAVE_JOGADORES` (`jogadores:<partida_id>`) — hash com todos os
    jogadores.
  - `CHAVE_TIMES` (`times:<partida_id>`) — hash com todos os times.
  - `CHAVE_CONTADOR_JOGADORES` / `CHAVE_CONTADOR_TIMES` — contadores usados
    para gerar IDs novos e únicos (via `INCR` do Redis, que é atômico mesmo
    com múltiplos workers escrevendo ao mesmo tempo).

### 4.2 `app/cadastro_repo.py` (novo arquivo)

Camada de acesso a dados para jogadores e times — o "banco de dados" deles,
implementado como hashes do Redis guardando cada jogador/time como um JSON.

Funções principais:

- `migrar_seed_se_vazio()` — roda uma vez, no `startup` da aplicação
  (ver 4.4). Se o hash de jogadores no Redis ainda estiver vazio (primeira
  vez que a aplicação sobe), copia o elenco de `JOGADORES_SEED` para lá.
  Se já existir algo no Redis, não faz nada — por isso é seguro que **todos
  os 4 workers** chamem essa função ao subir: só o primeiro a chegar
  realmente popula os dados.
- `listar_jogadores()` / `listar_times()` — leem todos os registros do
  Redis e devolvem como lista de dicionários (jogadores vêm ordenados por
  número da camisa).
- `criar_jogador(...)` / `criar_time(...)` — geram um novo ID (via
  contador do Redis) e salvam.
- `atualizar_jogador(...)` / `atualizar_time(...)` — substituem o registro
  inteiro (a tela de admin sempre manda todos os campos, então não há
  necessidade de "patch parcial").
- `remover_jogador(...)` — apaga o jogador e também limpa a contagem de
  votos dele no placar (`HDEL` na chave do placar), para não sobrar lixo.
- `remover_time(...)` — apaga o time e, em cascata, **desvincula** (não
  apaga) os jogadores que pertenciam a ele, setando `time_id = null`. Ou
  seja: excluir um time nunca excluir jogadores.

### 4.3 `app/auth.py` (novo arquivo)

Uma única dependência do FastAPI, `exigir_admin`, que:

1. Lê o header HTTP `X-Admin-Senha` de cada requisição.
2. Compara com `ADMIN_SENHA` usando `secrets.compare_digest` (comparação em
   tempo constante, evita um tipo de ataque de "timing" para descobrir a
   senha por tentativa e erro).
3. Se não bater, retorna `401 Unauthorized`.

Essa dependência é aplicada só nos endpoints de escrita (criar/editar/
excluir). Os de leitura (`/api/jogadores`, `/api/times`) continuam públicos,
porque a tela de votação e o dashboard precisam deles sem senha.

### 4.4 `app/main.py`

- No evento de `startup`, antes de começar a escutar o Redis pub/sub, agora
  chama `cadastro_repo.migrar_seed_se_vazio()`.
- `GET /api/jogadores` e `GET /api/times` — passaram a ler do Redis via
  `cadastro_repo`, em vez da constante fixa.
- `POST /api/votar` — a validação de "esse `jogador_id` existe?" agora
  consulta a lista dinâmica de jogadores, em vez da constante fixa.
- Novos endpoints, todos exigindo `Depends(exigir_admin)`:

| Método | Rota | Ação |
|---|---|---|
| `POST` | `/api/admin/verificar-senha` | Só valida a senha (usado pela tela de login do admin). |
| `POST` | `/api/admin/times` | Cria um time. |
| `PUT` | `/api/admin/times/{id}` | Edita um time. |
| `DELETE` | `/api/admin/times/{id}` | Remove um time (desvincula jogadores). |
| `POST` | `/api/admin/jogadores` | Cria um jogador (opcionalmente vinculado a um `time_id`). |
| `PUT` | `/api/admin/jogadores/{id}` | Edita um jogador. |
| `DELETE` | `/api/admin/jogadores/{id}` | Remove um jogador (limpa o placar dele). |

- O middleware que desativa cache do navegador (`Cache-Control: no-store`)
  passou a incluir também `/admin.html`, pelo mesmo motivo das outras
  páginas: garantir que o cadastro exibido esteja sempre atualizado.

### 4.5 `app/redis_client.py`

- `obter_placar()` não recebe mais a lista de jogadores de uma constante
  fixa — busca a lista atual via `cadastro_repo.listar_jogadores()` (import
  feito **dentro da função**, e não no topo do arquivo, para evitar
  import circular: `cadastro_repo` importa `r` deste mesmo arquivo).

### 4.6 `static/admin.html` (novo arquivo)

Tela de cadastro, no mesmo estilo visual das outras páginas (fundo de
gramado, fonte Oswald/Space Mono):

- **Login**: campo de senha que chama `POST /api/admin/verificar-senha`. Se
  certo, a senha fica guardada em `sessionStorage` (some ao fechar a aba) e
  é reenviada em todo request seguinte no header `X-Admin-Senha`. Se algum
  request voltar `401` (senha errada/expirada), a tela de login reaparece.
- **Aba Times**: formulário (nome + cor opcional) e lista dos times já
  cadastrados, cada um com botões Editar/Excluir.
- **Aba Jogadores**: formulário (nome, número, posição, time — dropdown
  alimentado pelos times já cadastrados) e lista dos jogadores, cada um com
  Editar/Excluir.
- Toda a lógica é JavaScript puro (sem framework), consistente com o resto
  do projeto.

### 4.7 `static/index.html` e `static/dashboard.html`

Ajuste pequeno: como agora um jogador pode ter um time, ambas as páginas
passaram a buscar `/api/times` também e exibir o nome do time (quando
existir) junto ao jogador — na tela de votação, como uma etiqueta abaixo da
posição; no dashboard, ao lado da posição, separado por `·`.

---

## 5. Fluxo de dados, de ponta a ponta

```
Admin cadastra jogador em /admin.html
        │  POST /api/admin/jogadores  (header X-Admin-Senha)
        ▼
cadastro_repo.criar_jogador() grava no Redis (hash "jogadores:<partida>")
        │
        ▼
GET /api/jogadores (sem senha) já devolve o jogador novo
        │
        ├──► static/index.html (tela de votação) mostra o jogador
        └──► static/dashboard.html (placar) mostra o jogador
```

Como o Redis é compartilhado por todos os workers do Uvicorn, um cadastro
feito por qualquer um deles fica visível para todos imediatamente — sem
precisar reiniciar nada.

---

## 6. Deploy em produção (Render)

### 6.1 Por que Render, e não outra coisa

Foi cogitado usar Supabase (backend) + Netlify (frontend), mas isso exigiria
reescrever a aplicação inteira: trocar o Redis + script Lua (que garante
"um voto por pessoa" de forma atômica) por Postgres, e trocar o WebSocket
próprio (`/ws/resultado`) pelo Realtime do Supabase — Netlify não sustenta
conexões WebSocket de longa duração.

O Render foi escolhido porque hospeda a aplicação **exatamente como ela é**
(FastAPI + Redis, com WebSocket funcionando), e dá HTTPS automático em um
domínio `*.onrender.com`, sem precisar gerar/instalar certificado.

### 6.2 `render.yaml` (novo arquivo, na raiz do projeto)

É o "blueprint": descreve a infraestrutura como código, para o Render criar
tudo de uma vez ao conectar o repositório.

```yaml
services:
  - type: web
    name: votacao-mvp
    runtime: python
    plan: free
    buildCommand: pip install -r requirements.txt
    startCommand: uvicorn app.main:app --host 0.0.0.0 --port $PORT
    envVars:
      - key: REDIS_URL
        fromService:
          type: keyvalue
          name: votacao-redis
          property: connectionString
      - key: PARTIDA_ID
        value: final-2026
      - key: ADMIN_SENHA
        sync: false

  - type: keyvalue
    name: votacao-redis
    plan: free
    maxmemoryPolicy: noeviction
    ipAllowList:
      - source: 0.0.0.0/0
        description: liberar acesso ao web service do Render
```

Explicando cada parte:

- **`votacao-mvp` (`type: web`)**: o serviço que roda `app/main.py`.
  `runtime: python` diz ao Render para instalar dependências com pip
  (`buildCommand`) e depois rodar o Uvicorn (`startCommand`). A porta não é
  fixa — o Render injeta a porta certa na variável `$PORT` em tempo de
  execução.
- **`REDIS_URL` via `fromService`**: em vez de colar a URL do Redis à mão,
  o Render resolve automaticamente o endereço interno do serviço
  `votacao-redis` e injeta como variável de ambiente — o mesmo mecanismo
  que `app/config.py` já usava (`os.getenv("REDIS_URL", ...)`).
- **`ADMIN_SENHA` com `sync: false`**: marca a variável como "secreta,
  definida manualmente". Isso faz o Render perguntar o valor uma única vez,
  na hora de criar o Blueprint pela interface — o valor nunca fica exposto
  no `render.yaml` nem no Git.
- **`votacao-redis` (`type: keyvalue`)**: é como o Render chama hoje o
  serviço de Redis gerenciado (`redis` é um apelido antigo do mesmo tipo).
  `maxmemoryPolicy: noeviction` evita que o Redis apague votos silenciosamente
  se a memória (limitada, no plano grátis) ficar cheia — prefere dar erro a
  perder dado. `ipAllowList` com `0.0.0.0/0` libera o acesso (obrigatório
  preencher esse campo; como o Redis não fica exposto publicamente por
  padrão nesse tipo de serviço, e só o web service o acessa pela rede
  interna, isso não expõe o banco à internet).

### 6.3 Passo a passo que foi feito no dashboard do Render

(Essa parte só pode ser feita por quem tem a conta — eu não tenho acesso.)

1. Login no [render.com](https://render.com) com a conta do GitHub.
2. **New → Blueprint** → selecionar o repositório
   `leonidasrangel/votacao-mvp`.
3. Render leu o `render.yaml` e propôs os dois serviços (`votacao-mvp` e
   `votacao-redis`).
4. Na criação, foi pedido o valor de `ADMIN_SENHA` (por causa do
   `sync: false`) — foi definida uma senha de produção ali.
5. Clicado em **Apply** — Render buildou e subiu os dois serviços.

### 6.4 Problema encontrado no primeiro deploy, e a correção

O primeiro deploy **falhou** com este erro (resumo do log):

```
==> Using Python version 3.14.3 (default)
...
Collecting pydantic-core==2.23.4
  Preparing metadata (pyproject.toml): finished with status 'error'
  ...
  error: failed to create directory `/usr/local/cargo/registry/cache/...`
  Caused by: Read-only file system (os error 30)
  💥 maturin failed
```

**Causa**: o Render usa Python 3.14.3 por padrão (versão bem nova). O
`pydantic-core` (dependência do `pydantic==2.9.2`, fixado no
`requirements.txt`) é escrito em Rust — normalmente o pip baixa um binário
já compilado ("wheel") para a versão do Python em uso, mas ainda não existe
um wheel pronto para Python 3.14. Sem o wheel, o pip tentou **compilar do
zero** usando o compilador Rust (`cargo`/`maturin`) — e essa compilação
falhou porque o ambiente de build do Render tem parte do sistema de
arquivos em modo somente-leitura (onde o Cargo tentava gravar cache).

**Correção**: arquivo `.python-version` na raiz do projeto, com o conteúdo
`3.13.1` — a mesma versão já usada no `.venv` local, onde o `pydantic-core`
já tem wheel pronta (não precisa compilar nada). O Render lê esse arquivo e
usa a versão especificada em vez do padrão.

Depois desse commit (`0649270`) e novo push, o deploy seguinte funcionou:

```
==> Using Python version 3.13.1 (pinned)
...
==> Your service is live 🎉
==> Available at your primary URL https://votacao-mvp.onrender.com
```

### 6.5 Deploy automático

O Render está configurado para redeploy automático a cada `git push` na
branch `main` — não é preciso repetir os passos manuais do dashboard depois
da primeira vez. Basta commitar e dar push (via `git push origin main`; a
autenticação por senha simples do GitHub não funciona mais, é preciso estar
logado via Git Credential Manager ou usar um token).

---

## 7. URLs, credenciais e limitações do plano grátis

| Item | Valor |
|---|---|
| Votação | `https://votacao-mvp.onrender.com/` |
| Placar ao vivo | `https://votacao-mvp.onrender.com/dashboard.html` |
| Cadastro (admin) | `https://votacao-mvp.onrender.com/admin.html` |
| Senha do admin | a que foi definida na criação do Blueprint (não é `admin123` — esse é só o padrão de desenvolvimento local) |

Limitações do plano gratuito do Render que valem lembrar:

- O **web service dorme** depois de ~15 minutos sem receber requisições, e
  a próxima leva uns 30-60s para "acordar". Para um evento ao vivo, acesse
  a URL alguns minutos antes para a instância já estar ativa.
- O **Redis grátis tem pouca memória** — suficiente para o volume de votos
  de um evento (dezenas a ~130 pessoas), mas não é ilimitado.
- O deploy grátis sobe com `WEB_CONCURRENCY=1` (um único worker), porque o
  plano grátis tem CPU limitada — o suporte a múltiplos workers que a
  aplicação já tinha continua funcionando, mas só é aproveitado de verdade
  se/quando migrar para um plano pago com mais CPU.

---

## 8. O que ficou de fora (possíveis próximos passos)

- **Ambiente local vs. produção têm Redis diferentes**: o cadastro feito
  localmente (`docker compose up -d`) não aparece em produção, e
  vice-versa — são bancos separados. Se quiser popular a produção com o
  mesmo elenco testado localmente, é preciso cadastrar de novo pelo
  `/admin.html` de produção (ou escrever um script de migração, se fizer
  sentido no futuro).
- **Bug visual pré-existente, não relacionado a essas mudanças**: em
  `static/index.html`, o nome do jogador aparece em texto escuro sobre o
  card escuro, porque o elemento é um `<button>` e o navegador aplica uma
  cor padrão por cima da herdada do `body`. Já existia antes dessas
  mudanças; não foi mexido para não sair do escopo do que foi pedido.
