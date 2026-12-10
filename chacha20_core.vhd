library IEEE;
use IEEE.STD_LOGIC_1164.ALL;
use IEEE.NUMERIC_STD.ALL;

entity chacha20_core is
    port (
        clk_i     : in  std_logic;
        rstn_i    : in  std_logic;
        start_i   : in  std_logic;

        key_i     : in  std_logic_vector(255 downto 0);
        nonce_i   : in  std_logic_vector(95 downto 0);
        counter_i : in  std_logic_vector(31 downto 0);

        block_o   : out std_logic_vector(511 downto 0);
        busy_o    : out std_logic;
        done_o    : out std_logic
    );
end entity chacha20_core;

architecture rtl of chacha20_core is

    subtype word_t is unsigned(31 downto 0);

    type state_t is array (0 to 15) of word_t;
    type control_t is (IDLE, RUN, ADD_RESULT, WRITE_RESULT);

    signal control : control_t := IDLE;

    signal initial_state : state_t := (others => (others => '0'));
    signal state         : state_t := (others => (others => '0'));

    -- One quarter-round is executed as nine small steps.
    signal qr_index : integer range 0 to 79 := 0;
    signal qr_step  : integer range 0 to 8 := 0;

    signal qr_a : word_t := (others => '0');
    signal qr_b : word_t := (others => '0');
    signal qr_c : word_t := (others => '0');
    signal qr_d : word_t := (others => '0');

    -- The final feed-forward addition is also performed one word at a time.
    signal out_index : integer range 0 to 15 := 0;
    signal sum_temp  : word_t := (others => '0');

    -- Shared arithmetic datapath: one 32-bit adder for all additions.
    signal adder_a      : word_t := (others => '0');
    signal adder_b      : word_t := (others => '0');
    signal adder_result : word_t := (others => '0');

    -- Shared XOR/rotate datapath for the four QR XOR/rotate operations.
    signal xor_a       : word_t := (others => '0');
    signal xor_b       : word_t := (others => '0');
    signal xor_result  : word_t := (others => '0');
    signal rot_result  : word_t := (others => '0');

    function rotl32(x : word_t; n : natural) return word_t is
    begin
        return shift_left(x, n) or shift_right(x, 32 - n);
    end function;

