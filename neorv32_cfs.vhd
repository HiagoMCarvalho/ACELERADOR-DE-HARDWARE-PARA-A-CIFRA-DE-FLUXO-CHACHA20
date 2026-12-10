
-- NEORV32 Custom Functions Subsystem
-- Integracao com o acelerador ChaCha20

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

library neorv32;
use neorv32.neorv32_package.all;

entity neorv32_cfs is
  port (
    clk_i      : in  std_ulogic;
    rstn_i     : in  std_ulogic;

    req_addr_i : in  std_ulogic_vector(15 downto 0);
    req_data_i : in  std_ulogic_vector(31 downto 0);
    req_ben_i  : in  std_ulogic_vector(3 downto 0);
    req_stb_i  : in  std_ulogic;
    req_rw_i   : in  std_ulogic;

    rsp_data_o : out std_ulogic_vector(31 downto 0);
    rsp_ack_o  : out std_ulogic;

    irq_o      : out std_ulogic;

    cfs_in_i   : in  std_ulogic_vector(255 downto 0);
    cfs_out_o  : out std_ulogic_vector(255 downto 0)
  );
end entity;

architecture neorv32_cfs_rtl of neorv32_cfs is

  -- Registradores de entrada:
  -- 0..7  = chave
  -- 8..10 = nonce
  -- 11    = contador
  type cfs_regs_t is array (11 downto 0)
    of std_ulogic_vector(31 downto 0);

  signal cfs_reg_wr : cfs_regs_t;

  -- Sinais do acelerador ChaCha20
  signal core_key     : std_logic_vector(255 downto 0);
  signal core_nonce   : std_logic_vector(95 downto 0);
  signal core_counter : std_logic_vector(31 downto 0);
  signal core_block   : std_logic_vector(511 downto 0);

  signal core_start   : std_logic;
  signal core_busy    : std_logic;
  signal core_done    : std_logic;
  signal done_latched : std_logic;

begin

  -- Conduites externos nao utilizados
  cfs_out_o <= (others => '0');
  irq_o     <= '0';

  -- Montagem da chave de 256 bits
  key_map : for i in 0 to 7 generate
    core_key(32*i+31 downto 32*i)
      <= std_logic_vector(cfs_reg_wr(i));
  end generate;

  -- Montagem do nonce de 96 bits
  nonce_map : for i in 0 to 2 generate
    core_nonce(32*i+31 downto 32*i)
      <= std_logic_vector(cfs_reg_wr(i+8));
  end generate;

  core_counter <= std_logic_vector(cfs_reg_wr(11));

  -- Instancia do nucleo ChaCha20.
  -- O arquivo chacha20_core.vhd deve estar na biblioteca neorv32.
  chacha20_inst : entity neorv32.chacha20_core
    port map (
      clk_i     => std_logic(clk_i),
      rstn_i    => std_logic(rstn_i),
      start_i   => core_start,
      key_i     => core_key,
      nonce_i   => core_nonce,
      counter_i => core_counter,
      block_o   => core_block,
      busy_o    => core_busy,
      done_o    => core_done
    );

  -- Interface de registradores do processador
  host_access : process(rstn_i, clk_i)
    variable word_addr  : integer range 0 to 16383;
    variable block_word : integer range 0 to 15;
    variable read_data  : std_ulogic_vector(31 downto 0);
  begin
    if rstn_i = '0' then
      cfs_reg_wr   <= (others => (others => '0'));
      rsp_data_o   <= (others => '0');
      rsp_ack_o    <= '0';
      core_start   <= '0';
      done_latched <= '0';

    elsif rising_edge(clk_i) then

      word_addr := to_integer(unsigned(req_addr_i(15 downto 2)));
      read_data := (others => '0');

      -- Resposta ao barramento
      rsp_ack_o <= req_stb_i;

      -- O comando de inicio dura um ciclo
      core_start <= '0';

      -- Memoriza a conclusao, pois core_done pode durar apenas um ciclo
      if core_done = '1' then
        done_latched <= '1';
      end if;

      if req_stb_i = '1' then

        -- Escrita
        if req_rw_i = '1' then

          -- Aceita somente escritas de 32 bits completos
          if req_ben_i = "1111" then

            -- Chave, nonce e contador
            if word_addr <= 11 then
              cfs_reg_wr(word_addr) <= req_data_i;

            -- Comando de controle: endereco 0x30
            elsif word_addr = 12 then
              if req_data_i(0) = '1' and core_busy = '0' then
                core_start   <= '1';
                done_latched <= '0';
              end if;
            end if;

          end if;

        -- Leitura
        else
          case word_addr is

            -- Leitura dos parametros configurados
            when 0 to 11 =>
              read_data := cfs_reg_wr(word_addr);

            -- Estado: bit 0 ocupado; bit 1 concluido
            when 13 =>
              -- core_start cobre os ciclos entre o comando de inicio e o busy_o subir
              read_data(0) := std_ulogic(core_busy or core_start);
              read_data(1) := std_ulogic(done_latched);

            -- Resultado: 16 palavras de 32 bits
            when 14 to 29 =>
              block_word := word_addr - 14;
              read_data :=
                std_ulogic_vector(
                  core_block(32*block_word+31 downto 32*block_word)
                );

            when others =>
              null;

          end case;
        end if;

      end if;

      -- Retorna zero quando nao ha leitura valida
      rsp_data_o <= read_data;

    end if;
  end process;

end architecture;
