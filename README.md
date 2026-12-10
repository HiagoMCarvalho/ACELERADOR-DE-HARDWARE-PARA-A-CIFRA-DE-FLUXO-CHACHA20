# Acelerador de hardware para a cifra de fluxo ChaCha20

Códigos do Trabalho de Conclusão de Curso de Engenharia de Computação da Univasf, de Hiago Moura Carvalho, orientado pelo Prof. Dr. Jairson Barbosa Rodrigues.

O trabalho projeta um acelerador de hardware para o ChaCha20 em VHDL, integrado ao processador RISC-V NEORV32 por meio do Subsistema de Funções Customizadas (CFS), em uma FPGA Altera Cyclone IV EP4CE6E22C8. O acelerador é comparado com uma implementação em software executada no mesmo processador, em tempo de execução, medido pela contagem de ciclos, e em energia, estimada pelo Power Analyzer do Quartus Prime.

## Conteúdo

| Arquivo | Descrição |
| --- | --- |
| `chacha20_core.vhd` | Núcleo do acelerador ChaCha20. Máquina de estados com `IDLE`, `RUN`, `ADD_RESULT` e `WRITE_RESULT`, e um somador e uma unidade XOR/rotação compartilhados. |
| `neorv32_cfs.vhd` | Integração do acelerador ao CFS do NEORV32: registradores de chave, nonce, contador, comando, estado e saída de 16 palavras. |
| `main.c` | Programa de ensaio. Gera as entradas, mede a janela entre `c0` e `c1` e imprime o resultado pela UART. Modo definido por `MODE=SW` ou `MODE=HW`. |
| `chacha20_sw.h` | Implementação em software do bloco ChaCha20. |
| `run_experiment.py` | Automação dos ensaios: gera a imagem do programa, compila no Quartus, simula com o GHDL, estima a potência e grava os resultados em CSV. Aceita `--repeat K` para repetições. |

## Observações

- Os arquivos VHDL fazem parte de um projeto maior baseado no [NEORV32](https://github.com/stnolting/neorv32). Este repositório contém apenas os arquivos desenvolvidos ou modificados neste trabalho, e não o NEORV32 completo.
- `neorv32_cfs.vhd` substitui o arquivo de mesmo nome em `rtl/core/` do NEORV32, e `chacha20_core.vhd` é adicionado à biblioteca `neorv32` no projeto do Quartus.
- `main.c` e `chacha20_sw.h` ficam em um diretório de exemplo em `sw/example/` do NEORV32.
- O trabalho completo cita esta versão do repositório como `v1.0`.