begin

    -- Operand multiplexers explicitly share the same adder and XOR/rotate
    -- datapath across QR micro-steps and the final feed-forward stage.
    process(control, qr_step, qr_a, qr_b, qr_c, qr_d,
            state, initial_state, out_index)
    begin
        adder_a <= (others => '0');
        adder_b <= (others => '0');
        xor_a   <= (others => '0');
        xor_b   <= (others => '0');

        if control = RUN then
            case qr_step is
                when 1 | 5 =>
                    adder_a <= qr_a;
                    adder_b <= qr_b;
                when 3 | 7 =>
                    adder_a <= qr_c;
                    adder_b <= qr_d;
                when others =>
                    null;
            end case;

            case qr_step is
                when 2 | 6 =>
                    xor_a <= qr_d;
                    xor_b <= qr_a;
                when 4 | 8 =>
                    xor_a <= qr_b;
                    xor_b <= qr_c;
                when others =>
                    null;
            end case;

        elsif control = ADD_RESULT then
            adder_a <= state(out_index);
            adder_b <= initial_state(out_index);
        end if;
    end process;

    adder_result <= adder_a + adder_b;
    xor_result   <= xor_a xor xor_b;

    process(qr_step, xor_result)
    begin
        case qr_step is
            when 2      => rot_result <= rotl32(xor_result, 16);
            when 4      => rot_result <= rotl32(xor_result, 12);
            when 6      => rot_result <= rotl32(xor_result, 8);
            when 8      => rot_result <= rotl32(xor_result, 7);
            when others => rot_result <= (others => '0');
        end case;
    end process;

    process(clk_i, rstn_i)
        variable init_v : state_t;
    begin
        if rstn_i = '0' then
            control       <= IDLE;
            initial_state <= (others => (others => '0'));
            state         <= (others => (others => '0'));
            qr_index      <= 0;
            qr_step       <= 0;
            qr_a          <= (others => '0');
            qr_b          <= (others => '0');
            qr_c          <= (others => '0');
            qr_d          <= (others => '0');
            out_index     <= 0;
            sum_temp      <= (others => '0');
            block_o       <= (others => '0');
            busy_o        <= '0';
            done_o        <= '0';

        elsif rising_edge(clk_i) then
            done_o <= '0';
            busy_o <= '0';

            case control is
                when IDLE =>
                    if start_i = '1' then
                        init_v(0) := unsigned'(x"61707865");
                        init_v(1) := unsigned'(x"3320646E");
                        init_v(2) := unsigned'(x"79622D32");
                        init_v(3) := unsigned'(x"6B206574");

                        for i in 0 to 7 loop
                            init_v(i + 4) :=
                                unsigned(key_i(32*i + 31 downto 32*i));
                        end loop;

                        init_v(12) := unsigned(counter_i);

                        for i in 0 to 2 loop
                            init_v(i + 13) :=
                                unsigned(nonce_i(32*i + 31 downto 32*i));
                        end loop;

                        initial_state <= init_v;
                        state         <= init_v;
                        qr_index      <= 0;
                        qr_step       <= 0;
                        out_index     <= 0;
                        busy_o        <= '1';
                        control       <= RUN;
                    end if;

                when RUN =>
                    busy_o <= '1';

                    case qr_step is
                        -- Select the four state words for this quarter-round.
                        when 0 =>
                            case qr_index mod 8 is
                                when 0 =>
                                    qr_a <= state(0);  qr_b <= state(4);
                                    qr_c <= state(8);  qr_d <= state(12);
                                when 1 =>
                                    qr_a <= state(1);  qr_b <= state(5);
                                    qr_c <= state(9);  qr_d <= state(13);
                                when 2 =>
                                    qr_a <= state(2);  qr_b <= state(6);
                                    qr_c <= state(10); qr_d <= state(14);
                                when 3 =>
                                    qr_a <= state(3);  qr_b <= state(7);
                                    qr_c <= state(11); qr_d <= state(15);
                                when 4 =>
                                    qr_a <= state(0);  qr_b <= state(5);
                                    qr_c <= state(10); qr_d <= state(15);
                                when 5 =>
                                    qr_a <= state(1);  qr_b <= state(6);
                                    qr_c <= state(11); qr_d <= state(12);
                                when 6 =>
                                    qr_a <= state(2);  qr_b <= state(7);
                                    qr_c <= state(8);  qr_d <= state(13);
                                when others =>
                                    qr_a <= state(3);  qr_b <= state(4);
                                    qr_c <= state(9);  qr_d <= state(14);
                            end case;
                            qr_step <= 1;

                        -- a = a + b
                        when 1 =>
                            qr_a <= adder_result;
                            qr_step <= 2;

                        -- d = ROTL(d XOR a, 16)
                        when 2 =>
                            qr_d <= rot_result;
                            qr_step <= 3;

                        -- c = c + d
                        when 3 =>
                            qr_c <= adder_result;
                            qr_step <= 4;

                        -- b = ROTL(b XOR c, 12)
                        when 4 =>
                            qr_b <= rot_result;
                            qr_step <= 5;

                        -- a = a + b
                        when 5 =>
                            qr_a <= adder_result;
                            qr_step <= 6;

                        -- d = ROTL(d XOR a, 8)
                        when 6 =>
                            qr_d <= rot_result;
                            qr_step <= 7;

                        -- c = c + d
                        when 7 =>
                            qr_c <= adder_result;
                            qr_step <= 8;

                        -- b = ROTL(b XOR c, 7), then commit this QR.
                        when others =>
                            qr_b <= rot_result;
                            case qr_index mod 8 is
                                when 0 =>
                                    state(0)  <= qr_a;      state(4)  <= rot_result;
                                    state(8)  <= qr_c;      state(12) <= qr_d;
                                when 1 =>
                                    state(1)  <= qr_a;      state(5)  <= rot_result;
                                    state(9)  <= qr_c;      state(13) <= qr_d;
                                when 2 =>
                                    state(2)  <= qr_a;      state(6)  <= rot_result;
                                    state(10) <= qr_c;      state(14) <= qr_d;
                                when 3 =>
                                    state(3)  <= qr_a;      state(7)  <= rot_result;
                                    state(11) <= qr_c;      state(15) <= qr_d;
                                when 4 =>
                                    state(0)  <= qr_a;      state(5)  <= rot_result;
                                    state(10) <= qr_c;      state(15) <= qr_d;
                                when 5 =>
                                    state(1)  <= qr_a;      state(6)  <= rot_result;
                                    state(11) <= qr_c;      state(12) <= qr_d;
                                when 6 =>
                                    state(2)  <= qr_a;      state(7)  <= rot_result;
                                    state(8)  <= qr_c;      state(13) <= qr_d;
                                when others =>
                                    state(3)  <= qr_a;      state(4)  <= rot_result;
                                    state(9)  <= qr_c;      state(14) <= qr_d;
                            end case;

                            qr_step <= 0;
                            if qr_index = 79 then
                                out_index <= 0;
                                control   <= ADD_RESULT;
                            else
                                qr_index <= qr_index + 1;
                            end if;
                    end case;

                -- One feed-forward addition per cycle, using the same adder
                -- already used by the quarter-round datapath.
                when ADD_RESULT =>
                    busy_o   <= '1';
                    sum_temp <= adder_result;
                    control  <= WRITE_RESULT;

                -- Static slice assignments avoid a variable 512-bit part-select.
                when WRITE_RESULT =>
                    busy_o <= '1';
                    case out_index is
                        when 0  => block_o(31 downto 0)    <= std_logic_vector(sum_temp);
                        when 1  => block_o(63 downto 32)   <= std_logic_vector(sum_temp);
                        when 2  => block_o(95 downto 64)   <= std_logic_vector(sum_temp);
                        when 3  => block_o(127 downto 96)  <= std_logic_vector(sum_temp);
                        when 4  => block_o(159 downto 128) <= std_logic_vector(sum_temp);
                        when 5  => block_o(191 downto 160) <= std_logic_vector(sum_temp);
                        when 6  => block_o(223 downto 192) <= std_logic_vector(sum_temp);
                        when 7  => block_o(255 downto 224) <= std_logic_vector(sum_temp);
                        when 8  => block_o(287 downto 256) <= std_logic_vector(sum_temp);
                        when 9  => block_o(319 downto 288) <= std_logic_vector(sum_temp);
                        when 10 => block_o(351 downto 320) <= std_logic_vector(sum_temp);
                        when 11 => block_o(383 downto 352) <= std_logic_vector(sum_temp);
                        when 12 => block_o(415 downto 384) <= std_logic_vector(sum_temp);
                        when 13 => block_o(447 downto 416) <= std_logic_vector(sum_temp);
                        when 14 => block_o(479 downto 448) <= std_logic_vector(sum_temp);
                        when others => block_o(511 downto 480) <= std_logic_vector(sum_temp);
                    end case;

                    if out_index = 15 then
                        busy_o  <= '0';
                        done_o  <= '1';
                        control <= IDLE;
                    else
                        out_index <= out_index + 1;
                        control   <= ADD_RESULT;
                    end if;
            end case;
        end if;
    end process;

end architecture rtl;
