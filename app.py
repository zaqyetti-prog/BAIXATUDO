import atexit, time
import faulthandler, gc, traceback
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

PASTA_APP = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "ZCREATOOLS")
os.makedirs(PASTA_APP, exist_ok=True)
ARQUIVO_ERRO = os.path.join(PASTA_APP, "erro.log")
try:
    registro = open(ARQUIVO_ERRO, "a", encoding="utf-8")
    faulthandler.enable(registro)
except OSError:
    registro = sys.stderr

def anotar_erro(*erro):
    traceback.print_exception(*(erro or sys.exc_info()), file=registro)
    registro.flush()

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

def mover_sem_apagar(origem, pasta):
    """Move para a pasta sem substituir um arquivo que ja exista."""
    base, ext = os.path.splitext(os.path.basename(origem))
    destino, n = os.path.join(pasta, base + ext), 2
    while os.path.exists(destino):
        destino, n = os.path.join(pasta, f"{base} ({n}){ext}"), n + 1
    shutil.move(origem, destino)
    return destino

def baixar_midia(url, tipo, formato, qualidade, pasta, firefox, trecho=None, item=None):
    os.makedirs(pasta, exist_ok=True)
    temporaria = tempfile.mkdtemp(prefix=".zc_", dir=pasta)
    feitos = []
    opts = {"outtmpl": os.path.join(temporaria, "%(title).200B.%(ext)s"),
            "noplaylist": True, "logger": Logger(), "progress_hooks": [progresso], "post_hooks": [feitos.append],
            "ffmpeg_location": BASE if os.path.exists(os.path.join(BASE, "ffmpeg.exe")) else None}
    if item:  # um video especifico de uma lista sem link proprio
        opts["noplaylist"] = False
        opts["playlist_items"] = str(item)
    if trecho:
        opts["download_ranges"] = yt_dlp.utils.download_range_func(None, [trecho])
        opts["force_keyframes_at_cuts"] = True
        log("Baixando o trecho, aguarde...")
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
    try:
        with yt_dlp.YoutubeDL(opts) as y:
            if y.download([url]) != 0 or not feitos:
                raise RuntimeError("Falha no download.")
        for arquivo in feitos:
            salvou(mover_sem_apagar(arquivo, pasta))
    finally:
        shutil.rmtree(temporaria, ignore_errors=True)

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

def baixar_lista(itens, link, tipo, formato, qualidade, pasta, firefox):
    falhas = 0
    for n, (indice, titulo, endereco) in enumerate(itens, 1):
        log(f"Baixando {n} de {len(itens)}: {titulo}")
        msgs.put(("bar", 0))
        try:
            if endereco:
                baixar_midia(endereco, tipo, formato, qualidade, pasta, firefox)
            else:
                baixar_midia(link, tipo, formato, qualidade, pasta, firefox, item=indice)
        except Exception as e:
            falhas += 1
            log(f"Nao foi possivel baixar '{titulo}': {e}")
    msgs.put(("bar", 100))
    log(f"Playlist: {len(itens) - falhas} de {len(itens)} baixados.")
    msgs.put(("fim", None))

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
root.geometry("960x680")
root.minsize(860, 620)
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
corpo.pack(fill="both", expand=True, padx=24, pady=(10, 0))
corpo.columnconfigure(0, weight=1, uniform="col", minsize=int(300 * k))
corpo.columnconfigure(1, minsize=int(500 * k))
corpo.rowconfigure(0, weight=1)
esquerda = ctk.CTkFrame(corpo, fg_color=CARTAO, corner_radius=20)
esquerda.grid(row=0, column=0, sticky="nsew", padx=(0, 14), pady=(0, 10))
direita = ctk.CTkFrame(corpo, fg_color="transparent")
direita.grid(row=0, column=1, sticky="new")

quadro = tk.Canvas(esquerda, bg=CAMPO, highlightthickness=0, width=10, height=int(150 * k))
quadro.pack(fill="both", expand=True, padx=16, pady=(16, 8))
titulo_video = ctk.CTkLabel(esquerda, text="", font=FB, text_color=TEXTO, justify="left", anchor="w")
titulo_video.pack(fill="x", padx=18)
largura_titulo = [0]

