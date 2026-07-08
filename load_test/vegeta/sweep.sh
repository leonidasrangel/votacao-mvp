#!/usr/bin/env bash
# Varredura de taxas fixas com o Vegeta: descobre em que req/s a latência
# começa a degradar. Rode com o servidor já no ar.
#
# Uso (Linux/Mac/WSL/Git Bash no Windows):
#   cd load_test/vegeta
#   ./sweep.sh http://localhost:8000
#
set -e

HOST="${1:-http://localhost:8000}"
DURACAO="20s"
TAXAS=(10 30 60 100 150)   # req/s testados -- ajuste conforme seu evento (30-130 votantes)

mkdir -p resultados

for taxa in "${TAXAS[@]}"; do
  echo ""
  echo "=== Taxa fixa: ${taxa} req/s por ${DURACAO} ==="

  requisicoes_previstas=$((taxa * 20 + 100))
  python3 gerar_targets.py --host "$HOST" --quantidade "$requisicoes_previstas" > "resultados/targets_${taxa}rps.json"

  vegeta attack -targets="resultados/targets_${taxa}rps.json" -format=json -rate="${taxa}/1s" -duration="${DURACAO}" \
    | vegeta encode > "resultados/bruto_${taxa}rps.json"

  vegeta report -type=text "resultados/bruto_${taxa}rps.json" | tee "resultados/relatorio_${taxa}rps.txt"
  vegeta report -type=json "resultados/bruto_${taxa}rps.json" > "resultados/relatorio_${taxa}rps.json"
done

echo ""
echo "Consolidando tabela final (rate x latência x sucesso)..."
python3 resumir_resultados.py resultados/relatorio_*rps.json

echo ""
echo "Gráficos individuais (latência ao longo do tempo) disponíveis em resultados/*.html"
for taxa in "${TAXAS[@]}"; do
  vegeta plot "resultados/bruto_${taxa}rps.json" > "resultados/grafico_${taxa}rps.html"
done
