# Votação em Tempo Real — Melhor da Partida

Sistema web para votação do "melhor jogador da partida", pensado para rodar na
rede local do IF Sudeste MG — Campus Rio Pomba, com 30 a 130 pessoas votando
simultaneamente no apito final.

## Arquitetura (visão geral)

```
[Celulares na arquibancada] --HTTP-- FastAPI (N workers Uvicorn) --async-- Redis
                                            |                          (INCR atômico
                                       WebSocket                        + set de votantes)
                                            |
                              Dashboard telão (tempo real)
```

Decisões de projeto e o conceito de sistemas distribuídos/paralelos por trás de cada uma:

| Decisão | Conceito aplicado |
|---|---|
| Redis com script Lua para votar | **Exclusão mútua distribuída** sem lock explícito no código — check-and-increment atômico resolve a condição de corrida clássica de votos duplicados |
| Vários workers Uvicorn (`--workers N`) | **Paralelismo real** entre processos (contorna o GIL), todos compartilhando o mesmo estado via Redis |
| Redis Pub/Sub entre os workers | **Sincronização entre processos independentes** — cada worker só sabe dos WebSockets que ele mesmo aceitou, então o evento de voto é replicado via pub/sub para todos "verem" a atualização |
| FastAPI assíncrono (`async def`) | **Concorrência via I/O não-bloqueante** — enquanto um voto espera resposta do Redis, o worker atende outras requisições |
| `SADD` (idempotência) antes do `HINCRBY` | Garantia de **exactly-once** por eleitor mesmo sob concorrência |

## Rodando localmente

```bash
# 1. Suba o Redis
docker compose up -d

# 2. Instale as dependências
python -m venv .venv && source .venv/bin/activate   # (no Windows: .venv\Scripts\activate)
pip install -r requirements.txt

# 3. Rode com múltiplos workers (paralelismo entre processos)
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4
```

Depois abra, na rede do IF:
- `http://<ip-da-maquina>:8000/` → tela de votação (celular de cada pessoa)
- `http://<ip-da-maquina>:8000/dashboard.html` → placar ao vivo (telão)
- `http://<ip-da-maquina>:8000/admin.html` → cadastro de jogadores e times

> Descubra o IP da máquina na rede local com `ip addr` (Linux) ou `ipconfig` (Windows) e garanta que a porta 8000 esteja liberada no firewall.

### Cadastro de jogadores e times

Jogadores e times não são mais fixos no código: ficam salvos no Redis e são
editados pela tela `/admin.html`, protegida por senha. Defina a senha antes de
subir o servidor (o padrão `admin123` é só para desenvolvimento local):

```bash
export ADMIN_SENHA="uma-senha-forte"   # no Windows: $env:ADMIN_SENHA = "uma-senha-forte"
```

O sistema sobe **sem nenhum jogador ou time cadastrado**: quem monta o elenco é
o administrador, pela tela `/admin.html`. Enquanto não houver ninguém cadastrado,
a votação e o placar mostram "Nenhum jogador cadastrado ainda".

A tela de cadastro é responsiva: no desktop mostra formulário e tabela lado a
lado; no celular a tabela vira uma lista de cartões, com busca por nome/posição
e filtro por time.

#### Foto do jogador e brasão do time

Cada jogador tem uma **foto** e cada time um **brasão**, e os dois aceitam duas
formas de cadastro:

- **Enviar um arquivo** do computador ou do celular (botão "Enviar foto" /
  "Enviar imagem"). Antes de subir, o próprio navegador reduz a imagem para no
  máximo 512px de lado — uma foto de 4 MB tirada no celular chega ao servidor
  com poucas dezenas de KB. Formatos aceitos: JPEG, PNG e WebP.
- **Colar um endereço** `http://` ou `https://` de uma imagem já hospedada em
  outro lugar (opção "ou usar um endereço da web").

As imagens enviadas ficam no Redis, junto com o resto do cadastro, e são
servidas em `/api/fotos/<id>`. Guardar em disco não funcionaria: o app roda com
vários workers e, no Render, o sistema de arquivos é apagado a cada deploy.
Trocar ou excluir a imagem apaga a antiga automaticamente, então o Redis não
acumula lixo.

A foto é exibida num avatar circular na votação, no placar e no cadastro; o
brasão aparece ao lado do nome do time, no lugar do pontinho colorido. Quando
não há foto — ou quando um endereço externo deixa de responder — o avatar volta
a mostrar o **número da camisa**, sem quebrar o layout.

### Aparência

As três telas compartilham `static/estilo.css`, onde ficam as variáveis de cor,
a tipografia e os componentes comuns. Cada HTML mantém em `<style>` apenas o que
é exclusivo dele. Para mudar o visual do sistema inteiro, comece pelo bloco
`:root` dessa folha.

> As fontes vêm do Google Fonts. Se a rede do evento estiver sem internet, o
> navegador cai para as fontes do sistema declaradas no fallback — a página
> continua legível, apenas com outro desenho de letra.

## Testes de carga (k6)

