// ============================================================================
// energy_cfs (v2) - cifra N_BLOCKS blocos de 64 B com entradas pseudoaleatorias
// determinadas por SEED; imprime o contador de ciclos antes/depois do laco e um
// checksum do texto cifrado (SW e HW com o mesmo SEED/N devem imprimir o mesmo).
//
//    make image MODE=SW|HW  NBLOCKS=1|8|15  SEED=1..k
//
// Fora da janela medida (c0..c1): geracao de chave/nonce/texto claro (xorshift)
// e a impressao pela UART. Dentro da janela: so a cifragem (keystream + XOR).
// ============================================================================
#include <neorv32.h>
#include "chacha20_sw.h"

#ifndef BAUD_RATE
#define BAUD_RATE 1000000
#endif
#ifndef N_BLOCKS
#define N_BLOCKS 8
#endif
#ifndef SEED
#define SEED 1
#endif
#if !defined(MODE_SW) && !defined(MODE_HW)
#error "Defina MODE=SW ou MODE=HW no make"
#endif

#define CFS_KEY     0
#define CFS_NONCE   8
#define CFS_COUNTER 11
#define CFS_CTRL    12
#define CFS_STATUS  13
#define CFS_BLOCK   14
#define CFS_STATUS_DONE (1u << 1)

static uint32_t pt[N_BLOCKS * 16];   // texto claro
static uint32_t ct[N_BLOCKS * 16];   // texto cifrado
static uint32_t rng_state;

static uint32_t xorshift32(void) {
  uint32_t x = rng_state;
  x ^= x << 13;
  x ^= x >> 17;
  x ^= x << 5;
  rng_state = x;
  return x;
}

#ifdef MODE_HW
static void cfs_block(const uint32_t key[8], const uint32_t nonce[3], uint32_t counter, uint32_t out[16]) {
  int i;
  for (i = 0; i < 8; i++) NEORV32_CFS->REG[CFS_KEY + i] = key[i];
  for (i = 0; i < 3; i++) NEORV32_CFS->REG[CFS_NONCE + i] = nonce[i];
  NEORV32_CFS->REG[CFS_COUNTER] = counter;
  NEORV32_CFS->REG[CFS_CTRL] = 1u;
  while ((NEORV32_CFS->REG[CFS_STATUS] & CFS_STATUS_DONE) == 0) { }
  for (i = 0; i < 16; i++) out[i] = NEORV32_CFS->REG[CFS_BLOCK + i];
}
#endif

int main(void) {
  uint32_t key[8], nonce[3], ks[16];
  uint32_t c0, c1, chk = 0;
  int b, i;

  neorv32_uart0_setup(BAUD_RATE, 0);

  // entradas (fora da janela medida)
  rng_state = 0x9E3779B9u ^ ((uint32_t)SEED * 0x01000193u);
  for (i = 0; i < 8; i++) key[i] = xorshift32();
  for (i = 0; i < 3; i++) nonce[i] = xorshift32();
  for (i = 0; i < N_BLOCKS * 16; i++) pt[i] = xorshift32();

  // janela medida: so a cifragem
  c0 = (uint32_t)neorv32_cpu_get_cycle();
  for (b = 0; b < N_BLOCKS; b++) {
#ifdef MODE_HW
    cfs_block(key, nonce, 1u + (uint32_t)b, ks);
#else
    chacha20_block_sw(key, nonce, 1u + (uint32_t)b, ks);
#endif
    for (i = 0; i < 16; i++) ct[b * 16 + i] = pt[b * 16 + i] ^ ks[i];
  }
  c1 = (uint32_t)neorv32_cpu_get_cycle();

  // checksum (fora da janela)
  for (i = 0; i < N_BLOCKS * 16; i++) chk = ((chk << 1) | (chk >> 31)) ^ ct[i];

#ifdef MODE_HW
  neorv32_uart0_printf("MODE=HW N=%u S=%u c0=%u c1=%u k=%x\n", (uint32_t)N_BLOCKS, (uint32_t)SEED, c0, c1, chk);
#else
  neorv32_uart0_printf("MODE=SW N=%u S=%u c0=%u c1=%u k=%x\n", (uint32_t)N_BLOCKS, (uint32_t)SEED, c0, c1, chk);
#endif
  while (1) { }
  return 0;
}
