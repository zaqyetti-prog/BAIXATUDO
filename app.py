import atexit, time
import html, json, os, queue, re, shutil, subprocess, sys, tempfile, threading
import tkinter as tk
from tkinter import filedialog
import customtkinter as ctk
from io import BytesIO
from PIL import Image, ImageOps, ImageTk
from urllib.parse import quote
from urllib.request import Request, urlopen

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
os.environ["PATH"] = BASE + os.pathsep + os.environ.get("PATH", "")
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# teste usado pelo GitHub para conferir se o player foi empacotado
if len(sys.argv) > 1 and sys.argv[1] == "--teste":
    try:
        from ffpyplayer.player import MediaPlayer
        sys.exit(0)
    except Exception:
        sys.exit(1)

# modo interno usado para baixar imagens
if len(sys.argv) > 1 and sys.argv[1] == "--gallery":
    import gallery_dl
    sys.argv = ["gallery-dl"] + sys.argv[2:]
    sys.exit(gallery_dl.main())

import yt_dlp
import versao

FORMATOS = {"Video": ["MP4", "MKV", "WEBM"],
            "Musica": ["MP3", "M4A", "WAV"],
            "Imagem": ["Original", "JPG", "PNG"]}
QUALIDADES = {"Video": ["Superior (maxima)", "4K (2160p)", "2K (1440p)", "Alta (1080p)", "Media (720p)", "Baixa (480p)"],
              "Musica": ["Superior (320 kbps)", "Alta (192 kbps)", "Media (128 kbps)"],
              "Imagem": ["Original"]}
msgs = queue.Queue()
ultimo_arquivo = ""

def salvou(caminho):
    msgs.put(("arquivo", caminho))

def log(texto):
    msgs.put(("log", texto))

class Logger:
    def debug(self, m): pass
    def info(self, m): pass
    def warning(self, m): pass
    def error(self, m): log(m)

def progresso(d):
    if d["status"] == "downloading":
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        if total:
            msgs.put(("bar", d["downloaded_bytes"] * 100 / total))
    elif d["status"] == "finished":
        log("Convertendo...")

def busca_spotify(url):
    """O Spotify e protegido: pegamos so o nome e procuramos no YouTube."""
    if "/track/" not in url:
        raise ValueError("No Spotify, use o link de UMA musica (nao playlist ou album).")
    nome, artista = "", ""
    try:
        req = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; Twitterbot/1.0)"})
        pagina = urlopen(req, timeout=20).read().decode("utf-8", "ignore")
        t = re.search(r'property="og:title" content="([^"]*)"', pagina)
        a = re.search(r'property="og:description" content="([^"]*)"', pagina)
        nome = html.unescape(t.group(1)) if t else ""
        artista = html.unescape(a.group(1)).split("\u00b7")[0].strip() if a else ""
    except Exception:
        pass
    if not nome:
        api = "https://open.spotify.com/oembed?url=" + quote(url, safe="")
        nome = json.load(urlopen(api, timeout=20))["title"]
    log(f"Procurando no YouTube: {artista} {nome}".strip())
    return f"ytsearch1:{artista} {nome}"

