"""
HAlexandre - Radar de IA
Todo dia: junta as novidades de IA de várias fontes (empresas, China, ferramentas,
notícias), pede ao Gemini um resumo fácil em português, manda no Telegram e
atualiza o catálogo da página (site/catalogo.json e site/novidades.json).
Também guarda o ranking das IAs da Artificial Analysis (site/ranking.json), uma vez por dia.
"""
import datetime as dt
import email.utils
import html
import json
import os
import re
import sys
import time
import urllib.parse

import requests
from bs4 import BeautifulSoup

GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
SITE_URL = os.environ.get("SITE_URL", "https://halexandre1.github.io/Radar_IA/")
FORCAR_ENVIO = os.environ.get("FORCAR_ENVIO", "") == "1"
AA_KEY = os.environ.get("AA_API_KEY", "").strip()

ARQ_ESTADO = "estado.json"
ARQ_CATALOGO = "site/catalogo.json"
ARQ_NOVIDADES = "site/novidades.json"
ARQ_RANKING = "site/ranking.json"
AA_LINK = "https://artificialanalysis.ai/leaderboards/models"
JANELA_HORAS = 48
MAX_ITENS_GEMINI = 160

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
S = requests.Session()
S.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9,pt-BR;q=0.8"})

PALAVRAS_IA = re.compile(
    r"\b(AI|A\.I\.|IA|LLM|GPT|ChatGPT|Claude|Gemini|Llama|Mistral|Qwen|DeepSeek|Kimi|"
    r"Grok|Copilot|agent|agente|modelo|model|machine learning|neural|diffusion|"
    r"intelig[eê]ncia artificial|artificial intelligence|chatbot|Sora|Veo|Midjourney|"
    r"Runway|ElevenLabs|Perplexity|OpenAI|Anthropic|DeepMind|Hugging ?Face|transformer)\b",
    re.I)

# ------------------------------------------------------------------ fontes
FEEDS = [
    # (nome, url, grupo, filtrar_por_ia)
    ("OpenAI", "https://openai.com/news/rss.xml", "Empresas", False),
    ("Google AI", "https://blog.google/technology/ai/rss/", "Empresas", False),
    ("Google DeepMind", "https://deepmind.google/blog/rss.xml", "Empresas", False),
    ("Microsoft", "https://blogs.microsoft.com/feed/", "Empresas", True),
    ("Hugging Face Blog", "https://huggingface.co/blog/feed.xml", "Empresas", False),
    ("NVIDIA Blog", "https://blogs.nvidia.com/feed/", "Empresas", True),
    ("Qwen (Alibaba)", "https://qwenlm.github.io/blog/index.xml", "China", False),
    ("TechCrunch IA", "https://techcrunch.com/category/artificial-intelligence/feed/", "Notícias", False),
    ("The Verge IA", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml", "Notícias", False),
    ("VentureBeat IA", "https://venturebeat.com/category/ai/feed/", "Notícias", False),
    ("MIT Tech Review IA", "https://www.technologyreview.com/topic/artificial-intelligence/feed", "Notícias", False),
    ("TechNode (China)", "https://technode.com/feed/", "China", True),
    ("Pandaily (China)", "https://pandaily.com/feed/", "China", True),
    ("SCMP Tech (China)", "https://www.scmp.com/rss/36/feed", "China", True),
    ("Tecnoblog", "https://tecnoblog.net/feed/", "Brasil", True),
    ("Canaltech", "https://canaltech.com.br/rss/", "Brasil", True),
    ("Hacker News", "https://hnrss.org/frontpage?points=120", "Comunidade", True),
    ("Product Hunt IA", "https://www.producthunt.com/feed?category=artificial-intelligence", "Ferramentas", False),
]
PAGINAS = [
    # (nome, url, prefixo de link que indica um post)
    ("Anthropic", "https://www.anthropic.com/news", "/news/"),
    ("Mistral AI", "https://mistral.ai/news", "/news/"),
]
ORGS_CHINA = ["Qwen", "deepseek-ai", "moonshotai", "zai-org", "MiniMaxAI", "baidu", "tencent",
              "ByteDance-Seed", "XiaomiMiMo", "stepfun-ai", "inclusionAI", "Wan-AI",
              "OpenGVLab", "Kwai-Kolors", "THUDM", "internlm"]


def agora():
    return dt.datetime.now(dt.timezone.utc)


def limpar(txt, n=350):
    txt = html.unescape(re.sub(r"<[^>]+>", " ", txt or ""))
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt if len(txt) <= n else txt[: n - 1].rsplit(" ", 1)[0] + "…"


def data_feed(txt):
    if not txt:
        return None
    try:
        d = email.utils.parsedate_to_datetime(txt)
    except Exception:  # noqa: BLE001
        try:
            d = dt.datetime.fromisoformat(txt.replace("Z", "+00:00"))
        except Exception:  # noqa: BLE001
            return None
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)


