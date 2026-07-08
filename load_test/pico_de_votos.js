import http from 'k6/http';
import { check, sleep } from 'k6';
import { randomString } from 'https://jslib.k6.io/k6-utils/1.2.0/index.js';

// Aponte para o IP/hostname da máquina rodando a aplicação na rede do IF.
// Ex.: k6 run -e BASE_URL=http://192.168.0.42:8000 load_test/pico_de_votos.js
const BASE_URL = __ENV.BASE_URL || 'http://localhost:8000';

// IDs de jogadores devem bater com app/config.py
const JOGADORES_IDS = ['10', '7', '1', '5'];

export const options = {
  scenarios: {
    pico_apito_final: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '15s', target: 15 },   // torcida chegando / votos esparsos durante o jogo
        { duration: '10s', target: 130 },  // APITO FINAL: todo mundo vota junto
        { duration: '20s', target: 130 },  // sustenta o pico (130 pessoas votando)
        { duration: '10s', target: 0 },    // esvaziamento
      ],
      gracefulRampDown: '5s',
    },
  },
  thresholds: {
    // Critério de aceite do projeto: latência não pode "explodir" no pico.
    'http_req_duration': ['p(95)<300', 'p(99)<800'],
    'http_req_failed': ['rate<0.01'],
  },
};

export default function () {
  // Cada VU/iteração é um "eleitor" diferente -> testa o caminho feliz (voto aceito).
  const eleitorId = `carga-${__VU}-${__ITER}-${randomString(8)}`;
  const jogadorId = JOGADORES_IDS[Math.floor(Math.random() * JOGADORES_IDS.length)];

  const payload = JSON.stringify({ jogador_id: jogadorId, eleitor_id: eleitorId });
  const params = { headers: { 'Content-Type': 'application/json' } };

  const resposta = http.post(`${BASE_URL}/api/votar`, payload, params);

  check(resposta, {
    'voto aceito (200)': (r) => r.status === 200,
    'latencia < 500ms': (r) => r.timings.duration < 500,
  });

  sleep(Math.random() * 0.5); // pequena variação, evita todo mundo bater no mesmo milissegundo
}