def baixar_midia(url, tipo, formato, qualidade, pasta, firefox, trecho=None):
    opts = {"outtmpl": os.path.join(pasta, "%(title).150B [%(id)s].%(ext)s"),
            "noplaylist": True, "logger": Logger(), "progress_hooks": [progresso], "post_hooks": [salvou],
            "ffmpeg_location": BASE if os.path.exists(os.path.join(BASE, "ffmpeg.exe")) else None}
    if trecho:
        opts["download_ranges"] = yt_dlp.utils.download_range_func(None, [trecho])
        opts["force_keyframes_at_cuts"] = True
        opts["outtmpl"] = os.path.join(pasta, f"%(title).150B [%(id)s] corte {trecho[0]}-{trecho[1]}s.%(ext)s")
        log("Baixando o trecho, aguarde...")
    if tipo == "Musica":
        opts["outtmpl"] = opts["outtmpl"].replace(".%(ext)s", " audio.%(ext)s")
    if firefox:
        opts["cookiesfrombrowser"] = ("firefox",)
    if tipo == "Musica":
        kbps = re.search(r"\d+", qualidade).group()
        opts["format"] = "bestaudio/best"
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio",
                                   "preferredcodec": formato.lower(),
                                   "preferredquality": kbps}]
    else:
        altura = re.search(r"(\d+)p", qualidade)
        res = f"res:{altura.group(1)}" if altura else "res"
        ext = formato.lower()
        if ext == "webm":
            opts["format"] = "bv*[ext=webm]+ba[ext=webm]/b[ext=webm]"
            opts["format_sort"] = [res]
        else:
            opts["format"] = "bv*+ba/b"
            opts["format_sort"] = [res, "vcodec:h264", "acodec:aac"]
            opts["merge_output_format"] = ext
            opts["postprocessors"] = [{"key": "FFmpegVideoRemuxer", "preferedformat": ext}]
    with yt_dlp.YoutubeDL(opts) as y:
        if y.download([url]) != 0:
            raise RuntimeError("Falha no download.")

def baixar_imagem(url, formato, pasta, firefox):
    with tempfile.TemporaryDirectory() as tmp:
        eu = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(__file__)]
        cmd = eu + ["--gallery", "-D", tmp, "--filter", "extension not in ('mp4','webm')"]
        if firefox:
            cmd += ["--cookies-from-browser", "firefox"]
        r = subprocess.run(cmd + [url], capture_output=True, text=True, errors="ignore", creationflags=NOWIN)
        arquivos = os.listdir(tmp)
        if not arquivos:
            raise RuntimeError("Nenhuma imagem baixada. " + (r.stderr or "")[-300:])
        for nome in arquivos:
            origem = os.path.join(tmp, nome)
            base, ext = os.path.splitext(nome)
            novo = ext if formato == "Original" else "." + formato.lower()
            destino = os.path.join(pasta, base + novo)
            if novo.lower() == ext.lower():
                shutil.copy(origem, destino)
            else:
                subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-y", "-i", origem, destino],
                               check=True, capture_output=True, creationflags=NOWIN)
            salvou(destino)
        log(f"{len(arquivos)} imagem(ns) salva(s).")

def trabalhar(url, tipo, formato, qualidade, pasta, firefox, trecho=None):
    try:
        if "spotify.com" in url:
            if tipo != "Musica":
                raise ValueError("Para Spotify, escolha o tipo Musica.")
            url = busca_spotify(url)
        if tipo == "Imagem":
            baixar_imagem(url, formato, pasta, firefox)
        else:
            baixar_midia(url, tipo, formato, qualidade, pasta, firefox, trecho)
        msgs.put(("bar", 100))
        log("Concluido!")
    except Exception as e:
        log(f"Erro: {e}")
    msgs.put(("fim", None))

ctk.set_appearance_mode("dark")
FUNDO, ROXO, TEXTO, SUAVE = "#1f2633", "#2f86ff", "#ffffff", "#98a6bd"
CARTAO, CAMPO, BOTAO2, HOVER = "#2a3345", "#222a39", "#37435a", "#1f6fe0"
root = ctk.CTk(fg_color=FUNDO)
root.title("ZCREATOOLS")
if os.name == "nt":
    # o customtkinter troca o icone na abertura, por isso aplicamos depois
    root.after(300, lambda: root.iconbitmap(os.path.join(BASE, "icone.ico")))
root.geometry("940x660")
root.minsize(940, 660)
FONTE = "Segoe UI" if os.name == "nt" else "DejaVu Sans"
F = ctk.CTkFont(FONTE, 13)
FB = ctk.CTkFont(FONTE, 15, "bold")

url = tk.StringVar()
tipo = tk.StringVar(value="Video")
formato = tk.StringVar()
qualidade = tk.StringVar()
pasta = tk.StringVar(value=os.path.join(os.path.expanduser("~"), "Downloads"))
firefox = tk.BooleanVar()

def cartao():
    c = ctk.CTkFrame(direita, fg_color=CARTAO, corner_radius=20)
    c.pack(fill="x", pady=(0, 10))
    c.columnconfigure(1, weight=1)
    return c

