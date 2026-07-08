"""
Lê os relatórios JSON do Vegeta (um arquivo por taxa testada) e monta uma
tabela única: taxa alvo x throughput real x latência (p50/p95/p99) x % sucesso.

Essa tabela é o que efetivamente vai pro relatório da disciplina como
"curva de capacidade" do sistema.

Uso:
    python resumir_resultados.py resultados/relatorio_*rps.json
"""
import csv
import json
import re
import sys

NS_PARA_MS = 1_000_000


def carregar(caminho):
    with open(caminho) as f:
        dados = json.load(f)

    taxa_alvo = re.search(r"relatorio_(\d+)rps", caminho).group(1)
    lat = dados["latencies"]
    return {
        "taxa_alvo_rps": int(taxa_alvo),
        "throughput_real_rps": round(dados["throughput"], 1),
        "p50_ms": round(lat["50th"] / NS_PARA_MS, 1),
        "p95_ms": round(lat["95th"] / NS_PARA_MS, 1),
        "p99_ms": round(lat["99th"] / NS_PARA_MS, 1),
        "max_ms": round(lat["max"] / NS_PARA_MS, 1),
        "sucesso_pct": round(dados["success"] * 100, 2),
        "total_requisicoes": dados["requests"],
    }


def main():
    caminhos = sorted(sys.argv[1:], key=lambda c: int(re.search(r"relatorio_(\d+)rps", c).group(1)))
    linhas = [carregar(c) for c in caminhos]

    colunas = list(linhas[0].keys())

    print("\n" + " | ".join(f"{c:>18}" for c in colunas))
    print("-" * (21 * len(colunas)))
    for linha in linhas:
        print(" | ".join(f"{linha[c]:>18}" for c in colunas))

    saida_csv = "resultados/tabela_final.csv"
    with open(saida_csv, "w", newline="") as f:
        escritor = csv.DictWriter(f, fieldnames=colunas)
        escritor.writeheader()
        escritor.writerows(linhas)

    print(f"\nTabela salva em: {saida_csv} (abra no Excel/Sheets pra montar o gráfico do relatório)")


if __name__ == "__main__":
    main()
