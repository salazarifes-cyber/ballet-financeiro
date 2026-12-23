import base64
import hashlib
import hmac
import html
import io
import json
import re
import time
import unicodedata
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import requests
import streamlit as st
from supabase import Client, create_client

try:
    from PIL import Image as _PILImage
except Exception:
    _PILImage = None

try:
    from pypdf import PdfReader
except Exception:
    PdfReader = None

try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.pdfgen import canvas as _rl_canvas
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
except Exception:
    colors = None
    A4 = landscape = getSampleStyleSheet = _rl_canvas = None
    Paragraph = SimpleDocTemplate = Spacer = Table = TableStyle = None

ADMIN_EMAIL = "adm.bpsalazar@gmail.com"
TITULO_APP = "Controle Financeiro — Ballet • Pollydiana Salazar"
SENHA_REGEX = re.compile(r"^(?=.*[^\d\s])[\d\S]+$")
SESSION_TTL_SECONDS = 60 * 60 * 24  # 24h
VALORES_NULOS_TEXTO = {"", "nan", "NaN", "None", "none", "null", "NULL", "<NA>", "nat", "NaT"}
CATEGORIA_TRANSF_SISBANK = "TRANSFERENCIA_SISBANK"
COLUNAS_OCULTAS_TELA = {
    "responsavel_aluna",
    "aluna_id",
    "categoria_id",
    "aluna_nome_outros",
    "categoria_nome_outros",
    "ativa",
    "asaas_customer_id",
    "gateway_id",
    "lancamento_id",
}
COLUNAS_ADMIN_LANCAMENTOS = {"descricao_erro", "conferencia"}
OPCOES_CONFERENCIA = ["LANÇADO", "OK", "ERRO"]
FORMAS_PAGAMENTO = ["PIX", "DINHEIRO", "CARTÃO", "TRANSFERÊNCIA", "BOLETO", "SISBANK"]
STATUS_COBRANCA = ["PENDENTE", "PAGO", "VENCIDO", "CANCELADO"]
PALETA_PIZZA = [
    "#c95b84",
    "#8e4466",
    "#e5989b",
    "#52a67d",
    "#d4a373",
    "#6d597a",
    "#f28482",
    "#4ea8de",
    "#9b8b92",
]

_BASE_DIR = Path(__file__).resolve().parent
CAMINHOS_LOGO = [
    _BASE_DIR / "logo_escola.jpg",
    _BASE_DIR / "logo_escola.png",
    _BASE_DIR / "logo_escola.webp",
    _BASE_DIR / "assets" / "logo_escola.jpg",
    _BASE_DIR / "assets" / "logo_escola.png",
    _BASE_DIR / "assets" / "logo_escola.webp",
]

_RE_DATA = re.compile(r"\d{2}/\d{2}/\d{4}")
_RE_MOEDA_PDF = re.compile(r"(-?\s*R\$\s*[\d.,]+)")


def obter_logo_escola():
    for caminho in CAMINHOS_LOGO:
        if caminho.exists() and caminho.is_file():
            if _PILImage is not None:
                try:
                    with _PILImage.open(caminho) as img:
                        img.verify()
                    return _PILImage.open(caminho)
                except Exception:
                    return str(caminho)
            return str(caminho)
    return None


def construir_url_nova_pagina(pagina: str, **params: str) -> str:
    query: dict[str, str] = {"pagina": pagina}
    try:
        token_atual = st.query_params.get("auth_s")
        if isinstance(token_atual, list):
            token_atual = token_atual[0] if token_atual else None
        if token_atual:
            query["auth_s"] = str(token_atual)
    except Exception:
        pass
    for k, v in params.items():
        if v:
            query[k] = str(v)
    return "?" + urllib.parse.urlencode(query)


def construir_url_edicao_id(
    pagina: str,
    reg_id: int | str,
    nome_filtro: str = "",
    tipo_lanc: str = "",
) -> str:
    params: dict[str, str] = {"edit_id": str(reg_id), "aba": "editar"}
    if pagina == "Lançamentos":
        if tipo_lanc:
            params["tipo"] = tipo_lanc
        if nome_filtro:
            params["busca"] = nome_filtro
    else:
        if nome_filtro:
            params["busca"] = nome_filtro
    return construir_url_nova_pagina(pagina, **params)


def renderizar_link_nome_nova_pagina(nome: str, pagina: str = "Lançamentos", **params: str) -> str:
    nome_esc = html.escape(str(nome or ""))
    url_esc = html.escape(construir_url_nova_pagina(pagina, **params), quote=True)
    return (
        f'<a class="ballet-name-link" href="{url_esc}" target="_blank" '
        f'rel="noopener noreferrer" title="Abrir {nome_esc} em nova página">{nome_esc} ↗</a>'
    )


def renderizar_cabecalho_marca(subtitulo: str | None = None) -> None:
    logo = obter_logo_escola()
    sub = subtitulo or "Gestão financeira, cobranças Asaas, conciliação SisBank e relatórios"
    st.markdown('<div class="ballet-hero">', unsafe_allow_html=True)
    if logo is not None:
        col_logo, col_titulo = st.columns([0.14, 0.86], vertical_alignment="center")
        with col_logo:
            st.image(logo, use_container_width=True)
        with col_titulo:
            st.markdown('<div class="ballet-kicker">ATELIER &amp; ESCOLA</div>', unsafe_allow_html=True)
            st.markdown(f'<h1 class="ballet-title">{html.escape(TITULO_APP)}</h1>', unsafe_allow_html=True)
            st.markdown(f'<p class="ballet-subtitle">{html.escape(sub)}</p>', unsafe_allow_html=True)
    else:
        st.markdown('<div class="ballet-kicker">ATELIER &amp; ESCOLA</div>', unsafe_allow_html=True)
        st.markdown(f'<h1 class="ballet-title">{html.escape(TITULO_APP)}</h1>', unsafe_allow_html=True)
        st.markdown(f'<p class="ballet-subtitle">{html.escape(sub)}</p>', unsafe_allow_html=True)
    st.markdown("</div>", unsafe_allow_html=True)


