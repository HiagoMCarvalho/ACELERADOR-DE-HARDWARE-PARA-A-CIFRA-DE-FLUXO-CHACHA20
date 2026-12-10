// ============================================================================
// chacha20_sw.h  -  ChaCha20 em software (bloco de 64 bytes) + vetores de teste
// Sem dependencias do NEORV32: tambem compila em PC (gcc) para teste.
// Convencao igual a do acelerador: palavras de 32 bits "little-endian".
//   key[8], nonce[3], counter -> out[16] (keystream do bloco, RFC 8439 2.3)
// ============================================================================
#ifndef CHACHA20_SW_H
#define CHACHA20_SW_H

#include <stdint.h>

static inline uint32_t cc20_rotl(uint32_t x, int n) {
  return (x << n) | (x >> (32 - n));
}

#define CC20_QR(a, b, c, d) \
  a += b; d ^= a; d = cc20_rotl(d, 16); \
  c += d; b ^= c; b = cc20_rotl(b, 12); \
  a += b; d ^= a; d = cc20_rotl(d, 8);  \
  c += d; b ^= c; b = cc20_rotl(b, 7);

static void chacha20_block_sw(const uint32_t key[8], const uint32_t nonce[3],
                              uint32_t counter, uint32_t out[16]) {
  uint32_t init[16], x[16];
  int i;
  init[0] = 0x61707865u; init[1] = 0x3320646eu;
  init[2] = 0x79622d32u; init[3] = 0x6b206574u;
  for (i = 0; i < 8; i++) init[4 + i] = key[i];
  init[12] = counter;
  for (i = 0; i < 3; i++) init[13 + i] = nonce[i];
  for (i = 0; i < 16; i++) x[i] = init[i];

  for (i = 0; i < 10; i++) {
    CC20_QR(x[0], x[4], x[8],  x[12])
    CC20_QR(x[1], x[5], x[9],  x[13])
    CC20_QR(x[2], x[6], x[10], x[14])
    CC20_QR(x[3], x[7], x[11], x[15])
    CC20_QR(x[0], x[5], x[10], x[15])
    CC20_QR(x[1], x[6], x[11], x[12])
    CC20_QR(x[2], x[7], x[8],  x[13])
    CC20_QR(x[3], x[4], x[9],  x[14])
  }
  for (i = 0; i < 16; i++) out[i] = x[i] + init[i];
}

// ---- Vetores (RFC 8439) ----------------------------------------------------
// Vetor 1: RFC 8439 secao 2.3.2 (chave 00..1f, nonce 00:00:00:09:00:00:00:4a:00:00:00:00, contador 1)
static const uint32_t CC20_V1_KEY[8]   = { 0x03020100u, 0x07060504u, 0x0b0a0908u, 0x0f0e0d0cu,
                                           0x13121110u, 0x17161514u, 0x1b1a1918u, 0x1f1e1d1cu };
static const uint32_t CC20_V1_NONCE[3] = { 0x09000000u, 0x4a000000u, 0x00000000u };
static const uint32_t CC20_V1_CTR      = 1u;
static const uint32_t CC20_V1_EXP[16]  = {
    0xe4e7f110u, 0x15593bd1u, 0x1fdd0f50u, 0xc47120a3u,
    0xc7f4d1c7u, 0x0368c033u, 0x9aaa2204u, 0x4e6cd4c3u,
    0x466482d2u, 0x09aa9f07u, 0x05d7c214u, 0xa2028bd9u,
    0xd19c12b5u, 0xb94e16deu, 0xe883d0cbu, 0x4e3c50a2u
};

// Vetor 2: RFC 8439 apendice A.1 #1 (chave, nonce e contador zerados)
static const uint32_t CC20_V2_KEY[8]   = { 0, 0, 0, 0, 0, 0, 0, 0 };
static const uint32_t CC20_V2_NONCE[3] = { 0, 0, 0 };
static const uint32_t CC20_V2_CTR      = 0u;
static const uint32_t CC20_V2_EXP[16]  = {
    0xade0b876u, 0x903df1a0u, 0xe56a5d40u, 0x28bd8653u,
    0xb819d2bdu, 0x1aed8da0u, 0xccef36a8u, 0xc70d778bu,
    0x7c5941dau, 0x8d485751u, 0x3fe02477u, 0x374ad8b8u,
    0xf4b8436au, 0x1ca11815u, 0x69b687c3u, 0x8665eeb2u
};

#endif // CHACHA20_SW_H