def botao_cinza(pai, texto, comando):
    return ctk.CTkButton(pai, text=texto, command=comando, width=90, height=34, corner_radius=10,
                         font=F, fg_color=BOTAO2, hover_color=HOVER, text_color=TEXTO)

def campo(pai, var, dica=None):
    e = ctk.CTkEntry(pai, height=34, corner_radius=10, border_width=1, border_color="#3b475e",
                     fg_color=CAMPO, text_color=TEXTO, font=F)
    e.configure(textvariable=var)
    return e

def rotulo(pai, texto, linha):
    ctk.CTkLabel(pai, text=texto, font=F, text_color=SUAVE).grid(row=linha, column=0, sticky="w", padx=16, pady=10)

def lista(pai, var):
    return ctk.CTkOptionMenu(pai, variable=var, height=34, corner_radius=10, font=F, dropdown_font=F,
                             fg_color=CAMPO, button_color=BOTAO2, button_hover_color=HOVER,
                             text_color=TEXTO)

def colar():
    try:
        url.set(root.clipboard_get().strip())
    except tk.TclError:
        pass

k = ctk.ScalingTracker.get_widget_scaling(root)
topo = tk.Canvas(root, height=int(86 * k), bg=FUNDO, highlightthickness=0)
topo.pack(fill="x")

marca = Image.open(os.path.join(BASE, "logo.png"))
marca = ImageTk.PhotoImage(marca.resize((int(220 * k), int(220 * k * marca.height / marca.width)), Image.LANCZOS))

def desenhar_topo(ev):
    topo.delete("all")
    w, h = ev.width, ev.height
    topo.create_polygon(w * 0.55, 0, w, 0, w, h, w * 0.47, h, fill="#2f6fe8", outline="")
    topo.create_polygon(w * 0.55, 0, w * 0.68, 0, w * 0.60, h, w * 0.47, h, fill="#35a8f5", outline="")
    topo.create_image(26 * k, 34 * k, anchor="w", image=marca)
    topo.create_text(27 * k, 66 * k, anchor="w", text="Videos, musicas e imagens", fill=SUAVE, font=(FONTE, -int(13 * k)))
topo.bind("<Configure>", desenhar_topo)

corpo = ctk.CTkFrame(root, fg_color="transparent")
corpo.pack(fill="x", padx=24, pady=(10, 0))
esquerda = ctk.CTkFrame(corpo, fg_color=CARTAO, corner_radius=20, width=352, height=372)
esquerda.pack(side="left", fill="y", padx=(0, 14), pady=(0, 10))
esquerda.pack_propagate(False)
direita = ctk.CTkFrame(corpo, fg_color="transparent")
direita.pack(side="left", fill="both", expand=True)

quadro = ctk.CTkFrame(esquerda, width=320, height=200, fg_color=CAMPO, corner_radius=16)
quadro.pack(padx=16, pady=(14, 6))
quadro.pack_propagate(False)
miniatura = ctk.CTkLabel(quadro, text="", font=F, text_color=SUAVE)
miniatura.pack(expand=True)
titulo_video = ctk.CTkLabel(esquerda, text="", font=FB, text_color=TEXTO, wraplength=310, justify="left")
titulo_video.pack(anchor="w", padx=18)
detalhe = ctk.CTkLabel(esquerda, text="", font=F, text_color=SUAVE)
detalhe.pack(anchor="w", padx=18)
estado = ctk.CTkLabel(esquerda, text="", font=F, height=34, corner_radius=12, fg_color=CAMPO, text_color=SUAVE)
estado.pack(side="bottom", fill="x", padx=16, pady=16)

c = cartao()
rotulo(c, "Link", 0)
campo(c, url).grid(row=0, column=1, sticky="ew")
botao_cinza(c, "Colar", colar).grid(row=0, column=2, padx=12)

def atualizar(*_):
    cb_formato.configure(values=FORMATOS[tipo.get()])
    cb_qual.configure(values=QUALIDADES[tipo.get()])
    formato.set(FORMATOS[tipo.get()][0])
    qualidade.set(QUALIDADES[tipo.get()][0])

