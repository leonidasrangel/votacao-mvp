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
  > Superado pela seção 16: o seed foi removido e o sistema passou a subir com
  > o cadastro vazio.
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
  **(Resolvido na etapa seguinte — ver seção 12.4.)**

---
---

# Redesenho das telas + CRUD responsivo + foto dos jogadores

Segunda etapa de trabalho, documentada a partir da seção 9. O objetivo aqui foi
de interface: deixar o cadastro utilizável no celular e enxugar o visual das
telas públicas, acrescentando a possibilidade de exibir a foto de cada jogador.

## 9. Problema de partida

Depois que o cadastro passou a funcionar, três limitações ficaram evidentes:

1. **O CSS estava duplicado inline nas três telas.** `index.html`,
   `dashboard.html` e `admin.html` traziam, cada uma, seu próprio bloco
   `<style>` com um `:root` parecido — mas já não idêntico. O `dashboard.html`
   usava um fundo chapado (`--fundo:#081712`) enquanto as outras duas usavam o
   gramado listrado, e as variáveis de cor tinham nomes diferentes entre os
   arquivos. Qualquer ajuste visual exigia editar três lugares, e as cópias
   continuariam divergindo.
2. **O cadastro não era usável no celular.** A lista de jogadores era uma
   sequência de blocos `.item` com `justify-content: space-between`: com nome,
   número, posição e dois botões na mesma linha, tudo se espremia numa tela
   estreita. Administrar o elenco pelo telefone, à beira da quadra, era
   inviável.
3. **Não havia como identificar visualmente o jogador.** A tela de votação
   mostrava apenas número, nome e posição. Para quem está na arquibancada e não
   decorou a numeração, isso dificulta reconhecer em quem votar.

## 10. Visão geral da solução

| Frente | O que mudou |
|---|---|
| Estilo | Nova folha compartilhada `static/estilo.css`; as três telas passaram a carregá-la e mantêm inline apenas o que é exclusivo delas. |
| Direção visual | Abandonadas as listras de gramado e o brilho de refletores. Fundo chapado quase preto, superfícies separadas por linhas de 1px, e o dourado reservado ao voto e ao líder do placar. |
| Tipografia | Oswald + Space Mono deram lugar a Barlow + Barlow Condensed — uma única superfamília, com números tabulares para as contagens. |
| CRUD | Formulário e lista lado a lado a partir de 1000px; abaixo disso a tabela vira uma lista de cartões. Somaram-se busca por nome/posição e filtro por time. |
| Foto | Campo `foto_url` no jogador, exibido num avatar circular que cai para o número da camisa quando não há foto (ou quando a URL quebra). |

## 11. Por que a foto era uma URL, e não um upload

> Esta seção descreve a decisão desta etapa. Ela foi revista depois: a seção 16
> explica por que o upload passou a ser possível guardando a imagem no Redis.

Aceitar upload de arquivo exigiria um lugar para guardar os binários, e nenhuma
das peças atuais serve para isso: o Redis é um banco em memória, pensado para
contadores e não para imagens, e o disco do Render no plano grátis é efêmero —
qualquer arquivo enviado desapareceria no próximo restart. Guardar a **URL** de
uma imagem que já está hospedada em outro lugar mantém o custo em zero e não
acrescenta nenhuma peça nova à arquitetura.

A contrapartida é que a foto depende de um endereço externo continuar no ar. Por
isso o avatar foi construído para degradar bem: ver a seção 13.

## 12. Mudanças de código, arquivo por arquivo

### 12.1 `app/config.py`

- Cada item de `JOGADORES_SEED` ganhou a chave `"foto_url": None`, para que o
  elenco inicial já nasça com o formato completo do registro.

Registros antigos, gravados no Redis antes desta mudança, **não** têm a chave.
Isso não quebra nada: o JSON simplesmente volta sem o campo, e o JavaScript
trata `undefined` da mesma forma que `null` — o avatar cai para o número da
camisa. Nenhuma migração de dados foi necessária.

### 12.2 `app/cadastro_repo.py`

- `criar_jogador()` e `atualizar_jogador()` receberam o parâmetro
  `foto_url: Optional[str] = None`, gravado junto com o restante do registro.
- O valor padrão `None` foi mantido de propósito: qualquer chamada existente que
  não passe o argumento continua funcionando.

### 12.3 `app/main.py`

- `JogadorRequest` ganhou o campo `foto_url: Optional[str] = None`.
- Foi acrescentado um `@field_validator` que **só aceita endereços `http://` ou
  `https://`**, convertendo string vazia em `None`. O motivo é concreto: essa
  URL é injetada direto num `<img src>`, e sem a checagem o cadastro viraria uma
  porta de entrada para esquemas como `javascript:` ou `data:`. A validação
  acontece no servidor justamente para não depender do JavaScript da tela.