Instale o k6: https://k6.io/docs/get-started/installation/

### 1. Simulação do pico real (30–130 eleitores no apito final)

```bash
k6 run -e BASE_URL=http://<ip-da-maquina>:8000 load_test/pico_de_votos.js
```

O script sobe gradualmente até 130 usuários virtuais simultâneos e sustenta o
pico por 20s — exatamente o cenário de "todo mundo vota ao mesmo tempo quando
o juiz apita o fim do jogo". Métricas-chave no relatório final do k6:

- `http_req_duration` (p95 / p99) → latência sob pico. Threshold definido: **p95 < 300ms, p99 < 800ms**.
- `http_reqs` (rate) → throughput (req/s) sustentado durante o pico.
- `http_req_failed` → taxa de erro (deve ficar abaixo de 1%).

Se os thresholds falharem, o k6 retorna código de saída ≠ 0 — bom para incluir
num pipeline/relatório da disciplina mostrando "passou/não passou" sob carga.

### 2. Prova de que não existe voto duplicado sob concorrência

```bash
k6 run -e BASE_URL=http://<ip-da-maquina>:8000 load_test/teste_condicao_de_corrida.js
```

Dispara 50 requisições simultâneas com o **mesmo** eleitor. Depois do teste,
confira no Redis que só existe 1 voto contabilizado para esse eleitor:

```bash
docker compose exec redis redis-cli SISMEMBER votantes:final-2026 eleitor-teste-condicao-de-corrida
docker compose exec redis redis-cli HGET placar:final-2026 10
```

Esse teste é o que efetivamente demonstra, na prática, que a exclusão mútua
funciona — ótimo ponto para a apresentação/relatório.

## Por que k6 e não Vegeta

O k6 foi escolhido porque:
- `ramping-vus` modela o comportamento real do evento (poucos votos durante o
  jogo, pico no apito final), o que o Vegeta — focado em taxa fixa de
  requisições — não faz com a mesma naturalidade.
- Métricas de latência em percentis (p95/p99) e thresholds programáveis vêm
  prontos, sem precisar processar a saída manualmente.
- Suporta cenários com múltiplos comportamentos de VU no mesmo teste (dá pra
  evoluir facilmente para "alguns tentam votar 2x", "alguns têm rede ruim", etc.)

## Usando k6 e Vegeta juntos (curva de capacidade + validação do cenário real)

Os dois têm papéis diferentes e complementares:

- **Vegeta** dispara uma **taxa fixa e precisa** de req/s (ex: exatamente 100
  req/s) por um tempo determinado. Serve pra responder: *"qual é o limite de
  req/s que meu servidor aguenta antes da latência degradar?"*
- **k6** simula o **comportamento realista** do evento (rampa de usuários,
  pico, sustentação). Serve pra responder: *"o cenário real de 130 pessoas
  votando no apito final passa no critério de aceite?"*

### Passo 1 — instalar o Vegeta

- **Windows**: baixe o binário em https://github.com/tsenart/vegeta/releases
  (arquivo `.zip`, extraia o `vegeta.exe` e coloque numa pasta do seu `PATH`),
  ou rode via WSL: `sudo apt install -y golang-go && go install github.com/tsenart/vegeta@latest`
- **Mac**: `brew install vegeta`
- **Linux**: baixe o binário do link acima ou compile com Go

### Passo 2 — rodar a varredura de taxas (curva de capacidade)

Com o servidor no ar, rode (Git Bash, WSL ou Linux/Mac):

```bash
cd load_test/vegeta
./sweep.sh http://localhost:8000
```

Isso testa 10, 30, 60, 100 e 150 req/s (20s cada), gera:
- `resultados/relatorio_<taxa>rps.txt` — relatório legível por taxa
- `resultados/grafico_<taxa>rps.html` — gráfico de latência ao longo do tempo
- `resultados/tabela_final.csv` — tabela consolidada (taxa x throughput real x p50/p95/p99 x % sucesso) pronta pra virar gráfico no relatório da disciplina

### Passo 3 — rodar o k6 pro cenário real (já documentado acima)

```bash
k6 run -e BASE_URL=http://localhost:8000 pico_de_votos.js
```

### Como interpretar os dois juntos no relatório

Compare o req/s real que o k6 gerou durante o pico (aparece no resumo final
do k6, campo `http_reqs`) com a tabela do Vegeta: se esse número está bem
abaixo da taxa onde a Vegeta mostrou a latência degradando, você tem **margem
de segurança** comprovada — ótimo argumento pra conclusão do trabalho.

## Escalando além de uma máquina (próximo passo, se quiser ir além)

Hoje a app roda como instância única com múltiplos processos (workers). Se
quiser evoluir para uma arquitetura distribuída "de verdade" depois:
1. Subir 2+ réplicas da app em máquinas/containers diferentes, todas apontando
   para o mesmo Redis.
2. Colocar um balanceador (Nginx/Traefik) na frente.
3. O pub/sub do Redis já garante que o dashboard sincroniza entre réplicas —
   nenhuma mudança de código necessária nesse ponto.
