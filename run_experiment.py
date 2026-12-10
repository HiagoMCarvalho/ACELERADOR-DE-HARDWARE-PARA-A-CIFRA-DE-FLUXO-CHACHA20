# -*- coding: utf-8 -*-
"""
run_experiment.py - automatiza o ciclo completo de cada execucao experimental:

  make image  ->  compilacao COMPLETA do Quartus num projeto de rascunho (o programa fica
  gravado dentro do .vho)  ->  simulacao do netlist (GHDL) com VCD  ->  fix_vcd  ->
  Power Analyzer (quartus_pow, no proprio projeto de rascunho)  ->  CSV

Uso (cmd normal, na pasta sim_out\\gl; feche o Quartus antes):
    py run_experiment.py --jobs HW:8:1,SW:8:1          (modo:N:semente, ...)
    py run_experiment.py --pilot                       (HW e SW, N=8, sementes 1..5)
    py run_experiment.py --cells --seeds 1,2,3         (as 6 celulas x sementes)
Execucoes ja presentes no CSV sao puladas (pode interromper e retomar).
"""
import os, re, sys, csv, shutil, subprocess, time, argparse, datetime, math

# ============================ CONFIGURACAO ===================================
ROOT    = r"C:\Users\hiago\Documents\TCC"
PROJ    = ROOT + r"\Neorv32"                 # projeto original (tem o fit pronto)
SCRATCH = ROOT + r"\scratch_map"             # projeto de rascunho (so para o .mif)
APPDIR  = ROOT + r"\neorv32_repo\neorv32-main\sw\example\energy_cfs"
SIMDIR  = r"C:\Users\hiago\Desktop\sim_out"
GL      = SIMDIR + r"\gl"
OUT     = ROOT + r"\resultados_fatorial"
GHDL    = r"C:\Users\hiago\Documents\Codes\mingw\ucrt64\bin\ghdl.exe"
QBIN    = r"C:\intelFPGA_lite\23.1std\quartus\bin64"
GITBIN  = r"C:\Program Files\Git\usr\bin"
MIFNAME = "neorv32_cyclone4.neorv32_cyclone4_top0.rtl.mif"
QSF     = "neorv32_cyclone4_top.qsf"
GHDL_FLAGS = ["--std=93c", "-fsynopsys", "-fexplicit", "-frelaxed",
              "--warn-no-hide", "--no-vital-checks"]
T_CLK_NS    = 20          # 50 MHz
RESET_NS    = 200         # o reset solta em t = 200 ns
CYC_PER_BLK = {"HW": 2050, "SW": 15600}   # so para escolher o tempo de simulacao
CYC_START   = 17500                        # ciclos antes de c0 (boot + geracao das entradas)
MARGIN_US   = 1100                         # folga p/ a UART imprimir a linha (~900 us)
ROM_LIMIT   = 4096
# =============================================================================

CSV_COLS = ["mode", "N", "seed", "c0", "c1", "cycles", "chk", "chk_ok",
            "P_total_mW", "P_dyn_mW", "P_static_mW", "P_io_mW", "confidence",
            "sim_signals", "les", "mem_bits", "image_bytes", "when"]

M32 = 0xffffffff

# ------------------------- referencia do checksum ----------------------------
def _rotl(x, n):
    return ((x << n) | (x >> (32 - n))) & M32

def chacha_block(key, nonce, ctr):
    init = [0x61707865, 0x3320646e, 0x79622d32, 0x6b206574] + key + [ctr] + nonce
    x = init[:]
    def qr(a, b, c, d):
        x[a] = (x[a] + x[b]) & M32; x[d] ^= x[a]; x[d] = _rotl(x[d], 16)
        x[c] = (x[c] + x[d]) & M32; x[b] ^= x[c]; x[b] = _rotl(x[b], 12)
        x[a] = (x[a] + x[b]) & M32; x[d] ^= x[a]; x[d] = _rotl(x[d], 8)
        x[c] = (x[c] + x[d]) & M32; x[b] ^= x[c]; x[b] = _rotl(x[b], 7)
    for _ in range(10):
        qr(0, 4, 8, 12); qr(1, 5, 9, 13); qr(2, 6, 10, 14); qr(3, 7, 11, 15)
        qr(0, 5, 10, 15); qr(1, 6, 11, 12); qr(2, 7, 8, 13); qr(3, 4, 9, 14)
    return [(x[i] + init[i]) & M32 for i in range(16)]