- As duas rotas de jogador passaram a repassar `dados.foto_url` ao repositório.
- O middleware `sem_cache_em_estaticos` passou a incluir `/estilo.css` na lista
  de caminhos sem cache. Sem isso, a folha de estilo nova ficaria cacheada no
  navegador e as alterações de layout não apareceriam sem um recarregamento
  forçado — exatamente o problema que o middleware já resolvia para os HTMLs.

### 12.4 `static/estilo.css` (novo arquivo)

Concentra tudo que as três telas têm em comum: variáveis de cor, tipografia,
estrutura de página, botões, formulários, avisos, abas, o avatar e a tabela
responsiva. As telas ficaram com blocos `<style>` bem menores, contendo só o que
é específico de cada uma.

Aqui também foi corrigido o **bug visual pré-existente** citado na seção 8: o
`<button>` do cartão de jogador recebeu `color: inherit`, e o nome voltou a usar
a cor de texto do tema em vez da cor padrão que o navegador aplica a botões.

O ponto mais importante do arquivo é a tabela responsiva. Acima de 780px ela é
uma `<table>` normal. Abaixo disso, `thead` some e cada `<tr>` vira um cartão:
as células com o atributo `data-rotulo` passam a exibir o nome da coluna via
`::before`, formando pares rótulo/valor empilhados. É o que permite usar
marcação semântica de tabela no desktop sem sacrificar o celular.

### 12.5 `static/index.html`

- Grade de cartões com `repeat(auto-fill, minmax(150px, 1fr))`: duas colunas no
  celular, quatro ou mais no desktop, sem breakpoint escrito à mão.
- Cada cartão mostra o avatar (foto ou número), nome, posição e o time com um
  ponto na cor cadastrada.
- Depois do voto, o cartão escolhido ganha borda dourada e o selo "Seu voto",
  enquanto os demais ficam esmaecidos. Antes, todos apenas eram desabilitados,
  sem indicar em quem a pessoa havia votado.
- O `localStorage` passou a guardar também `voto_jogador_id`, para que a escolha
  continue destacada se a pessoa recarregar a página.
- Todo texto vindo do banco passou a ser escapado com `escaparHtml()` antes de
  ir para `innerHTML`. Antes, um nome de jogador com HTML dentro era
  interpretado pelo navegador.

### 12.6 `static/dashboard.html`

- Ranking com posição, avatar, nome, posição/time e a contagem de votos em
  números tabulares — o dígito não "dança" quando o valor muda.
- A barra proporcional ao líder virou um pseudo-elemento (`::before`) em vez de
  uma `<div>` filha; a seção 14 explica por quê.
- Só o líder recebe o dourado, e apenas quando já tem pelo menos um voto: com o
  placar zerado ninguém aparece destacado.
- Empates são desempatados por nome, para a ordem não oscilar a cada
  atualização.
- Mesmo tratamento de escape de HTML do `index.html`.

### 12.7 `static/admin.html`

- Layout em duas colunas a partir de 1000px — formulário à esquerda (fixo na
  rolagem, via `position: sticky`) e lista à direita. Abaixo disso, tudo empilha.
- As listas viraram `<table>` de verdade, com cabeçalho, e usam a regra
  responsiva descrita em 12.4.
- A tabela de times mostra a cor cadastrada e **quantos jogadores cada time
  tem** — informação que antes não existia em lugar nenhum.
- A tabela de jogadores ganhou **busca** por nome ou posição e **filtro por
  time**, com um contador que mostra "X de Y" quando há filtro ativo.
- Novo campo de foto, com **pré-visualização ao vivo** dentro do formulário: ao
  colar a URL, o avatar do formulário já mostra o resultado, incluindo a
  mensagem de erro se a imagem não carregar.
- A cor do time deixou de ser um campo de texto solto e virou um par
  `<input type="color">` + campo hexadecimal, sincronizados nos dois sentidos.
- A posição ganhou um `<datalist>` com as opções comuns, mantendo a liberdade de
  digitar qualquer valor.
- Os `onclick="..."` inline foram substituídos por **delegação de eventos**: um
  único listener no documento trata editar/excluir de times e jogadores. Como as
  linhas são recriadas a cada renderização, isso evita reanexar listeners e
  dispensa expor funções no escopo global.

## 13. Como a foto funciona de ponta a ponta

O avatar é montado de forma que o número da camisa esteja **sempre** presente no
HTML, e a foto entre por cima como uma camada absoluta:

```html
<div class="avatar avatar--g avatar--time" style="--cor-time:#2ecc71">
  10
  <img src="https://..." alt="" loading="lazy" onerror="this.remove()">
</div>
```

Daí saem três comportamentos, sem nenhum código condicional extra na tela:

| Situação | O que aparece |
|---|---|
| Jogador com `foto_url` válida | A foto, recortada em círculo por `object-fit: cover`. |
| Jogador sem foto | O número da camisa. |
| URL cadastrada mas quebrada | O `onerror` remove o `<img>` e o número reaparece. |

O terceiro caso é o que torna a escolha por URL externa segura na prática: se o
site que hospeda a foto sair do ar no dia do jogo, a tela não mostra ícone
quebrado nem buraco no layout — ela volta ao número da camisa.

A borda do avatar usa a variável `--cor-time`, preenchida com a cor do time
cadastrada no admin. É o mesmo valor que alimenta os pontinhos coloridos ao lado
do nome do time nas listagens.

## 14. Problemas encontrados durante a implementação, e as correções

Os três apareceram só ao rodar a aplicação e olhar a tela — nenhum deles quebra
o JavaScript nem aparece no console.

### 14.1 A barra do placar desmontava o layout da linha

**Sintoma:** no ranking, a contagem de votos caía numa segunda linha, abaixo do
jogador, e o nome era empurrado para a direita.

**Causa:** a barra proporcional era uma `<div class="barra">` filha da linha,
com `position: absolute` para ficar atrás do conteúdo. Só que logo abaixo havia
a regra `.linha-ranking > * { position: relative; z-index: 1; }`, usada para
colocar o conteúdo na frente da barra. Esse seletor tem especificidade maior e
alcança **todos** os filhos — inclusive a própria barra, devolvendo-a para
`position: relative`. Deixando de ser posicionada de forma absoluta, ela voltou
a ocupar uma célula do grid e deslocou todas as colunas em uma posição.

**Correção:** a barra deixou de ser um elemento filho e virou um pseudo-elemento
`.linha-ranking::before`, com a largura vinda de uma variável CSS
(`style="--largura:73%"`) definida no JavaScript. Pseudo-elemento não é item do
grid, então o conflito desaparece pela raiz em vez de ser remendado com um
seletor mais específico.

### 14.2 Botões no meio do cartão no CRUD em telas pequenas

**Sintoma:** na versão de celular da lista de jogadores, os botões "Editar" e
"Excluir" apareciam entre "Camisa" e "Posição", em vez de ficarem no fim do
cartão.

**Causa:** a primeira versão do cartão usava `grid-template-areas` com três
faixas (`avatar/principal`, `dados`, `acoes`). As células rótulo/valor não
tinham área nomeada e eram posicionadas automaticamente: a primeira ocupava a
faixa livre, e as seguintes criavam linhas implícitas **depois** da faixa de
ações — empurrando os botões para o meio.

**Correção:** o cartão passou a ser `flex-wrap` com `order` explícito (1 avatar,
2 nome, 3 pares rótulo/valor, 4 ações). Com `order`, a posição de cada bloco
independe de quantas células a tabela tem — a mesma regra serve para a tabela de
times, com três colunas, e a de jogadores, com cinco.

### 14.3 Espaço morto acima da grade de votação

**Sintoma:** um vão visível entre o cabeçalho e os cartões enquanto não havia
mensagem de status.

**Causa:** o aviso vazio some por `.aviso:empty { display: none }`, mas ele
estava dentro de um `<div>` invólucro. O invólucro continuava sendo um item do
flex da página e, mesmo com altura zero, consumia mais um `gap` de 28px.

**Correção:** o invólucro foi removido e o `#status` virou filho direto de
`.pagina`. Vazio, ele agora é `display: none` de fato e não gera espaçamento.

## 15. O que ficou de fora

- **Fonte depende de internet.** Barlow é carregada do Google Fonts. Na rede
  local do campus, sem saída para a internet, o navegador cai para a pilha de
  fallback declarada em `--fonte` (Segoe UI / system-ui / Arial). A página fica
  legível e o layout se mantém, mas o desenho das letras muda. Se o evento for
  mesmo offline, vale baixar os arquivos `.woff2` para `static/` e servi-los com
  `@font-face`.
- **A foto continua sendo apenas uma URL.** Não há upload, recorte nem
  redimensionamento; uma imagem muito grande é baixada inteira pelo celular de
  quem vota. Vale orientar quem cadastra a usar imagens pequenas e quadradas.
  > Resolvido na seção 16: passou a existir upload, com redimensionamento feito
  > no navegador antes do envio.
- **As telas têm um único tema (escuro).** A escolha é deliberada — placar
  projetado em telão e ginásio à noite —, mas não há alternância para tema
  claro.
- **A senha do admin continua em `sessionStorage`** e viaja no cabeçalho
  `X-Admin-Senha` a cada requisição. Nada disso mudou nesta etapa; segue valendo
  o que a seção 7 já dizia sobre credenciais.

## 16. Upload de imagens e cadastro começando vazio