def quebrar_titulo(e):
    nova = max(200, int(e.width / k) - 10)
    if abs(nova - largura_titulo[0]) > 8:
        largura_titulo[0] = nova
        titulo_video.configure(wraplength=nova)

titulo_video.bind("<Configure>", quebrar_titulo)
detalhe = ctk.CTkLabel(esquerda, text="", font=F, text_color=SUAVE, anchor="w")
detalhe.pack(fill="x", padx=18)
lista_videos = ctk.CTkFrame(esquerda, fg_color=CAMPO, corner_radius=12)
caixa_lista = tk.Listbox(lista_videos, selectmode="multiple", bg=CAMPO, fg=TEXTO, selectbackground=ROXO,
                         selectforeground=TEXTO, bd=0, highlightthickness=0, activestyle="none",
                         exportselection=False, height=3, font=(FONTE, 10))
rolagem = ctk.CTkScrollbar(lista_videos, command=caixa_lista.yview)
caixa_lista.configure(yscrollcommand=rolagem.set)
rolagem.pack(side="right", fill="y", padx=(0, 4), pady=6)
caixa_lista.pack(side="left", fill="both", expand=True, padx=8, pady=8)
botao_assistir = ctk.CTkButton(esquerda, text="\u25B6  Assistir e cortar", height=34, corner_radius=12, font=F,
                               fg_color=BOTAO2, hover_color=HOVER, state="disabled", command=lambda: abrir_editor())
estado = ctk.CTkLabel(esquerda, text="", font=F, height=34, corner_radius=12, fg_color=CAMPO, text_color=SUAVE)
# os botoes de baixo sao reservados primeiro para nunca ficarem escondidos
estado.pack(side="bottom", fill="x", padx=16, pady=(8, 16), before=quadro)
botao_assistir.pack(side="bottom", fill="x", padx=16, pady=(8, 0), before=quadro)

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

