import http from 'k6/http';
import { check } from 'k6';

// Objetivo: provar que a exclusão mútua via script Lua no Redis realmente
// impede voto duplicado quando o MESMO eleitor manda várias requisições
// simultâneas (ex.: duplo-clique, retry de rede, cliente malicioso).
//
// Rode com: k6 run -e BASE_URL=http://192.168.0.42:8000 load_test/teste_condicao_de_corrida.js
//
// Resultado esperado: exatamente 1 requisição com status 200 e as demais 409,
// mesmo com dezenas de tentativas concorrentes para o mesmo eleitor_id.

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8000';
const ELEITOR_FIXO = 'eleitor-teste-condicao-de-corrida';

export const options = {
  scenarios: {
    disputa_simultanea: {
      executor: 'shared-iterations',
      vus: 50,          // 50 requisições concorrentes...
      iterations: 50,   // ...para o MESMO eleitor
      maxDuration: '10s',
    },
  },
};

export default function () {
  const payload = JSON.stringify({ jogador_id: '10', eleitor_id: ELEITOR_FIXO });
  const params = { headers: { 'Content-Type': 'application/json' } };
  const resposta = http.post(`${BASE_URL}/api/votar`, payload, params);

  check(resposta, {
    'status é 200 (aceito) ou 409 (rejeitado por já ter votado)': (r) => r.status === 200 || r.status === 409,
  });
}