c = cartao()
ctk.CTkSegmentedButton(c, values=list(FORMATOS), variable=tipo, command=atualizar, height=34,
                       corner_radius=10, font=F, fg_color=CAMPO, unselected_color=CAMPO,
                       unselected_hover_color=BOTAO2, selected_color=ROXO,
                       selected_hover_color=HOVER, text_color=TEXTO).grid(
                       row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(14, 4))
rotulo(c, "Formato", 1)
cb_formato = lista(c, formato)
cb_formato.grid(row=1, column=1, sticky="ew", padx=(0, 16))
rotulo(c, "Qualidade", 2)
cb_qual = lista(c, qualidade)
cb_qual.grid(row=2, column=1, sticky="ew", padx=(0, 16))
atualizar()

c = cartao()
rotulo(c, "Salvar em", 0)
campo(c, pasta).grid(row=0, column=1, sticky="ew")
botao_cinza(c, "Escolher", lambda: pasta.set(filedialog.askdirectory() or pasta.get())).grid(row=0, column=2, padx=12)
ctk.CTkCheckBox(c, text="Usar meu login do Firefox (ajuda no Instagram)", variable=firefox, font=F,
                text_color=SUAVE, checkbox_width=18, checkbox_height=18, corner_radius=5,
                fg_color=ROXO).grid(row=1, column=0, columnspan=3, sticky="w", padx=16, pady=(0, 12))

def tempo(s):
    h, resto = divmod(int(s), 3600)
    m, s = divmod(resto, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"

def ler_duracao(dados):
    """Descobre a duracao antes de abrir a janela de corte (roda em segundo plano)."""
    url_, firefox_ = dados[0], dados[5]
    try:
        if "spotify.com" in url_:
            if dados[1] != "Musica":
                raise ValueError("Para Spotify, escolha o tipo Musica.")
            url_ = busca_spotify(url_)
        opts = {"noplaylist": True, "logger": Logger()}
        if firefox_:
            opts["cookiesfrombrowser"] = ("firefox",)
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(url_, download=False)
        if info.get("entries") is not None:
            info = list(info["entries"])[0]
            if url_.startswith("ytsearch"):
                url_ = info["webpage_url"]
        duracao = info.get("duration")
        if not duracao and info.get("url"):
            r = subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-i", info["url"]], capture_output=True,
                               text=True, errors="ignore", timeout=60, creationflags=NOWIN)
            t = re.search(r"Duration: (\d+):(\d+):(\d+)", r.stderr)
            if t:
                h, m, s = map(int, t.groups())
                duracao = h * 3600 + m * 60 + s
        msgs.put(("corte", ((url_,) + dados[1:], int(duracao or 0), info.get("title", ""))))
    except Exception as e:
        log(f"Erro: {e}")
        msgs.put(("fim", None))

def baixar_com(trecho, dados):
    botao.configure(state="disabled")
    barra.set(0)
    threading.Thread(target=trabalhar, daemon=True, args=dados + (trecho,)).start()