def item(fonte, grupo, titulo, link, resumo="", data=None, extra=""):
    return {"fonte": fonte, "grupo": grupo, "titulo": limpar(titulo, 200), "link": link,
            "resumo": limpar(resumo), "data": data.isoformat() if data else "", "extra": extra}


def ler_feed(nome, url, grupo, filtrar):
    r = S.get(url, timeout=30)
    r.raise_for_status()
    sopa = BeautifulSoup(r.content, "xml")
    limite = agora() - dt.timedelta(hours=JANELA_HORAS)
    saida = []
    for e in sopa.find_all(["item", "entry"])[:60]:
        titulo = e.title.get_text(" ", strip=True) if e.title else ""
        link_tag = e.find("link")
        link = (link_tag.get("href") or link_tag.get_text(strip=True)) if link_tag else ""
        resumo_tag = e.find(["description", "summary", "content"])
        resumo = resumo_tag.get_text(" ", strip=True) if resumo_tag else ""
        data_tag = e.find(["pubDate", "published", "updated", "dc:date"])
        data = data_feed(data_tag.get_text(strip=True)) if data_tag else None
        if data and data < limite:
            continue
        if filtrar and not PALAVRAS_IA.search(titulo + " " + resumo[:300]):
            continue
        if titulo and link:
            saida.append(item(nome, grupo, titulo, link, resumo, data))
    return saida


def ler_pagina(nome, url, prefixo):
    r = S.get(url, timeout=30)
    r.raise_for_status()
    sopa = BeautifulSoup(r.text, "html.parser")
    saida, vistos = [], set()
    for a in sopa.find_all("a", href=True):
        href = urllib.parse.urljoin(url, a["href"]).split("#")[0]
        caminho = urllib.parse.urlparse(href).path
        if prefixo not in caminho or caminho.rstrip("/").endswith(prefixo.rstrip("/")):
            continue
        titulo = limpar(a.get_text(" "), 200)
        if len(titulo) < 8 or href in vistos:
            continue
        vistos.add(href)
        saida.append(item(nome, "Empresas" if nome != "DeepSeek" else "China", titulo, href))
        if len(saida) >= 12:
            break
    return saida


def hf_trending():
    saida = []
    r = S.get("https://huggingface.co/api/models",
              params={"sort": "trendingScore", "direction": "-1", "limit": "25"}, timeout=30)
    r.raise_for_status()
    for m in r.json():
        mid = m.get("id") or m.get("modelId")
        saida.append(item("Hugging Face (modelos em alta)", "Modelos abertos", mid,
                          f"https://huggingface.co/{mid}",
                          f"Tipo: {m.get('pipeline_tag') or '?'}; curtidas: {m.get('likes', 0)}"))
    r = S.get("https://huggingface.co/api/spaces",
              params={"sort": "trendingScore", "direction": "-1", "limit": "15"}, timeout=30)
    r.raise_for_status()
    for sp in r.json():
        sid = sp.get("id")
        saida.append(item("Hugging Face (apps em alta)", "Ferramentas", sid,
                          f"https://huggingface.co/spaces/{sid}",
                          f"App/demo de IA para testar no navegador; curtidas: {sp.get('likes', 0)}"))
    return saida