_logo_cfg = obter_logo_escola()
st.set_page_config(
    page_title="Financeiro Ballet - Pollydiana Salazar",
    page_icon=_logo_cfg if _logo_cfg is not None else "🩰",
    layout="wide",
)

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@600;700&family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap');

    :root {
        --bg-rose: #fdf6f8;
        --bg-rose-2: #faedf2;
        --surface: #ffffff;
        --border-rose: #edd5df;
        --ink: #2b1922;
        --muted: #6f5360;
        --accent: #9d3b63;
        --accent-dark: #782749;
        --accent-soft: #f7e3ec;
    }

    html, body, [data-testid="stAppViewContainer"] {
        background: linear-gradient(180deg, #fdf6f8 0%, #fcf1f5 55%, #fdf8fa 100%) !important;
        color: var(--ink);
        font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
    }

    [data-testid="stHeader"] {
        background: rgba(253, 246, 248, 0.85) !important;
        backdrop-filter: blur(8px);
    }

    [data-testid="stSidebar"] {
        background: linear-gradient(180deg, #f9e8ef 0%, #f4dce6 100%) !important;
        border-right: 1px solid var(--border-rose);
    }

    .block-container {
        padding-top: 1.2rem;
        padding-bottom: 2.5rem;
        max-width: 1380px;
    }

    .ballet-hero {
        background: linear-gradient(120deg, #ffffff 0%, #fff4f8 62%, #f9e2ec 100%);
        border: 1px solid var(--border-rose);
        border-radius: 18px;
        padding: 18px 24px;
        margin-bottom: 18px;
        box-shadow: 0 8px 24px rgba(157, 59, 99, 0.06);
    }
    .ballet-kicker {
        font-size: 0.72rem;
        font-weight: 700;
        letter-spacing: 0.14em;
        color: var(--accent);
        text-transform: uppercase;
        margin-bottom: 2px;
    }
    .ballet-title {
        font-family: 'Cormorant Garamond', Georgia, serif;
        font-size: 2rem;
        font-weight: 700;
        color: var(--accent-dark);
        margin: 0;
        line-height: 1.15;
    }
    .ballet-subtitle {
        color: var(--muted);
        font-size: 0.9rem;
        margin: 4px 0 0 0;
    }

    [data-testid="stMetric"] {
        background: var(--surface);
        border: 1px solid var(--border-rose);
        border-top: 3px solid var(--accent);
        border-radius: 14px;
        padding: 12px 14px;
        box-shadow: 0 4px 14px rgba(157, 59, 99, 0.05);
        min-width: 0;
    }
    [data-testid="stMetricLabel"] {
        color: var(--muted) !important;
        font-weight: 600;
        font-size: 0.85rem !important;
        white-space: nowrap;
    }
    [data-testid="stMetricValue"] {
        color: var(--accent-dark) !important;
        font-weight: 700;
        font-size: clamp(1.1rem, 1.45vw, 1.55rem) !important;
        line-height: 1.2 !important;
        white-space: nowrap !important;
        overflow: visible !important;
        text-overflow: clip !important;
    }

    .ballet-card {
        background: var(--surface);
        border: 1px solid var(--border-rose);
        border-radius: 16px;
        padding: 14px 18px;
        margin-bottom: 14px;
        box-shadow: 0 4px 16px rgba(157, 59, 99, 0.04);
    }

    .ballet-name-link {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        color: #8b2e55 !important;
        background: #fdf0f5;
        border: 1px solid #e9c7d5;
        padding: 3px 9px;
        border-radius: 999px;
        font-size: 0.84rem;
        font-weight: 600;
        text-decoration: none !important;
        transition: all 0.16s ease;
        margin: 2px 4px 2px 0;
    }
    .ballet-name-link:hover {
        background: #9d3b63;
        color: #ffffff !important;
        border-color: #9d3b63;
    }

    .stButton > button[kind="primary"],
    .stFormSubmitButton > button[kind="primary"] {
        background: linear-gradient(135deg, #a83f6a 0%, #7c274a 100%) !important;
        border: none !important;
        color: #ffffff !important;
        border-radius: 10px !important;
        font-weight: 600 !important;
        box-shadow: 0 4px 12px rgba(124, 39, 74, 0.18);
        white-space: pre-line;
    }
    .stButton > button[kind="secondary"] {
        background: #ffffff !important;
        border: 1px solid var(--border-rose) !important;
        color: var(--accent-dark) !important;
        border-radius: 10px !important;
        font-weight: 600 !important;
        white-space: pre-line;
    }
    .stButton > button[kind="secondary"]:hover {
        background: var(--accent-soft) !important;
    }

    .st-key-btn_tipo_entrada button[kind="primary"] {
        background: linear-gradient(135deg, #16a34a 0%, #15803d 100%) !important;
        color: #ffffff !important;
    }
    .st-key-btn_tipo_saida button[kind="primary"] {
        background: linear-gradient(135deg, #dc2626 0%, #b91c1c 100%) !important;
        color: #ffffff !important;
    }

    [data-testid="stDataFrame"] {
        border: 1px solid var(--border-rose);
        border-radius: 14px;
        overflow: hidden;
        background: #ffffff;
    }

    .stTabs [data-baseweb="tab-list"] {
        gap: 6px;
    }
    .stTabs [data-baseweb="tab"] {
        background: #fff5f8;
        border: 1px solid var(--border-rose);
        border-radius: 10px 10px 0 0;
        color: var(--muted);
        font-weight: 600;
    }
    .stTabs [aria-selected="true"] {
        background: #ffffff !important;
        color: var(--accent-dark) !important;
        border-bottom-color: #ffffff !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def texto_limpo_ou_vazio(valor: object) -> str:
    if valor is None:
        return ""
    if isinstance(valor, float) and np.isnan(valor):
        return ""
    txt = str(valor).strip()
    return "" if txt in VALORES_NULOS_TEXTO else txt


def limpar_serie_texto_vazio(serie: pd.Series) -> pd.Series:
    limpa = serie.where(serie.notna(), other="").astype(str).str.strip()
    return limpa.where(~limpa.isin(VALORES_NULOS_TEXTO), other="")


def apenas_digitos(valor: object) -> str:
    return re.sub(r"\D", "", texto_limpo_ou_vazio(valor))


def inteiro_seguro(valor: object, padrao: int = 0) -> int:
    num = pd.to_numeric(valor, errors="coerce")
    if num is None or pd.isna(num) or not np.isfinite(float(num)):
        return int(padrao)
    return int(round(float(num)))


def validar_senha_regra(senha: str) -> tuple[bool, str]:
    s = senha or ""
    if len(s) < 6:
        return False, "A palavra-passe deve ter pelo menos 6 caracteres (ex.: 12345a)."
    if not re.search(r"\d", s):
        return False, "A palavra-passe precisa de conter números."
    if not re.search(r"[^\d\s]", s):
        return False, "A palavra-passe precisa de conter pelo menos um carácter não numérico (ex.: letra ou símbolo)."
    if not SENHA_REGEX.match(s):
        return False, "A palavra-passe não pode conter espaços."
    return True, ""


def get_supabase_config() -> tuple[str, str]:
    try:
        url = str(st.secrets.get("SUPABASE_URL", "") or "").strip()
        key = str(st.secrets.get("SUPABASE_KEY", "") or "").strip()
    except Exception as exc:
        st.error(f"Falha ao ler Secrets: {exc}")
        st.stop()
    if not url or not key:
        st.error("Configure SUPABASE_URL e SUPABASE_KEY em Secrets.")
        st.stop()
    return url, key


def get_asaas_config() -> tuple[str, str, bool]:
    try:
        api_key = str(st.secrets.get("ASAAS_API_KEY", "") or "").strip()
        base_url = str(st.secrets.get("ASAAS_BASE_URL", "https://api.asaas.com/v3") or "https://api.asaas.com/v3").strip().rstrip("/")
    except Exception:
        return "", "https://api.asaas.com/v3", False
    return api_key, base_url, bool(api_key)


def _get_state_secret() -> bytes:
    secret = str(st.secrets.get("AUTH_STATE_SECRET", "") or "").strip()
    if secret:
        return secret.encode("utf-8")
    key = str(st.secrets.get("SUPABASE_KEY", "") or "fallback-key").encode("utf-8")
    return hashlib.sha256(key).digest()


def _codificar_sessao_url(session_dict: dict) -> str:
    payload = {"exp": int(time.time()) + SESSION_TTL_SECONDS, "s": session_dict}
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    sig = hmac.new(_get_state_secret(), raw, hashlib.sha256).digest()
    token = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    tag = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    return f"{token}.{tag}"


def _decodificar_sessao_url(valor: str) -> dict | None:
    if not valor or "." not in valor:
        return None
    token, tag = valor.split(".", 1)
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        sig = base64.urlsafe_b64decode(tag + "=" * (-len(tag) % 4))
        esperado = hmac.new(_get_state_secret(), raw, hashlib.sha256).digest()
        if not hmac.compare_digest(sig, esperado):
            return None
        payload = json.loads(raw.decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        s = payload.get("s")
        if isinstance(s, dict) and s.get("access_token") and s.get("refresh_token"):
            return s
    except Exception:
        return None
    return None


def salvar_sessao_persistente(session_dict: dict) -> None:
    st.session_state["sb_auth_session"] = session_dict
    try:
        st.query_params["auth_s"] = _codificar_sessao_url(session_dict)
    except Exception:
        pass


def restaurar_sessao_se_necessario() -> None:
    if st.session_state.get("sb_auth_session"):
        return
    try:
        token_url = st.query_params.get("auth_s")
    except Exception:
        token_url = None
    if isinstance(token_url, list):
        token_url = token_url[0] if token_url else None
    sess = _decodificar_sessao_url(str(token_url or ""))
    if sess:
        st.session_state["sb_auth_session"] = sess


@st.cache_resource
def get_supabase_anon() -> Client:
    url, key = get_supabase_config()
    return create_client(url, key)


def get_supabase_authed() -> Client:
    sb = get_supabase_anon()
    auth_session = st.session_state.get("sb_auth_session")
    if isinstance(auth_session, dict):
        access_token = auth_session.get("access_token")
        refresh_token = auth_session.get("refresh_token")
        if access_token and refresh_token:
            try:
                res = sb.auth.set_session(access_token, refresh_token)
                nova_sess = getattr(res, "session", None)
                user = getattr(res, "user", None)
                if nova_sess and getattr(nova_sess, "access_token", None):
                    atualizada = {
                        "access_token": nova_sess.access_token,
                        "refresh_token": getattr(nova_sess, "refresh_token", refresh_token),
                    }
                    if atualizada != auth_session:
                        salvar_sessao_persistente(atualizada)
                if user and not st.session_state.get("sb_user_email"):
                    st.session_state["sb_user_email"] = (getattr(user, "email", "") or "").lower()
                    st.session_state["sb_user_id"] = getattr(user, "id", "")
            except Exception as exc:
                st.warning(f"Sessão expirada ou inválida; faça início de sessão novamente. ({exc})")
                sair_sessao()
    return sb


def verificar_precisa_trocar_senha(sb: Client, email: str, user_meta: dict | None) -> bool:
    if isinstance(user_meta, dict) and "precisa_trocar_senha" in user_meta:
        if user_meta.get("precisa_trocar_senha") is False:
            return False
        if user_meta.get("precisa_trocar_senha") is True:
            return True
    try:
        resp = (
            sb.table("solicitacoes_acesso")
            .select("precisa_trocar_senha,status")
            .eq("email", email.strip().lower())
            .limit(1)
            .execute()
        )
        rows = resp.data or []
        if rows:
            return bool(rows[0].get("precisa_trocar_senha", False))
    except Exception:
        return isinstance(user_meta, dict) and user_meta.get("precisa_trocar_senha") is True
    return False


def fazer_login(email: str, senha: str) -> tuple[bool, str]:
    try:
        sb = get_supabase_anon()
        resp = sb.auth.sign_in_with_password({"email": email.strip(), "password": senha})
        session = getattr(resp, "session", None)
        user = getattr(resp, "user", None)
        if not session or not user:
            return False, "Não foi possível iniciar sessão. Verifique o e-mail e a palavra-passe."
        email_norm = (getattr(user, "email", None) or email.strip()).lower()
        user_meta = getattr(user, "user_metadata", None) or {}
        salvar_sessao_persistente({"access_token": session.access_token, "refresh_token": session.refresh_token})
        st.session_state["sb_user_email"] = email_norm
        st.session_state["sb_user_id"] = getattr(user, "id", "")
        sb_auth = get_supabase_authed()
        st.session_state["precisa_trocar_senha"] = verificar_precisa_trocar_senha(sb_auth, email_norm, user_meta)
        return True, "Início de sessão concluído."
    except Exception as exc:
        return False, f"Falha no início de sessão: {exc}"


def sair_sessao() -> None:
    try:
        get_supabase_anon().auth.sign_out()
    except Exception:
        pass
    for chave in ("sb_auth_session", "sb_user_email", "sb_user_id", "precisa_trocar_senha"):
        st.session_state.pop(chave, None)
    try:
        if "auth_s" in st.query_params:
            del st.query_params["auth_s"]
    except Exception:
        pass
    st.rerun()


def tela_troca_senha_obrigatoria(sb: Client, email_usuario: str) -> None:
    renderizar_cabecalho_marca("Primeiro acesso — defina sua nova palavra-passe")
    st.subheader("Alteração de palavra-passe obrigatória")
    st.warning("Entrou com a palavra-passe inicial. Defina uma nova palavra-passe para liberar o sistema.")
    st.caption("Regra: pelo menos 6 caracteres, contendo números e pelo menos 1 carácter não numérico (sem espaços).")
    with st.form("form_trocar_senha_primeiro_acesso"):
        nova_senha = st.text_input("Nova palavra-passe", type="password")
        confirmar_senha = st.text_input("Confirmar nova palavra-passe", type="password")
        col1, col2 = st.columns([1, 1])
        salvar = col1.form_submit_button("Guardar nova palavra-passe", type="primary")
        sair = col2.form_submit_button("Sair")
    if sair:
        sair_sessao()
    if salvar:
        if nova_senha != confirmar_senha:
            st.error("As palavras-passe não coincidem.")
            return
        ok, msg = validar_senha_regra(nova_senha)
        if not ok:
            st.error(msg)
            return
        try:
            resp_upd = sb.auth.update_user({"password": nova_senha, "data": {"precisa_trocar_senha": False}})
            session_upd = getattr(resp_upd, "session", None)
            if session_upd and getattr(session_upd, "access_token", None):
                salvar_sessao_persistente({"access_token": session_upd.access_token, "refresh_token": session_upd.refresh_token})
            try:
                sb.table("solicitacoes_acesso").update({"precisa_trocar_senha": False}).eq("email", email_usuario.lower()).execute()
            except Exception as exc_tbl:
                st.warning(f"Palavra-passe atualizada no Auth, mas não foi possível atualizar solicitacoes_acesso: {exc_tbl}")
            st.session_state["precisa_trocar_senha"] = False
            st.success("Palavra-passe atualizada com sucesso!")
            st.rerun()
        except Exception as exc:
            st.error(f"Falha ao atualizar palavra-passe no Supabase Auth: {exc}.")


def montar_mailto_aprovacao(nome: str, email_solicitante: str, motivo: str) -> str:
    assunto = urllib.parse.quote(f"[Financeiro Ballet] Pedido de acesso — {email_solicitante}")
    corpo = urllib.parse.quote(
        f"Olá,\n\nFoi solicitada aprovação de acesso ao Controle Financeiro — Ballet - Pollydiana Salazar.\n"
        f"Nome: {nome}\nE-mail: {email_solicitante}\nMotivo/Função: {motivo or 'Não informado'}"
    )
    return f"mailto:{ADMIN_EMAIL}?subject={assunto}&body={corpo}"


def tela_login() -> None:
    renderizar_cabecalho_marca("Portal de acesso seguro da equipe")
    tab_login, tab_solicitar = st.tabs(["Entrar", "Solicitar acesso"])
    with tab_login:
        st.subheader("Acesso de Operadores")
        with st.form("form_login_supabase"):
            email = st.text_input("E-mail", placeholder="operador@escoladebale.com.br")
            senha = st.text_input("Palavra-passe", type="password")
            entrar = st.form_submit_button("Entrar", type="primary")
        if entrar:
            if not email.strip() or not senha:
                st.warning("Informe o e-mail e a palavra-passe.")
                return
            ok, msg = fazer_login(email, senha)
            if ok:
                st.rerun()
            else:
                st.error(msg)
    with tab_solicitar:
        st.subheader("Pedido de registo / aprovação")
        with st.form("form_solicitar_acesso"):
            nome = st.text_input("Nome completo")
            email_sol = st.text_input("E-mail para acesso")
            motivo = st.text_area("Função / observação (opcional)")
            enviar = st.form_submit_button("Enviar pedido de aprovação", type="primary")
        if enviar:
            nome_clean = nome.strip()
            email_clean = email_sol.strip().lower()
            motivo_clean = motivo.strip()
            if not nome_clean or "@" not in email_clean:
                st.warning("Preencha o nome e um e-mail válido.")
                return
            try:
                sb = get_supabase_anon()
                sb.table("solicitacoes_acesso").insert(
                    {
                        "nome": nome_clean,
                        "email": email_clean,
                        "motivo": motivo_clean or None,
                        "status": "PENDENTE",
                        "precisa_trocar_senha": True,
                    }
                ).execute()
                st.success("Pedido registado como PENDENTE.")
                st.link_button(f"Notificar {ADMIN_EMAIL} por e-mail", montar_mailto_aprovacao(nome_clean, email_clean, motivo_clean))
            except Exception as exc:
                st.error(f"Não foi possível registar o pedido: {exc}")


def carregar_tabela(sb: Client, tabela: str, opcional: bool = False) -> pd.DataFrame:
    try:
        todas: list[dict] = []
        passo = 1000
        inicio = 0
        while True:
            resp = sb.table(tabela).select("*").range(inicio, inicio + passo - 1).execute()
            dados = resp.data or []
            todas.extend(dados)
            if len(dados) < passo:
                break
            inicio += passo
        return pd.DataFrame(todas)
    except Exception:
        if opcional:
            return pd.DataFrame()
        raise


def _remover_acentos_lower(texto: str) -> str:
    txt = unicodedata.normalize("NFKD", str(texto or ""))
    txt = "".join(ch for ch in txt if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", txt).strip().lower()


def _tem_transf(texto: str) -> bool:
    return bool(re.search(r"\btransf\w*\b", _remover_acentos_lower(texto)))


def parse_datas_seguro(serie: pd.Series) -> pd.Series:
    s = serie.where(serie.notna(), other="").astype(str).str.strip().str.slice(0, 10)
    dt = pd.to_datetime(s, format="%Y-%m-%d", errors="coerce")
    faltando = dt.isna()
    if faltando.any():
        dt2 = pd.to_datetime(s.loc[faltando], format="%d/%m/%Y", errors="coerce")
        dt = dt.combine_first(dt2)
    faltando2 = dt.isna()
    if faltando2.any():
        orig_sub = serie.loc[faltando2]
        dt3 = pd.to_datetime(orig_sub, errors="coerce", dayfirst=True)
        dt = dt.combine_first(dt3)
    return pd.to_datetime(dt, errors="coerce")


def formatar_moeda(valor: float) -> str:
    return f"R$ {float(valor or 0.0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def parse_moeda_digitada_br(texto: object) -> float:
    raw = str(texto or "").strip()
    if not raw:
        return 0.0
    limpo = raw.replace("R$", "").replace("\u00a0", "").replace(" ", "")
    if "," in limpo:
        limpo = limpo.replace(".", "").replace(",", ".")
    elif "." in limpo:
        partes = limpo.split(".")
        if len(partes) > 1 and all(len(p) == 3 for p in partes[1:]):
            limpo = "".join(partes)
    try:
        val = float(limpo)
        return abs(val) if np.isfinite(val) else 0.0
    except Exception:
        digitos = re.sub(r"\D", "", raw)
        return float(digitos) if digitos else 0.0


def _callback_formatar_moeda_input(key_input: str) -> None:
    val = parse_moeda_digitada_br(st.session_state.get(key_input, ""))
    st.session_state[key_input] = formatar_moeda(val)


def input_moeda_br(label: str, key: str, valor_inicial: float = 0.0, mostrar_preview: bool = True) -> float:
    if key not in st.session_state:
        st.session_state[key] = formatar_moeda(valor_inicial)
    st.text_input(
        label,
        key=key,
        placeholder="R$ 0,00",
        on_change=_callback_formatar_moeda_input,
        args=(key,),
    )
    valor_num = parse_moeda_digitada_br(st.session_state.get(key, ""))
    if mostrar_preview:
        st.caption(f"Valor interpretado: **{formatar_moeda(valor_num)}**")
    return valor_num


def parse_valor_br(serie: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(serie):
        return pd.to_numeric(serie, errors="coerce").fillna(0.0)
    limpo = (
        serie.fillna("").astype(str).str.replace("R$", "", regex=False).str.replace("\u00a0", "", regex=False).str.strip()
    )
    ambos = limpo.str.contains(",", regex=False) & limpo.str.contains(".", regex=False)
    res = pd.Series(0.0, index=serie.index)
    idx_ambos = limpo[ambos].index
    if len(idx_ambos) > 0:
        s_a = limpo.loc[idx_ambos].str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
        res.loc[idx_ambos] = pd.to_numeric(s_a, errors="coerce").fillna(0.0)
    idx_rest = limpo[~ambos].index
    if len(idx_rest) > 0:
        s_r = limpo.loc[idx_rest].str.replace(",", ".", regex=False)
        res.loc[idx_rest] = pd.to_numeric(s_r, errors="coerce").fillna(0.0)
    return res


def formatar_df_br(
    df: pd.DataFrame,
    ocultar_colunas: set[str] | None = None,
    formatar_moeda_cols: bool = True,
) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.copy()
    for col in out.columns:
        col_low = col.lower()
        if "alterado_em" in col_low or "criado_em" in col_low or "decidido_em" in col_low or "pago_em" in col_low:
            parsed = pd.to_datetime(out[col], errors="coerce")
            out[col] = out[col].astype(object)
            mask = parsed.notna()
            if mask.any():
                out.loc[mask, col] = parsed.loc[mask].dt.strftime("%d/%m/%Y %H:%M:%S")
            out.loc[~mask, col] = ""
        elif "data" in col_low or "vencimento" in col_low:
            serie_col = out[col]
            if pd.api.types.is_numeric_dtype(serie_col) and "vencimento" in col_low:
                out[col] = limpar_serie_texto_vazio(serie_col)
                continue
            parsed = parse_datas_seguro(serie_col)
            out[col] = out[col].astype(object)
            mask = parsed.notna()
            if mask.any():
                out.loc[mask, col] = parsed.loc[mask].dt.strftime("%d/%m/%Y")
            out.loc[~mask, col] = limpar_serie_texto_vazio(out[col]).loc[~mask]
        elif formatar_moeda_cols and (
            col_low in {"valor", "valor_mensalidade"}
            or col_low.startswith(("valor_", "ent_", "sai_", "dif_", "transf_", "saldo_", "total_"))
            or col in {"Entradas", "Saídas", "Diferença (Saldo do Dia)", "Saldo Acumulado"}
        ):
            nums = pd.to_numeric(out[col], errors="coerce")
            out[col] = out[col].astype(object)
            mask = nums.notna()
            if mask.any():
                out.loc[mask, col] = nums.loc[mask].map(formatar_moeda)
            out.loc[~mask, col] = ""
        else:
            out[col] = limpar_serie_texto_vazio(out[col])
    if ocultar_colunas:
        cols_drop = [c for c in out.columns if c in ocultar_colunas]
        if cols_drop:
            out = out.drop(columns=cols_drop)
    return out


def renderizar_tabela_com_id_link(
    df: pd.DataFrame,
    pagina_destino: str,
    ocultar_colunas: set[str] | None = None,
    col_nome_filtro: str = "nome",
    col_tipo_lanc: str = "tipo",
    destacar_conferencia: bool = False,
) -> None:
    if df.empty or "id" not in df.columns:
        st.dataframe(formatar_df_br(df, ocultar_colunas=ocultar_colunas), use_container_width=True, hide_index=True)
        return

    df_raw = df.copy()
    ids_orig = pd.to_numeric(df_raw["id"], errors="coerce")
    nomes_orig = (
        limpar_serie_texto_vazio(df_raw[col_nome_filtro])
        if col_nome_filtro in df_raw.columns
        else pd.Series("", index=df_raw.index)
    )
    tipos_orig = (
        limpar_serie_texto_vazio(df_raw[col_tipo_lanc]).str.upper()
        if col_tipo_lanc in df_raw.columns
        else pd.Series("", index=df_raw.index)
    )

    df_fmt = formatar_df_br(df_raw, ocultar_colunas=ocultar_colunas)
    df_fmt["id"] = [
        construir_url_edicao_id(
            pagina_destino,
            int(rid),
            nome_filtro=str(nomes_orig.loc[idx] or ""),
            tipo_lanc=str(tipos_orig.loc[idx] or ""),
        )
        if pd.notna(rid)
        else ""
        for idx, rid in ids_orig.items()
    ]

    cols_ord = ["id"] + [c for c in df_fmt.columns if c != "id"]
    df_fmt = df_fmt[cols_ord]

    col_cfg = {
        "id": st.column_config.LinkColumn(
            "ID",
            display_text=r"edit_id=(\d+)",
            help="Clique para abrir o cadastro ou lançamento em nova aba",
            width="small",
        )
    }
    if "url_boleto" in df_fmt.columns:
        col_cfg["url_boleto"] = st.column_config.LinkColumn("Boleto / Fatura", display_text="Abrir ↗")

    if destacar_conferencia and "conferencia" in df_fmt.columns:
        def _estilo_status(val: object) -> str:
            s = str(val or "").strip().upper()
            if s in {"OK", "PAGO"}:
                return "background-color: #dcfce7; color: #166534; font-weight: 700;"
            if s in {"ERRO", "VENCIDO", "CANCELADO"}:
                return "background-color: #fee2e2; color: #991b1b; font-weight: 700;"
            if s in {"LANÇADO", "LANCADO", "PENDENTE"}:
                return "background-color: #fce7f3; color: #831843; font-weight: 700;"
            return ""

        st.dataframe(
            df_fmt.style.map(_estilo_status, subset=["conferencia"]),
            column_config=col_cfg,
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.dataframe(
            df_fmt,
            column_config=col_cfg,
            use_container_width=True,
            hide_index=True,
        )


def renderizar_tabela_lancamentos(df: pd.DataFrame, ocultar_extra: set[str] | None = None) -> None:
    ocultar = set(COLUNAS_OCULTAS_TELA) | (ocultar_extra or set())
    renderizar_tabela_com_id_link(
        df,
        pagina_destino="Lançamentos",
        ocultar_colunas=ocultar,
        col_nome_filtro="aluna",
        col_tipo_lanc="tipo",
        destacar_conferencia=True,
    )


def registrar_auditoria(
    sb: Client,
    lancamento_id: int | None,
    titulo_snapshot: str,
    acao: str,
    usuario: str,
    resumo_alteracoes: str,
) -> None:
    payload = {
        "lancamento_id": lancamento_id,
        "titulo_snapshot": titulo_snapshot,
        "acao": acao,
        "usuario": usuario.strip() or "Não identificado",
        "resumo_alteracoes": resumo_alteracoes,
        "alterado_em": datetime.now(timezone.utc).isoformat(),
    }
    try:
        sb.table("lancamentos_auditoria").insert(payload).execute()
    except Exception as exc:
        st.warning(f"Operação concluída, mas não foi possível gravar o histórico: {exc}")


def _executar_acao_confirmada(sb: Client, acao_cfg: dict, usuario_atual: str) -> None:
    tabela = acao_cfg["tabela"]
    reg_id = int(acao_cfg["id"])
    operacao = acao_cfg["operacao"]
    rotulo = acao_cfg["rotulo"]
    try:
        if operacao == "ATUALIZAR":
            payload = acao_cfg["payload"]
            sb.table(tabela).update(payload).eq("id", reg_id).execute()
            prefixo = {"lancamentos": "EDITAR", "alunas": "EDITAR_ALUNA", "categorias": "EDITAR_CATEGORIA"}.get(tabela, "EDITAR")
            registrar_auditoria(sb, reg_id, rotulo, prefixo, usuario_atual, acao_cfg.get("resumo", "Atualizado"))
            st.session_state["flash_sucesso"] = f"{rotulo} atualizado com sucesso."
        else:
            sb.table(tabela).delete().eq("id", reg_id).execute()
            prefixo = {"lancamentos": "EXCLUIR", "alunas": "EXCLUIR_ALUNA", "categorias": "EXCLUIR_CATEGORIA"}.get(tabela, "EXCLUIR")
            registrar_auditoria(sb, reg_id, rotulo, prefixo, usuario_atual, "Excluído pelo admin")
            st.session_state["flash_sucesso"] = f"{rotulo} excluído com sucesso."
        st.session_state.pop("confirm_acao_pendente", None)
        st.rerun()
    except Exception as exc:
        st.error(f"Falha ao {operacao.lower()} {rotulo} no Supabase: {exc}")


def _renderizar_corpo_confirmacao(sb: Client, acao_cfg: dict, usuario_atual: str, in_dialog: bool) -> None:
    operacao = acao_cfg["operacao"]
    rotulo = acao_cfg["rotulo"]
    detalhes = acao_cfg.get("detalhes", [])
    aviso_vinculo = acao_cfg.get("aviso_vinculo")
    if operacao == "EXCLUIR":
        st.warning(f"Tem certeza que deseja **excluir** {rotulo}? Esta ação não pode ser desfeita.")
    else:
        st.info(f"Confirma que deseja **atualizar** {rotulo} com os dados abaixo?")
    if aviso_vinculo:
        st.error(aviso_vinculo)
    for linha in detalhes:
        st.write(f"• {linha}")
    c1, c2 = st.columns(2)
    lbl_ok = "Sim, excluir" if operacao == "EXCLUIR" else "Sim, atualizar"
    if c1.button(lbl_ok, type="primary", use_container_width=True, key=f"confirm_sim_{in_dialog}_{acao_cfg['tabela']}_{acao_cfg['id']}"):
        _executar_acao_confirmada(sb, acao_cfg, usuario_atual)
    if c2.button("Cancelar", use_container_width=True, key=f"confirm_nao_{in_dialog}_{acao_cfg['tabela']}_{acao_cfg['id']}"):
        st.session_state.pop("confirm_acao_pendente", None)
        st.rerun()


if hasattr(st, "dialog"):
    @st.dialog("Confirmar ação")
    def _dialog_confirmar_acao(sb: Client, acao_cfg: dict, usuario_atual: str) -> None:
        _renderizar_corpo_confirmacao(sb, acao_cfg, usuario_atual, in_dialog=True)
else:
    _dialog_confirmar_acao = None


def processar_confirmacao_pendente(sb: Client, usuario_atual: str) -> None:
    flash = st.session_state.pop("flash_sucesso", None)
    if flash:
        st.success(flash)
    acao_cfg = st.session_state.get("confirm_acao_pendente")
    if not isinstance(acao_cfg, dict):
        return
    if _dialog_confirmar_acao is not None:
        _dialog_confirmar_acao(sb, acao_cfg, usuario_atual)
    else:
        with st.container(border=True):
            st.markdown("### Confirmar ação")
            _renderizar_corpo_confirmacao(sb, acao_cfg, usuario_atual, in_dialog=False)


def _asaas_headers(api_key: str) -> dict[str, str]:
    return {
        "accept": "application/json",
        "content-type": "application/json",
        "access_token": api_key,
    }


def garantir_cliente_asaas(sb: Client, aluna: dict, api_key: str, base_url: str) -> tuple[bool, str]:
    customer_id = texto_limpo_ou_vazio(aluna.get("asaas_customer_id"))
    if customer_id:
        return True, customer_id

    cpf_cnpj = apenas_digitos(aluna.get("responsavel_cpf"))
    email_resp = texto_limpo_ou_vazio(aluna.get("responsavel_email"))
    nome_resp = texto_limpo_ou_vazio(aluna.get("responsavel")) or texto_limpo_ou_vazio(aluna.get("nome"))
    fone_resp = apenas_digitos(aluna.get("responsavel_telefone"))

    if len(cpf_cnpj) not in {11, 14}:
        return False, "CPF/CNPJ do responsável inválido ou não preenchido no cadastro da aluna."
    if "@" not in email_resp:
        return False, "E-mail do responsável não preenchido no cadastro da aluna."

    payload = {
        "name": nome_resp,
        "cpfCnpj": cpf_cnpj,
        "email": email_resp,
        "externalReference": f"aluna_{aluna['id']}",
        "notificationDisabled": False,
    }
    if fone_resp:
        payload["mobilePhone"] = fone_resp

    resp = requests.post(f"{base_url}/customers", json=payload, headers=_asaas_headers(api_key), timeout=25)
    if resp.status_code >= 400:
        return False, f"Asaas ({resp.status_code}): {resp.text[:300]}"
    novo_id = str(resp.json().get("id") or "").strip()
    if not novo_id:
        return False, "Asaas não retornou ID de cliente."

    sb.table("alunas").update({"asaas_customer_id": novo_id}).eq("id", int(aluna["id"])).execute()
    return True, novo_id


def emitir_cobranca_asaas(
    sb: Client,
    aluna: dict,
    valor: float,
    vencimento: date,
    competencia: str,
    billing_type: str = "BOLETO",
    descricao_extra: str = "",
) -> tuple[bool, str]:
    api_key, base_url, ok_cfg = get_asaas_config()
    if not ok_cfg:
        return False, "Configure ASAAS_API_KEY nos Secrets do Streamlit."

    ok_cli, customer_or_err = garantir_cliente_asaas(sb, aluna, api_key, base_url)
    if not ok_cli:
        return False, customer_or_err

    aluna_id = int(aluna["id"])
    aluna_nome = texto_limpo_ou_vazio(aluna.get("nome"))
    existente = (
        sb.table("cobrancas")
        .select("id,status")
        .eq("aluna_id", aluna_id)
        .eq("competencia", competencia)
        .neq("status", "CANCELADO")
        .limit(1)
        .execute()
        .data
        or []
    )
    if existente:
        return False, f"Já existe cobrança ({existente[0].get('status')}) para {aluna_nome} em {competencia}."

    desc = descricao_extra.strip() or f"Mensalidade Ballet {competencia} — {aluna_nome}"
    payload_pay = {
        "customer": customer_or_err,
        "billingType": billing_type,
        "value": round(float(valor), 2),
        "dueDate": vencimento.strftime("%Y-%m-%d"),
        "description": desc,
        "externalReference": f"aluna_{aluna_id}_{competencia}",
    }
    resp = requests.post(f"{base_url}/payments", json=payload_pay, headers=_asaas_headers(api_key), timeout=25)
    if resp.status_code >= 400:
        return False, f"Asaas ({resp.status_code}): {resp.text[:300]}"
    pay = resp.json()
    gateway_id = str(pay.get("id") or "")

    linha_digitavel = ""
    pix_copia_cola = ""
    if gateway_id and billing_type == "BOLETO":
        try:
            r_linha = requests.get(f"{base_url}/payments/{gateway_id}/identificationField", headers=_asaas_headers(api_key), timeout=15)
            if r_linha.ok:
                linha_digitavel = str(r_linha.json().get("identificationField") or "")
        except Exception:
            pass
    if gateway_id:
        try:
            r_pix = requests.get(f"{base_url}/payments/{gateway_id}/pixQrCode", headers=_asaas_headers(api_key), timeout=15)
            if r_pix.ok:
                pix_copia_cola = str(r_pix.json().get("payload") or "")
        except Exception:
            pass

    sb.table("cobrancas").insert(
        {
            "aluna_id": aluna_id,
            "aluna_nome": aluna_nome,
            "competencia": competencia,
            "vencimento": vencimento.strftime("%Y-%m-%d"),
            "valor": round(float(valor), 2),
            "gateway": "ASAAS",
            "gateway_id": gateway_id or None,
            "linha_digitavel": linha_digitavel or None,
            "url_boleto": pay.get("bankSlipUrl") or pay.get("invoiceUrl"),
            "pix_copia_cola": pix_copia_cola or None,
            "status": "PENDENTE",
        }
    ).execute()
    return True, f"Cobrança emitida para {aluna_nome} ({gateway_id})."


def sincronizar_cobranca_asaas(sb: Client, cobranca: dict, usuario_atual: str) -> tuple[bool, str]:
    api_key, base_url, ok_cfg = get_asaas_config()
    if not ok_cfg:
        return False, "ASAAS_API_KEY não configurada."
    gateway_id = texto_limpo_ou_vazio(cobranca.get("gateway_id"))
    if not gateway_id:
        return False, "Cobrança sem gateway_id."

    resp = requests.get(f"{base_url}/payments/{gateway_id}", headers=_asaas_headers(api_key), timeout=20)
    if resp.status_code == 404:
        cob_id = int(cobranca["id"])
        sb.table("cobrancas").update({"status": "CANCELADO"}).eq("id", cob_id).execute()
        return True, f"Cobrança #{cob_id} não existe mais no Asaas; marcada como CANCELADO."
    if resp.status_code >= 400:
        return False, f"Asaas ({resp.status_code}): {resp.text[:200]}"
    pay = resp.json()
    status_asaas = str(pay.get("status") or "").upper()

    mapa_status = {
        "RECEIVED": "PAGO",
        "CONFIRMED": "PAGO",
        "RECEIVED_IN_CASH": "PAGO",
        "OVERDUE": "VENCIDO",
        "REFUNDED": "CANCELADO",
    }
    novo_status = mapa_status.get(status_asaas, "PENDENTE")
    cob_id = int(cobranca["id"])
    lanc_id = cobranca.get("lancamento_id")

    if novo_status == "PAGO" and not lanc_id:
        data_pgto = texto_limpo_ou_vazio(pay.get("paymentDate")) or date.today().strftime("%Y-%m-%d")
        forma = "PIX" if str(pay.get("billingType") or "").upper() == "PIX" else "BOLETO"
        ins = (
            sb.table("lancamentos")
            .insert(
                {
                    "data": data_pgto,
                    "tipo": "ENTRADA",
                    "origem": "ASAAS",
                    "forma_pagamento": forma,
                    "aluna": cobranca.get("aluna_nome"),
                    "categoria": "MENSALIDADE",
                    "descricao": f"Baixa Asaas {cobranca.get('competencia')} ({gateway_id})",
                    "valor": float(pay.get("value") or cobranca.get("valor") or 0),
                    "conferencia": "OK",
                }
            )
            .execute()
        )
        lanc_id = ins.data[0]["id"] if ins.data else None
        sb.table("cobrancas").update(
            {
                "status": "PAGO",
                "pago_em": datetime.now(timezone.utc).isoformat(),
                "lancamento_id": lanc_id,
            }
        ).eq("id", cob_id).execute()
        registrar_auditoria(sb, lanc_id, f"Cobrança #{cob_id} — {cobranca.get('aluna_nome')}", "BAIXA_ASAAS", usuario_atual, gateway_id)
        return True, f"Cobrança #{cob_id} marcada como PAGO e lançada em Entradas."

    sb.table("cobrancas").update({"status": novo_status}).eq("id", cob_id).execute()
    return True, f"Cobrança #{cob_id} sincronizada: {novo_status}."


def cancelar_cobranca_asaas(sb: Client, cobranca: dict, usuario_atual: str) -> tuple[bool, str]:
    api_key, base_url, ok_cfg = get_asaas_config()
    gateway_id = texto_limpo_ou_vazio(cobranca.get("gateway_id"))
    if ok_cfg and gateway_id:
        resp = requests.delete(f"{base_url}/payments/{gateway_id}", headers=_asaas_headers(api_key), timeout=20)
        if resp.status_code >= 400 and resp.status_code != 404:
            return False, f"Asaas ({resp.status_code}): {resp.text[:200]}"
    cob_id = int(cobranca["id"])
    upd = sb.table("cobrancas").update({"status": "CANCELADO"}).eq("id", cob_id).execute()
    if not upd.data:
        return False, f"Cobrança #{cob_id} não foi atualizada no Supabase (verifique permissões/RLS de UPDATE)."
    registrar_auditoria(sb, None, f"Cobrança #{cob_id} — {cobranca.get('aluna_nome')}", "CANCELAR_COBRANCA", usuario_atual, gateway_id or "-")
    return True, f"Cobrança #{cob_id} cancelada."


def gerar_pdf_cobranca_com_marca_dagua(cobranca: dict) -> bytes:
    status = texto_limpo_ou_vazio(cobranca.get("status")).upper() or "PENDENTE"
    valor_num = float(pd.to_numeric(cobranca.get("valor"), errors="coerce") or 0.0)
    campos = [
        ("ID", texto_limpo_ou_vazio(cobranca.get("id")) or "-"),
        ("Aluna", texto_limpo_ou_vazio(cobranca.get("aluna_nome")) or "-"),
        ("Competência", texto_limpo_ou_vazio(cobranca.get("competencia")) or "-"),
        ("Vencimento", texto_limpo_ou_vazio(cobranca.get("vencimento")) or "-"),
        ("Valor", formatar_moeda(valor_num)),
        ("Gateway / ID", f"{texto_limpo_ou_vazio(cobranca.get('gateway')) or 'ASAAS'} — {texto_limpo_ou_vazio(cobranca.get('gateway_id')) or '-'}"),
        ("Linha digitável", texto_limpo_ou_vazio(cobranca.get("linha_digitavel")) or "-"),
        ("Status", status),
    ]

    if _rl_canvas is None:
        linhas = [f"{r}: {v}" for r, v in campos]
        if status == "CANCELADO":
            linhas.insert(0, "=== CANCELADO ===")
        return _pdf_fallback_simples("Comprovante de Cobrança", TITULO_APP, pd.DataFrame({"detalhe": linhas}))

    buf = io.BytesIO()
    c = _rl_canvas.Canvas(buf, pagesize=A4)
    largura, altura = A4

    c.setFont("Helvetica-Bold", 16)
    c.drawString(40, altura - 60, "Comprovante de Cobrança — Ballet Pollydiana Salazar")
    c.setFont("Helvetica", 10)
    c.drawString(40, altura - 78, f"Emitido em {datetime.now().strftime('%d/%m/%Y %H:%M')}")

    y = altura - 118
    for rotulo, valor in campos:
        c.setFont("Helvetica-Bold", 11)
        c.drawString(40, y, f"{rotulo}:")
        c.setFont("Helvetica", 11)
        c.drawString(165, y, str(valor)[:85])
        y -= 26

    if status == "CANCELADO":
        c.saveState()
        c.setFont("Helvetica-Bold", 78)
        c.setFillColorRGB(0.82, 0.15, 0.25, alpha=0.28)
        c.translate(largura / 2, altura / 2)
        c.rotate(35)
        c.drawCentredString(0, 0, "CANCELADO")
        c.restoreState()

    c.showPage()
    c.save()
    buf.seek(0)
    return buf.getvalue()


def inserir_transferencia_manual_admin(
    sb: Client,
    data_iso: str,
    tipo_perna: str,
    valor_perna: float,
    descricao_perna: str,
    usuario: str,
    lancamento_id_alvo: int | None = None,
) -> tuple[bool, str, int | None]:
    tipo_norm = str(tipo_perna or "").upper().strip()
    if tipo_norm not in ("ENTRADA", "SAIDA"):
        return False, "Tipo de transferência inválido.", None
    val_limpo = round(float(valor_perna or 0.0), 2)
    if val_limpo <= 0:
        return False, "Informe um valor maior que R$ 0,00.", None
    dt_br = datetime.strptime(data_iso, "%Y-%m-%d").strftime("%d/%m/%Y")
    desc_final = texto_limpo_ou_vazio(descricao_perna) or f"Transferência SisBank ({tipo_norm.lower()}) — {dt_br}"
    payload = {
        "data": data_iso,
        "tipo": tipo_norm,
        "origem": "SISBANK",
        "forma_pagamento": "TRANSFERENCIA",
        "categoria": CATEGORIA_TRANSF_SISBANK,
        "aluna_nome_outros": "SISBANK",
        "descricao": desc_final,
        "valor": float(val_limpo),
        "conferencia": "OK",
    }
    try:
        if lancamento_id_alvo is not None:
            resp = sb.table("lancamentos").update(payload).eq("id", int(lancamento_id_alvo)).execute()
            if not resp.data:
                return False, f"Transferência #{lancamento_id_alvo} não atualizada.", None
            alvo_id = int(lancamento_id_alvo)
            acao_txt = "Atualizada"
        else:
            resp = sb.table("lancamentos").insert(payload).execute()
            alvo_id = int(resp.data[0]["id"]) if resp.data else 0
            acao_txt = "Lançada"
        registrar_auditoria(
            sb,
            alvo_id or None,
            f"Transf. {tipo_norm} #{alvo_id} — {dt_br}",
            "EDITAR" if lancamento_id_alvo is not None else "CRIAR",
            usuario,
            f"{acao_txt} {tipo_norm}: {formatar_moeda(val_limpo)} | {desc_final}",
        )
        return True, f"Transferência {tipo_norm} ({dt_br}) {acao_txt.lower()}: {formatar_moeda(val_limpo)}.", alvo_id
    except Exception as exc:
        return False, f"Falha ao gravar transferência: {exc}", None


def _filtrar_categorias_por_tipo(df_categorias: pd.DataFrame, tipo_lanc: str) -> list[str]:
    if df_categorias.empty or "nome" not in df_categorias.columns:
        return []
    tipo_alvo = str(tipo_lanc or "").upper().strip()
    nomes_col = limpar_serie_texto_vazio(df_categorias["nome"])
    col_tipo = next(
        (c for c in df_categorias.columns if _remover_acentos_lower(str(c)) in {"tipo", "tipo_padrao", "natureza"}),
        None,
    )
    if col_tipo is None:
        return sorted({n for n in nomes_col.tolist() if n})
    tipos_norm = limpar_serie_texto_vazio(df_categorias[col_tipo]).str.upper()
    aceitos = {"ENTRADA", "ENTRADAS", "RECEITA", "AMBOS"} if tipo_alvo == "ENTRADA" else {"SAIDA", "SAÍDA", "SAIDAS", "DESPESA", "AMBOS"}
    return sorted({n for n in nomes_col[tipos_norm.isin(aceitos)].tolist() if n})


def construir_resumos_fluxo(df_lancamentos: pd.DataFrame) -> dict[str, pd.DataFrame]:
    vazio = {
        "entradas_diarias": pd.DataFrame(),
        "entradas_mensais": pd.DataFrame(),
        "saidas_diarias": pd.DataFrame(),
        "saidas_mensais": pd.DataFrame(),
    }
    if df_lancamentos.empty:
        return vazio
    df = df_lancamentos.copy()
    df["_dt"] = parse_datas_seguro(df.get("data", pd.Series("", index=df.index)))
    df["_tipo"] = limpar_serie_texto_vazio(df.get("tipo", pd.Series("", index=df.index))).str.upper()
    df["_cat"] = limpar_serie_texto_vazio(df.get("categoria", pd.Series("", index=df.index))).str.upper()
    df["_val"] = pd.to_numeric(df.get("valor", 0), errors="coerce").fillna(0.0).abs()
    df = df[(df["_dt"].notna()) & (df["_cat"] != CATEGORIA_TRANSF_SISBANK)].copy()
    if df.empty:
        return vazio
    df["_dia_iso"] = df["_dt"].dt.strftime("%Y-%m-%d")
    df["_mes_iso"] = df["_dt"].dt.strftime("%Y-%m")

    def _agg_tipo(tipo_alvo: str, col_qtd: str, col_tot: str):
        sub = df[df["_tipo"] == tipo_alvo]
        if sub.empty:
            return pd.DataFrame(), pd.DataFrame()
        d = sub.groupby("_dia_iso", as_index=False).agg(**{col_qtd: ("_val", "count"), col_tot: ("_val", "sum")}).sort_values("_dia_iso")
        d["data"] = pd.to_datetime(d["_dia_iso"]).dt.strftime("%d/%m/%Y")
        m = sub.groupby("_mes_iso", as_index=False).agg(**{col_qtd: ("_val", "count"), col_tot: ("_val", "sum")}).sort_values("_mes_iso")
        m["mes_ano"] = pd.to_datetime(m["_mes_iso"] + "-01").dt.strftime("%m/%Y")
        return d[["data", col_qtd, col_tot]], m[["mes_ano", col_qtd, col_tot]]

    ent_d, ent_m = _agg_tipo("ENTRADA", "qtd_entradas", "total_entradas")
    sai_d, sai_m = _agg_tipo("SAIDA", "qtd_saidas", "total_saidas")
    return {"entradas_diarias": ent_d, "entradas_mensais": ent_m, "saidas_diarias": sai_d, "saidas_mensais": sai_m}


def construir_fluxo_caixa_completo(df_lancamentos: pd.DataFrame) -> pd.DataFrame:
    if df_lancamentos.empty:
        return pd.DataFrame()
    df = df_lancamentos.copy()
    df["_dt"] = parse_datas_seguro(df.get("data", pd.Series("", index=df.index)))
    df["_tipo"] = limpar_serie_texto_vazio(df.get("tipo", pd.Series("", index=df.index))).str.upper()
    df["_cat"] = limpar_serie_texto_vazio(df.get("categoria", pd.Series("", index=df.index))).str.upper()
    df["_val"] = pd.to_numeric(df.get("valor", 0), errors="coerce").fillna(0.0).abs()
    df_op = df[(df["_dt"].notna()) & (df["_cat"] != CATEGORIA_TRANSF_SISBANK)].copy()
    if df_op.empty:
        return pd.DataFrame()
    ent = df_op[df_op["_tipo"] == "ENTRADA"].groupby("_dt")["_val"].sum()
    sai = df_op[df_op["_tipo"] == "SAIDA"].groupby("_dt")["_val"].sum()
    base = pd.DataFrame({"Entradas": ent, "Saídas": sai}).fillna(0.0).sort_index(ascending=True)
    base["Diferença (Saldo do Dia)"] = base["Entradas"] - base["Saídas"]
    base["Saldo Acumulado"] = base["Diferença (Saldo do Dia)"].cumsum()
    base = base.reset_index()
    base["Data"] = pd.to_datetime(base["_dt"]).dt.strftime("%d/%m/%Y")
    return base[["Data", "Entradas", "Saídas", "Diferença (Saldo do Dia)", "Saldo Acumulado"]]


def _obter_meses_disponiveis_relatorio(df_lancamentos: pd.DataFrame) -> list[str]:
    if df_lancamentos.empty or "data" not in df_lancamentos.columns:
        return ["Todos"]
    dt = parse_datas_seguro(df_lancamentos["data"]).dropna()
    meses = sorted({d.strftime("%m/%Y") for d in dt}, key=lambda x: (int(x.split("/")[1]), int(x.split("/")[0])), reverse=True)
    return ["Todos"] + meses


def _obter_anos_disponiveis_relatorio(df_lancamentos: pd.DataFrame) -> list[str]:
    if df_lancamentos.empty or "data" not in df_lancamentos.columns:
        return [str(date.today().year)]
    dt = parse_datas_seguro(df_lancamentos["data"]).dropna()
    anos = sorted({str(d.year) for d in dt}, reverse=True)
    return anos or [str(date.today().year)]


def _filtrar_df_por_mes_relatorio(df: pd.DataFrame, mes_selecionado: str) -> pd.DataFrame:
    if df.empty or mes_selecionado == "Todos":
        return df.copy()
    if "mes_ano" in df.columns:
        return df[df["mes_ano"].astype(str) == mes_selecionado].copy()
    for col in ("data", "Data"):
        if col in df.columns:
            dt = parse_datas_seguro(df[col])
            return df[dt.dt.strftime("%m/%Y") == mes_selecionado].copy()
    return df.copy()


def _filtrar_df_por_recorte_relatorio(
    df: pd.DataFrame,
    modo: str,
    mes_sel: str = "Todos",
    ano_sel: str = "",
    dt_ini: date | None = None,
    dt_fim: date | None = None,
) -> pd.DataFrame:
    if df.empty:
        return df.copy()
    if modo == "Mês":
        return _filtrar_df_por_mes_relatorio(df, mes_sel)

    col_data = (
        "mes_ano"
        if "mes_ano" in df.columns
        else ("data" if "data" in df.columns else ("Data" if "Data" in df.columns else None))
    )
    if col_data is None:
        return df.copy()

    if col_data == "mes_ano":
        dt = pd.to_datetime("01/" + df[col_data].astype(str), format="%d/%m/%Y", errors="coerce")
    else:
        dt = parse_datas_seguro(df[col_data])

    if modo == "Ano" and ano_sel:
        return df[dt.dt.year.astype(str) == str(ano_sel)].copy()
    if modo == "Período" and dt_ini is not None and dt_fim is not None:
        d_series = dt.dt.date
        return df[d_series.notna() & (d_series >= dt_ini) & (d_series <= dt_fim)].copy()
    return df.copy()


def gerar_excel_relatorios(abas: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for nome_aba, df in abas.items():
            safe_name = nome_aba[:31] or "Relatorio"
            df_out = formatar_df_br(df, formatar_moeda_cols=False) if not df.empty else pd.DataFrame({"aviso": ["Sem dados"]})
            df_out.to_excel(writer, sheet_name=safe_name, index=False)
    buf.seek(0)
    return buf.getvalue()


def _escape_pdf_text(txt: str) -> str:
    limpo = unicodedata.normalize("NFKD", texto_limpo_ou_vazio(txt))
    limpo = "".join(ch for ch in limpo if not unicodedata.combining(ch))
    limpo = limpo.encode("latin-1", errors="replace").decode("latin-1")
    return limpo.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _pdf_fallback_simples(titulo: str, subtitulo: str, df: pd.DataFrame) -> bytes:
    gerado_em = datetime.now().strftime("%d/%m/%Y %H:%M")
    linhas = [titulo, f"{subtitulo} | Emitido em {gerado_em}", "-" * 80]
    if df.empty:
        linhas.append("Sem registos para o periodo selecionado.")
    else:
        df_txt = formatar_df_br(df, formatar_moeda_cols=True)
        linhas.append(" | ".join(str(c) for c in df_txt.columns))
        for _, r in df_txt.iterrows():
            linhas.append(" | ".join(str(v) for v in r.tolist()))
    stream_lines = ["BT", "/F1 9 Tf"]
    for idx, ln in enumerate(linhas[:58]):
        y_pos = 780 - idx * 12
        stream_lines.append(f"1 0 0 1 36 {y_pos} Tm ({_escape_pdf_text(ln[:110])}) Tj")
    stream_lines.append("ET")
    stream_bytes = "\n".join(stream_lines).encode("latin-1", errors="replace")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(stream_bytes)} >> stream\n".encode("ascii") + stream_bytes + b"\nendstream endobj\n",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    pdf.extend(f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF".encode("ascii"))
    return bytes(pdf)


def gerar_pdf_tabela(titulo: str, subtitulo: str, df: pd.DataFrame, paisagem: bool = True) -> bytes:
    if SimpleDocTemplate is None:
        return _pdf_fallback_simples(titulo, subtitulo, df)
    buf = io.BytesIO()
    pagesize = landscape(A4) if paisagem else A4
    doc = SimpleDocTemplate(buf, pagesize=pagesize, leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24)
    styles = getSampleStyleSheet()
    gerado_em = datetime.now().strftime("%d/%m/%Y %H:%M")
    story = [
        Paragraph(titulo, styles["Title"]),
        Paragraph(f"{subtitulo} • Emitido em {gerado_em}", styles["Normal"]),
        Spacer(1, 12),
    ]
    if df.empty:
        story.append(Paragraph("Sem registos para o período selecionado.", styles["Normal"]))
    else:
        df_txt = formatar_df_br(df, formatar_moeda_cols=True)
        dados = [list(df_txt.columns)] + df_txt.astype(str).values.tolist()
        tabela = Table(dados, repeatRows=1)
        tabela.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#782749")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#e5cbd5")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#fdf4f7")]),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]
            )
        )
        story.append(tabela)
        story.append(Spacer(1, 8))
        story.append(Paragraph(f"Total de linhas: {len(df_txt)}", styles["Normal"]))
    doc.build(story)
    buf.seek(0)
    return buf.getvalue()


def renderizar_bloco_relatorios_exportacao(
    df_lancamentos: pd.DataFrame,
    rotulo_periodo: str,
    prefixo_key: str = "rel",
) -> None:
    st.markdown("### Relatórios e Exportação (Excel e PDF)")

    ativo_key = f"{prefixo_key}_aba_ativa"
    if ativo_key not in st.session_state:
        st.session_state[ativo_key] = "entradas"

    res = construir_resumos_fluxo(df_lancamentos)
    df_fluxo_base = construir_fluxo_caixa_completo(df_lancamentos)

    c1, c2, c3 = st.columns(3)
    with c1:
        if st.button(
            "Entradas",
            type="primary" if st.session_state[ativo_key] == "entradas" else "secondary",
            use_container_width=True,
            key=f"{prefixo_key}_btn_entradas",
        ):
            st.session_state[ativo_key] = "entradas"
            st.rerun()
    with c2:
        if st.button(
            "Saídas",
            type="primary" if st.session_state[ativo_key] == "saidas" else "secondary",
            use_container_width=True,
            key=f"{prefixo_key}_btn_saidas",
        ):
            st.session_state[ativo_key] = "saidas"
            st.rerun()
    with c3:
        if st.button(
            "Fluxo de Caixa",
            type="primary" if st.session_state[ativo_key] == "fluxo" else "secondary",
            use_container_width=True,
            key=f"{prefixo_key}_btn_fluxo",
        ):
            st.session_state[ativo_key] = "fluxo"
            st.rerun()

    aba_ativa = st.session_state[ativo_key]
    meses_opcoes = _obter_meses_disponiveis_relatorio(df_lancamentos)
    anos_opcoes = _obter_anos_disponiveis_relatorio(df_lancamentos)
    hoje = date.today()

    f_modo, f_val1, f_val2 = st.columns([1.1, 1.3, 1.3])
    modo_filtro = f_modo.selectbox("Filtrar por", ["Mês", "Período", "Ano"], key=f"{prefixo_key}_{aba_ativa}_modo")

    mes_sel = "Todos"
    ano_sel = anos_opcoes[0]
    dt_ini = hoje.replace(day=1)
    dt_fim = hoje
    ref_txt = rotulo_periodo
    tag_arq = "periodo"

    if modo_filtro == "Mês":
        mes_sel = f_val1.selectbox("Mês", meses_opcoes, key=f"{prefixo_key}_{aba_ativa}_mes")
        f_val2.caption(f"Recorte base: {rotulo_periodo}")
        ref_txt = f"Mês {mes_sel}" if mes_sel != "Todos" else rotulo_periodo
        tag_arq = mes_sel.replace("/", "-")
    elif modo_filtro == "Período":
        dt_ini = f_val1.date_input("Data inicial", value=hoje.replace(day=1), format="DD/MM/YYYY", key=f"{prefixo_key}_{aba_ativa}_ini")
        dt_fim = f_val2.date_input("Data final", value=hoje, format="DD/MM/YYYY", key=f"{prefixo_key}_{aba_ativa}_fim")
        if dt_ini > dt_fim:
            st.warning("Data inicial maior que a data final.")
        ref_txt = f"{dt_ini.strftime('%d/%m/%Y')} a {dt_fim.strftime('%d/%m/%Y')}"
        tag_arq = f"{dt_ini.strftime('%Y%m%d')}_{dt_fim.strftime('%Y%m%d')}"
    else:
        ano_sel = f_val1.selectbox("Ano", anos_opcoes, key=f"{prefixo_key}_{aba_ativa}_ano")
        f_val2.caption("Consolidado anual")
        ref_txt = f"Ano {ano_sel}"
        tag_arq = str(ano_sel)

    if aba_ativa == "entradas":
        entradas_diarias = _filtrar_df_por_recorte_relatorio(res["entradas_diarias"], modo_filtro, mes_sel, ano_sel, dt_ini, dt_fim)
        st.markdown(f"#### Entradas — {ref_txt}")
        if entradas_diarias.empty:
            st.info("Sem entradas no recorte selecionado.")
        else:
            st.dataframe(formatar_df_br(entradas_diarias), use_container_width=True, hide_index=True)
        b_xlsx, b_pdf = st.columns(2)
        b_xlsx.download_button(
            "Baixar entradas_diarias (.xlsx)",
            data=gerar_excel_relatorios({"entradas_diarias": entradas_diarias}),
            file_name=f"entradas_diarias_{tag_arq}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key=f"{prefixo_key}_ed_xlsx",
            use_container_width=True,
        )
        b_pdf.download_button(
            "Baixar entradas_diarias (.pdf)",
            data=gerar_pdf_tabela("Entradas Diárias", f"Referência: {ref_txt}", entradas_diarias, paisagem=False),
            file_name=f"entradas_diarias_{tag_arq}.pdf",
            mime="application/pdf",
            key=f"{prefixo_key}_ed_pdf",
            use_container_width=True,
        )

    elif aba_ativa == "saidas":
        saidas_diarias = _filtrar_df_por_recorte_relatorio(res["saidas_diarias"], modo_filtro, mes_sel, ano_sel, dt_ini, dt_fim)
        saidas_mensais = _filtrar_df_por_recorte_relatorio(res["saidas_mensais"], modo_filtro, mes_sel, ano_sel, dt_ini, dt_fim)
        st.markdown(f"#### Saídas — {ref_txt}")
        col_sd, col_sm = st.columns(2)
        with col_sd:
            st.caption("Saídas diárias")
            if saidas_diarias.empty:
                st.info("Sem saídas diárias no recorte selecionado.")
            else:
                st.dataframe(formatar_df_br(saidas_diarias), use_container_width=True, hide_index=True)
        with col_sm:
            st.caption("Saídas mensais")
            if saidas_mensais.empty:
                st.info("Sem saídas mensais no recorte selecionado.")
            else:
                st.dataframe(formatar_df_br(saidas_mensais), use_container_width=True, hide_index=True)
        df_sai_pdf = saidas_diarias if not saidas_diarias.empty else saidas_mensais
        b_xlsx, b_pdf = st.columns(2)
        b_xlsx.download_button(
            "Baixar saidas (.xlsx)",
            data=gerar_excel_relatorios({"saidas_diarias": saidas_diarias, "saidas_mensais": saidas_mensais}),
            file_name=f"saidas_{tag_arq}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key=f"{prefixo_key}_sai_xlsx",
            use_container_width=True,
        )
        b_pdf.download_button(
            "Baixar saidas (.pdf)",
            data=gerar_pdf_tabela("Relatório de Saídas", f"Referência: {ref_txt}", df_sai_pdf, paisagem=False),
            file_name=f"saidas_{tag_arq}.pdf",
            mime="application/pdf",
            key=f"{prefixo_key}_sai_pdf",
            use_container_width=True,
        )

    else:
        fluxo_caixa = _filtrar_df_por_recorte_relatorio(df_fluxo_base, modo_filtro, mes_sel, ano_sel, dt_ini, dt_fim)
        st.markdown(f"#### Fluxo de Caixa — {ref_txt}")
        if fluxo_caixa.empty:
            st.info("Sem movimentações de fluxo de caixa no recorte selecionado.")
        else:
            soma_entradas = float(fluxo_caixa["Entradas"].sum())
            soma_saidas = float(fluxo_caixa["Saídas"].sum())
            soma_saldo = float(fluxo_caixa["Diferença (Saldo do Dia)"].sum())
            linha_total = pd.DataFrame(
                [
                    {
                        "Data": "TOTAL",
                        "Entradas": soma_entradas,
                        "Saídas": soma_saidas,
                        "Diferença (Saldo do Dia)": soma_saldo,
                        "Saldo Acumulado": float(fluxo_caixa["Saldo Acumulado"].iloc[-1]),
                    }
                ]
            )
            fluxo_com_total = pd.concat([fluxo_caixa, linha_total], ignore_index=True)
            st.dataframe(formatar_df_br(fluxo_com_total), use_container_width=True, hide_index=True)
            m1, m2, m3 = st.columns(3)
            m1.metric("Soma das Entradas", formatar_moeda(soma_entradas))
            m2.metric("Soma das Saídas", formatar_moeda(soma_saidas))
            m3.metric("Soma do Saldo", formatar_moeda(soma_saldo))
            b_xlsx, b_pdf = st.columns(2)
            b_xlsx.download_button(
                "Baixar fluxo_caixa (.xlsx)",
                data=gerar_excel_relatorios({"fluxo_caixa": fluxo_com_total}),
                file_name=f"fluxo_caixa_{tag_arq}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key=f"{prefixo_key}_fc_xlsx",
                use_container_width=True,
            )
            b_pdf.download_button(
                "Baixar fluxo_caixa (.pdf)",
                data=gerar_pdf_tabela(
                    "Fluxo de Caixa Completo",
                    f"Referência: {ref_txt} | Soma Entradas: {formatar_moeda(soma_entradas)} | Soma Saídas: {formatar_moeda(soma_saidas)} | Soma Saldo: {formatar_moeda(soma_saldo)}",
                    fluxo_com_total,
                    paisagem=True,
                ),
                file_name=f"fluxo_caixa_{tag_arq}.pdf",
                mime="application/pdf",
                key=f"{prefixo_key}_fc_pdf",
                use_container_width=True,
            )


def seletor_periodo_conferencia(
    df_base: pd.DataFrame,
    col_data: str = "data",
    prefixo_key: str = "conf",
) -> tuple[str, pd.Timestamp | None, pd.Timestamp | None, str | None, int | None]:
    hoje = date.today()
    dt_serie = (
        parse_datas_seguro(df_base[col_data])
        if (not df_base.empty and col_data in df_base.columns)
        else pd.Series(dtype="datetime64[ns]")
    )
    meses_disp = sorted(
        {d.strftime("%m/%Y") for d in dt_serie.dropna()},
        key=lambda x: (int(x.split("/")[1]), int(x.split("/")[0])),
        reverse=True,
    )
    mes_atual = hoje.strftime("%m/%Y")
    if mes_atual not in meses_disp:
        meses_disp = [mes_atual] + meses_disp
    anos_disp = sorted({int(d.year) for d in dt_serie.dropna()}, reverse=True)
    if hoje.year not in anos_disp:
        anos_disp = [hoje.year] + anos_disp

    c_modo, c_param1, c_param2 = st.columns([1.2, 1.1, 1.1])
    with c_modo:
        modo = st.selectbox(
            "Período para comparar",
            ["Mês atual", "Mês/Ano específico", "Período personalizado", "Ano de referência"],
            key=f"{prefixo_key}_modo_periodo",
        )
    dt_ini_ts = dt_fim_ts = None
    mes_ano_str = None
    ano_ref_int = None

    if modo == "Mês atual":
        mes_ano_str = mes_atual
        with c_param1:
            st.text_input("Referência", value=mes_atual, disabled=True, key=f"{prefixo_key}_mes_atual_txt")
        with c_param2:
            st.caption("Filtro automático pelo mês corrente.")
    elif modo == "Mês/Ano específico":
        with c_param1:
            mes_ano_str = st.selectbox("Mês/Ano", meses_disp, key=f"{prefixo_key}_mes_especifico")
        with c_param2:
            st.caption("Compara o mês selecionado.")
    elif modo == "Período personalizado":
        inicio_padrao = hoje.replace(day=1)
        with c_param1:
            dt_ini = st.date_input("Data inicial", value=inicio_padrao, format="DD/MM/YYYY", key=f"{prefixo_key}_dt_ini")
        with c_param2:
            dt_fim = st.date_input("Data final", value=hoje, format="DD/MM/YYYY", key=f"{prefixo_key}_dt_fim")
        if dt_ini > dt_fim:
            st.warning("Data inicial maior que a data final; ajuste o intervalo.")
        dt_ini_ts, dt_fim_ts = pd.Timestamp(dt_ini), pd.Timestamp(dt_fim)
    else:
        with c_param1:
            ano_ref_int = int(st.selectbox("Ano de referência", anos_disp, key=f"{prefixo_key}_ano_ref"))
        with c_param2:
            st.caption("Compara todos os meses do ano.")
    return modo, dt_ini_ts, dt_fim_ts, mes_ano_str, ano_ref_int


def filtrar_df_por_periodo_conf(
    df: pd.DataFrame,
    col_data_dt: str,
    modo: str,
    dt_ini_ts: pd.Timestamp | None,
    dt_fim_ts: pd.Timestamp | None,
    mes_ano_str: str | None,
    ano_ref_int: int | None,
) -> pd.DataFrame:
    if df.empty or col_data_dt not in df.columns:
        return df
    dt = pd.to_datetime(df[col_data_dt], errors="coerce")
    if modo in ("Mês atual", "Mês/Ano específico") and mes_ano_str:
        return df[dt.dt.strftime("%m/%Y") == mes_ano_str].copy()
    if modo == "Período personalizado" and dt_ini_ts is not None and dt_fim_ts is not None:
        return df[(dt >= dt_ini_ts) & (dt <= dt_fim_ts)].copy()
    if modo == "Ano de referência" and ano_ref_int is not None:
        return df[dt.dt.year == int(ano_ref_int)].copy()
    return df.copy()


def eh_planilha_fluxo_caixa_diario(df: pd.DataFrame) -> bool:
    if df is None or df.empty:
        return False
    cols_norm = {_remover_acentos_lower(str(c)) for c in df.columns}
    return (
        any("dia da transacao" in c or c == "dia" for c in cols_norm)
        and any("total recebimentos" in c or "recebimentos" in c for c in cols_norm)
        and any("total pagamentos" in c or "pagamentos" in c for c in cols_norm)
    )


def parse_fluxo_caixa_diario(df: pd.DataFrame) -> pd.DataFrame:
    mapa_cols = {_remover_acentos_lower(str(c)): c for c in df.columns}
    col_dia = next((v for k, v in mapa_cols.items() if "dia da transacao" in k or k == "dia"), None)
    col_rec = next((v for k, v in mapa_cols.items() if "total recebimentos" in k or "recebimentos" in k), None)
    col_pag = next((v for k, v in mapa_cols.items() if "total pagamentos" in k or "pagamentos" in k), None)
    if not (col_dia and col_rec and col_pag):
        return pd.DataFrame()
    out = pd.DataFrame(
        {
            "data_dt": parse_datas_seguro(df[col_dia]),
            "ent_fc": parse_valor_br(df[col_rec]).abs(),
            "sai_fc": parse_valor_br(df[col_pag]).abs(),
        }
    )
    return out[out["data_dt"].notna()].copy()


def _detectar_linha_cabecalho_raw(raw_bytes: bytes, nome_arquivo: str) -> int | None:
    nome = nome_arquivo.lower()
    df_preview = pd.DataFrame()
    if nome.endswith(".xlsx"):
        for engine in ("openpyxl", "calamine"):
            try:
                df_preview = pd.read_excel(io.BytesIO(raw_bytes), engine=engine, header=None, nrows=30)
                break
            except Exception:
                pass
    elif nome.endswith(".xls"):
        for engine in ("xlrd", "calamine", "openpyxl"):
            try:
                df_preview = pd.read_excel(io.BytesIO(raw_bytes), engine=engine, header=None, nrows=30)
                break
            except Exception:
                pass
    else:
        for sep in (";", ",", "\t"):
            try:
                df_preview = pd.read_csv(io.BytesIO(raw_bytes), sep=sep, header=None, nrows=30, encoding="latin1")
                if df_preview.shape[1] >= 2:
                    break
            except Exception:
                pass
    if df_preview.empty:
        return None
    for idx, row in df_preview.iterrows():
        cells = {_remover_acentos_lower(str(v)) for v in row.tolist() if pd.notna(v)}
        tem_dia = any("dia da transacao" in c or c == "dia" or "data" in c for c in cells)
        tem_valor = any(k in c for c in cells for k in ("total recebimentos", "recebimentos", "total pagamentos", "pagamentos", "valor", "saldo"))
        if tem_dia and tem_valor:
            return int(idx)
    return None


def ler_extrato_upload(uploaded_file) -> pd.DataFrame:
    nome = uploaded_file.name.lower()
    raw = uploaded_file.getvalue()
    erros: list[str] = []

    def _ler_com_header(header_row: int | None) -> pd.DataFrame | None:
        kwargs = {"header": header_row} if header_row is not None else {}
        if nome.endswith(".xlsx"):
            for engine in ("openpyxl", "calamine"):
                try:
                    df_ok = pd.read_excel(io.BytesIO(raw), engine=engine, **kwargs)
                    if not df_ok.empty:
                        return df_ok
                except Exception as exc:
                    erros.append(f"xlsx-{engine}: {exc}")
        elif nome.endswith(".xls"):
            for engine in ("xlrd", "calamine", "openpyxl"):
                try:
                    df_ok = pd.read_excel(io.BytesIO(raw), engine=engine, **kwargs)
                    if not df_ok.empty:
                        return df_ok
                except Exception as exc:
                    erros.append(f"xls-{engine}: {exc}")
            for enc in ("utf-8-sig", "latin1"):
                try:
                    texto = raw.decode(enc, errors="ignore")
                    if "<table" in texto.lower() or "<tr" in texto.lower():
                        tabelas = pd.read_html(io.StringIO(texto))
                        if tabelas:
                            melhor = max(tabelas, key=lambda t: t.shape[0] * t.shape[1])
                            if not melhor.empty:
                                return melhor
                except Exception as exc:
                    erros.append(f"html-{enc}: {exc}")
        else:
            for sep in (";", ",", "\t"):
                try:
                    df_try = pd.read_csv(io.BytesIO(raw), sep=sep, encoding="utf-8-sig", **kwargs)
                    if df_try.shape[1] >= 2 and not df_try.empty:
                        return df_try
                except Exception as exc:
                    erros.append(f"csv-{sep}: {exc}")
            try:
                return pd.read_csv(io.BytesIO(raw), encoding="latin1", **kwargs)
            except Exception as exc:
                erros.append(f"csv-latin1: {exc}")
        return None

    df = _ler_com_header(None)
    if df is not None and not df.empty and not eh_planilha_fluxo_caixa_diario(df):
        cols_txt = " ".join(_remover_acentos_lower(str(c)) for c in df.columns)
        if "data" not in cols_txt and "dia" not in cols_txt:
            hdr = _detectar_linha_cabecalho_raw(raw, uploaded_file.name)
            if hdr is not None:
                df_hdr = _ler_com_header(hdr)
                if df_hdr is not None and not df_hdr.empty:
                    df = df_hdr
    if df is not None:
        return df
    raise RuntimeError(" ; ".join(erros[-3:]) if erros else "Formato de ficheiro não suportado.")


def parse_pagamento_por_dia_pdf(uploaded_file) -> pd.DataFrame:
    if PdfReader is None:
        raise RuntimeError("Instale 'pypdf' no requirements.txt para ler PDF.")
    reader = PdfReader(io.BytesIO(uploaded_file.getvalue()))
    linhas: list[dict] = []
    for page in reader.pages:
        texto = page.extract_text() or ""
        for raw_line in texto.splitlines():
            linha = " ".join(raw_line.split())
            if not linha or linha.startswith(("Pagamentos para a data", "Registro dos pagamentos", "Vencimen Valor", "Gerado em:")) or "Saldo Pago:" in linha:
                continue
            datas = list(_RE_DATA.finditer(linha))
            if len(datas) < 2:
                continue
            dt_pgto_str = datas[1].group(0)
            apos_pgto = linha[datas[1].end() :].strip()
            moedas = list(_RE_MOEDA_PDF.finditer(apos_pgto))
            if not moedas:
                continue
            rec_val = 0.0
            desp_val = 0.0
            for m_val in moedas:
                token = m_val.group(1).replace(" ", "")
                eh_neg = token.startswith("-")
                val_num = float(parse_valor_br(pd.Series([token.lstrip("-")])).iloc[0])
                if eh_neg:
                    desp_val += abs(val_num)
                else:
                    rec_val += abs(val_num)
            if _tem_transf(linha):
                continue
            data_dt = parse_datas_seguro(pd.Series([dt_pgto_str])).iloc[0]
            if pd.isna(data_dt):
                continue
            if rec_val > 0:
                linhas.append({"data_dt": data_dt, "tipo": "ENTRADA", "valor": float(rec_val)})
            if desp_val > 0:
                linhas.append({"data_dt": data_dt, "tipo": "SAIDA", "valor": float(desp_val)})
    return pd.DataFrame(linhas)


def _resumo_diario_de_arquivo(uploaded_file) -> pd.DataFrame:
    nome = uploaded_file.name.lower()
    if nome.endswith(".pdf"):
        df_pdf = parse_pagamento_por_dia_pdf(uploaded_file)
        if df_pdf.empty:
            return pd.DataFrame(columns=["data_dt", "ent", "sai"])
        ent = df_pdf[df_pdf["tipo"] == "ENTRADA"].groupby("data_dt")["valor"].sum()
        sai = df_pdf[df_pdf["tipo"] == "SAIDA"].groupby("data_dt")["valor"].sum()
        return pd.DataFrame({"ent": ent, "sai": sai}).fillna(0.0).reset_index()

    df_raw = ler_extrato_upload(uploaded_file)
    if df_raw.empty:
        return pd.DataFrame(columns=["data_dt", "ent", "sai"])
    if eh_planilha_fluxo_caixa_diario(df_raw):
        df_fc = parse_fluxo_caixa_diario(df_raw)
        if df_fc.empty:
            return pd.DataFrame(columns=["data_dt", "ent", "sai"])
        return df_fc.groupby("data_dt", as_index=False).agg(ent=("ent_fc", "sum"), sai=("sai_fc", "sum"))

    cols = list(df_raw.columns)
    col_dt = next((c for c in cols if any(k in _remover_acentos_lower(str(c)) for k in ("data", "dia", "vencimento", "pagamento"))), cols[0])
    col_val = next((c for c in cols if any(k in _remover_acentos_lower(str(c)) for k in ("valor", "total", "receb", "pag", "liquido"))), cols[-1])
    vals = parse_valor_br(df_raw[col_val])
    tmp = pd.DataFrame({"data_dt": parse_datas_seguro(df_raw[col_dt]), "ent": np.where(vals >= 0, vals, 0.0), "sai": np.where(vals < 0, vals.abs(), 0.0)})
    tmp = tmp[tmp["data_dt"].notna()]
    if tmp.empty:
        return pd.DataFrame(columns=["data_dt", "ent", "sai"])
    return tmp.groupby("data_dt", as_index=False)[["ent", "sai"]].sum()


def comparar_dois_relatorios_ui(
    modo: str,
    dt_ini_ts: pd.Timestamp | None,
    dt_fim_ts: pd.Timestamp | None,
    mes_ano_str: str | None,
    ano_ref_int: int | None,
    tol_valor: float = 0.01,
) -> pd.DataFrame:
    st.markdown("#### Comparar dois relatórios (Relatório A × Relatório B)")
    c1, c2 = st.columns(2)
    with c1:
        arq_a = st.file_uploader("Relatório A", type=["pdf", "csv", "xlsx", "xls"], key="comp_2_arq_a")
    with c2:
        arq_b = st.file_uploader("Relatório B", type=["pdf", "csv", "xlsx", "xls"], key="comp_2_arq_b")
    if not (arq_a and arq_b):
        st.caption("Envie os dois arquivos para listar as divergências diárias entre eles.")
        return pd.DataFrame()
    try:
        raw_a = _resumo_diario_de_arquivo(arq_a)
        raw_b = _resumo_diario_de_arquivo(arq_b)
    except Exception as exc:
        st.error(f"Falha ao ler relatórios: {exc}")
        return pd.DataFrame()

    df_a = filtrar_df_por_periodo_conf(raw_a, "data_dt", modo, dt_ini_ts, dt_fim_ts, mes_ano_str, ano_ref_int)
    df_b = filtrar_df_por_periodo_conf(raw_b, "data_dt", modo, dt_ini_ts, dt_fim_ts, mes_ano_str, ano_ref_int)
    if df_a.empty and df_b.empty:
        meses_a = sorted({d.strftime("%m/%Y") for d in pd.to_datetime(raw_a.get("data_dt", []), errors="coerce").dropna()})
        meses_b = sorted({d.strftime("%m/%Y") for d in pd.to_datetime(raw_b.get("data_dt", []), errors="coerce").dropna()})
        st.warning("Não foi possível extrair datas e valores no período selecionado.")
        if meses_a or meses_b:
            st.caption(f"Meses encontrados — A: {', '.join(meses_a) or 'nenhum'} | B: {', '.join(meses_b) or 'nenhum'}.")
        return pd.DataFrame()

    m = (
        pd.merge(
            df_a.rename(columns={"ent": "ent_a", "sai": "sai_a"}),
            df_b.rename(columns={"ent": "ent_b", "sai": "sai_b"}),
            on="data_dt",
            how="outer",
        )
        .fillna(0.0)
        .sort_values("data_dt")
    )
    m["dif_ent"] = m["ent_a"] - m["ent_b"]
    m["dif_sai"] = m["sai_a"] - m["sai_b"]
    m["dif_liq"] = (m["ent_a"] - m["sai_a"]) - (m["ent_b"] - m["sai_b"])
    m["status"] = np.where((m["dif_ent"].abs() <= tol_valor) & (m["dif_sai"].abs() <= tol_valor), "OK", "DIVERGENTE")
    m["data"] = pd.to_datetime(m["data_dt"]).dt.strftime("%d/%m/%Y")
    cols = ["data", "ent_a", "ent_b", "dif_ent", "sai_a", "sai_b", "dif_sai", "dif_liq", "status"]
    somente_div = st.checkbox("Mostrar apenas dias DIVERGENTE", value=True, key="chk_2_rel_div")
    view = m[m["status"] == "DIVERGENTE"][cols] if somente_div else m[cols]
    st.dataframe(formatar_df_br(view), use_container_width=True, hide_index=True)
    st.download_button(
        "Baixar comparativo A × B (.xlsx)",
        data=gerar_excel_relatorios({"comparativo_a_b": m[cols]}),
        file_name="comparativo_relatorio_a_b.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key="dl_comp_2_rel_xlsx",
    )
    return m[cols]


def _estilizar_pizza_ballet(fig, ax, wedges, autotexts, legs) -> None:
    fig.patch.set_alpha(0.0)
    ax.set_facecolor("none")
    for t in autotexts:
        t.set_color("#2b1922")
        t.set_fontsize(8.5)
        t.set_fontweight("bold")
    ax.legend(wedges, legs, loc="center left", bbox_to_anchor=(1.02, 0.5), frameon=False, fontsize=8.3, labelcolor="#2b1922")
    fig.subplots_adjust(left=0.04, right=0.58, top=0.95, bottom=0.05)


def renderizar_painel_resumo(df_lancamentos: pd.DataFrame, df_alunas: pd.DataFrame, df_categorias: pd.DataFrame) -> None:
    st.subheader("Resumo Geral")
    if df_lancamentos.empty:
        st.info("Ainda não há lançamentos registados.")
        return

    df_base = df_lancamentos.copy()
    df_base["_dt"] = parse_datas_seguro(df_base.get("data", pd.Series("", index=df_base.index)))
    df_base["_val"] = pd.to_numeric(df_base.get("valor"), errors="coerce").fillna(0.0).abs()
    df_base["_tipo"] = limpar_serie_texto_vazio(df_base.get("tipo", pd.Series("", index=df_base.index))).str.upper()
    df_base["_cat"] = limpar_serie_texto_vazio(df_base.get("categoria", pd.Series("", index=df_base.index))).str.upper()
    df_base["_origem"] = limpar_serie_texto_vazio(df_base.get("origem", pd.Series("", index=df_base.index)))
    df_base["_conf"] = limpar_serie_texto_vazio(df_base.get("conferencia", pd.Series("", index=df_base.index))).str.upper()

    meses_disp = sorted(
        {d.strftime("%m/%Y") for d in df_base["_dt"].dropna()},
        key=lambda x: (int(x.split("/")[1]), int(x.split("/")[0])),
        reverse=True,
    )
    origens_disp = ["Todos"] + sorted({o for o in df_base["_origem"] if o})
    mes_atual = date.today().strftime("%m/%Y")
    mes_default = mes_atual if mes_atual in meses_disp else (meses_disp[0] if meses_disp else "Todos")

    st.markdown('<div class="ballet-card">', unsafe_allow_html=True)
    f1, f2, f3, f4 = st.columns(4)
    modo_resumo = f1.selectbox("Modo do resumo", ["Mês/Ano", "Todo o período"], key="res_modo")
    mes_sel = f2.selectbox(
        "Mês/Ano",
        meses_disp or ["Todos"],
        index=meses_disp.index(mes_default) if meses_disp and mes_default in meses_disp else 0,
        disabled=(modo_resumo != "Mês/Ano"),
        key="res_mes_ano",
    )
    origem_sel = f3.selectbox("Origem", origens_disp, key="res_origem")
    tipo_sel = f4.selectbox("Tipo", ["Todos", "ENTRADA", "SAIDA"], key="res_tipo")
    st.markdown("</div>", unsafe_allow_html=True)

    df_filt = df_base[df_base["_cat"] != CATEGORIA_TRANSF_SISBANK].copy()
    if modo_resumo == "Mês/Ano" and mes_sel != "Todos":
        df_filt = df_filt[df_filt["_dt"].dt.strftime("%m/%Y") == mes_sel]
    if origem_sel != "Todos":
        df_filt = df_filt[df_filt["_origem"] == origem_sel]
    if tipo_sel != "Todos":
        df_filt = df_filt[df_filt["_tipo"] == tipo_sel]

    df_ent = df_filt[df_filt["_tipo"] == "ENTRADA"]
    df_sai = df_filt[df_filt["_tipo"] == "SAIDA"]
    entradas = float(df_ent["_val"].sum())
    saidas = float(df_sai["_val"].sum())
    saldo = entradas - saidas

    qtd_lancado = int(df_filt["_conf"].isin({"LANÇADO", "LANCADO"}).sum())
    qtd_ok = int((df_filt["_conf"] == "OK").sum())
    qtd_erro = int((df_filt["_conf"] == "ERRO").sum())

    k1, k2, k3, k4, k5 = st.columns([0.85, 0.85, 1.2, 1.2, 1.2])
    k1.metric("Alunas", len(df_alunas))
    k2.metric("Categorias", len(df_categorias))
    k3.metric("Entradas", formatar_moeda(entradas), delta=f"{len(df_ent)} lanç.", delta_color="normal")
    k4.metric("Saídas", formatar_moeda(saidas), delta=f"{len(df_sai)} lanç.", delta_color="off")
    k5.metric("Saldo", formatar_moeda(saldo))

    c_st1, c_st2, c_st3 = st.columns(3)
    c_st1.caption(f"Conferência — Pendentes (LANÇADO): **{qtd_lancado}**")
    c_st2.caption(f"Conferência — OK: **{qtd_ok}**")
    c_st3.caption(f"Conferência — ERRO: **{qtd_erro}**")

    g1, g2, g3 = st.columns(3)
    with g1:
        st.markdown('<div class="ballet-card"><strong>Entradas vs. Saídas</strong>', unsafe_allow_html=True)
        if entradas + saidas > 0:
            fig, ax = plt.subplots(figsize=(5.4, 3.3))
            vals = [v for v in (entradas, saidas) if v > 0]
            cores = [c for v, c in zip((entradas, saidas), ("#2e9e6b", "#c95b84")) if v > 0]
            legs = [lbl for v, lbl in zip((entradas, saidas), (f"Entradas ({formatar_moeda(entradas)})", f"Saídas ({formatar_moeda(saidas)})")) if v > 0]
            wedges, _, autotexts = ax.pie(
                vals,
                autopct="%1.1f%%",
                pctdistance=0.72,
                startangle=90,
                colors=cores,
                wedgeprops=dict(width=0.45, edgecolor="#fdf6f8", linewidth=1.6),
            )
            _estilizar_pizza_ballet(fig, ax, wedges, autotexts, legs)
            st.pyplot(fig, use_container_width=True)
            plt.close(fig)
        else:
            st.info("Sem valores positivos para montar o gráfico.")
        st.markdown("</div>", unsafe_allow_html=True)

    with g2:
        st.markdown('<div class="ballet-card"><strong>Entradas por categoria</strong>', unsafe_allow_html=True)
        cat_ent = df_ent.groupby("categoria")["_val"].sum().loc[lambda s: s > 0].sort_values(ascending=False)
        if not cat_ent.empty:
            fig, ax = plt.subplots(figsize=(5.4, 3.3))
            wedges, _, autotexts = ax.pie(
                cat_ent.values,
                autopct="%1.1f%%",
                pctdistance=0.65,
                startangle=90,
                colors=PALETA_PIZZA[: len(cat_ent)],
                wedgeprops=dict(edgecolor="#fdf6f8", linewidth=1.3),
            )
            legs = [f"{k} ({formatar_moeda(float(v))})" for k, v in cat_ent.items()]
            _estilizar_pizza_ballet(fig, ax, wedges, autotexts, legs)
            st.pyplot(fig, use_container_width=True)
            plt.close(fig)
        else:
            st.info("Sem valores positivos para montar o gráfico.")
        st.markdown("</div>", unsafe_allow_html=True)

    with g3:
        st.markdown('<div class="ballet-card"><strong>Saídas por categoria</strong>', unsafe_allow_html=True)
        cat_sai = df_sai.groupby("categoria")["_val"].sum().loc[lambda s: s > 0].sort_values(ascending=False)
        if not cat_sai.empty:
            fig, ax = plt.subplots(figsize=(5.4, 3.3))
            wedges, _, autotexts = ax.pie(
                cat_sai.values,
                autopct="%1.1f%%",
                pctdistance=0.65,
                startangle=90,
                colors=PALETA_PIZZA[: len(cat_sai)],
                wedgeprops=dict(edgecolor="#fdf6f8", linewidth=1.3),
            )
            legs = [f"{k} ({formatar_moeda(float(v))})" for k, v in cat_sai.items()]
            _estilizar_pizza_ballet(fig, ax, wedges, autotexts, legs)
            st.pyplot(fig, use_container_width=True)
            plt.close(fig)
        else:
            st.info("Sem valores positivos para montar o gráfico.")
        st.markdown("</div>", unsafe_allow_html=True)

    if not df_alunas.empty and "nome" in df_alunas.columns:
        todas_alunas = sorted({n for n in limpar_serie_texto_vazio(df_alunas["nome"]).tolist() if n})
        if todas_alunas:
            st.markdown('<div class="ballet-card">', unsafe_allow_html=True)
            c_hdr, c_inp = st.columns([2.2, 1.3], vertical_alignment="center")
            with c_hdr:
                st.markdown("<strong>Acesso rápido por aluna (abre em nova página)</strong>", unsafe_allow_html=True)
            with c_inp:
                busca_rapida = st.text_input(
                    "Buscar aluna",
                    value="",
                    placeholder="Pesquisar nome...",
                    label_visibility="collapsed",
                    key="res_busca_aluna_rapida",
                )

            termo_norm = _remover_acentos_lower(busca_rapida)
            if termo_norm:
                filtradas = [n for n in todas_alunas if termo_norm in _remover_acentos_lower(n)]
                exatas = [n for n in filtradas if _remover_acentos_lower(n) == termo_norm]
                alvo_direto = exatas[0] if exatas else (filtradas[0] if len(filtradas) == 1 else None)

                if alvo_direto:
                    url_alvo = html.escape(construir_url_nova_pagina("Lançamentos", aluna=alvo_direto), quote=True)
                    nome_alvo_esc = html.escape(alvo_direto)
                    st.markdown(
                        f'<div style="margin:6px 0 8px 0;">'
                        f'<a class="ballet-name-link" style="background:#9d3b63;color:#ffffff !important;border-color:#9d3b63;" '
                        f'href="{url_alvo}" target="_blank" rel="noopener noreferrer">'
                        f'Abrir página de {nome_alvo_esc} ↗</a></div>',
                        unsafe_allow_html=True,
                    )

                if filtradas:
                    chips = "".join(
                        renderizar_link_nome_nova_pagina(n, pagina="Lançamentos", aluna=n)
                        for n in filtradas[:30]
                    )
                    extra_txt = f" <span style='color:#6f5360;font-size:0.8rem;'>(+{len(filtradas) - 30} encontradas)</span>" if len(filtradas) > 30 else ""
                    st.markdown(f'<div style="margin-top:4px;">{chips}{extra_txt}</div>', unsafe_allow_html=True)
                else:
                    st.caption("Nenhuma aluna encontrada com esse nome.")
            else:
                chips = "".join(
                    renderizar_link_nome_nova_pagina(n, pagina="Lançamentos", aluna=n)
                    for n in todas_alunas[:18]
                )
                st.markdown(f'<div style="margin-top:6px;">{chips}</div>', unsafe_allow_html=True)
            st.markdown("</div>", unsafe_allow_html=True)


def renderizar_pagina_lancamentos(
    sb: Client,
    df_lancamentos: pd.DataFrame,
    df_alunas: pd.DataFrame,
    df_categorias: pd.DataFrame,
    usuario_atual: str,
    eh_admin: bool,
) -> None:
    st.subheader("Lançamentos")

    lista_alunas = (
        sorted({n for n in limpar_serie_texto_vazio(df_alunas["nome"]).tolist() if n})
        if (not df_alunas.empty and "nome" in df_alunas.columns)
        else []
    )

    modo_key = "lanc_modo_aba"
    if modo_key not in st.session_state:
        st.session_state[modo_key] = "novo"

    b1, b2, b3 = st.columns(3)
    if b1.button("+ Novo lançamento", type="primary" if st.session_state[modo_key] == "novo" else "secondary", use_container_width=True, key="btn_modo_novo_lanc"):
        st.session_state[modo_key] = "novo"
    if b2.button("Editar / Excluir por ID", type="primary" if st.session_state[modo_key] == "editar" else "secondary", use_container_width=True, key="btn_modo_editar_lanc"):
        st.session_state[modo_key] = "editar"
    if b3.button("Histórico de modificações", type="primary" if st.session_state[modo_key] == "historico" else "secondary", use_container_width=True, key="btn_modo_hist_lanc"):
        st.session_state[modo_key] = "historico"

    modo_atual = st.session_state[modo_key]

    if modo_atual == "novo":
        st.markdown("### Novo lançamento")
        if "lanc_tipo_btn" not in st.session_state:
            st.session_state["lanc_tipo_btn"] = "ENTRADA"

        st.caption("Tipo")
        t1, t2 = st.columns(2)
        if t1.button("✓ ENTRADA" if st.session_state["lanc_tipo_btn"] == "ENTRADA" else "ENTRADA", type="primary" if st.session_state["lanc_tipo_btn"] == "ENTRADA" else "secondary", use_container_width=True, key="btn_tipo_entrada"):
            st.session_state["lanc_tipo_btn"] = "ENTRADA"
            st.rerun()
        if t2.button("✓ SAÍDA" if st.session_state["lanc_tipo_btn"] == "SAIDA" else "SAÍDA", type="primary" if st.session_state["lanc_tipo_btn"] == "SAIDA" else "secondary", use_container_width=True, key="btn_tipo_saida"):
            st.session_state["lanc_tipo_btn"] = "SAIDA"
            st.rerun()

        tipo_l = st.session_state["lanc_tipo_btn"]
        st.success(f"Selecionado: {'ENTRADA' if tipo_l == 'ENTRADA' else 'SAÍDA'}")

        lista_cats_filtradas = _filtrar_categorias_por_tipo(df_categorias, tipo_l)

        aluna_sel = st.selectbox("Nome / Aluna", options=[""] + lista_alunas + ["Outro"], index=0, key="lanc_aluna_sel")
        if aluna_sel and aluna_sel != "Outro":
            st.markdown(renderizar_link_nome_nova_pagina(aluna_sel, pagina="Inserir aluna", aluna=aluna_sel), unsafe_allow_html=True)

        cat_sel = st.selectbox(f"Categoria ({'ENTRADA' if tipo_l == 'ENTRADA' else 'SAÍDA'})", options=[""] + lista_cats_filtradas, index=0, key=f"lanc_cat_sel_{tipo_l}")
        if cat_sel:
            st.markdown(renderizar_link_nome_nova_pagina(cat_sel, pagina="Inserir categoria", categoria=cat_sel), unsafe_allow_html=True)

        o1, o2 = st.columns(2)
        origem_l = o1.selectbox("Origem", ["MANUAL", "SISBANK", "ASAAS", "OUTRA"], index=0, key="lanc_origem_sel")
        forma_l = o2.selectbox("Forma de pagamento", FORMAS_PAGAMENTO, index=0, key="lanc_forma_sel")
        desc_l = st.text_input("Descrição", placeholder="", key="lanc_desc_input")
        valor_l = input_moeda_br("Valor (R$)", key="lanc_valor_moeda_v2", valor_inicial=0.0)
        dt_l = st.date_input("Data", value=date.today(), format="DD/MM/YYYY", key="lanc_data_input")
        guardar = st.button("Guardar lançamento", type="primary", key="btn_guardar_lancamento")

        if guardar:
            if valor_l <= 0:
                st.warning("Informe um valor maior que R$ 0,00.")
                return
            desc_limpa = texto_limpo_ou_vazio(desc_l)
            aluna_limpa = texto_limpo_ou_vazio(aluna_sel) or None
            payload = {
                "data": dt_l.strftime("%Y-%m-%d"),
                "tipo": tipo_l,
                "origem": origem_l,
                "forma_pagamento": forma_l,
                "aluna": aluna_limpa,
                "categoria": texto_limpo_ou_vazio(cat_sel) or None,
                "descricao": desc_limpa or None,
                "valor": float(valor_l),
                "conferencia": "LANÇADO",
            }
            resp = sb.table("lancamentos").insert(payload).execute()
            novo_id = int(resp.data[0]["id"]) if resp.data else None
            registrar_auditoria(sb, novo_id, f"{tipo_l} {formatar_moeda(valor_l)} — {aluna_sel or cat_sel or 'Sem ref.'}", "CRIAR", usuario_atual, f"{origem_l}/{forma_l} | {desc_limpa or '-'}")
            st.session_state["lanc_valor_moeda_v2"] = formatar_moeda(0.0)
            st.session_state["lanc_desc_input"] = ""
            st.success("Lançamento guardado.")
            st.rerun()

    elif modo_atual == "editar":
        st.markdown("### Editar / Excluir por ID")
        if df_lancamentos.empty or "id" not in df_lancamentos.columns:
            st.info("Sem lançamentos para editar.")
            return

        df_base = df_lancamentos.copy()
        df_base["_dt"] = parse_datas_seguro(df_base.get("data", pd.Series("", index=df_base.index)))

        meses_disp = sorted({d.strftime("%m/%Y") for d in df_base["_dt"].dropna()}, key=lambda x: (int(x.split("/")[1]), int(x.split("/")[0])), reverse=True)
        datas_disp = sorted({d.strftime("%d/%m/%Y") for d in df_base["_dt"].dropna()}, key=lambda x: tuple(reversed(x.split("/"))), reverse=True)
        cats_disp = ["Todas"] + sorted({c for c in limpar_serie_texto_vazio(df_base.get("categoria", pd.Series("", index=df_base.index))).tolist() if c})

        f1, f2, f3, f4 = st.columns([1.0, 1.1, 1.0, 1.2])
        modo_filtro = f1.selectbox("Período", ["Todos", "Mês", "Data"], key="edit_filtro_modo")
        df_view = df_base.copy()
        if modo_filtro == "Mês":
            mes_f = f2.selectbox("Mês", meses_disp or [""], key="edit_filtro_mes")
            if mes_f:
                df_view = df_view[df_view["_dt"].dt.strftime("%m/%Y") == mes_f].copy()
        elif modo_filtro == "Data":
            data_f = f2.selectbox("Data", datas_disp or [""], key="edit_filtro_data")
            if data_f:
                df_view = df_view[df_view["_dt"].dt.strftime("%d/%m/%Y") == data_f].copy()
        else:
            f2.caption("Todos os períodos")

        tipo_f = f3.selectbox("Tipo", ["Todos", "ENTRADA", "SAIDA"], key="edit_filtro_tipo")
        cat_f = f4.selectbox("Categoria", cats_disp, key="edit_filtro_cat")

        fb1, fb2 = st.columns([3.0, 1.0])
        busca_default = str(st.session_state.get("edit_busca_prefill") or "")
        busca_txt = fb1.text_input("Buscar por descrição, aluna ou forma", value=busca_default, key="edit_busca_txt")
        if fb2.button("Limpar filtros", use_container_width=True, key="btn_limpar_filtros_lanc"):
            for k in ("edit_filtro_modo", "edit_filtro_tipo", "edit_filtro_cat", "edit_busca_txt", "edit_busca_prefill"):
                st.session_state.pop(k, None)
            st.rerun()

        if tipo_f != "Todos" and "tipo" in df_view.columns:
            df_view = df_view[limpar_serie_texto_vazio(df_view["tipo"]).str.upper() == tipo_f].copy()
        if cat_f != "Todas" and "categoria" in df_view.columns:
            df_view = df_view[limpar_serie_texto_vazio(df_view["categoria"]) == cat_f].copy()
        if texto_limpo_ou_vazio(busca_txt):
            termo = busca_txt.strip().lower()
            cols_busca = [c for c in ("descricao", "aluna", "aluna_nome_outros", "forma_pagamento", "categoria") if c in df_view.columns]
            if cols_busca:
                mask = pd.Series(False, index=df_view.index)
                for c in cols_busca:
                    mask = mask | limpar_serie_texto_vazio(df_view[c]).str.lower().str.contains(termo, na=False)
                df_view = df_view[mask].copy()

        ids = df_view["id"].dropna().astype(int).tolist()
        id_alvo_qp = st.session_state.get("sel_id_lanc_edit")
        if isinstance(id_alvo_qp, int) and id_alvo_qp in df_base["id"].dropna().astype(int).tolist() and id_alvo_qp not in ids:
            df_view = pd.concat([df_base[df_base["id"] == id_alvo_qp], df_view], ignore_index=True).drop_duplicates(subset=["id"])
            ids = df_view["id"].dropna().astype(int).tolist()
        if isinstance(id_alvo_qp, int) and id_alvo_qp in ids:
            st.session_state["sel_id_lanc_edit"] = id_alvo_qp

        id_sel = st.selectbox("ID do lançamento", ids if ids else [], key="sel_id_lanc_edit")

        renderizar_tabela_lancamentos(df_view.drop(columns=["_dt"], errors="ignore"))

        if not ids or id_sel is None:
            st.info("Nenhum lançamento encontrado para o filtro selecionado.")
            return

        row_sel = df_view[df_view["id"] == id_sel].iloc[0]
        desc_atual = texto_limpo_ou_vazio(row_sel.get("descricao"))
        erro_atual = texto_limpo_ou_vazio(row_sel.get("descricao_erro"))
        valor_atual = float(pd.to_numeric(row_sel.get("valor"), errors="coerce") or 0.0)
        tipo_atual = texto_limpo_ou_vazio(row_sel.get("tipo")).upper()
        tipo_atual = tipo_atual if tipo_atual in ("ENTRADA", "SAIDA") else "ENTRADA"
        dt_atual = parse_datas_seguro(pd.Series([row_sel.get("data")])).iloc[0]
        dt_val = dt_atual.date() if pd.notna(dt_atual) else date.today()
        forma_atual = texto_limpo_ou_vazio(row_sel.get("forma_pagamento")).upper() or "PIX"
        aluna_atual = texto_limpo_ou_vazio(row_sel.get("aluna")) or texto_limpo_ou_vazio(row_sel.get("aluna_nome_outros"))
        cat_atual = texto_limpo_ou_vazio(row_sel.get("categoria"))

        e1, e2, e3 = st.columns(3)
        dt_e = e1.date_input("Data", value=dt_val, format="DD/MM/YYYY", key=f"edit_lanc_dt_{id_sel}")
        tipo_e = e2.selectbox("Tipo", ["ENTRADA", "SAIDA"], index=0 if tipo_atual == "ENTRADA" else 1, key=f"edit_lanc_tipo_{id_sel}")
        forma_opts = FORMAS_PAGAMENTO if forma_atual in FORMAS_PAGAMENTO else FORMAS_PAGAMENTO + [forma_atual]
        forma_e = e3.selectbox("Forma de pagamento", forma_opts, index=forma_opts.index(forma_atual), key=f"edit_lanc_forma_{id_sel}")

        e4, e5 = st.columns(2)
        aluna_opts = [""] + lista_alunas + (["Outro"] if "Outro" not in lista_alunas else [])
        if aluna_atual and aluna_atual not in aluna_opts:
            aluna_opts.append(aluna_atual)
        aluna_e = e4.selectbox("Nome / Aluna", aluna_opts, index=aluna_opts.index(aluna_atual) if aluna_atual in aluna_opts else 0, key=f"edit_lanc_aluna_{id_sel}")

        cats_tipo_e = _filtrar_categorias_por_tipo(df_categorias, tipo_e)
        cat_opts = [""] + cats_tipo_e + ([cat_atual] if cat_atual and cat_atual not in cats_tipo_e else [])
        cat_e = e5.selectbox("Categoria", cat_opts, index=cat_opts.index(cat_atual) if cat_atual in cat_opts else 0, key=f"edit_lanc_cat_{id_sel}")

        c1, c2, c3 = st.columns(3)
        with c1:
            valor_e = input_moeda_br("Valor (R$)", key=f"edit_lanc_valor_v2_{id_sel}", valor_inicial=valor_atual)
        conf_atual = texto_limpo_ou_vazio(row_sel.get("conferencia")).upper() or "LANÇADO"
        conf_e = c2.selectbox("Conferência", OPCOES_CONFERENCIA, index=OPCOES_CONFERENCIA.index(conf_atual) if conf_atual in OPCOES_CONFERENCIA else 0, key=f"edit_lanc_conf_{id_sel}")
        desc_e = c3.text_input("Descrição", value=desc_atual, placeholder="", key=f"edit_lanc_desc_{id_sel}")
        erro_e = st.text_input("Descrição do erro (se ERRO)", value=erro_atual, placeholder="", key=f"edit_lanc_erro_{id_sel}") if eh_admin else erro_atual
        b_upd, b_del = st.columns(2)
        guardar_ed = b_upd.button("Atualizar", type="primary", key=f"btn_upd_lanc_{id_sel}")
        excluir_ed = b_del.button("Excluir", key=f"btn_del_lanc_{id_sel}") if eh_admin else False

        if guardar_ed:
            desc_save = texto_limpo_ou_vazio(desc_e)
            upd = {
                "data": dt_e.strftime("%Y-%m-%d"),
                "tipo": tipo_e,
                "forma_pagamento": forma_e,
                "aluna": texto_limpo_ou_vazio(aluna_e) or None,
                "categoria": texto_limpo_ou_vazio(cat_e) or None,
                "valor": float(valor_e),
                "conferencia": conf_e,
                "descricao": desc_save or None,
            }
            if eh_admin:
                upd["descricao_erro"] = texto_limpo_ou_vazio(erro_e) or None
            st.session_state["confirm_acao_pendente"] = {
                "tabela": "lancamentos",
                "id": int(id_sel),
                "operacao": "ATUALIZAR",
                "rotulo": f"Lançamento #{id_sel}",
                "payload": upd,
                "resumo": f"data={dt_e}, tipo={tipo_e}, conf={conf_e}, valor={valor_e}",
                "detalhes": [
                    f"Data: {dt_e.strftime('%d/%m/%Y')} | Tipo: {tipo_e}",
                    f"Valor: {formatar_moeda(valor_e)} | Forma: {forma_e}",
                    f"Categoria: {texto_limpo_ou_vazio(cat_e) or '(vazio)'} | Aluna: {texto_limpo_ou_vazio(aluna_e) or '(vazio)'}",
                    f"Conferência: {conf_e}",
                    f"Descrição: {desc_save or '(vazio)'}",
                ],
            }
            st.rerun()
        if excluir_ed:
            st.session_state["confirm_acao_pendente"] = {
                "tabela": "lancamentos",
                "id": int(id_sel),
                "operacao": "EXCLUIR",
                "rotulo": f"Lançamento #{id_sel}",
                "detalhes": [f"Categoria: {texto_limpo_ou_vazio(row_sel.get('categoria')) or '-'}", f"Valor atual: {formatar_moeda(valor_atual)}"],
            }
            st.rerun()

    else:
        st.markdown("### Histórico de modificações")
        df_aud = carregar_tabela(sb, "lancamentos_auditoria", opcional=True)
        if df_aud.empty:
            st.info("Sem registos de auditoria.")
        else:
            st.dataframe(formatar_df_br(df_aud.tail(200)), use_container_width=True, hide_index=True)


def renderizar_pagina_alunas(
    sb: Client,
    df_alunas: pd.DataFrame,
    df_lancamentos: pd.DataFrame,
    usuario_atual: str,
    eh_admin: bool,
) -> None:
    st.subheader("Alunas")
    modo_key = "alunas_modo_aba"
    if modo_key not in st.session_state:
        st.session_state[modo_key] = "novo"

    b1, b2 = st.columns(2)
    if b1.button("+ Nova aluna", type="primary" if st.session_state[modo_key] == "novo" else "secondary", use_container_width=True, key="btn_modo_nova_aluna"):
        st.session_state[modo_key] = "novo"
    if b2.button("Editar / Excluir por ID", type="primary" if st.session_state[modo_key] == "editar" else "secondary", use_container_width=True, key="btn_modo_editar_aluna"):
        st.session_state[modo_key] = "editar"

    if st.session_state[modo_key] == "novo":
        st.markdown("### Nova aluna")
        with st.form("form_inserir_aluna"):
            c1, c2 = st.columns(2)
            nome_a = c1.text_input("Nome da aluna", placeholder="")
            resp_a = c2.text_input("Responsável financeiro", placeholder="")
            c3, c4, c5 = st.columns(3)
            cpf_a = c3.text_input("CPF/CNPJ do responsável", placeholder="000.000.000-00")
            email_a = c4.text_input("E-mail do responsável", placeholder="pais@exemplo.com")
            fone_a = c5.text_input("WhatsApp / Telefone", placeholder="(27) 99999-9999")
            c6, c7, c8 = st.columns([1.2, 1.0, 1.0])
            mens_a = c6.number_input("Mensalidade (R$)", min_value=0.0, step=10.0, value=0.0)
            dia_a = c7.number_input("Dia vencimento", min_value=1, max_value=28, value=10)
            ativo_a = c8.checkbox("Boleto automático ativo", value=False)
            ok_a = st.form_submit_button("Adicionar aluna", type="primary")
        if ok_a:
            nome_limpo = texto_limpo_ou_vazio(nome_a)
            if not nome_limpo:
                st.warning("Informe o nome da aluna.")
                return
            payload = {
                "nome": nome_limpo,
                "responsavel": texto_limpo_ou_vazio(resp_a) or None,
                "responsavel_cpf": apenas_digitos(cpf_a) or None,
                "responsavel_email": texto_limpo_ou_vazio(email_a).lower() or None,
                "responsavel_telefone": apenas_digitos(fone_a) or None,
                "valor_mensalidade": float(mens_a),
                "dia_vencimento": int(dia_a),
                "boleto_ativo": bool(ativo_a),
            }
            sb.table("alunas").insert(payload).execute()
            registrar_auditoria(sb, None, nome_limpo, "CRIAR_ALUNA", usuario_atual, f"Mensalidade R$ {mens_a:.2f}, dia {int(dia_a)}")
            st.success("Aluna adicionada.")
            st.rerun()
        renderizar_tabela_com_id_link(df_alunas, pagina_destino="Inserir aluna", ocultar_colunas={"ativa", "asaas_customer_id"}, col_nome_filtro="nome")
    else:
        st.markdown("### Editar / Excluir por ID")
        if df_alunas.empty or "id" not in df_alunas.columns:
            st.info("Sem alunas cadastradas.")
            return
        f1, f2 = st.columns([1.6, 1.2])
        busca = f1.text_input("Pesquisar aluna", value="", placeholder="Digite o nome...", key="aluna_busca_edit")
        df_view = df_alunas.copy()
        if texto_limpo_ou_vazio(busca):
            df_view = df_view[limpar_serie_texto_vazio(df_view["nome"]).str.contains(busca.strip(), case=False, na=False)].copy()
        ids = df_view["id"].dropna().astype(int).tolist()
        id_alvo_qp = st.session_state.get("sel_id_aluna_edit")
        if isinstance(id_alvo_qp, int) and id_alvo_qp in df_alunas["id"].dropna().astype(int).tolist() and id_alvo_qp not in ids:
            df_view = pd.concat([df_alunas[df_alunas["id"] == id_alvo_qp], df_view], ignore_index=True).drop_duplicates(subset=["id"])
            ids = df_view["id"].dropna().astype(int).tolist()
        id_sel = f2.selectbox("ID da aluna", ids if ids else [], key="sel_id_aluna_edit")
        renderizar_tabela_com_id_link(df_view, pagina_destino="Inserir aluna", ocultar_colunas={"ativa", "asaas_customer_id"}, col_nome_filtro="nome")
        if not ids or id_sel is None:
            st.info("Nenhuma aluna encontrada.")
            return
        row_sel = df_view[df_view["id"] == id_sel].iloc[0]
        nome_atual = texto_limpo_ou_vazio(row_sel.get("nome"))
        resp_atual = texto_limpo_ou_vazio(row_sel.get("responsavel"))
        cpf_atual = texto_limpo_ou_vazio(row_sel.get("responsavel_cpf"))
        email_atual = texto_limpo_ou_vazio(row_sel.get("responsavel_email"))
        fone_atual = texto_limpo_ou_vazio(row_sel.get("responsavel_telefone"))
        mens_atual = float(pd.to_numeric(row_sel.get("valor_mensalidade"), errors="coerce") or 0.0)
        dia_raw = pd.to_numeric(row_sel.get("dia_vencimento"), errors="coerce")
        dia_atual = int(dia_raw) if pd.notna(dia_raw) and 1 <= int(dia_raw) <= 28 else 10
        ativo_atual = bool(row_sel.get("boleto_ativo") or False)

        with st.form(f"form_editar_aluna_{id_sel}"):
            c1, c2 = st.columns(2)
            nome_e = c1.text_input("Nome da aluna", value=nome_atual)
            resp_e = c2.text_input("Responsável financeiro", value=resp_atual)
            c3, c4, c5 = st.columns(3)
            cpf_e = c3.text_input("CPF/CNPJ do responsável", value=cpf_atual)
            email_e = c4.text_input("E-mail do responsável", value=email_atual)
            fone_e = c5.text_input("WhatsApp / Telefone", value=fone_atual)
            c6, c7, c8 = st.columns([1.2, 1.0, 1.0])
            mens_e = c6.number_input("Mensalidade (R$)", min_value=0.0, step=10.0, value=mens_atual)
            dia_e = c7.number_input("Dia vencimento", min_value=1, max_value=28, value=dia_atual)
            ativo_e = c8.checkbox("Boleto automático ativo", value=ativo_atual)
            b_upd, b_del = st.columns(2)
            guardar_ed = b_upd.form_submit_button("Atualizar", type="primary")
            excluir_ed = b_del.form_submit_button("Excluir") if eh_admin else False

        if guardar_ed:
            nome_save = texto_limpo_ou_vazio(nome_e)
            if not nome_save:
                st.warning("O nome não pode ficar vazio.")
                return
            upd = {
                "nome": nome_save,
                "responsavel": texto_limpo_ou_vazio(resp_e) or None,
                "responsavel_cpf": apenas_digitos(cpf_e) or None,
                "responsavel_email": texto_limpo_ou_vazio(email_e).lower() or None,
                "responsavel_telefone": apenas_digitos(fone_e) or None,
                "valor_mensalidade": float(mens_e),
                "dia_vencimento": int(dia_e),
                "boleto_ativo": bool(ativo_e),
            }
            st.session_state["confirm_acao_pendente"] = {
                "tabela": "alunas",
                "id": int(id_sel),
                "operacao": "ATUALIZAR",
                "rotulo": f"Aluna #{id_sel} — {nome_save}",
                "payload": upd,
                "resumo": f"nome={nome_save}, mens={mens_e}, dia={int(dia_e)}, ativo={bool(ativo_e)}",
                "detalhes": [
                    f"Nome: {nome_save} | Responsável: {upd['responsavel'] or '(vazio)'}",
                    f"E-mail: {upd['responsavel_email'] or '(vazio)'} | CPF: {upd['responsavel_cpf'] or '(vazio)'}",
                    f"Mensalidade: {formatar_moeda(mens_e)} | Dia: {int(dia_e)} | Boleto ativo: {'Sim' if ativo_e else 'Não'}",
                ],
            }
            st.rerun()
        if excluir_ed:
            qtd_vinculos = 0
            if not df_lancamentos.empty and nome_atual:
                for col_a in ("aluna", "aluna_nome_outros"):
                    if col_a in df_lancamentos.columns:
                        qtd_vinculos += int((limpar_serie_texto_vazio(df_lancamentos[col_a]).str.lower() == nome_atual.lower()).sum())
            st.session_state["confirm_acao_pendente"] = {
                "tabela": "alunas",
                "id": int(id_sel),
                "operacao": "EXCLUIR",
                "rotulo": f"Aluna #{id_sel} — {nome_atual}",
                "aviso_vinculo": f"Atenção: existem {qtd_vinculos} lançamento(s) referenciando '{nome_atual}'." if qtd_vinculos else None,
                "detalhes": [f"Nome atual: {nome_atual}"],
            }
            st.rerun()


def renderizar_pagina_cobrancas(sb: Client, df_alunas: pd.DataFrame, usuario_atual: str) -> None:
    st.subheader("Cobranças e Boletos (Asaas)")
    _, base_url, ok_api = get_asaas_config()
    if not ok_api:
        st.warning("Configure `ASAAS_API_KEY` nos Secrets do Streamlit para emitir ou sincronizar cobranças.")
    else:
        st.caption(f"Gateway ativo: Asaas (`{base_url}`)")

    df_cob = carregar_tabela(sb, "cobrancas", opcional=True)

    with st.expander("+ Emitir cobrança avulsa / teste", expanded=df_cob.empty):
        if df_alunas.empty:
            st.info("Cadastre alunas primeiro.")
        else:
            mapa_alunas = {
                f"#{inteiro_seguro(r.get('id'), 0)} — {texto_limpo_ou_vazio(r.get('nome'))}": r.to_dict()
                for _, r in df_alunas.iterrows()
                if pd.notna(r.get("id"))
            }
            c1, c2, c3, c4 = st.columns([2.0, 1.0, 1.0, 1.0])
            chave_aluna = c1.selectbox("Aluna", list(mapa_alunas.keys()), key="cob_aluna_sel")
            aluna_row = mapa_alunas[chave_aluna]
            valor_num = pd.to_numeric(aluna_row.get("valor_mensalidade"), errors="coerce")
            valor_padrao = float(valor_num) if pd.notna(valor_num) and np.isfinite(float(valor_num)) else 0.0
            dia_padrao = inteiro_seguro(aluna_row.get("dia_vencimento"), 10)
            hoje = date.today()
            venc_padrao = min(max(dia_padrao, 1), 28)
            venc_sug = date(hoje.year, hoje.month, venc_padrao)
            if venc_sug <= hoje:
                venc_sug = hoje + timedelta(days=10)

            valor_cob = c2.number_input("Valor (R$)", min_value=0.0, step=10.0, value=valor_padrao, key="cob_valor_num")
            venc_cob = c3.date_input("Vencimento", value=venc_sug, format="DD/MM/YYYY", key="cob_venc_dt")
            tipo_cob = c4.selectbox("Tipo", ["BOLETO", "PIX"], key="cob_tipo_sel")
            comp_cob = venc_cob.strftime("%Y-%m")
            if st.button("Emitir cobrança agora", type="primary", disabled=not ok_api, key="btn_emitir_cob"):
                if valor_cob <= 0:
                    st.warning("Informe um valor maior que R$ 0,00.")
                else:
                    ok_e, msg_e = emitir_cobranca_asaas(sb, aluna_row, valor_cob, venc_cob, comp_cob, billing_type=tipo_cob)
                    if ok_e:
                        st.success(msg_e)
                        st.rerun()
                    else:
                        st.error(msg_e)

    if df_cob.empty:
        st.info("Nenhuma cobrança registada na tabela `cobrancas`.")
        return

    df_cob_copy = df_cob.copy()
    df_cob_copy["_val"] = pd.to_numeric(df_cob_copy.get("valor"), errors="coerce").fillna(0.0)
    df_cob_copy["_st"] = limpar_serie_texto_vazio(df_cob_copy.get("status", pd.Series("", index=df_cob_copy.index))).str.upper()

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Pendentes", int((df_cob_copy["_st"] == "PENDENTE").sum()), formatar_moeda(float(df_cob_copy.loc[df_cob_copy["_st"] == "PENDENTE", "_val"].sum())))
    m2.metric("Pagos", int((df_cob_copy["_st"] == "PAGO").sum()), formatar_moeda(float(df_cob_copy.loc[df_cob_copy["_st"] == "PAGO", "_val"].sum())))
    m3.metric("Vencidos", int((df_cob_copy["_st"] == "VENCIDO").sum()), formatar_moeda(float(df_cob_copy.loc[df_cob_copy["_st"] == "VENCIDO", "_val"].sum())))
    m4.metric("Cancelados", int((df_cob_copy["_st"] == "CANCELADO").sum()), formatar_moeda(float(df_cob_copy.loc[df_cob_copy["_st"] == "CANCELADO", "_val"].sum())))

    st_filtro = st.selectbox("Filtrar status", ["Todos"] + STATUS_COBRANCA, key="cob_filtro_status")
    df_view = df_cob_copy.copy()
    if st_filtro != "Todos":
        df_view = df_view[df_view["_st"] == st_filtro].copy()

    st.caption(f"Total filtrado ({st_filtro}): **{len(df_view)}** cobrança(s) — **{formatar_moeda(float(df_view['_val'].sum()))}**")
    df_view_tabela = df_view.drop(columns=["_val", "_st"])

    renderizar_tabela_com_id_link(
        df_view_tabela,
        pagina_destino="Cobranças",
        ocultar_colunas=COLUNAS_OCULTAS_TELA,
        col_nome_filtro="aluna_nome",
    )

    if "id" in df_view_tabela.columns and not df_view_tabela.empty:
        ids = df_view_tabela["id"].dropna().astype(int).tolist()
        c_id, c_sync, c_canc, c_pdf = st.columns([1.3, 1.0, 1.0, 1.1])
        id_sel = c_id.selectbox("Selecionar cobrança (ID)", ids, key="cob_sel_id")
        cob_row = df_view_tabela[df_view_tabela["id"] == id_sel].iloc[0].to_dict()
        status_row = texto_limpo_ou_vazio(cob_row.get("status")).upper()
        if c_sync.button("Sincronizar / Baixar", type="primary", disabled=not ok_api, use_container_width=True, key="btn_sync_cob"):
            ok_s, msg_s = sincronizar_cobranca_asaas(sb, cob_row, usuario_atual)
            if ok_s:
                st.success(msg_s)
                st.rerun()
            else:
                st.error(msg_s)
        if c_canc.button("Cancelar cobrança", disabled=(status_row == "CANCELADO"), use_container_width=True, key="btn_canc_cob"):
            ok_c, msg_c = cancelar_cobranca_asaas(sb, cob_row, usuario_atual)
            if ok_c:
                st.success(msg_c)
                st.rerun()
            else:
                st.error(msg_c)
        pdf_cob = gerar_pdf_cobranca_com_marca_dagua(cob_row)
        c_pdf.download_button(
            "PDF / Imprimir",
            data=pdf_cob,
            file_name=f"cobranca_{id_sel}_{status_row.lower() or 'recibo'}.pdf",
            mime="application/pdf",
            use_container_width=True,
            key=f"btn_pdf_cob_{id_sel}",
        )


def renderizar_pagina_categorias(
    sb: Client,
    df_categorias: pd.DataFrame,
    df_lancamentos: pd.DataFrame,
    usuario_atual: str,
    eh_admin: bool,
) -> None:
    st.subheader("Categorias")
    modo_key = "cats_modo_aba"
    if modo_key not in st.session_state:
        st.session_state[modo_key] = "novo"

    b1, b2 = st.columns(2)
    if b1.button("+ Nova categoria", type="primary" if st.session_state[modo_key] == "novo" else "secondary", use_container_width=True, key="btn_modo_nova_cat"):
        st.session_state[modo_key] = "novo"
    if b2.button("Editar / Excluir por ID", type="primary" if st.session_state[modo_key] == "editar" else "secondary", use_container_width=True, key="btn_modo_editar_cat"):
        st.session_state[modo_key] = "editar"

    if st.session_state[modo_key] == "novo":
        st.markdown("### Nova categoria")
        with st.form("form_inserir_categoria"):
            nome_c = st.text_input("Nome da categoria", placeholder="")
            tipo_c = st.selectbox("Tipo padrão", ["ENTRADA", "SAIDA", "AMBOS"])
            ok_c = st.form_submit_button("Adicionar categoria", type="primary")
        if ok_c:
            nome_limpo = texto_limpo_ou_vazio(nome_c)
            if not nome_limpo:
                st.warning("Informe o nome da categoria.")
                return
            sb.table("categorias").insert({"nome": nome_limpo, "tipo": tipo_c}).execute()
            registrar_auditoria(sb, None, nome_limpo, "CRIAR_CATEGORIA", usuario_atual, tipo_c)
            st.success("Categoria adicionada.")
            st.rerun()
        renderizar_tabela_com_id_link(df_categorias, pagina_destino="Inserir categoria", col_nome_filtro="nome")
        if not df_categorias.empty and "nome" in df_categorias.columns:
            nomes_c = sorted({n for n in limpar_serie_texto_vazio(df_categorias["nome"]).tolist() if n})
            chips_c = "".join(renderizar_link_nome_nova_pagina(n, pagina="Lançamentos", categoria=n) for n in nomes_c)
            st.markdown(f'<div class="ballet-card"><strong>Abrir lançamentos da categoria em nova página:</strong><br>{chips_c}</div>', unsafe_allow_html=True)
    else:
        st.markdown("### Editar / Excluir por ID")
        if df_categorias.empty or "id" not in df_categorias.columns:
            st.info("Sem categorias cadastradas.")
            return
        f1, f2, f3 = st.columns([1.2, 1.4, 1.2])
        tipo_filtro = f1.selectbox("Filtrar por tipo", ["Todos", "ENTRADA", "SAIDA", "AMBOS"], key="cat_filtro_tipo")
        busca = f2.text_input("Pesquisar categoria", value="", placeholder="Digite o nome...", key="cat_busca_edit")
        df_view = df_categorias.copy()
        if tipo_filtro != "Todos" and "tipo" in df_view.columns:
            df_view = df_view[limpar_serie_texto_vazio(df_view["tipo"]).str.upper() == tipo_filtro].copy()
        if texto_limpo_ou_vazio(busca):
            df_view = df_view[limpar_serie_texto_vazio(df_view["nome"]).str.contains(busca.strip(), case=False, na=False)].copy()
        ids = df_view["id"].dropna().astype(int).tolist()
        id_alvo_qp = st.session_state.get("sel_id_cat_edit")
        if isinstance(id_alvo_qp, int) and id_alvo_qp in df_categorias["id"].dropna().astype(int).tolist() and id_alvo_qp not in ids:
            df_view = pd.concat([df_categorias[df_categorias["id"] == id_alvo_qp], df_view], ignore_index=True).drop_duplicates(subset=["id"])
            ids = df_view["id"].dropna().astype(int).tolist()
        id_sel = f3.selectbox("ID da categoria", ids if ids else [], key="sel_id_cat_edit")
        renderizar_tabela_com_id_link(df_view, pagina_destino="Inserir categoria", col_nome_filtro="nome")
        if not ids or id_sel is None:
            st.info("Nenhuma categoria encontrada.")
            return
        row_sel = df_view[df_view["id"] == id_sel].iloc[0]
        nome_atual = texto_limpo_ou_vazio(row_sel.get("nome"))
        tipo_atual = texto_limpo_ou_vazio(row_sel.get("tipo")).upper() or "AMBOS"
        opcoes_tipo = ["ENTRADA", "SAIDA", "AMBOS"]
        st.markdown(renderizar_link_nome_nova_pagina(nome_atual, pagina="Lançamentos", categoria=nome_atual), unsafe_allow_html=True)

        with st.form(f"form_editar_categoria_{id_sel}"):
            c1, c2 = st.columns([2, 1])
            nome_e = c1.text_input("Nome da categoria", value=nome_atual)
            tipo_e = c2.selectbox("Tipo padrão", opcoes_tipo, index=opcoes_tipo.index(tipo_atual) if tipo_atual in opcoes_tipo else 2)
            b_upd, b_del = st.columns(2)
            guardar_ed = b_upd.form_submit_button("Atualizar", type="primary")
            excluir_ed = b_del.form_submit_button("Excluir") if eh_admin else False

        if guardar_ed:
            nome_save = texto_limpo_ou_vazio(nome_e)
            if not nome_save:
                st.warning("O nome não pode ficar vazio.")
                return
            st.session_state["confirm_acao_pendente"] = {
                "tabela": "categorias",
                "id": int(id_sel),
                "operacao": "ATUALIZAR",
                "rotulo": f"Categoria #{id_sel} — {nome_save}",
                "payload": {"nome": nome_save, "tipo": tipo_e},
                "resumo": f"nome={nome_save}, tipo={tipo_e}",
                "detalhes": [f"Nome: {nome_save}", f"Tipo: {tipo_e}"],
            }
            st.rerun()
        if excluir_ed:
            qtd_vinculos = 0
            if not df_lancamentos.empty and "categoria" in df_lancamentos.columns and nome_atual:
                qtd_vinculos = int((limpar_serie_texto_vazio(df_lancamentos["categoria"]).str.lower() == nome_atual.lower()).sum())
            st.session_state["confirm_acao_pendente"] = {
                "tabela": "categorias",
                "id": int(id_sel),
                "operacao": "EXCLUIR",
                "rotulo": f"Categoria #{id_sel} — {nome_atual}",
                "aviso_vinculo": f"Atenção: existem {qtd_vinculos} lançamento(s) usando '{nome_atual}'." if qtd_vinculos else None,
                "detalhes": [f"Nome atual: {nome_atual}", f"Tipo: {tipo_atual}"],
            }
            st.rerun()


def renderizar_pagina_transferencias_admin(sb: Client, df_lancamentos: pd.DataFrame, usuario_atual: str, eh_admin: bool) -> None:
    if not eh_admin:
        st.error("Acesso restrito ao administrador.")
        return
    st.subheader("Transferências SisBank (lançamento manual — somente admin)")
    col_d, col_t, col_v = st.columns([1.1, 1.1, 1.2])
    with col_d:
        data_transf = st.date_input("Data da transferência", value=date.today(), format="DD/MM/YYYY", key="admin_transf_data")
    with col_t:
        perna_transf = st.radio("Tipo da transferência", ["ENTRADA", "SAIDA"], horizontal=True, key="admin_transf_perna")
    with col_v:
        valor_transf = input_moeda_br("Valor da transferência (R$)", key="admin_transf_valor_manual_v2", valor_inicial=0.0)
    desc_transf = st.text_input("Descrição (opcional)", placeholder="", key="admin_transf_desc")
    if st.button("Lançar transferência", type="primary", key="btn_admin_gerar_transf"):
        ok, msg, _ = inserir_transferencia_manual_admin(sb, data_transf.strftime("%Y-%m-%d"), perna_transf, float(valor_transf), desc_transf, usuario_atual)
        if ok:
            st.session_state["admin_transf_valor_manual_v2"] = formatar_moeda(0.0)
            st.success(msg)
            st.rerun()
        else:
            st.error(msg)
    st.markdown("#### Auditoria recente")
    df_aud = carregar_tabela(sb, "lancamentos_auditoria", opcional=True)
    st.dataframe(formatar_df_br(df_aud.tail(100)), use_container_width=True, hide_index=True)


def renderizar_pagina_aprovacoes_admin(sb: Client, usuario_atual: str, eh_admin: bool) -> None:
    if not eh_admin:
        st.error("Acesso restrito ao administrador.")
        return
    st.subheader("Aprovações de acesso")
    df_sol = carregar_tabela(sb, "solicitacoes_acesso", opcional=True)
    st.dataframe(formatar_df_br(df_sol), use_container_width=True, hide_index=True)
    if not df_sol.empty and "id" in df_sol.columns:
        ids = df_sol["id"].dropna().astype(int).tolist()
        c1, c2, c3 = st.columns([1.2, 1, 1])
        id_sol = c1.selectbox("ID da solicitação", ids, key="sel_id_sol")
        if c2.button("Aprovar", type="primary"):
            sb.table("solicitacoes_acesso").update({"status": "APROVADO", "decidido_em": datetime.now(timezone.utc).isoformat()}).eq("id", int(id_sol)).execute()
            registrar_auditoria(sb, None, f"Solicitação #{id_sol}", "APROVAR", usuario_atual, "Aprovado pelo admin")
            st.rerun()
        if c3.button("Rejeitar"):
            sb.table("solicitacoes_acesso").update({"status": "REJEITADO", "decidido_em": datetime.now(timezone.utc).isoformat()}).eq("id", int(id_sol)).execute()
            registrar_auditoria(sb, None, f"Solicitação #{id_sol}", "REJEITAR", usuario_atual, "Rejeitado pelo admin")
            st.rerun()


def _aplicar_atalhos_query_params(menu_paginas: list[str]) -> str | None:
    try:
        def _qp(chave: str) -> str | None:
            val = st.query_params.get(chave)
            if isinstance(val, list):
                val = val[0] if val else None
            return str(val) if val else None

        pag_qp = _qp("pagina")
        aluna_qp = _qp("aluna")
        cat_qp = _qp("categoria")
        rel_aba_qp = _qp("rel_aba")
        edit_id_qp = _qp("edit_id")
        aba_qp = _qp("aba")
        busca_qp = _qp("busca")
        tipo_qp = _qp("tipo")
    except Exception:
        return None

    if rel_aba_qp in {"entradas", "saidas", "fluxo"}:
        st.session_state["conf_rel_aba_ativa"] = rel_aba_qp

    if pag_qp == "Lançamentos":
        if aba_qp == "editar" or aluna_qp or cat_qp or edit_id_qp:
            st.session_state["lanc_modo_aba"] = "editar"
        if busca_qp:
            st.session_state["edit_busca_prefill"] = busca_qp
        elif aluna_qp:
            st.session_state["edit_busca_prefill"] = aluna_qp
        elif cat_qp:
            st.session_state["edit_busca_prefill"] = cat_qp
        if tipo_qp in {"ENTRADA", "SAIDA"}:
            st.session_state["edit_filtro_tipo"] = tipo_qp
        if edit_id_qp and edit_id_qp.isdigit():
            st.session_state["sel_id_lanc_edit"] = int(edit_id_qp)
    elif pag_qp == "Inserir aluna":
        if aba_qp == "editar" or edit_id_qp:
            st.session_state["alunas_modo_aba"] = "editar"
        if busca_qp:
            st.session_state["aluna_busca_edit"] = busca_qp
        if edit_id_qp and edit_id_qp.isdigit():
            st.session_state["sel_id_aluna_edit"] = int(edit_id_qp)
    elif pag_qp == "Inserir categoria":
        if aba_qp == "editar" or edit_id_qp:
            st.session_state["cats_modo_aba"] = "editar"
        if busca_qp:
            st.session_state["cat_busca_edit"] = busca_qp
        if edit_id_qp and edit_id_qp.isdigit():
            st.session_state["sel_id_cat_edit"] = int(edit_id_qp)

    if pag_qp and pag_qp in menu_paginas:
        return pag_qp
    return None


def main() -> None:
    try:
        restaurar_sessao_se_necessario()
        if not st.session_state.get("sb_auth_session"):
            tela_login()
            return
        sb = get_supabase_authed()
        usuario_atual = str(st.session_state.get("sb_user_email") or "Operador").strip().lower()
        eh_admin = usuario_atual == ADMIN_EMAIL
        if st.session_state.get("precisa_trocar_senha") is True:
            tela_troca_senha_obrigatoria(sb, usuario_atual)
            return

        menu_paginas = ["Resumo", "Lançamentos", "Cobranças", "Inserir aluna", "Inserir categoria", "Conferência"]
        if eh_admin:
            menu_paginas.extend(["Transferências", "Aprovações"])

        pagina_qp = _aplicar_atalhos_query_params(menu_paginas)
        if pagina_qp and "nav_pagina_inicializada" not in st.session_state:
            st.session_state["nav_pagina"] = pagina_qp
            st.session_state["nav_pagina_inicializada"] = True

        with st.sidebar:
            logo_sidebar = obter_logo_escola()
            if logo_sidebar is not None:
                st.image(logo_sidebar, use_container_width=True)
            st.header("Sessão")
            st.write(f"**Operador:** {usuario_atual}")
            if st.button("Sair", use_container_width=True):
                sair_sessao()
            st.divider()
            st.header("Navegação")
            pagina = st.radio("Ir para", menu_paginas, key="nav_pagina")
            if st.button("Atualizar dados", use_container_width=True):
                st.cache_data.clear()
                st.rerun()

        renderizar_cabecalho_marca()
        processar_confirmacao_pendente(sb, usuario_atual)
        df_alunas = carregar_tabela(sb, "alunas")
        df_categorias = carregar_tabela(sb, "categorias")
        df_lancamentos = carregar_tabela(sb, "lancamentos")

        if pagina == "Transferências":
            renderizar_pagina_transferencias_admin(sb, df_lancamentos, usuario_atual, eh_admin)
        elif pagina == "Aprovações":
            renderizar_pagina_aprovacoes_admin(sb, usuario_atual, eh_admin)
        elif pagina == "Resumo":
            renderizar_painel_resumo(df_lancamentos, df_alunas, df_categorias)
        elif pagina == "Lançamentos":
            renderizar_pagina_lancamentos(sb, df_lancamentos, df_alunas, df_categorias, usuario_atual, eh_admin)
        elif pagina == "Cobranças":
            renderizar_pagina_cobrancas(sb, df_alunas, usuario_atual)
        elif pagina == "Inserir aluna":
            renderizar_pagina_alunas(sb, df_alunas, df_lancamentos, usuario_atual, eh_admin)
        elif pagina == "Inserir categoria":
            renderizar_pagina_categorias(sb, df_categorias, df_lancamentos, usuario_atual, eh_admin)
        elif pagina == "Conferência":
            st.subheader("Conferência, Conciliação SisBank e Exportação")
            modo_p, dt_ini_ts, dt_fim_ts, mes_ano_str, ano_ref_int = seletor_periodo_conferencia(df_lancamentos, col_data="data", prefixo_key="conf")
            tol_valor = float(st.number_input("Tolerância de valor (R$)", min_value=0.0, max_value=5.0, value=0.01, step=0.01))
            modo_comp = st.radio("Modo de comparação", ["Sistema vs. Arquivo", "Relatório A × Relatório B (2 uploads)"], horizontal=True, key="conf_modo_comp")
            if modo_comp == "Relatório A × Relatório B (2 uploads)":
                comparar_dois_relatorios_ui(modo_p, dt_ini_ts, dt_fim_ts, mes_ano_str, ano_ref_int, tol_valor=tol_valor)
            else:
                arquivo_ext = st.file_uploader("Relatório PDF ou Extrato / Folha para comparar", type=["pdf", "csv", "xlsx", "xls"], key="upload_extrato_sisbank")
                if arquivo_ext is not None:
                    df_arq = filtrar_df_por_periodo_conf(_resumo_diario_de_arquivo(arquivo_ext), "data_dt", modo_p, dt_ini_ts, dt_fim_ts, mes_ano_str, ano_ref_int)
                    df_sis = df_lancamentos.copy()
                    if not df_sis.empty:
                        df_sis["data_dt"] = parse_datas_seguro(df_sis.get("data", pd.Series("", index=df_sis.index)))
                        df_sis = filtrar_df_por_periodo_conf(df_sis, "data_dt", modo_p, dt_ini_ts, dt_fim_ts, mes_ano_str, ano_ref_int)
                        cat_u = limpar_serie_texto_vazio(df_sis.get("categoria", pd.Series("", index=df_sis.index))).str.upper()
                        df_sis = df_sis[cat_u != CATEGORIA_TRANSF_SISBANK].copy()
                        df_sis["_val"] = pd.to_numeric(df_sis.get("valor"), errors="coerce").fillna(0.0).abs()
                        df_sis["_tipo"] = limpar_serie_texto_vazio(df_sis.get("tipo", pd.Series("", index=df_sis.index))).str.upper()
                        ent_sis = df_sis[df_sis["_tipo"] == "ENTRADA"].groupby("data_dt")["_val"].sum()
                        sai_sis = df_sis[df_sis["_tipo"] == "SAIDA"].groupby("data_dt")["_val"].sum()
                        df_sis_d = pd.DataFrame({"ent_sis": ent_sis, "sai_sis": sai_sis}).fillna(0.0).reset_index()
                    else:
                        df_sis_d = pd.DataFrame(columns=["data_dt", "ent_sis", "sai_sis"])
                    m = pd.merge(df_arq.rename(columns={"ent": "ent_arq", "sai": "sai_arq"}), df_sis_d, on="data_dt", how="outer").fillna(0.0).sort_values("data_dt")
                    if not m.empty:
                        m["dif_ent"] = m["ent_sis"] - m["ent_arq"]
                        m["dif_sai"] = m["sai_sis"] - m["sai_arq"]
                        m["dif_liq"] = (m["ent_sis"] - m["sai_sis"]) - (m["ent_arq"] - m["sai_arq"])
                        m["status"] = np.where((m["dif_ent"].abs() <= tol_valor) & (m["dif_sai"].abs() <= tol_valor), "OK", "DIVERGENTE")
                        m["data"] = pd.to_datetime(m["data_dt"]).dt.strftime("%d/%m/%Y")
                        cols = ["data", "ent_arq", "ent_sis", "dif_ent", "sai_arq", "sai_sis", "dif_sai", "dif_liq", "status"]
                        st.dataframe(formatar_df_br(m[cols]), use_container_width=True, hide_index=True)
            rotulo_conf = mes_ano_str or (str(ano_ref_int) if ano_ref_int else modo_p)
            renderizar_bloco_relatorios_exportacao(df_lancamentos, rotulo_periodo=rotulo_conf, prefixo_key="conf_rel")
    except Exception as exc:
        st.error(f"Erro inesperado na aplicação: {exc}")
        st.exception(exc)


if __name__ == "__main__":
    main()