def janela_corte(dados, duracao, titulo):
    j = ctk.CTkToplevel(root, fg_color=FUNDO)
    j.title("Cortar")
    j.geometry("480x320")
    j.resizable(False, False)
    j.transient(root)
    ctk.CTkLabel(j, text="Escolha o trecho", font=FB, text_color=TEXTO).pack(pady=(16, 0))
    ctk.CTkLabel(j, text=titulo[:55], font=F, text_color=SUAVE).pack()
    k = ctk.ScalingTracker.get_widget_scaling(j)
    larg, alt, margem = 420 * k, 50 * k, 16 * k
    tela = tk.Canvas(j, width=larg, height=alt, bg=FUNDO, highlightthickness=0, cursor="hand2")
    tela.pack(pady=4)
    val = [0, duracao]
    ativo = [0]

    linha_ = ctk.CTkFrame(j, fg_color="transparent")
    linha_.pack(fill="x", padx=30)
    textos = []

    def x_de(s):
        return margem + (larg - 2 * margem) * s / duracao

    def desenhar():
        tela.delete("all")
        meio = alt / 2
        tela.create_line(margem, meio, larg - margem, meio, width=8 * k, fill=CARTAO, capstyle="round")
        tela.create_line(x_de(val[0]), meio, x_de(val[1]), meio, width=8 * k, fill=ROXO)
        for s in val:
            r = 12 * k
            tela.create_oval(x_de(s) - r, meio - r, x_de(s) + r, meio + r, fill=TEXTO, outline=ROXO, width=4 * k)
        for i in (0, 1):
            textos[i].configure(text=tempo(val[i]))
        total.configure(text=f"Trecho: {tempo(val[1] - val[0])} de {tempo(duracao)}")

    def definir(i, s):
        val[i] = max(0, min(s, val[1] - 1)) if i == 0 else min(duracao, max(s, val[0] + 1))
        desenhar()

    def mover(ev):
        definir(ativo[0], round((ev.x - margem) / (larg - 2 * margem) * duracao))

    def pegar(ev):
        ativo[0] = min((0, 1), key=lambda i: abs(ev.x - x_de(val[i])))
        mover(ev)

    tela.bind("<Button-1>", pegar)
    tela.bind("<B1-Motion>", mover)

    for i, (nome, lado) in enumerate((("Inicio", "left"), ("Fim", "right"))):
        c = ctk.CTkFrame(linha_, fg_color=CARTAO, corner_radius=14)
        c.pack(side=lado)
        ctk.CTkLabel(c, text=nome, font=F, text_color=SUAVE).grid(row=0, column=0, columnspan=3)
        t = ctk.CTkLabel(c, text="", width=80, font=FB, text_color=TEXTO)
        t.grid(row=1, column=1)
        textos.append(t)
        for coluna, sinal, passo in ((0, "-", -1), (2, "+", 1)):
            ctk.CTkButton(c, text=sinal, width=30, height=28, font=FB, fg_color=BOTAO2, hover_color=HOVER,
                          command=lambda i=i, p=passo: definir(i, val[i] + p)).grid(row=1, column=coluna, padx=8, pady=(0, 8))
    total = ctk.CTkLabel(j, text="", font=F, text_color=SUAVE)
    total.pack(pady=4)

    def concluir(trecho):
        j.destroy()
        baixar_com(trecho, dados)

    def cancelar():
        j.destroy()
        botao.configure(state="normal")

    b = ctk.CTkFrame(j, fg_color="transparent")
    b.pack(pady=4)
    ctk.CTkButton(b, text="Baixar inteiro", command=lambda: concluir(None), width=150, height=36, font=F,
                  fg_color=BOTAO2, hover_color=HOVER).pack(side="left", padx=6)
    ctk.CTkButton(b, text="Cortar e baixar", command=lambda: concluir(tuple(val)), width=150, height=36, font=F,
                  fg_color=ROXO, hover_color=HOVER).pack(side="left", padx=6)
    j.protocol("WM_DELETE_WINDOW", cancelar)
    desenhar()
    j.after(200, j.grab_set)

def iniciar():
    if not url.get().strip().startswith("http"):
        log("Cole um link valido.")
        return
    pausar()
    dados = (url.get().strip(), tipo.get(), formato.get(), qualidade.get(), pasta.get(), firefox.get())
    if tipo.get() == "Imagem":
        baixar_com(None, dados)
    else:
        botao.configure(state="disabled")
        log("Lendo as informacoes do link...")
        threading.Thread(target=ler_duracao, daemon=True, args=(dados,)).start()