def hf_china():
    saida = []
    limite = agora() - dt.timedelta(days=3)
    for org in ORGS_CHINA:
        try:
            r = S.get("https://huggingface.co/api/models",
                      params={"author": org, "sort": "createdAt", "direction": "-1", "limit": "5"},
                      timeout=30)
            r.raise_for_status()
        except Exception:  # noqa: BLE001
            continue
        for m in r.json():
            criado = data_feed(m.get("createdAt", ""))
            if criado and criado >= limite:
                mid = m.get("id") or m.get("modelId")
                saida.append(item(f"Hugging Face · {org}", "China", f"Novo modelo: {mid}",
                                  f"https://huggingface.co/{mid}",
                                  f"Tipo: {m.get('pipeline_tag') or '?'}", criado))
        time.sleep(0.3)
    return saida


def github_trending():
    r = S.get("https://github.com/trending?since=daily", timeout=30)
    r.raise_for_status()
    sopa = BeautifulSoup(r.text, "html.parser")
    saida = []
    for art in sopa.select("article.Box-row"):
        a = art.select_one("h2 a")
        if not a:
            continue
        repo = re.sub(r"\s+", "", a.get_text())
        desc = art.select_one("p")
        desc = desc.get_text(" ", strip=True) if desc else ""
        if PALAVRAS_IA.search(repo + " " + desc):
            saida.append(item("GitHub (em alta hoje)", "Ferramentas", repo,
                              f"https://github.com/{repo}", desc))
    return saida


def coletar(est):
    todos, status = [], {}
    tarefas = [(n, (lambda n=n, u=u, g=g, f=f: ler_feed(n, u, g, f))) for n, u, g, f in FEEDS]
    tarefas += [(n, (lambda n=n, u=u, p=p: ler_pagina(n, u, p))) for n, u, p in PAGINAS]
    tarefas += [("Hugging Face em alta", hf_trending), ("Hugging Face China", hf_china),
                ("GitHub em alta", github_trending)]
    for nome, func in tarefas:
        try:
            itens = func()
            status[nome] = f"ok ({len(itens)})"
            todos += itens
        except Exception as e:  # noqa: BLE001
            status[nome] = f"erro: {str(e)[:120]}"
    novos, chaves = [], set()
    for it in todos:
        chave = re.sub(r"[?#].*$", "", it["link"]).rstrip("/").lower()
        if chave in est["vistos"] or chave in chaves:
            continue
        chaves.add(chave)
        it["chave"] = chave
        novos.append(it)
    # prioridade: empresas e China primeiro, depois ferramentas, notícias, comunidade
    ordem = {"Empresas": 0, "China": 1, "Ferramentas": 2, "Modelos abertos": 3,
             "Notícias": 4, "Brasil": 5, "Comunidade": 6}
    novos.sort(key=lambda x: (ordem.get(x["grupo"], 9), x["data"] == ""))
    return novos, status

# ------------------------------------------------------------------ Gemini

def escolher_modelos():
    preferidos = []
    try:
        r = S.get("https://generativelanguage.googleapis.com/v1beta/models",
                  params={"key": GEMINI_KEY, "pageSize": 200}, timeout=30)
        r.raise_for_status()
        for m in r.json().get("models", []):
            nome = m["name"].split("/")[-1]
            if "generateContent" not in m.get("supportedGenerationMethods", []):
                continue
            if "flash" not in nome or re.search(r"(lite|image|tts|audio|live|embed|thinking|exp)", nome):
                continue
            versao = re.search(r"(\d+(?:\.\d+)?)", nome)
            preferidos.append((float(versao.group(1)) if versao else 0, "preview" not in nome, nome))
    except Exception as e:  # noqa: BLE001
        print("Não consegui listar modelos do Gemini:", e)
    preferidos.sort(reverse=True)
    nomes = [n for *_, n in preferidos][:4]
    for reserva in ("gemini-flash-latest", "gemini-2.5-flash"):
        if reserva not in nomes:
            nomes.append(reserva)
    return nomes