def expected_checksum(n_blocks, seed):
    st = [(0x9E3779B9 ^ ((seed * 0x01000193) & M32)) & M32]
    def xs():
        x = st[0]
        x ^= (x << 13) & M32; x ^= x >> 17; x ^= (x << 5) & M32
        st[0] = x
        return x
    key = [xs() for _ in range(8)]
    nonce = [xs() for _ in range(3)]
    pt = [xs() for _ in range(n_blocks * 16)]
    ct = []
    for b in range(n_blocks):
        ks = chacha_block(key, nonce, 1 + b)
        ct += [pt[b * 16 + i] ^ ks[i] for i in range(16)]
    chk = 0
    for w in ct:
        chk = (((chk << 1) | (chk >> 31)) & M32) ^ w
    return chk

# ------------------------------- utilidades ----------------------------------
LOG = None
def log(msg):
    line = "[%s] %s" % (datetime.datetime.now().strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    if LOG:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")

def run(cmd, cwd, env=None, shell=False, logfile=None):
    t0 = time.time()
    p = subprocess.run(cmd, cwd=cwd, env=env, shell=shell,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = p.stdout.decode("utf-8", errors="replace")
    if logfile:
        with open(logfile, "w", encoding="utf-8") as f:
            f.write(out)
    return p.returncode, out, time.time() - t0

def read_text(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()

def write_text(path, txt):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(txt)

# ------------------------------- transformacoes de QSF -----------------------
IMG_LINE_RE = re.compile(r'^set_global_assignment -name VHDL_FILE "[^"]*neorv32_imem_image\.vhd" -library neorv32\s*$',
                         re.M)

def qsf_for_scratch(qsf_text):
    """QSF do projeto de rascunho: igual ao original, mas com a imagem local."""
    new, n = IMG_LINE_RE.subn(
        'set_global_assignment -name VHDL_FILE neorv32_imem_image.vhd -library neorv32', qsf_text)
    if n != 1:
        raise RuntimeError("linha da imagem (neorv32_imem_image.vhd) nao encontrada no .qsf (n=%d)" % n)
    return new

POWER_PREFIXES = (
    "set_global_assignment -name POWER_INPUT_FILE_NAME",
    "set_global_assignment -name POWER_VCD_FILE_START_TIME",
    "set_global_assignment -name POWER_VCD_FILE_END_TIME",
    "set_instance_assignment -name POWER_READ_INPUT_FILE",
)

def qsf_with_power(qsf_text, vcd_rel, start_ns, end_ns):
    """Remove as entradas de VCD do Power Analyzer e escreve as novas."""
    kept = [l for l in qsf_text.splitlines() if not l.startswith(POWER_PREFIXES)]
    kept += [
        'set_global_assignment -name POWER_INPUT_FILE_NAME %s -section_id current.vcd' % vcd_rel,
        'set_global_assignment -name POWER_VCD_FILE_START_TIME "%d ns" -section_id current.vcd' % start_ns,
        'set_global_assignment -name POWER_VCD_FILE_END_TIME "%d ns" -section_id current.vcd' % end_ns,
        'set_instance_assignment -name POWER_READ_INPUT_FILE current.vcd -to neorv32_cyclone4_top',
    ]
    return "\n".join(kept) + "\n"

# ------------------------------- parsers -------------------------------------
UART_RE = re.compile(r"MODE=(\w+) N=(\d+) S=(\d+) c0=(\d+) c1=(\d+) k=([0-9a-fA-F]+)")

def parse_uart(text):
    m = None
    for m in UART_RE.finditer(text):
        pass
    if not m:
        return None
    return dict(mode=m.group(1), N=int(m.group(2)), seed=int(m.group(3)),
                c0=int(m.group(4)), c1=int(m.group(5)), chk=int(m.group(6), 16))

def parse_pow_summary(text):
    def num(label):
        m = re.search(re.escape(label) + r"\s*:\s*([\d.]+)\s*mW", text)
        return float(m.group(1)) if m else None
    conf = re.search(r"Power Estimation Confidence\s*:\s*(.+)", text)
    return dict(P_total_mW=num("Total Thermal Power Dissipation"),
                P_dyn_mW=num("Core Dynamic Thermal Power Dissipation"),
                P_static_mW=num("Core Static Thermal Power Dissipation"),
                P_io_mW=num("I/O Thermal Power Dissipation"),
                confidence=(conf.group(1).strip() if conf else ""))

def parse_sim_signals(rpt_text):
    m = re.search(r"Number of signals with Toggle Rate from Simulation[^0-9\n]*(\d+)", rpt_text)
    return int(m.group(1)) if m else ""

def parse_fit_summary(text):
    def num(label):
        m = re.search(re.escape(label) + r"\s*:\s*([\d,]+)", text)
        return int(m.group(1).replace(",", "")) if m else ""
    return dict(les=num("Total logic elements"), mem_bits=num("Total memory bits"))

# ------------------------------- etapas --------------------------------------
def build_image(mode, n, seed, outdir):
    env = dict(os.environ)
    env["PATH"] = env.get("PATH", "") + ";" + GITBIN
    run("make clean", APPDIR, env, shell=True)
    rc, out, dt = run("make image MODE=%s NBLOCKS=%d SEED=%d" % (mode, n, seed),
                      APPDIR, env, shell=True)
    m = re.search(r"Executable \(VHD\):\s*(\d+) bytes", out)
    img = os.path.join(APPDIR, "neorv32_imem_image.vhd")
    if rc != 0 or not m or not os.path.exists(img):
        raise RuntimeError("make image falhou:\n" + out[-1500:])
    size = int(m.group(1))
    if size > ROM_LIMIT:
        raise RuntimeError("imagem com %d bytes > %d (a ROM mudaria de tamanho)" % (size, ROM_LIMIT))
    dst = os.path.join(outdir, "img_%s_n%d_s%d.vhd" % (mode.lower(), n, seed))
    shutil.copyfile(img, dst)
    log("  imagem: %d bytes (%.0fs)" % (size, dt))
    return dst, size

def compile_project(img_path):
    """Compilacao completa (map+fit+asm+sta+EDA netlist) no projeto de rascunho."""
    if os.path.isdir(SCRATCH):
        shutil.rmtree(SCRATCH)
    os.makedirs(SCRATCH)
    for f in ("neorv32_cyclone4.qpf", "neorv32_cyclone4_top.sdc", "neorv32_cyclone4_top.vhd"):
        shutil.copyfile(os.path.join(PROJ, f), os.path.join(SCRATCH, f))
    write_text(os.path.join(SCRATCH, QSF), qsf_for_scratch(read_text(os.path.join(PROJ, QSF))))
    shutil.copyfile(img_path, os.path.join(SCRATCH, "neorv32_imem_image.vhd"))
    rc, out, dt = run([os.path.join(QBIN, "quartus_sh.exe"), "--flow", "compile",
                       "neorv32_cyclone4", "-c", "neorv32_cyclone4_top"], SCRATCH,
                      logfile=os.path.join(OUT, "last_quartus_compile.log"))
    vho = os.path.join(SCRATCH, "simulation", "questa", "neorv32_cyclone4_top.vho")
    fitsum = os.path.join(SCRATCH, "output_files", "neorv32_cyclone4_top.fit.summary")
    if rc != 0 or not os.path.exists(vho) or not os.path.exists(fitsum):
        raise RuntimeError("a compilacao do Quartus falhou (veja last_quartus_compile.log)")
    fit = parse_fit_summary(read_text(fitsum))
    log("  compilacao Quartus ok (%.0fs): %s LEs, %s bits de memoria" % (dt, fit["les"], fit["mem_bits"]))
    return vho, fit

def simulate(mode, n, seed, vho, tag):
    env = dict(os.environ)
    env["PATH"] = os.path.dirname(GHDL) + ";" + env.get("PATH", "")
    # o programa esta DENTRO do .vho: precisa ser (re)analisado a cada compilacao
    rc, out, dt = run([GHDL, "-a"] + GHDL_FLAGS + ["--work=work", vho], GL, env,
                      logfile=os.path.join(OUT, "last_ghdl_analyze.log"))
    if rc != 0:
        raise RuntimeError("GHDL nao analisou o netlist (veja last_ghdl_analyze.log)")
    rc, out, dt = run([GHDL, "-a"] + GHDL_FLAGS + ["--work=work", os.path.join("tb", "sim_uart_rx.vhd"),
                      os.path.join("tb", "gl_tb.vhd")], GL, env,
                      logfile=os.path.join(OUT, "last_ghdl_analyze_tb.log"))
    if rc != 0:
        raise RuntimeError("GHDL nao analisou o testbench (veja last_ghdl_analyze_tb.log)")
    # o .mif do mesmo build (a simulacao pode pedi-lo pelo nome)
    mif = os.path.join(SCRATCH, "db", MIFNAME)
    if os.path.exists(mif):
        shutil.copyfile(mif, os.path.join(GL, MIFNAME))
    c1_est = CYC_START + n * CYC_PER_BLK[mode]
    margin_us = MARGIN_US + (800 if mode == "SW" else 0)   # SW: a linha termina mais tarde (medido)
    vcd = os.path.join(GL, tag + ".vcd")
    for attempt in range(3):
        stop_us = int(math.ceil(c1_est * T_CLK_NS / 1000.0)) + margin_us
        uart_log = os.path.join(GL, "tb.uart0_rx.log")
        if os.path.exists(uart_log):
            os.remove(uart_log)
        cmd = [GHDL, "--elab-run"] + GHDL_FLAGS + [
            "--work=work", "gl_tb", "--ieee-asserts=disable",
            "--stop-time=%dus" % stop_us, "--vcd=" + tag + ".vcd",
            "--read-wave-opt=dut_only.opt"]
        rc, out, dt = run(cmd, GL, env, logfile=os.path.join(OUT, "last_ghdl.log"))
        txt = read_text(uart_log) if os.path.exists(uart_log) else ""
        res = parse_uart(txt)
        log("  simulacao %dus: %.0fs, uart=%s" % (stop_us, dt, "ok" if res else "sem linha"))
        if res:
            return res, vcd
        if "MODE=" in txt:
            raise RuntimeError("a UART imprimiu algo diferente do esperado (programa errado?): %r" % txt.strip()[:120])
        # o log da UART so recebe a linha no fim de linha; os caracteres soltos aparecem no log do GHDL
        n_chars = read_text(os.path.join(OUT, "last_ghdl.log")).count("tb.uart0_rx:")
        log("  caracteres recebidos pela UART ate agora: %d" % n_chars)
        if n_chars == 0:
            raise RuntimeError("a UART nao recebeu nenhum caractere em %dus (programa travado?)" % stop_us)
        margin_us += 800
    raise RuntimeError("a UART nao imprimiu a linha de resultado")

def fix_vcd(src, dst):
    rc, out, dt = run([sys.executable, os.path.join(GL, "fix_vcd.py"), src, dst], GL)
    if rc != 0 or not os.path.exists(dst):
        raise RuntimeError("fix_vcd falhou:\n" + out[-800:])
    log("  fix_vcd: %s" % out.strip().splitlines()[-1])

def power(c0, c1, fixed_vcd, tag):
    start = c0 * T_CLK_NS + RESET_NS
    end = c1 * T_CLK_NS + RESET_NS
    qsf_path = os.path.join(SCRATCH, QSF)
    write_text(qsf_path, qsf_with_power(read_text(qsf_path),
               "../../../Desktop/sim_out/gl/current_fixed.vcd", start, end))
    rc, out, dt = run([os.path.join(QBIN, "quartus_pow.exe"), "--read_settings_files=on",
                       "--write_settings_files=off", "neorv32_cyclone4", "-c",
                       "neorv32_cyclone4_top"], SCRATCH,
                      logfile=os.path.join(OUT, "last_quartus_pow.log"))
    summ = os.path.join(SCRATCH, "output_files", "neorv32_cyclone4_top.pow.summary")
    rpt = os.path.join(SCRATCH, "output_files", "neorv32_cyclone4_top.pow.rpt")
    if rc != 0 or not os.path.exists(summ):
        raise RuntimeError("quartus_pow falhou (veja last_quartus_pow.log)")
    txt = read_text(summ)
    if "Successful" not in txt:
        raise RuntimeError("Power Analyzer nao terminou com sucesso:\n" + txt[:400])
    res = parse_pow_summary(txt)
    res["sim_signals"] = parse_sim_signals(read_text(rpt)) if os.path.exists(rpt) else ""
    shutil.copyfile(summ, os.path.join(OUT, "pow", tag + ".pow.summary"))
    log("  Power Analyzer ok (%.0fs): %.2f mW, %s" % (dt, res["P_total_mW"], res["confidence"][:30]))
    return res

# ------------------------------- CSV -----------------------------------------
def load_done(csv_path):
    done = set()
    if os.path.exists(csv_path):
        with open(csv_path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                done.add((r["mode"], int(r["N"]), int(r["seed"])))
    return done

REP_COLS = CSV_COLS + ["rep", "vho_sha", "vcd_sha"]

def append_row(csv_path, row, cols=None):
    new = not os.path.exists(csv_path)
    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols or CSV_COLS)
        if new:
            w.writeheader()
        w.writerow(row)

# ------------------------------- principal -----------------------------------
def parse_jobs(arg):
    jobs = []
    for item in arg.split(","):
        m, n, s = item.strip().split(":")
        jobs.append((m.upper(), int(n), int(s)))
    return jobs

def do_job(mode, n, seed, csv_path, keep_vcd):
    tag = "%s_n%d_s%d" % (mode.lower(), n, seed)
    log("== %s ==" % tag)
    img, size = build_image(mode, n, seed, os.path.join(OUT, "images"))
    vho, fit = compile_project(img)
    shutil.copyfile(os.path.join(SCRATCH, "output_files", "neorv32_cyclone4_top.fit.summary"),
                    os.path.join(OUT, "pow", tag + ".fit.summary"))
    res, vcd = simulate(mode, n, seed, vho, tag)
    exp = expected_checksum(n, seed)
    ok = (res["chk"] == exp and res["mode"] == mode and res["N"] == n and res["seed"] == seed)
    log("  c0=%d c1=%d ciclos=%d checksum=%x esperado=%x %s" %
        (res["c0"], res["c1"], res["c1"] - res["c0"], res["chk"], exp, "OK" if ok else "DIFERENTE!"))
    if not ok:
        raise RuntimeError("a simulacao executou outro programa ou o checksum nao confere")
    fixed = os.path.join(GL, "current_fixed.vcd")
    fix_vcd(vcd, fixed)
    if not keep_vcd:
        os.remove(vcd)
    pw = power(res["c0"], res["c1"], fixed, tag)
    if not keep_vcd and os.path.exists(fixed):
        os.remove(fixed)
    row = dict(mode=mode, N=n, seed=seed, c0=res["c0"], c1=res["c1"],
               cycles=res["c1"] - res["c0"], chk="%x" % res["chk"], chk_ok=int(ok),
               image_bytes=size, when=datetime.datetime.now().isoformat(timespec="seconds"))
    row.update(pw)
    row.update(fit)
    append_row(csv_path, row)


import hashlib

def sha_file(path, after=None):
    """SHA-256 do arquivo; se 'after' for dado, so do conteudo depois dessa marca
    (o cabecalho do VCD tem data e hora e mudaria o hash)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        data = f.read()
    if after:
        i = data.find(after.encode())
        if i >= 0:
            data = data[i:]
    h.update(data)
    return h.hexdigest()[:16]

def count_reps(csv_path, mode, n, seed):
    k = 0
    if os.path.exists(csv_path):
        with open(csv_path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if (r["mode"], int(r["N"]), int(r["seed"])) == (mode, n, seed):
                    k = max(k, int(r["rep"]))
    return k

def do_repeat(mode, n, seed, reps, csv_path, recompile):
    """Repete a MESMA execucao 'reps' vezes (mesmo programa, mesma semente).
    Compila uma vez (ou a cada repeticao com --recompile) e repete simulacao + Power Analyzer."""
    tag0 = "%s_n%d_s%d" % (mode.lower(), n, seed)
    start = count_reps(csv_path, mode, n, seed)
    log("== REPETICAO %s: %d ja feitas, meta %d ==" % (tag0, start, reps))
    vho = fit = None
    for rep in range(start + 1, reps + 1):
        log("--- %s repeticao %d/%d ---" % (tag0, rep, reps))
        try:
            if vho is None or recompile:
                img, size = build_image(mode, n, seed, os.path.join(OUT, "images"))
                vho, fit = compile_project(img)
            tag = "%s_r%d" % (tag0, rep)
            res, vcd = simulate(mode, n, seed, vho, tag)
            exp = expected_checksum(n, seed)
            ok = (res["chk"] == exp and res["mode"] == mode and res["N"] == n and res["seed"] == seed)
            log("  c0=%d c1=%d ciclos=%d checksum=%x %s" %
                (res["c0"], res["c1"], res["c1"] - res["c0"], res["chk"], "OK" if ok else "DIFERENTE!"))
            if not ok:
                raise RuntimeError("checksum nao confere")
            fixed = os.path.join(GL, "current_fixed.vcd")
            fix_vcd(vcd, fixed)
            vcd_sha = sha_file(fixed, after="$enddefinitions")
            if os.path.exists(vcd):
                os.remove(vcd)
            pw = power(res["c0"], res["c1"], fixed, tag)
            if os.path.exists(fixed):
                os.remove(fixed)
            row = dict(mode=mode, N=n, seed=seed, c0=res["c0"], c1=res["c1"],
                       cycles=res["c1"] - res["c0"], chk="%x" % res["chk"], chk_ok=int(ok),
                       image_bytes=size if recompile or rep == start + 1 else "",
                       when=datetime.datetime.now().isoformat(timespec="seconds"),
                       rep=rep, vho_sha=sha_file(vho), vcd_sha=vcd_sha)
            row.update(pw)
            row.update(fit)
            append_row(csv_path, row, REP_COLS)
        except Exception as e:
            log("ERRO em %s rep %d: %s" % (tag0, rep, e))

def main():
    global LOG
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", help="lista modo:N:semente separada por virgulas")
    ap.add_argument("--pilot", action="store_true", help="HW e SW, N=8, sementes 1..5")
    ap.add_argument("--cells", action="store_true", help="as 6 celulas (HW/SW x N=1,8,15)")
    ap.add_argument("--seeds", default="1", help="sementes para --cells, ex.: 1,2,3")
    ap.add_argument("--keep-vcd", action="store_true")
    ap.add_argument("--repeat", type=int, default=0,
                    help="repete cada --jobs K vezes (mesmo programa e semente); grava em repeticoes.csv")
    ap.add_argument("--recompile", action="store_true",
                    help="com --repeat: refaz a compilacao do Quartus em cada repeticao")
    a = ap.parse_args()

    jobs = []
    if a.jobs:
        jobs += parse_jobs(a.jobs)
    if a.pilot:
        jobs += [(m, 8, s) for s in range(1, 6) for m in ("HW", "SW")]
    if a.cells:
        seeds = [int(x) for x in a.seeds.split(",")]
        jobs += [(m, n, s) for s in seeds for n in (1, 8, 15) for m in ("HW", "SW")]
    if not jobs:
        ap.error("nada a fazer: use --jobs, --pilot ou --cells")

    for d in (OUT, os.path.join(OUT, "images"), os.path.join(OUT, "mif"), os.path.join(OUT, "pow")):
        os.makedirs(d, exist_ok=True)
    LOG = os.path.join(OUT, "log.txt")
    for p in (GHDL, os.path.join(QBIN, "quartus_sh.exe"), os.path.join(QBIN, "quartus_pow.exe"),
              os.path.join(GL, "fix_vcd.py"), os.path.join(GL, "dut_only.opt"), APPDIR):
        if not os.path.exists(p):
            sys.exit("caminho nao encontrado: " + p)
    free_gb = shutil.disk_usage(GL).free / 1e9
    if free_gb < 3:
        sys.exit("pouco espaco em disco (%.1f GB livres)" % free_gb)

    if a.repeat:
        rep_csv = os.path.join(OUT, "repeticoes.csv")
        t0 = time.time()
        for (mode, n, seed) in jobs:
            do_repeat(mode, n, seed, a.repeat, rep_csv, a.recompile)
        log("repeticoes terminadas em %.0f min. Resultados: %s" % ((time.time() - t0) / 60, rep_csv))
        return
    csv_path = os.path.join(OUT, "resultados.csv")
    done = load_done(csv_path)
    todo = [j for j in jobs if j not in done]
    log("%d execucoes pedidas, %d ja feitas, %d a fazer" % (len(jobs), len(jobs) - len(todo), len(todo)))
    t0 = time.time()
    for i, (mode, n, seed) in enumerate(todo, 1):
        log("--- %d/%d ---" % (i, len(todo)))
        try:
            do_job(mode, n, seed, csv_path, a.keep_vcd)
        except Exception as e:
            log("ERRO em %s N=%d S=%d: %s" % (mode, n, seed, e))
    log("terminado em %.0f min. Resultados: %s" % ((time.time() - t0) / 60, csv_path))

if __name__ == "__main__":
    main()