def buscar_atualizacao():
    try:
        if not versao.REPO:
            raise RuntimeError("A atualizacao so funciona no programa instalado pelo GitHub.")
        api = f"https://api.github.com/repos/{versao.REPO}/releases/latest"
        dados = json.load(urlopen(Request(api, headers={"User-Agent": "ZCreatools"}), timeout=20))
        nova = int(dados["tag_name"].rsplit(".", 1)[1])
        if nova <= versao.VERSAO:
            log("Voce ja esta na versao mais nova.")
        else:
            link = next(a["browser_download_url"] for a in dados["assets"] if a["name"] == "ZCreatools-Setup.exe")
            log("Baixando a nova versao, aguarde...")
            destino = os.path.join(tempfile.mkdtemp(), "ZCreatools-Setup.exe")
            with urlopen(Request(link, headers={"User-Agent": "ZCreatools"}), timeout=60) as r, open(destino, "wb") as arq:
                shutil.copyfileobj(r, arq)
            msgs.put(("instalar", destino))
            return
    except Exception as e:
        log(f"Nao foi possivel atualizar: {e}")
    msgs.put(("fim", None))

def atualizar_app():
    botao.configure(state="disabled")
    botao_upd.configure(state="disabled")
    log("Procurando atualizacao...")
    threading.Thread(target=buscar_atualizacao, daemon=True).start()

botao_upd = ctk.CTkButton(root, text="Atualizar", command=atualizar_app, width=90, height=28, corner_radius=10,
                          font=F, fg_color=BOTAO2, hover_color=HOVER)
botao_upd.configure(bg_color="#2f6fe8")
botao_upd.place(relx=1.0, x=-24, y=26, anchor="ne")

botao = ctk.CTkButton(direita, text="Baixar", command=iniciar, height=44, corner_radius=14,
                      font=FB, fg_color=ROXO, hover_color=HOVER)
botao.pack(fill="x", pady=(0, 10))
rodape = ctk.CTkFrame(root, fg_color="transparent")
rodape.pack(fill="x", padx=24)

def abrir_local():
    if os.path.exists(ultimo_arquivo):
        if os.name == "nt":
            subprocess.Popen(f'explorer /select,"{os.path.normpath(ultimo_arquivo)}"')
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(ultimo_arquivo)])
    elif os.path.isdir(pasta.get()):
        if os.name == "nt":
            os.startfile(pasta.get())
    else:
        log("Pasta nao encontrada.")

ctk.CTkButton(rodape, text="Abrir local", command=abrir_local, width=100, height=28, corner_radius=10,
              font=F, fg_color=BOTAO2, hover_color=HOVER).pack(side="right", padx=(12, 0))
barra = ctk.CTkProgressBar(rodape, height=8, fg_color=CARTAO, progress_color="#35c5ff")
barra.set(0)
barra.pack(side="left", fill="x", expand=True)
saida = ctk.CTkTextbox(root, height=80, corner_radius=14, fg_color=CARTAO, text_color=SUAVE, font=F, wrap="word")
saida.pack(fill="both", expand=True, padx=24, pady=(12, 20))

agendado, pedido = None, 0
imagem_atual = None

# ---------- previa em video (mini player) ----------
PASTA_PREVIA = tempfile.mkdtemp(prefix="zcreatools_")
atexit.register(shutil.rmtree, PASTA_PREVIA, ignore_errors=True)
player, tela_video, foto = None, None, None
arquivo_previa, carregando_video, tocando, arrastando = "", 0, False, 0.0
duracao_video = 0

controles = ctk.CTkFrame(esquerda, fg_color="transparent", height=30)
controles.pack(fill="x", padx=16)
botao_play = ctk.CTkButton(controles, text="\u25B6", width=34, height=28, corner_radius=10, font=F,
                           fg_color=ROXO, hover_color=HOVER, command=lambda: tocar(), state="disabled")
botao_play.pack(side="left")
rotulo_tempo = ctk.CTkLabel(controles, text="00:00 / 00:00", font=F, text_color=SUAVE, width=96)
rotulo_tempo.pack(side="right")

def pular(valor):
    global arrastando
    if player and duracao_video:
        arrastando = time.time() + 0.5
        player.seek(float(valor) * duracao_video, relative=False, accurate=False)
        rotulo_tempo.configure(text=f"{tempo(float(valor) * duracao_video)} / {tempo(duracao_video)}")

barrinha = ctk.CTkSlider(controles, from_=0, to=1, command=pular, progress_color=ROXO, button_color=TEXTO,
                         button_hover_color=TEXTO, fg_color=CAMPO, state="disabled")