PROMPT = """Você é o editor do "Radar de IA" do Herbert, um profissional da área fiscal/contábil
em Goiânia que não é programador, mas adora tecnologia e cria apps com ajuda de IA.
Ele quer ficar bem informado sobre IA no mundo todo (incluindo a CHINA), com linguagem
MUITO SIMPLES, como se explicasse para um amigo. Nada de jargão; se usar um termo técnico,
explique em poucas palavras.

Abaixo estão as novidades coletadas hoje (JSON). Faça:

1) "destaques": escolha de 8 a 12 itens mais importantes/úteis (sem repetir o mesmo
   assunto vindo de fontes diferentes — junte-os). Para cada um:
   - "titulo": título curto em português (máx. 80 caracteres)
   - "explicacao": 1 ou 2 frases simples dizendo o que é e por que importa
   - "categoria": uma destas: "Lançamento grande", "China", "Ferramenta prática",
     "Vídeo", "Áudio e voz", "Imagem", "Programação", "Mercado e negócios"
   - "empresa": quem fez (se souber)
   - "pais": país da empresa (ex.: "EUA", "China", "França", "Brasil")
   - "importancia": 1 a 5 (5 = muito importante)
   - "link": o link do item original (copie exatamente da entrada)
   - "dica": opcional, 1 frase de como o Herbert poderia usar isso no trabalho ou nos
     projetos dele (só se fizer sentido de verdade)
   Garanta pelo menos 1 destaque da China se houver algo relevante da China.
2) "catalogo": TODAS as ferramentas, apps ou modelos concretos que alguém pode usar
   (não notícias genéricas), mesmo os que não entraram nos destaques. Para cada um:
   "nome", "link" (site oficial se souber, senão o link da entrada), "o_que_faz"
   (1 frase simples), "categoria" (mesma lista acima, exceto "Mercado e negócios";
   use "Texto e assistentes" para chatbots/assistentes e "Produtividade" para ferramentas
   de trabalho), "preco" ("Grátis", "Gratuito com limites", "Pago", "Código aberto"
   ou "Não informado"), "empresa", "pais".
3) "frase": uma frase curta e simpática resumindo o dia na IA.

Responda SOMENTE com JSON válido no formato:
{"destaques":[...], "catalogo":[...], "frase":"..."}

NOVIDADES:
"""


