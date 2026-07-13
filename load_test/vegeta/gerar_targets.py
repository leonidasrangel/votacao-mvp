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