barrinha.set(0)
barrinha.pack(side="left", fill="x", expand=True, padx=8)

def parar_player():
    global player, tela_video, foto, tocando, arquivo_previa, carregando_video, duracao_video
    if player:
        player.close_player()
    player, tela_video, foto, tocando = None, None, None, False
    arquivo_previa, carregando_video, duracao_video = "", 0, 0
    barrinha.set(0)
    barrinha.configure(state="disabled")
    botao_play.configure(text="\u25B6", state="disabled")
    rotulo_tempo.configure(text="00:00 / 00:00")

def pausar():
    global tocando
    if player and tocando:
        player.set_pause(True)
        tocando = False
        botao_play.configure(text="\u25B6")

def tocar(*_):
    global tocando, carregando_video
    if player:
        if tocando:
            pausar()
        else:
            if barrinha.get() >= 0.99:
                player.seek(0, relative=False)
            player.set_pause(False)
            tocando = True
            botao_play.configure(text="\u23F8")
    elif not carregando_video:
        carregando_video = pedido
        botao_play.configure(state="disabled")
        estado.configure(text="Carregando o video...", text_color=SUAVE)
        threading.Thread(target=baixar_previa, daemon=True,
                         args=(pedido, url.get().strip(), firefox.get())).start()

def baixar_previa(numero, link, firefox_):
    """Baixa uma copia leve (480p) so para assistir antes."""
    try:
        alvo = busca_spotify(link) if "spotify.com" in link else link
        opts = {"noplaylist": True, "playlist_items": "1", "logger": Logger(),
                "outtmpl": os.path.join(PASTA_PREVIA, f"previa{numero}.%(ext)s"),
                "format": "bv*+ba/b", "format_sort": ["res:480", "vcodec:h264", "acodec:aac"],
                "ffmpeg_location": BASE if os.path.exists(os.path.join(BASE, "ffmpeg.exe")) else None}
        if firefox_:
            opts["cookiesfrombrowser"] = ("firefox",)
        with yt_dlp.YoutubeDL(opts) as y:
            y.download([alvo])
        nomes = [n for n in os.listdir(PASTA_PREVIA)
                 if n.startswith(f"previa{numero}.") and not n.endswith((".part", ".ytdl"))]
        msgs.put(("video", (numero, os.path.join(PASTA_PREVIA, nomes[0]))))
    except Exception:
        msgs.put(("video", (numero, "")))

def abrir_player(numero, caminho):
    global player, tela_video, tocando, carregando_video
    if numero != pedido:
        return
    carregando_video = 0
    botao_play.configure(state="normal")
    if not caminho:
        estado.configure(text="Nao deu para reproduzir este link.", text_color="#fbbf24")
        return
    try:
        from ffpyplayer.player import MediaPlayer
        player = MediaPlayer(caminho, ff_opts={"out_fmt": "rgb24"})
    except Exception as e:
        log(f"Erro no player: {e}")
        return
    for w in quadro.winfo_children():
        w.destroy()
    tela_video = tk.Label(quadro, bg=CAMPO, bd=0, cursor="hand2")
    tela_video.pack(expand=True)
    tela_video.bind("<Button-1>", tocar)
    tocando = True
    botao_play.configure(text="\u23F8")
    barrinha.configure(state="normal")
    estado.configure(text="\u2713  Pronto para baixar", text_color="#4ade80")
    quadro_a_quadro(player)

def quadro_a_quadro(atual):
    global foto, duracao_video
    if player is not atual:  # este player ja foi fechado
        return
    frame, val = atual.get_frame()
    espera = 30
    if not duracao_video:
        duracao_video = atual.get_metadata().get("duration") or 0
    if val == "eof":
        pausar()
    elif frame:
        imagem, pts = frame
        largura, altura = imagem.get_size()
        img = Image.frombytes("RGB", (largura, altura), bytes(imagem.to_bytearray()[0]))
        foto = ImageTk.PhotoImage(ImageOps.contain(img, (int(304 * k), int(184 * k))))
        tela_video.configure(image=foto)
        if duracao_video and time.time() > arrastando:
            barrinha.set(pts / duracao_video)
            rotulo_tempo.configure(text=f"{tempo(pts)} / {tempo(duracao_video)}")
        if isinstance(val, float):
            espera = max(1, int(val * 1000))
    root.after(espera, quadro_a_quadro, atual)