Duas mudanças pedidas depois da primeira rodada de uso: poder **enviar um
arquivo** de imagem (em vez de só colar um endereço) e **não vir nada
pré-cadastrado**, deixando o elenco inteiro por conta do administrador.

### 16.1 Onde as imagens são guardadas, e por quê

A seção 11 tinha descartado o upload por falta de lugar para os binários. O
argumento contra o disco continua valendo — no Render o sistema de arquivos é
efêmero e some a cada deploy, e com vários workers cada processo teria a sua
própria cópia. O que mudou foi a leitura sobre o Redis: **uma imagem já reduzida
pelo navegador cabe nele com folga**.

O navegador desenha a imagem escolhida num `<canvas>` de no máximo 512px de
lado e exporta em JPEG (ou PNG, quando o arquivo original é PNG, para preservar
a transparência dos brasões). Na prática, uma foto de celular de vários MB vira
algo entre 4 KB e 30 KB. Um elenco de 30 jogadores fica na casa de 1 MB — cabe
até no plano grátis do Redis no Render, que dá 25 MB.

Como o cliente Redis do projeto usa `decode_responses=True` (tudo entra e sai
como texto), os bytes são guardados em **base64** e decodificados só na hora de
responder o `GET`. O limite de tamanho é checado no servidor mesmo assim: o
redimensionamento do navegador é conveniência, não confiança.

### 16.2 `app/fotos_repo.py` (novo arquivo)

Camada de acesso às imagens, no mesmo espírito de `cadastro_repo.py`:

- `salvar_data_url()` — valida a data URL (`data:image/...;base64,...`), recusa
  tipo fora de JPEG/PNG/WebP, base64 quebrado e conteúdo acima de
  `MAX_FOTO_BYTES`, e grava no hash `fotos:<partida_id>` com um id sorteado
  (`uuid4`).
- `obter_foto()` — devolve `(tipo, bytes)` ou `None`. O id é validado contra
  `^[0-9a-f]{32}$` antes de virar campo de consulta no Redis.
- `remover_foto()` / `remover_foto_substituida()` — apagam a imagem quando o
  jogador/time é excluído ou quando a imagem é trocada por outra. Endereços
  `http(s)` externos são ignorados por essas funções: não são nossos para
  apagar.

O id ser sorteado a cada upload (e nunca reaproveitado) permite responder o
`GET /api/fotos/<id>` com `Cache-Control: immutable` — trocar a foto gera outra
URL, então não existe cache velho para invalidar.

### 16.3 `app/main.py`

- `POST /api/admin/fotos` (protegido por `exigir_admin`) recebe a data URL e
  devolve `{"url": "/api/fotos/<id>"}`. O corpo vai como JSON, e não como
  `multipart/form-data`, para não acrescentar a dependência `python-multipart`
  ao projeto — a imagem já sai do `<canvas>` como data URL de qualquer forma.
- `GET /api/fotos/{foto_id}` é **público**: a votação e o placar precisam
  carregar as fotos sem senha.
- O validador de `foto_url` foi generalizado em `_validar_endereco_de_imagem()`
  e passou a aceitar também o caminho interno `/api/fotos/...`, além de
  `http(s)`. Ele continua recusando `javascript:` e `data:`, que é o motivo de
  existir — a URL vai direto para um `<img src>`.
- `TimeRequest` ganhou `escudo_url`, com a mesma validação.

### 16.4 Cadastro começando vazio

`JOGADORES_SEED` e `migrar_seed_se_vazio()` foram removidos, junto com a
chamada no `startup`. Não há migração: instalações que já rodaram com o seed
continuam com aqueles quatro jogadores no Redis, e o administrador os exclui
pela própria tela de admin.

As três telas já tratavam a lista vazia ("Nenhum jogador cadastrado ainda"), o
que era, por acaso, o único preparo que faltava.

### 16.5 Telas

- `estilo.css` ganhou `.campo-imagem` (a caixa de pré-visualização com os
  botões), `.brasao` / `.brasao-mini` (o escudo do time, com `object-fit:
  contain` — logotipo não pode ser recortado como um rosto) e `.detalhes-url`,
  o `<details>` que esconde o campo de endereço da web sob "ou usar um endereço
  da web". O upload é o caminho principal; a URL virou a alternativa.
- No `admin.html`, uma única função `ligarCampoDeImagem()` monta o trio
  "escolher arquivo / remover / colar endereço" para os dois campos (foto do
  jogador e brasão do time). O `<input type="url">` continua sendo a **fonte da
  verdade**: o upload apenas escreve nele o endereço devolvido pela API, então o
  salvar do formulário não mudou.
- O `<input type="file">` fica escondido por CSS e quem abre o seletor é um
  `.btn` comum — o controle nativo não aceita estilo e destoava do resto.
- `marcaDoTime()`, presente nas três telas, mostra o brasão quando o time tem um
  e cai para o pontinho colorido quando não tem.
