"""
Gera o arquivo targets.json que o Vegeta usa como alvo de ataque.

Cada linha é um voto de um eleitor DIFERENTE (uuid único), para que o teste de
taxa fixa meça o caminho feliz (voto aceito) e não fique poluído por 409s de
eleitores repetidos -- isso é papel do teste de condição de corrida (k6), não
deste aqui.

Uso:
    python gerar_targets.py --host http://localhost:8000 --quantidade 5000 > targets.json
"""
import argparse
import base64
import json
import random
import uuid

JOGADORES_IDS = ["10", "7", "1", "5"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="http://localhost:8000")
    parser.add_argument("--quantidade", type=int, default=5000,
                         help="quantidade de alvos/votos únicos a gerar (gere mais do que rate*duration)")
    args = parser.parse_args()

    for _ in range(args.quantidade):
        payload = {
            "jogador_id": random.choice(JOGADORES_IDS),
            "eleitor_id": f"vegeta-{uuid.uuid4()}",
        }
        corpo_b64 = base64.b64encode(json.dumps(payload).encode()).decode()
        alvo = {
            "method": "POST",
            "url": f"{args.host}/api/votar",
            "body": corpo_b64,
            "header": {"Content-Type": ["application/json"]},
        }
        print(json.dumps(alvo))


if __name__ == "__main__":
    main()