def mostrar_previa(img, titulo, info, situacao, cor):
    global imagem_atual
    for w in quadro.winfo_children():
        w.destroy()
    imagem_atual = ctk.CTkImage(img, size=(304, 171)) if img else None
    capa = ctk.CTkLabel(quadro, text="" if img else "A miniatura aparece aqui", image=imagem_atual,
                        font=F, text_color=SUAVE)
    capa.pack(expand=True)
    pode_tocar = situacao.startswith("\u2713") and bool(info)  # so videos tem duracao
    if pode_tocar:
        capa.configure(cursor="hand2")
        capa.bind("<Button-1>", tocar)
    botao_play.configure(state="normal" if pode_tocar else "disabled")
    titulo_video.configure(text=titulo[:80])
    detalhe.configure(text=info)
    estado.configure(text=situacao, text_color=cor)

def carregar_previa(numero, link, firefox_):
    try:
        alvo = busca_spotify(link) if "spotify.com" in link else link
        opts = {"noplaylist": True, "playlist_items": "1", "logger": Logger()}
        if firefox_:
            opts["cookiesfrombrowser"] = ("firefox",)
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(alvo, download=False, process=True)
        if info.get("entries") is not None:
            info = list(info["entries"])[0]
        img = None
        if info.get("thumbnail"):
            try:
                req = Request(info["thumbnail"], headers={"User-Agent": "Mozilla/5.0"})
                img = Image.open(BytesIO(urlopen(req, timeout=20).read())).convert("RGB")
                img = ImageOps.pad(img, (608, 342), color=CAMPO)
            except Exception:
                img = None
        duracao = info.get("duration")
        msgs.put(("previa", (numero, img, info.get("title") or "", tempo(duracao) if duracao else "",
                             "\u2713  Pronto para baixar", "#4ade80")))
    except Exception:
        msgs.put(("previa", (numero, None, "", "", "Sem previa. Voce ainda pode tentar baixar.", "#fbbf24")))

def pedir_previa():
    link = url.get().strip()
    if link.startswith("http"):
        mostrar_previa(None, "", "", "Carregando...", SUAVE)
        threading.Thread(target=carregar_previa, daemon=True, args=(pedido, link, firefox.get())).start()

def link_mudou(*_):
    global agendado, pedido
    pedido += 1
    parar_player()
    if agendado:
        root.after_cancel(agendado)
    mostrar_previa(None, "", "", "Cole um link para comecar", SUAVE)
    if "spotify.com" in url.get() and tipo.get() != "Musica":
        tipo.set("Musica")
        atualizar()
    agendado = root.after(700, pedir_previa)

url.trace_add("write", link_mudou)
firefox.trace_add("write", link_mudou)
mostrar_previa(None, "", "", "Cole um link para comecar", SUAVE)

def ler():
    while not msgs.empty():
        k, v = msgs.get()
        if k == "log":
            saida.insert("end", v + "\n")
            saida.see("end")
        elif k == "bar":
            barra.set(v / 100)
        elif k == "arquivo":
            global ultimo_arquivo
            ultimo_arquivo = v
        elif k == "video":
            abrir_player(*v)
        elif k == "previa":
            if v[0] == pedido:  # ignora resposta de um link antigo
                mostrar_previa(*v[1:])
        elif k == "corte":
            if v[1] > 1:
                janela_corte(*v)
            else:
                log("Nao consegui ler a duracao. Baixando inteiro.")
                baixar_com(None, v[0])
        elif k == "instalar":
            # instala sozinho e reabre o programa ao terminar
            subprocess.Popen([v, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"],
                             env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))
            root.destroy()
            return
        else:
            botao.configure(state="normal")
            botao_upd.configure(state="normal")
    root.after(100, ler)
ler()
root.mainloop()