def tempo(s, decimo=False):
    d = int(round(s * 10))
    h, resto = divmod(d // 10, 3600)
    m, seg = divmod(resto, 60)
    texto = f"{h}:{m:02d}:{seg:02d}" if h else f"{m:02d}:{seg:02d}"
    return f"{texto}.{d % 10}" if decimo else texto

def baixar_com(trecho, dados):
    botao.configure(state="disabled")
    barra.set(0)
    threading.Thread(target=trabalhar, daemon=True, args=dados + (trecho,)).start()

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

botao = ctk.CTkButton(direita, text="Baixar", height=44, corner_radius=14,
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

# ---------- previa do link ----------
agendado, pedido = None, 0
info_atual = None          # None = carregando, {} = sem previa
capa_original, foto_capa = None, None
marcados = []              # (caixa, item) da playlist
PASTA_PREVIA = tempfile.mkdtemp(prefix="zcreatools_")
atexit.register(shutil.rmtree, PASTA_PREVIA, ignore_errors=True)
previas = {}               # pedido -> arquivo ja baixado para assistir
editor = None

def desenhar_capa(*_):
    global foto_capa
    quadro.delete("all")
    w, h = quadro.winfo_width(), quadro.winfo_height()
    if w < 20 or h < 20:
        return
    if capa_original:
        foto_capa = ImageTk.PhotoImage(ImageOps.contain(capa_original, (w, h)))
        quadro.create_image(w // 2, h // 2, image=foto_capa)
    else:
        quadro.create_text(w // 2, h // 2, text="A miniatura aparece aqui", fill=SUAVE, font=(FONTE, -int(13 * k)))

quadro.bind("<Configure>", desenhar_capa)
quadro.bind("<Button-1>", lambda e: abrir_editor() if str(botao_assistir.cget("state")) == "normal" else None)

def mostrar_previa(info, situacao="", cor=None):
    """info: dicionario com o que foi lido do link (ou None / {})."""
    global info_atual, capa_original
    info_atual = info
    dados = info or {}
    capa_original = dados.get("capa")
    desenhar_capa()
    titulo_video.configure(text=dados.get("titulo", "")[:90])
    itens = dados.get("itens")
    lista_videos.pack_forget()
    quadro.configure(height=int(150 * k))
    quadro.pack_configure(expand=True, fill="both")
    caixa_lista.delete(0, "end")
    marcados.clear()
    if itens:
        detalhe.configure(text=f"Playlist com {len(itens)} videos (clique para desmarcar)")
        marcados.extend(itens)
        caixa_lista.insert("end", *[f"{item[0]}. {item[1]}" for item in itens])
        caixa_lista.selection_set(0, "end")
        quadro.configure(height=int(90 * k))
        quadro.pack_configure(expand=False, fill="x")
        lista_videos.pack(fill="both", expand=True, padx=16, pady=(6, 0))
    else:
        detalhe.configure(text=tempo(dados["duracao"]) if dados.get("duracao") else "")
    pode = bool(dados.get("duracao")) and not itens
    botao_assistir.configure(state="normal" if pode else "disabled")
    quadro.configure(cursor="hand2" if pode else "")
    if dados:
        situacao, cor = "\u2713  Pronto para baixar", "#4ade80"
    estado.configure(text=situacao, text_color=cor or SUAVE)

def baixar_capa(endereco):
    try:
        req = Request(endereco, headers={"User-Agent": "Mozilla/5.0"})
        return Image.open(BytesIO(urlopen(req, timeout=20).read())).convert("RGB")
    except Exception:
        return None

def miniatura_de(info):
    if info.get("thumbnail"):
        return info["thumbnail"]
    lista = info.get("thumbnails") or []
    return lista[-1].get("url") if lista else None

def carregar_previa(numero, link, firefox_):
    try:
        spotify = "spotify.com" in link
        alvo = busca_spotify(link) if spotify else link
        mix = bool(re.search(r"[?&]v=|youtu\.be/", link) and re.search(r"[?&]list=RD", link))
        opts = {"noplaylist": mix, "extract_flat": "in_playlist", "playlistend": 200, "logger": Logger()}
        if firefox_:
            opts["cookiesfrombrowser"] = ("firefox",)
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(alvo, download=False)
            entradas = list(info["entries"]) if info.get("entries") is not None else None
            if entradas is not None and (spotify or len(entradas) == 1):
                info = entradas[0]
                if info.get("_type") in ("url", "url_transparent"):
                    info = y.extract_info(info["url"], download=False)
                entradas = None
        dados = {"titulo": info.get("title") or "Sem titulo", "duracao": info.get("duration") or 0,
                 "url": info.get("webpage_url") if (spotify or mix) else link,
                 "ao_vivo": bool(info.get("is_live"))}
        if dados["ao_vivo"]:
            dados["duracao"] = 0
        capa = miniatura_de(info)
        if entradas:
            dados["duracao"] = 0
            dados["itens"] = [(n, e.get("title") or f"Video {n}",
                               e.get("url") if e.get("_type") in ("url", "url_transparent") else None)
                              for n, e in enumerate(entradas, 1) if e]
            capa = capa or miniatura_de(entradas[0])
        elif not dados["duracao"] and not dados["ao_vivo"] and info.get("url"):
            r = subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-i", info["url"]], capture_output=True,
                               text=True, errors="ignore", timeout=60, creationflags=NOWIN)
            t = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr)
            if t:
                dados["duracao"] = int(t[1]) * 3600 + int(t[2]) * 60 + float(t[3])
        dados["capa"] = baixar_capa(capa) if capa else None
        msgs.put(("previa", (numero, dados)))
    except Exception:
        msgs.put(("previa", (numero, {})))

def pedir_previa():
    link = url.get().strip()
    if link.startswith("http"):
        mostrar_previa(None, "Carregando...")
        threading.Thread(target=carregar_previa, daemon=True, args=(pedido, link, firefox.get())).start()

def link_mudou(*_):
    global agendado, pedido
    pedido += 1
    fechar_editor()
    if agendado:
        root.after_cancel(agendado)
    mostrar_previa(None, "Cole um link para comecar")
    if "spotify.com" in url.get() and tipo.get() != "Musica":
        tipo.set("Musica")
        atualizar()
    agendado = root.after(700, pedir_previa)

# mostra o aviso de "sem previa" quando a leitura falha
_mostrar = mostrar_previa
def mostrar_previa(info, situacao="", cor=None):
    if info == {}:
        situacao, cor = "Sem previa. Voce ainda pode tentar baixar.", "#fbbf24"
    _mostrar(info, situacao, cor)

# ---------- janela grande: assistir e cortar ----------
def fechar_editor():
    global editor
    if editor:
        editor.fechar()
        editor = None

def video_pronto(numero, caminho):
    if caminho:
        previas[numero] = caminho
    if editor and numero == pedido:
        editor.carregar(caminho)

def baixar_previa(numero, link, firefox_):
    """Baixa uma copia leve (480p) so para assistir antes."""
    try:
        def cancelar_antiga(_):
            if numero != pedido:
                raise yt_dlp.utils.DownloadCancelled()

        opts = {"noplaylist": True, "playlist_items": "1", "logger": Logger(),
                "progress_hooks": [cancelar_antiga],
                "outtmpl": os.path.join(PASTA_PREVIA, f"previa{numero}.%(ext)s"),
                "format": "bv*+ba/b", "format_sort": ["res:360", "vcodec:h264", "acodec:aac"],
                "ffmpeg_location": BASE if os.path.exists(os.path.join(BASE, "ffmpeg.exe")) else None}
        if firefox_:
            opts["cookiesfrombrowser"] = ("firefox",)
        with yt_dlp.YoutubeDL(opts) as y:
            y.download([link])
        nomes = [n for n in os.listdir(PASTA_PREVIA)
                 if n.startswith(f"previa{numero}.") and not n.endswith((".part", ".ytdl"))]
        msgs.put(("video", (numero, os.path.join(PASTA_PREVIA, nomes[0]))))
    except Exception as e:
        if numero == pedido:
            log(f"Erro na previa: {e}")
        msgs.put(("video", (numero, "")))

class Editor:
    def __init__(self, titulo, duracao, link):
        self.duracao = float(duracao)
        self.link = link
        self.ini, self.fim = 0.0, self.duracao
        self.pos = 0.0
        self.player, self.foto, self.imagem = None, None, None
        self.tocando, self.espiando, self.alvo, self.ultimo_seek = False, 0.0, None, 0.0
        self.aviso = "Carregando o video..."
        self.aberto = True

        j = self.j = ctk.CTkToplevel(root, fg_color=FUNDO)
        j.title("ZCREATOOLS - Assistir e cortar")
        largura = min(max(int(root.winfo_width() / k), 960), int(j.winfo_screenwidth() / k) - 40)
        altura = min(max(int(root.winfo_height() / k), 720), int(j.winfo_screenheight() / k) - 90)
        j.geometry(f"{largura}x{altura}")
        j.minsize(700, 540)
        if os.name == "nt":
            j.after(300, lambda: j.iconbitmap(os.path.join(BASE, "icone.ico")))
        j.columnconfigure(0, weight=1)
        j.rowconfigure(1, weight=1)

        ctk.CTkLabel(j, text=titulo[:100], font=FB, text_color=TEXTO).grid(row=0, column=0, padx=20, pady=(10, 6))
        self.tela = tk.Canvas(j, bg="#000000", highlightthickness=0, width=10, height=10, cursor="hand2")
        self.tela.grid(row=1, column=0, sticky="nsew", padx=20)
        self.tela.bind("<Button-1>", lambda e: self.tocar())
        self.tela.bind("<Configure>", lambda e: self.desenhar_video())

        t = ctk.CTkFrame(j, fg_color="transparent")
        t.grid(row=2, column=0, sticky="ew", padx=20, pady=(8, 0))
        self.botao_play = self.botao(t, "\u25B6  Tocar", self.tocar, 100, ROXO)
        self.botao_play.pack(side="left")
        for texto, passo in (("-1s", -1), ("-0.1s", -0.1), ("+0.1s", 0.1), ("+1s", 1)):
            self.botao(t, texto, lambda p=passo: self.ir(self.pos + p), 56).pack(side="left", padx=(8, 0))
        self.relogio = ctk.CTkLabel(t, text="", font=ctk.CTkFont(FONTE, 22, "bold"), text_color=TEXTO)
        self.relogio.pack(side="right")

        self.barra_play = self.barra(j, 3, self.arrastar_play)
        self.barra_corte = self.barra(j, 4, self.arrastar_corte)
        self.barra_corte.bind("<Button-1>", self.pegar_corte)
        self.ativo = 0

        linha = ctk.CTkFrame(j, fg_color="transparent")
        linha.grid(row=5, column=0, sticky="ew", padx=20)
        self.textos = []
        for i, (nome, lado) in enumerate((("Inicio", "left"), ("Fim", "right"))):
            c = ctk.CTkFrame(linha, fg_color=CARTAO, corner_radius=14)
            c.pack(side=lado)
            rot = ctk.CTkLabel(c, text=nome, font=FB, text_color=TEXTO)
            rot.grid(row=0, column=0, columnspan=4, pady=(4, 0))
            self.textos.append(rot)
            for col, (texto, passo) in enumerate((("-1s", -1), ("-0.1", -0.1), ("+0.1", 0.1), ("+1s", 1))):
                self.botao(c, texto, lambda i=i, p=passo: self.definir(i, (self.ini, self.fim)[i] + p), 48).grid(
                    row=1, column=col, padx=3)
            self.botao(c, f"Marcar {nome.lower()} aqui", lambda i=i: self.definir(i, self.pos, False), 200).grid(
                row=2, column=0, columnspan=4, pady=6)
        self.total = ctk.CTkLabel(linha, text="", font=F, text_color=SUAVE)
        self.total.pack(expand=True)

        b = ctk.CTkFrame(j, fg_color="transparent")
        b.grid(row=6, column=0, pady=12)
        self.botao(b, "Baixar inteiro", lambda: self.concluir(None), 180).pack(side="left", padx=8)
        self.botao(b, "Cortar e baixar", lambda: self.concluir((self.ini, self.fim)), 180, ROXO).pack(side="left", padx=8)

        j.protocol("WM_DELETE_WINDOW", fechar_editor)
        j.bind("<space>", lambda e: self.tocar())
        j.bind("<Left>", lambda e: self.ir(self.pos - 1))
        j.bind("<Right>", lambda e: self.ir(self.pos + 1))
        self.redesenhar()
        j.after(100, j.focus_force)

    def botao(self, pai, texto, comando, largura, cor=None):
        return ctk.CTkButton(pai, text=texto, command=comando, width=largura, height=32, corner_radius=10,
                             font=F, fg_color=cor or BOTAO2, hover_color=HOVER)

    def barra(self, j, linha, ao_arrastar):
        c = tk.Canvas(j, bg=FUNDO, highlightthickness=0, height=int(40 * k), width=10, cursor="hand2")
        c.grid(row=linha, column=0, sticky="ew", padx=20, pady=2)
        c.bind("<Configure>", lambda e: self.redesenhar())
        c.bind("<Button-1>", ao_arrastar)
        c.bind("<B1-Motion>", ao_arrastar)
        return c

    def segundos(self, tela, x):
        m = 16 * k
        return max(0.0, min(1.0, (x - m) / max(1, tela.winfo_width() - 2 * m))) * self.duracao

    def redesenhar(self):
        if not hasattr(self, "total"):
            return
        m, r = 16 * k, 11 * k
        for tela, pontos in ((self.barra_play, (self.pos,)), (self.barra_corte, (self.ini, self.fim))):
            tela.delete("all")
            w, meio = tela.winfo_width(), int(40 * k) / 2
            x = lambda s: m + (w - 2 * m) * s / self.duracao
            tela.create_line(m, meio, w - m, meio, width=8 * k, fill=CARTAO, capstyle="round")
            a, b = (0, self.pos) if len(pontos) == 1 else pontos
            tela.create_line(x(a), meio, x(b), meio, width=8 * k, fill=ROXO)
            if len(pontos) == 2:  # risco mostrando onde o video esta
                tela.create_line(x(self.pos), meio - r, x(self.pos), meio + r, width=2 * k, fill="#fbbf24")
            for s in pontos:
                tela.create_oval(x(s) - r, meio - r, x(s) + r, meio + r, fill=TEXTO, outline=ROXO, width=4 * k)
        self.relogio.configure(text=f"{tempo(self.pos, True)}  /  {tempo(self.duracao)}")
        self.textos[0].configure(text=f"Inicio  {tempo(self.ini, True)}")
        self.textos[1].configure(text=f"Fim  {tempo(self.fim, True)}")
        self.total.configure(text=f"Trecho: {tempo(self.fim - self.ini, True)}")

    def definir(self, i, s, mostrar=True):
        s = round(s, 1)
        if i == 0:
            self.ini = max(0.0, min(s, self.fim - 0.5))
        else:
            self.fim = min(self.duracao, max(s, self.ini + 0.5))
        if mostrar:  # leva o video ate o ponto, para conferir a imagem
            self.ir((self.ini, self.fim)[i])
        self.redesenhar()

    def pegar_corte(self, ev):
        s = self.segundos(self.barra_corte, ev.x)
        self.ativo = 0 if abs(s - self.ini) <= abs(s - self.fim) else 1
        self.definir(self.ativo, s)

    def arrastar_corte(self, ev):
        self.definir(self.ativo, self.segundos(self.barra_corte, ev.x))

    def arrastar_play(self, ev):
        self.ir(self.segundos(self.barra_play, ev.x))

    def ir(self, s):
        self.pos = max(0.0, min(s, self.duracao))
        self.alvo = self.pos
        self.redesenhar()

    def carregar(self, caminho):
        if self.player:
            return
        if not caminho:
            self.aviso = "Nao deu para reproduzir este link. Voce ainda pode cortar pelos tempos."
            self.desenhar_video()
            return
        try:
            from ffpyplayer.player import MediaPlayer
            self.player = MediaPlayer(caminho, ff_opts={"out_fmt": "rgb24", "paused": True})
        except Exception as e:
            self.aviso = f"Erro no player: {e}"
            self.desenhar_video()
            return
        self.aviso = ""
        self.desenhar_video()
        self.j.after(300, lambda: self.ir(self.pos))  # mostra o primeiro quadro
        self.laco()

    def tocar(self):
        if not self.player:
            return
        self.tocando = not self.tocando
        if self.tocando and self.pos >= self.duracao - 0.3:
            self.ir(0)
        self.espiando = 0.0
        self.player.set_mute(False)
        self.player.set_pause(not self.tocando)
        self.botao_play.configure(text="\u23F8  Pausar" if self.tocando else "\u25B6  Tocar")

    def laco(self):
        if not self.aberto:
            return
        try:
            espera = self.passo_do_player()
        except Exception:
            anotar_erro()
            espera = 200
        if self.aberto:
            self.j.after(espera, self.laco)

    def passo_do_player(self):
        agora = time.time()
        if self.alvo is not None and agora - self.ultimo_seek > 0.12:
            destino, self.alvo, self.ultimo_seek = self.alvo, None, agora
            if not self.tocando:  # toca sem som so ate aparecer o quadro certo
                self.espiando = destino + 0.000001
                self.player.set_mute(True)
                self.player.set_pause(False)
            self.player.seek(min(destino, max(0.0, self.duracao - 0.1)), relative=False, accurate=True)
        frame, val = self.player.get_frame()
        pts = None
        if frame:
            img, pts = frame
            self.imagem = Image.frombytes("RGB", img.get_size(), bytes(img.to_bytearray()[0]))
            self.desenhar_video()
        if self.espiando:
            chegou = pts is not None and abs(pts - self.espiando) < 0.25
            if chegou or agora - self.ultimo_seek > 1.5:
                self.player.set_pause(True)
                self.player.set_mute(False)
                self.espiando = 0.0
        elif self.tocando and self.alvo is None and agora - self.ultimo_seek > 0.6:
            atual = pts if pts is not None else self.player.get_pts()
            if val == "eof" or atual >= self.duracao - 0.05:
                self.tocar()
            else:
                self.pos = max(0.0, atual)
                self.redesenhar()
        espera = int(val * 1000) if frame and isinstance(val, float) and val > 0 else 20
        return max(5, min(espera, 60))

    def desenhar_video(self):
        w, h = self.tela.winfo_width(), self.tela.winfo_height()
        self.tela.delete("all")
        if w < 20 or h < 20:
            return
        img = self.imagem or capa_original
        if img:
            self.foto = ImageTk.PhotoImage(ImageOps.contain(img, (w, h), Image.BILINEAR))
            self.tela.create_image(w // 2, h // 2, image=self.foto)
        if self.aviso:
            caixa = self.tela.create_text(w // 2, h - int(24 * k), text=self.aviso, fill=TEXTO, font=(FONTE, -int(15 * k)))
            fundo = self.tela.create_rectangle(self.tela.bbox(caixa), fill="#000000", outline="#000000")
            self.tela.tag_lower(fundo, caixa)

    def concluir(self, trecho):
        dados = (self.link, tipo.get(), formato.get(), qualidade.get(), pasta.get(), firefox.get())
        if trecho and trecho[0] <= 0 and trecho[1] >= self.duracao:
            trecho = None  # trecho = video todo
        fechar_editor()
        baixar_com(trecho, dados)

    def fechar(self):
        self.aberto = False
        if self.player:
            self.player.close_player()
            self.player = None
        self.j.destroy()

def abrir_editor():
    global editor
    if editor:
        editor.j.lift()
        return
    if not info_atual or not info_atual.get("duracao"):
        return
    editor = Editor(info_atual["titulo"], info_atual["duracao"], info_atual["url"])
    if pedido in previas:
        editor.carregar(previas[pedido])
    else:
        threading.Thread(target=baixar_previa, daemon=True,
                         args=(pedido, info_atual["url"], firefox.get())).start()

def iniciar():
    link = url.get().strip()
    if not link.startswith("http"):
        log("Cole um link valido.")
        return
    dados = (link, tipo.get(), formato.get(), qualidade.get(), pasta.get(), firefox.get())
    if tipo.get() == "Imagem":
        baixar_com(None, dados)
    elif info_atual is None:
        log("Aguarde o link terminar de carregar.")
    elif info_atual.get("itens"):
        itens = [marcados[i] for i in caixa_lista.curselection()]
        if not itens:
            log("Marque pelo menos um video da lista.")
            return
        botao.configure(state="disabled")
        threading.Thread(target=baixar_lista, daemon=True, args=(itens,) + dados).start()
    elif info_atual.get("ao_vivo"):
        log("Videos ao vivo nao sao suportados. Espere a transmissao terminar.")
    elif info_atual.get("duracao"):
        abrir_editor()
    else:
        baixar_com(None, dados)

botao.configure(command=iniciar)
# o rodape e reservado primeiro, para nunca sumir quando a janela diminui
for w in (corpo, rodape, saida):
    w.pack_forget()
saida.configure(height=90)
saida.pack(side="bottom", fill="x", padx=24, pady=(10, 16))
rodape.pack(side="bottom", fill="x", padx=24)
corpo.pack(fill="both", expand=True, padx=24, pady=(10, 0))
url.trace_add("write", link_mudou)
firefox.trace_add("write", link_mudou)
mostrar_previa(None, "Cole um link para comecar")

gc.disable()

def limpar_memoria():
    gc.collect()
    root.after(5000, limpar_memoria)

root.report_callback_exception = anotar_erro
limpar_memoria()

def tratar_mensagens():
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
            video_pronto(*v)
        elif k == "previa":
            if v[0] == pedido:  # ignora resposta de um link antigo
                mostrar_previa(v[1])
        elif k == "instalar":
            # instala sozinho e reabre o programa ao terminar
            subprocess.Popen([v, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"],
                             env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))
            root.destroy()
            return True
        else:
            botao.configure(state="normal")
            botao_upd.configure(state="normal")

def ler():
    fechou = False
    try:
        fechou = tratar_mensagens()
    except Exception:
        anotar_erro()
    if not fechou:  # um erro nunca pode parar a leitura das mensagens
        root.after(100, ler)
ler()
root.mainloop()