def perguntar_gemini(itens):
    entrada = [{k: it[k] for k in ("fonte", "grupo", "titulo", "link", "resumo", "extra") if it.get(k)}
               for it in itens[:MAX_ITENS_GEMINI]]
    corpo = {
        "contents": [{"role": "user", "parts": [{"text": PROMPT + json.dumps(entrada, ensure_ascii=False)}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4},
    }
    erros = []
    for modelo in escolher_modelos():
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent"
        for tentativa in range(3):
            try:
                r = S.post(url, params={"key": GEMINI_KEY}, json=corpo, timeout=240)
                if r.status_code in (429, 500, 503):
                    time.sleep(20 * (tentativa + 1))
                    continue
                r.raise_for_status()
                partes = r.json()["candidates"][0]["content"]["parts"]
                texto = "".join(p.get("text", "") for p in partes)
                texto = re.sub(r"^```(json)?|```$", "", texto.strip()).strip()
                dados = json.loads(texto)
                print("Gemini usado:", modelo)
                return dados, modelo
            except Exception as e:  # noqa: BLE001
                erros.append(f"{modelo}: {str(e)[:150]}")
                break
    raise RuntimeError("Gemini falhou: " + " | ".join(erros))

# ------------------------------------------------------------------ Ranking (Artificial Analysis)
#
# A Artificial Analysis aplica as mesmas provas difíceis em todas as IAs e dá uma nota
# (Intelligence Index). A API dela é gratuita (100 consultas por dia; usamos 1 a 5 por dia)
# e pede que a fonte seja citada, por isso o link aparece no site e no Telegram.

AA_URLS = ["https://artificialanalysis.ai/api/v2/language/models/free",   # plano gratuito
           "https://artificialanalysis.ai/api/v2/language/models"]
EMPRESAS_CHINA = re.compile(r"deepseek|alibaba|qwen|moonshot|kimi|zhipu|z\.ai|glm|minimax|bytedance|"
                            r"doubao|tencent|hunyuan|baidu|ernie|xiaomi|mimo|stepfun|iflytek|sensetime|"
                            r"01\.ai|baichuan|meituan|longcat|inclusion|ant group", re.I)
PAISES = {"US": "EUA", "USA": "EUA", "UNITED STATES": "EUA", "CN": "China", "CHINA": "China",
          "FR": "França", "FRANCE": "França", "GB": "Reino Unido", "UK": "Reino Unido",
          "UNITED KINGDOM": "Reino Unido", "CA": "Canadá", "CANADA": "Canadá", "KR": "Coreia do Sul",
          "SOUTH KOREA": "Coreia do Sul", "JP": "Japão", "JAPAN": "Japão", "IL": "Israel",
          "ISRAEL": "Israel", "AE": "Emirados Árabes", "UAE": "Emirados Árabes", "IN": "Índia",
          "INDIA": "Índia", "DE": "Alemanha", "GERMANY": "Alemanha", "BR": "Brasil", "BRAZIL": "Brasil"}
# palavras de "nível de esforço" que a AA põe no nome; o mesmo modelo aparece várias vezes
ESFORCO = re.compile(r"\s*(\([^)]*\)|,?\s*default fallback|(?<![\w-])(xhigh|x-high|high|medium|low|minimal|"
                     r"non-reasoning|reasoning|thinking|adaptive)(?![\w-]))", re.I)
# "Max" pode ser nível de esforço ("Opus 5.6 Max") ou parte do nome ("Qwen3 Max"):
# só é tirado quando vem com "Default Fallback" ou o mesmo modelo aparece com outro nível marcado
MAX_FIM = re.compile(r"[\s,]+max$", re.I)


def numero(v):
    try:
        v = float(v)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def baixar_aa():
    erros = []
    # sem o "disfarce" de navegador da sessão principal: é uma API, não um site
    cab = {"x-api-key": AA_KEY, "Accept": "application/json", "User-Agent": "HAlexandre-Radar/1.0"}
    for url in AA_URLS:
        modelos, pagina = [], 1
        try:
            while pagina <= 6:
                r = requests.get(url, headers=cab, params={"page": pagina}, timeout=60)
                if r.status_code >= 400:
                    motivo = limpar(r.text, 200).replace(AA_KEY, "***") if AA_KEY else limpar(r.text, 200)
                    raise RuntimeError(f"recusado ({r.status_code}): {motivo}")
                corpo = r.json()
                modelos += corpo.get("data") or []
                if not (corpo.get("pagination") or {}).get("has_more"):
                    break
                pagina += 1
            if modelos:
                return modelos, corpo.get("intelligence_index_version") or ""
            erros.append(f"{url}: lista vazia")
        except Exception as e:  # noqa: BLE001
            erros.append(f"{url.rsplit('/v2/', 1)[-1]}: {str(e)[:120]}")
    raise RuntimeError(" | ".join(erros))


def preco_medio(p):
    """Preço por 1 milhão de tokens, misturando 3 de entrada para 1 de saída (como a AA faz)."""
    if numero(p.get("price_1m_blended_3_to_1")) is not None:
        return numero(p["price_1m_blended_3_to_1"])
    ent, sai = numero(p.get("price_1m_input_tokens")), numero(p.get("price_1m_output_tokens"))
    return round((3 * ent + sai) / 4, 2) if ent is not None and sai is not None else None


def nome_base(nome):
    base = ESFORCO.sub("", nome or "")
    return re.sub(r"\s{2,}", " ", base).strip(" ,") or (nome or "").strip()


def pais_de(criador):
    bruto = str(criador.get("country") or "").strip()
    pais = PAISES.get(bruto.upper(), bruto)
    nome = str(criador.get("name") or "")
    if not pais and EMPRESAS_CHINA.search(nome):
        pais = "China"
    elif not pais and re.search(r"anthropic|openai|google|meta|xai|x\.ai|microsoft|amazon|nvidia|ibm|"
                                r"perplexity|reka|liquid|ai2|allen|cohere_us|databricks|snowflake", nome, re.I):
        pais = "EUA"
    elif not pais and re.search(r"mistral", nome, re.I):
        pais = "França"
    elif not pais and re.search(r"cohere", nome, re.I):
        pais = "Canadá"
    return pais


def montar_ranking(modelos):
    com_nivel = set()   # nomes que aparecem com um nível de esforço marcado, ex. "(High)"
    for m in modelos:
        bruto = (m.get("name") or "").strip()
        if nome_base(bruto) != bruto:
            com_nivel.add(nome_base(bruto).lower())
    melhores = {}
    for m in modelos:
        ev = m.get("evaluations") or m.get("indices") or m.get("headline_indices") or {}
        nota = numero(ev.get("artificial_analysis_intelligence_index") or ev.get("intelligence_index")
                      or m.get("artificial_analysis_intelligence_index") or m.get("intelligence_index"))
        if nota is None:
            continue
        criador = m.get("model_creator") or {}
        perf = m.get("performance") or {}
        preco = (m.get("pricing") or {})
        reg = {
            "nome": nome_base(m.get("name")),
            "versao": (m.get("name") or "").strip(),
            "empresa": (criador.get("name") or "").strip(),
            "pais": pais_de(criador),
            "nota": round(nota, 1),
            "aberto": bool((m.get("licensing") or {}).get("is_open_weights")),
            "preco": preco_medio(preco),
            "velocidade": numero(perf.get("median_output_tokens_per_second")
                                 or (m.get("performance_v3") or {}).get("mean_output_tokens_per_second")
                                 or m.get("median_output_tokens_per_second")),
            "lancamento": (m.get("release_date") or "")[:10],
        }
        curto = MAX_FIM.sub("", reg["nome"])
        if curto != reg["nome"] and ("default fallback" in reg["versao"].lower() or curto.lower() in com_nivel):
            reg["nome"] = curto
        chave = (reg["empresa"].lower(), reg["nome"].lower())
        if chave not in melhores or reg["nota"] > melhores[chave]["nota"]:
            melhores[chave] = reg
    lista = sorted(melhores.values(), key=lambda x: (-x["nota"], x["preco"] or 1e9))
    for i, reg in enumerate(lista, 1):
        reg["pos"] = i
    return lista


def comparar_ranking(antes, depois):
    """Frases simples com o que mudou no topo desde a última vez."""
    if not antes:
        return []
    velho = {x["nome"]: x["pos"] for x in antes}
    mud = []
    if depois and antes[0]["nome"] != depois[0]["nome"]:
        mud.append(f"Novo 1º lugar: {depois[0]['nome']} ({depois[0]['empresa']}), no lugar de {antes[0]['nome']}")
    for x in depois[:10]:
        if x["pos"] == 1 and mud:
            continue
        if x["nome"] not in velho:
            mud.append(f"{x['nome']} estreou em {x['pos']}º lugar")
        elif velho[x["nome"]] > 10:
            mud.append(f"{x['nome']} subiu para o top 10 ({x['pos']}º)")
    return mud[:5]


def atualizar_ranking(hoje):
    """Uma vez por dia. Devolve o ranking novo (ou None se não deu/já estava em dia)."""
    atual = ler_json(ARQ_RANKING, {})
    if not AA_KEY:
        return None
    if atual.get("atualizado") == hoje:
        return atual
    modelos, versao = baixar_aa()
    lista = montar_ranking(modelos)
    if len(lista) < 5:
        exemplo = sorted((modelos[0] or {}).keys()) if modelos else []
        raise RuntimeError(f"só {len(lista)} de {len(modelos)} modelos com nota; campos: {exemplo}")
    top_antes = atual.get("geral") or []
    novo = {
        "atualizado": hoje,
        "fonte": "Artificial Analysis",
        "link": AA_LINK,
        "versao_indice": versao,
        "total_modelos": len(lista),
        "geral": lista[:20],
        "abertos": [x for x in lista if x["aberto"]][:5],
        "china": [x for x in lista if x["pais"] == "China"][:5],
        "mudancas": comparar_ranking(top_antes, lista),
        "primeira_vez": not top_antes,
        "enviado_em": atual.get("enviado_em", ""),
    }
    gravar_json(ARQ_RANKING, novo)
    return novo


def bloco_ranking(rk, hoje_data):
    """Vai no resumo do Telegram às segundas, na 1ª vez e quando o topo muda."""
    if not rk or not rk.get("geral"):
        return None
    if not (rk.get("mudancas") or rk.get("primeira_vez") or hoje_data.weekday() == 0):
        return None
    e = html.escape
    linhas = ["🏅 <b>Ranking das IAs</b> <i>(nota das provas da Artificial Analysis)</i>"]
    medalhas = ["🥇", "🥈", "🥉", "4.", "5."]
    for x, md in zip(rk["geral"][:5], medalhas):
        linhas.append(f"{md} {e(x['nome'])} · {e(x['empresa'])} · <b>{x['nota']:g}</b>")
    if rk.get("abertos"):
        a = rk["abertos"][0]
        linhas.append(f"🔓 Melhor aberta (dá para baixar e usar de graça): {e(a['nome'])} ({a['nota']:g})")
    if rk.get("china"):
        c = rk["china"][0]
        linhas.append(f"🇨🇳 Melhor da China: {e(c['nome'])} ({c['nota']:g})")
    for m in rk.get("mudancas") or []:
        linhas.append(f"🆕 {e(m)}")
    linhas.append(f'<a href="{SITE_URL}#ranking">Ranking completo</a> · fonte: '
                  f'<a href="{AA_LINK}">Artificial Analysis</a>')
    return "\n".join(linhas)

# ------------------------------------------------------------------ Telegram

EMOJI = {"Lançamento grande": "🚀", "China": "🇨🇳", "Ferramenta prática": "🛠️", "Vídeo": "🎬",
         "Áudio e voz": "🎧", "Imagem": "🖼️", "Programação": "💻", "Mercado e negócios": "📈"}
ORDEM_CAT = list(EMOJI)


def tg(metodo, **dados):
    return requests.post(f"https://api.telegram.org/bot{TOKEN}/{metodo}", data=dados, timeout=30).json()


def enviar(texto):
    for _ in range(3):
        r = tg("sendMessage", chat_id=CHAT_ID, text=texto, parse_mode="HTML",
               disable_web_page_preview="true")
        if r.get("ok"):
            return True
        if r.get("parameters", {}).get("retry_after"):
            time.sleep(r["parameters"]["retry_after"] + 1)
            continue
        print("Erro Telegram:", r)
        return False
    return False


def montar_resumo(dados, hoje_txt, novos_catalogo, ranking_txt=None):
    e = html.escape
    blocos = [f"🤖 <b>Radar de IA</b> · {hoje_txt}"]
    if dados.get("frase"):
        blocos.append(f"<i>{e(dados['frase'])}</i>")
    destaques = sorted(dados.get("destaques", []),
                       key=lambda d: (-int(d.get("importancia") or 0),
                                      ORDEM_CAT.index(d.get("categoria")) if d.get("categoria") in ORDEM_CAT else 99))
    for d in destaques:
        emo = EMOJI.get(d.get("categoria"), "✨")
        quem = " · ".join(x for x in (d.get("empresa"), d.get("pais")) if x)
        linha = f"{emo} <b>{e(d.get('titulo', ''))}</b>"
        if quem:
            linha += f"\n<i>{e(quem)}</i>"
        linha += f"\n{e(d.get('explicacao', ''))}"
        if d.get("dica"):
            linha += f"\n💡 {e(d['dica'])}"
        if d.get("link"):
            linha += f'\n<a href="{e(d["link"], quote=True)}">Ver mais</a>'
        blocos.append(linha)
    if ranking_txt:
        blocos.append(ranking_txt)
    rodape = f'📚 <a href="{SITE_URL}">Catálogo de IAs</a>'
    if novos_catalogo:
        rodape += f" · +{novos_catalogo} ferramentas novas hoje"
    blocos.append(rodape)
    mensagens, atual = [], ""
    for b in blocos:
        if len(atual) + len(b) + 2 > 3800:
            mensagens.append(atual)
            atual = ""
        atual += ("\n\n" if atual else "") + b
    if atual:
        mensagens.append(atual)
    return mensagens

# ------------------------------------------------------------------ arquivos

def ler_json(caminho, padrao):
    try:
        with open(caminho, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return padrao


def gravar_json(caminho, dados):
    os.makedirs(os.path.dirname(caminho) or ".", exist_ok=True)
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)


def chave_nome(nome):
    return re.sub(r"[^a-z0-9]", "", (nome or "").lower())


def atualizar_catalogo(novas, hoje):
    cat = ler_json(ARQ_CATALOGO, [])
    indice = {chave_nome(c["nome"]): c for c in cat}
    adicionadas = 0
    for f in novas:
        k = chave_nome(f.get("nome"))
        if not k or not f.get("link", "").startswith("http"):
            continue
        if k in indice:
            indice[k]["visto_em"] = hoje
            indice[k]["mencoes"] = indice[k].get("mencoes", 1) + 1
            continue
        registro = {c: (f.get(c) or "").strip() for c in
                    ("nome", "link", "o_que_faz", "categoria", "preco", "empresa", "pais")}
        registro.update({"adicionado_em": hoje, "visto_em": hoje, "mencoes": 1})
        cat.append(registro)
        indice[k] = registro
        adicionadas += 1
    cat.sort(key=lambda c: (c.get("adicionado_em", ""), c.get("mencoes", 0)), reverse=True)
    gravar_json(ARQ_CATALOGO, cat)
    return adicionadas


def atualizar_novidades(dados, hoje):
    nov = ler_json(ARQ_NOVIDADES, [])
    nov = [d for d in nov if d.get("dia") != hoje]
    nov.insert(0, {"dia": hoje, "frase": dados.get("frase", ""), "destaques": dados.get("destaques", [])})
    gravar_json(ARQ_NOVIDADES, nov[:60])

# ------------------------------------------------------------------ main

def main():
    if not (GEMINI_KEY and TOKEN and CHAT_ID):
        sys.exit("Faltam segredos: GEMINI_API_KEY, TELEGRAM_TOKEN e TELEGRAM_CHAT_ID.")
    est = ler_json(ARQ_ESTADO, {"vistos": {}, "ultimo_resumo": "", "status": {}})
    agora_br = agora() - dt.timedelta(hours=3)
    hoje = agora_br.date().isoformat()

    # o ranking é atualizado mesmo que o resumo já tenha saído (útil ao rodar na mão)
    ranking = None
    try:
        ranking = atualizar_ranking(hoje)
        est.setdefault("status", {})["_ranking"] = (
            f"{hoje}: ok, {ranking['total_modelos']} modelos" if ranking else "sem AA_API_KEY")
    except Exception as e:  # noqa: BLE001
        est.setdefault("status", {})["_ranking"] = f"{hoje}: erro: {str(e)[:200]}"
        print("Ranking:", e)

    if est.get("ultimo_resumo") == hoje and not FORCAR_ENVIO:
        gravar_json(ARQ_ESTADO, est)
        print("Resumo de hoje já foi enviado; nada a fazer.")
        return

    novos, status = coletar(est)
    status["_ranking"] = est.get("status", {}).get("_ranking", "")
    est["status"] = status
    print(json.dumps(status, ensure_ascii=False, indent=1))
    print(len(novos), "itens novos")
    if len(novos) < 3:
        est["status"]["_resumo"] = f"{hoje}: poucas novidades ({len(novos)})"
        gravar_json(ARQ_ESTADO, est)
        return

    try:
        dados, modelo = perguntar_gemini(novos)
    except Exception as e:  # noqa: BLE001
        est["status"]["_resumo"] = f"{hoje}: {e}"[:400]
        gravar_json(ARQ_ESTADO, est)
        enviar(f"⚠️ Radar de IA: não consegui gerar o resumo hoje. Detalhe: {html.escape(str(e))[:300]}")
        sys.exit(1)

    adicionadas = atualizar_catalogo(dados.get("catalogo", []), hoje)
    atualizar_novidades(dados, hoje)
    ranking_txt = None
    if ranking and ranking.get("enviado_em") != hoje:
        ranking_txt = bloco_ranking(ranking, agora_br.date())
    for msg in montar_resumo(dados, agora_br.strftime("%d/%m/%Y"), adicionadas, ranking_txt):
        enviar(msg)
        time.sleep(1)
    if ranking_txt:
        ranking.update({"enviado_em": hoje, "mudancas": [], "primeira_vez": False})
        gravar_json(ARQ_RANKING, ranking)

    for it in novos[:MAX_ITENS_GEMINI]:
        est["vistos"][it["chave"]] = hoje
    limite = (agora_br - dt.timedelta(days=30)).date().isoformat()
    est["vistos"] = {k: v for k, v in est["vistos"].items() if v >= limite}
    est["ultimo_resumo"] = hoje
    est["status"]["_resumo"] = (f"{hoje}: {len(novos)} itens, {len(dados.get('destaques', []))} destaques, "
                                f"+{adicionadas} no catálogo, modelo {modelo}")
    gravar_json(ARQ_ESTADO, est)
    print(est["status"]["_resumo"])


if __name__ == "__main__":
    main()
