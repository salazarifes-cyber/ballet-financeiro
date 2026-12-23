import base64
import hashlib
import hmac
import io
import json
import re
import time
import unicodedata
import urllib.parse
from datetime import date, datetime, timezone
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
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
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
except Exception:
    colors = None
    A4 = landscape = getSampleStyleSheet = None
    Paragraph = SimpleDocTemplate = Spacer = Table = TableStyle = None

ADMIN_EMAIL = "adm.bpsalazar@gmail.com"
TITULO_APP = "🩰 Controle Financeiro — Ballet - Pollydiana Salazar"
SENHA_REGEX = re.compile(r"^(?=.*[^\d\s])[\d\S]+$")
SESSION_TTL_SECONDS = 60 * 60 * 24
VALORES_INVALIDOS_ALUNA = {"", "nan", "NaN", "None", "none", "null", "NULL", "<NA>"}
CATEGORIA_TRANSF_SISBANK = "TRANSFERENCIA_SISBANK"
COLUNAS_OCULTAS_TELA = {
    "responsavel_aluna",
    "aluna_id",
    "categoria_id",
    "aluna_nome_outros",
    "categoria_nome_outros",
}
COLUNAS_ADMIN_LANCAMENTOS = {"descricao_erro", "conferencia"}
OPCOES_CONFERENCIA = ["LANÇADO", "OK", "ERRO"]
PALETA_PIZZA = [
    "#ff7f50",
    "#2e86ab",
    "#f6ae2d",
    "#55a630",
    "#9b5de5",
    "#f15bb5",
    "#00bbf9",
    "#e76f51",
    "#6c757d",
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


def renderizar_cabecalho_marca(subtitulo: str | None = None) -> None:
    logo = obter_logo_escola()
    if logo is not None:
        col_logo, col_titulo = st.columns([0.14, 0.86], vertical_alignment="center")
        with col_logo:
            st.image(logo, use_container_width=True)
        with col_titulo:
            st.title(TITULO_APP)
            if subtitulo:
                st.caption(subtitulo)
    else:
        st.title(TITULO_APP)
        if subtitulo:
            st.caption(subtitulo)


_logo_cfg = obter_logo_escola()
st.set_page_config(
    page_title="Financeiro Ballet - Pollydiana Salazar",
    page_icon=_logo_cfg if _logo_cfg is not None else "🩰",
    layout="wide",
)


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
        sb = get_supabase_anon()
        sb.auth.sign_out()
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
    renderizar_cabecalho_marca()
    st.subheader("Alteração de palavra-passe obrigatória (primeiro acesso)")
    st.warning("Entrou com a palavra-passe inicial. Defina uma nova palavra-passe para liberar o sistema.")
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
            except Exception:
                pass
            st.session_state["precisa_trocar_senha"] = False
            st.success("Palavra-passe atualizada com sucesso!")
            st.rerun()
        except Exception as exc:
            st.error(f"Falha ao atualizar palavra-passe: {exc}")


def montar_mailto_aprovacao(nome: str, email_solicitante: str, motivo: str) -> str:
    assunto = urllib.parse.quote(f"[Financeiro Ballet] Pedido de acesso — {email_solicitante}")
    corpo = urllib.parse.quote(f"Nome: {nome}\nE-mail: {email_solicitante}\nMotivo: {motivo or 'Não informado'}")
    return f"mailto:{ADMIN_EMAIL}?subject={assunto}&body={corpo}"


def tela_login() -> None:
    renderizar_cabecalho_marca()
    tab_login, tab_solicitar = st.tabs(["Entrar", "Solicitar acesso"])
    with tab_login:
        with st.form("form_login_supabase"):
            email = st.text_input("E-mail")
            senha = st.text_input("Palavra-passe", type="password")
            entrar = st.form_submit_button("Entrar", type="primary")
        if entrar:
            ok, msg = fazer_login(email, senha)
            if ok:
                st.rerun()
            else:
                st.error(msg)
    with tab_solicitar:
        with st.form("form_solicitar_acesso"):
            nome = st.text_input("Nome completo")
            email_sol = st.text_input("E-mail para acesso")
            motivo = st.text_area("Função / observação (opcional)")
            enviar = st.form_submit_button("Enviar pedido de aprovação", type="primary")
        if enviar:
            try:
                sb = get_supabase_anon()
                sb.table("solicitacoes_acesso").insert(
                    {
                        "nome": nome.strip(),
                        "email": email_sol.strip().lower(),
                        "motivo": motivo.strip() or None,
                        "status": "PENDENTE",
                        "precisa_trocar_senha": True,
                    }
                ).execute()
                st.success("Pedido registado como PENDENTE.")
                st.link_button(f"Notificar {ADMIN_EMAIL}", montar_mailto_aprovacao(nome.strip(), email_sol.strip().lower(), motivo.strip()))
            except Exception as exc:
                st.error(f"Falha ao registar pedido: {exc}")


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


def normalizar_nome_chave(valor: object) -> str:
    txt = str(valor or "").strip().lower()
    txt = unicodedata.normalize("NFKD", txt)
    txt = "".join(ch for ch in txt if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", txt)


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
        dt.loc[faltando] = pd.to_datetime(s.loc[faltando], format="%d/%m/%Y", errors="coerce")
    faltando2 = dt.isna()
    if faltando2.any():
        dt.loc[faltando2] = pd.to_datetime(serie.loc[faltando2], errors="coerce", dayfirst=True)
    return dt


def normalizar_aluna_serie(serie: pd.Series, fallback: str = "Outro") -> pd.Series:
    limpa = serie.where(serie.notna(), other=fallback).astype(str).str.strip()
    return limpa.where(~limpa.isin(VALORES_INVALIDOS_ALUNA), other=fallback)


def normalizar_texto_aluna(valor: object, fallback: str = "Outro") -> str:
    if valor is None or (isinstance(valor, float) and np.isnan(valor)):
        return fallback
    txt = str(valor).strip()
    return fallback if txt in VALORES_INVALIDOS_ALUNA else txt


def formatar_moeda(valor: float) -> str:
    return f"R$ {float(valor or 0.0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def parse_valor_br(serie: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(serie):
        return pd.to_numeric(serie, errors="coerce").fillna(0.0)
    limpo = (
        serie.fillna("").astype(str).str.replace("R$", "", regex=False).str.replace("\u00a0", "", regex=False).str.strip()
    )
    ambos = limpo.str.contains(",", regex=False) & limpo.str.contains(".", regex=False)
    res = pd.Series(0.0, index=serie.index)
    if ambos.any():
        idx = limpo[ambos].index
        s_a = limpo.loc[idx].str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
        res.loc[idx] = pd.to_numeric(s_a, errors="coerce").fillna(0.0)
    if (~ambos).any():
        idx = limpo[~ambos].index
        s_r = limpo.loc[idx].str.replace(",", ".", regex=False)
        res.loc[idx] = pd.to_numeric(s_r, errors="coerce").fillna(0.0)
    return res


def formatar_df_br(df: pd.DataFrame, ocultar_colunas: set[str] | None = None, formatar_moeda_cols: bool = True) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.copy()
    if "aluna" in out.columns:
        out["aluna"] = normalizar_aluna_serie(out["aluna"], fallback="Outro")
    for col in out.columns:
        col_low = col.lower()
        if "alterado_em" in col_low or "criado_em" in col_low or "decidido_em" in col_low:
            parsed = pd.to_datetime(out[col], errors="coerce")
            if parsed.notna().any():
                out.loc[parsed.notna(), col] = parsed.loc[parsed.notna()].dt.strftime("%d/%m/%Y %H:%M:%S")
        elif "data" in col_low:
            parsed = parse_datas_seguro(out[col])
            if parsed.notna().any():
                out.loc[parsed.notna(), col] = parsed.loc[parsed.notna()].dt.strftime("%d/%m/%Y")
        elif formatar_moeda_cols and (
            col_low == "valor"
            or col_low.startswith(("valor_", "ent_", "sai_", "dif_", "transf_", "saldo_", "total_"))
        ):
            nums = pd.to_numeric(out[col], errors="coerce")
            if nums.notna().any():
                out[col] = out[col].astype(object)
                out.loc[nums.notna(), col] = nums.loc[nums.notna()].map(formatar_moeda)
    if ocultar_colunas:
        out = out.drop(columns=[c for c in out.columns if c in ocultar_colunas], errors="ignore")
    return out


def renderizar_tabela_lancamentos(df: pd.DataFrame, eh_admin: bool, ocultar_extra: set[str] | None = None) -> None:
    ocultar = set(COLUNAS_OCULTAS_TELA) | (ocultar_extra or set())
    df_fmt = formatar_df_br(df, ocultar_colunas=ocultar)
    if df_fmt.empty or "conferencia" not in df_fmt.columns:
        st.dataframe(df_fmt, use_container_width=True, hide_index=True)
        return

    def _estilo_status(val: object) -> str:
        s = str(val or "").strip().upper()
        if s == "OK":
            return "background-color: #dcfce7; color: #166534; font-weight: 700;"
        if s == "ERRO":
            return "background-color: #fee2e2; color: #991b1b; font-weight: 700;"
        if s in {"LANÇADO", "LANCADO"}:
            return "background-color: #ffa07a; color: #4a150b; font-weight: 700;"
        return ""

    st.dataframe(df_fmt.style.map(_estilo_status, subset=["conferencia"]), use_container_width=True, hide_index=True)


def registrar_auditoria(sb: Client, lancamento_id: int | None, titulo_snapshot: str, acao: str, usuario: str, resumo_alteracoes: str) -> None:
    try:
        sb.table("lancamentos_auditoria").insert(
            {
                "lancamento_id": lancamento_id,
                "titulo_snapshot": titulo_snapshot,
                "acao": acao,
                "usuario": usuario.strip() or "Não identificado",
                "resumo_alteracoes": resumo_alteracoes,
                "alterado_em": datetime.now(timezone.utc).isoformat(),
            }
        ).execute()
    except Exception:
        pass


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
        return False, "Tipo inválido.", None
    val_limpo = round(float(valor_perna or 0.0), 2)
    if val_limpo <= 0:
        return False, "Informe um valor maior que R$ 0,00.", None
    dt_br = datetime.strptime(data_iso, "%Y-%m-%d").strftime("%d/%m/%Y")
    desc_final = descricao_perna.strip() or f"Transferência SisBank ({tipo_norm.lower()}) — {dt_br}"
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
                return False, "Não atualizado.", None
            return True, f"Transferência #{lancamento_id_alvo} atualizada.", int(lancamento_id_alvo)
        resp = sb.table("lancamentos").insert(payload).execute()
        alvo_id = int(resp.data[0]["id"]) if resp.data else 0
        registrar_auditoria(sb, alvo_id or None, f"Transf. {tipo_norm} #{alvo_id}", "CRIAR", usuario, desc_final)
        return True, f"Transferência {tipo_norm} ({dt_br}) lançada: {formatar_moeda(val_limpo)}.", alvo_id
    except Exception as exc:
        return False, f"Falha ao gravar transferência: {exc}", None


def excluir_todas_transferencias_admin(sb: Client, df_lancamentos: pd.DataFrame, usuario: str) -> tuple[bool, str]:
    if df_lancamentos.empty or "categoria" not in df_lancamentos.columns:
        return True, "Não havia transferências para excluir."
    cat_u = df_lancamentos["categoria"].fillna("").astype(str).str.upper().str.strip()
    df_t = df_lancamentos[cat_u == CATEGORIA_TRANSF_SISBANK]
    if df_t.empty:
        return True, "Não havia transferências para excluir."
    ids = [int(v) for v in df_t["id"].dropna().tolist()] if "id" in df_t.columns else []
    try:
        for i in range(0, len(ids), 200):
            sb.table("lancamentos").delete().in_("id", ids[i : i + 200]).execute()
        registrar_auditoria(sb, None, f"Limpeza {len(ids)} transf.", "EXCLUIR", usuario, "Remoção em lote")
        return True, f"{len(ids)} transferência(s) excluída(s)."
    except Exception as exc:
        return False, f"Falha ao excluir: {exc}"


# ---------------------------------------------------------------------------
# Relatórios: Entradas e Saídas (diárias/mensais), Fluxo SisBank, Excel & PDF
# ---------------------------------------------------------------------------

def construir_resumos_fluxo(df_lancamentos: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Retorna entradas_diarias, entradas_mensais, saidas_diarias e saidas_mensais."""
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
    df["_tipo"] = df.get("tipo", pd.Series("", index=df.index)).fillna("").astype(str).str.upper().str.strip()
    df["_cat"] = df.get("categoria", pd.Series("", index=df.index)).fillna("").astype(str).str.upper().str.strip()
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
        d = (
            sub.groupby("_dia_iso", as_index=False)
            .agg(**{col_qtd: ("_val", "count"), col_tot: ("_val", "sum")})
            .sort_values("_dia_iso")
        )
        d["data"] = pd.to_datetime(d["_dia_iso"]).dt.strftime("%d/%m/%Y")
        d = d[["data", col_qtd, col_tot]]

        m = (
            sub.groupby("_mes_iso", as_index=False)
            .agg(**{col_qtd: ("_val", "count"), col_tot: ("_val", "sum")})
            .sort_values("_mes_iso")
        )
        m["mes_ano"] = pd.to_datetime(m["_mes_iso"] + "-01").dt.strftime("%m/%Y")
        m = m[["mes_ano", col_qtd, col_tot]]
        return d, m

    ent_d, ent_m = _agg_tipo("ENTRADA", "qtd_entradas", "total_entradas")
    sai_d, sai_m = _agg_tipo("SAIDA", "qtd_saidas", "total_saidas")

    return {
        "entradas_diarias": ent_d,
        "entradas_mensais": ent_m,
        "saidas_diarias": sai_d,
        "saidas_mensais": sai_m,
    }


def gerar_fluxo_caixa_sisbank(df_lancamentos: pd.DataFrame) -> pd.DataFrame:
    """Gera relatório diário no formato do Fluxo de Caixa (SisBank) sem saldo inicial."""
    if df_lancamentos.empty:
        return pd.DataFrame()

    df = df_lancamentos.copy()
    df["_dt"] = parse_datas_seguro(df.get("data", pd.Series("", index=df.index)))
    df["_tipo"] = df.get("tipo", pd.Series("", index=df.index)).fillna("").astype(str).str.upper().str.strip()
    df["_cat"] = df.get("categoria", pd.Series("", index=df.index)).fillna("").astype(str).str.upper().str.strip()
    df["_val"] = pd.to_numeric(df.get("valor", 0), errors="coerce").fillna(0.0).abs()

    df_op = df[(df["_dt"].notna()) & (df["_cat"] != CATEGORIA_TRANSF_SISBANK)].copy()
    if df_op.empty:
        return pd.DataFrame()

    ent = df_op[df_op["_tipo"] == "ENTRADA"].groupby("_dt")["_val"].sum()
    sai = df_op[df_op["_tipo"] == "SAIDA"].groupby("_dt")["_val"].sum()

    base = pd.DataFrame({"Total Recebimentos": ent, "Total Pagamentos": sai}).fillna(0.0).sort_index()
    base["Saldo do Dia"] = base["Total Recebimentos"] - base["Total Pagamentos"]
    base["Saldo"] = base["Saldo do Dia"].cumsum()
    base = base.reset_index()
    base["Dia da Transação"] = pd.to_datetime(base["_dt"]).dt.strftime("%d/%m/%Y")
    return base[["Dia da Transação", "Total Recebimentos", "Total Pagamentos", "Saldo do Dia", "Saldo"]]


def gerar_excel_relatorios(abas: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for nome_aba, df in abas.items():
            safe_name = nome_aba[:31] or "Relatorio"
            (df if not df.empty else pd.DataFrame({"aviso": ["Sem dados"]})).to_excel(
                writer, sheet_name=safe_name, index=False
            )
    buf.seek(0)
    return buf.getvalue()


def _escape_pdf_text(txt: str) -> str:
    limpo = unicodedata.normalize("NFKD", str(txt or ""))
    limpo = "".join(ch for ch in limpo if not unicodedata.combining(ch))
    limpo = limpo.encode("latin-1", errors="replace").decode("latin-1")
    return limpo.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _pdf_fallback_simples(titulo: str, subtitulo: str, df: pd.DataFrame) -> bytes:
    linhas = [titulo, subtitulo, "-" * 80]
    if df.empty:
        linhas.append("Sem registos para o periodo selecionado.")
    else:
        df_txt = formatar_df_br(df, formatar_moeda_cols=True)
        linhas.append(" | ".join(str(c) for c in df_txt.columns))
        for _, r in df_txt.iterrows():
            linhas.append(" | ".join(str(v) for v in r.tolist()))

    y = 780
    cmds = ["BT", "/F1 10 Tf", "36 800 Td", f"({_escape_pdf_text(linhas[0])}) Tj", "ET"]
    stream_lines = ["BT", "/F1 9 Tf"]
    for idx, ln in enumerate(linhas[1:58]):
        y_pos = 775 - idx * 12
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
    story = [
        Paragraph(titulo, styles["Title"]),
        Paragraph(subtitulo, styles["Normal"]),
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
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]
            )
        )
        story.append(tabela)

    doc.build(story)
    buf.seek(0)
    return buf.getvalue()


def renderizar_bloco_relatorios_exportacao(
    df_lancamentos: pd.DataFrame,
    rotulo_periodo: str,
    prefixo_key: str = "rel",
) -> None:
    st.markdown("### Relatórios e Exportação (Excel e PDF)")
    res = construir_resumos_fluxo(df_lancamentos)
    fluxo_sb = gerar_fluxo_caixa_sisbank(df_lancamentos)

    catalogo = {
        "Entradas diárias": ("entradas_diarias", res["entradas_diarias"], False),
        "Entradas mensais": ("entradas_mensais", res["entradas_mensais"], False),
        "Saídas diárias": ("saidas_diarias", res["saidas_diarias"], False),
        "Saídas mensais": ("saidas_mensais", res["saidas_mensais"], False),
        "Fluxo de Caixa (SisBank)": ("fluxo_caixa_sisbank", fluxo_sb, True),
        "Pacote completo (todas as abas)": ("relatorios_ballet_sisbank", fluxo_sb, True),
    }

    c_sel, c_fmt = st.columns([2.2, 1.4])
    with c_sel:
        rel_escolhido = st.selectbox(
            "Selecionar relatório para gerar",
            list(catalogo.keys()),
            key=f"{prefixo_key}_seletor_relatorio",
        )
    with c_fmt:
        formato_escolhido = st.radio(
            "Formato de saída",
            ["PDF", "Excel (.xlsx)"],
            horizontal=True,
            key=f"{prefixo_key}_formato_saida",
        )

    slug, df_alvo, paisagem = catalogo[rel_escolhido]

    if rel_escolhido == "Pacote completo (todas as abas)":
        tabs_nomes = list(res.keys()) + ["fluxo_caixa_sisbank"]
        tabs_dfs = [res[k] for k in res.keys()] + [fluxo_sb]
        tabs = st.tabs(tabs_nomes)
        for tab, df_t in zip(tabs, tabs_dfs):
            with tab:
                if df_t.empty:
                    st.info("Sem registos no recorte.")
                else:
                    st.dataframe(formatar_df_br(df_t), use_container_width=True, hide_index=True)
    else:
        if df_alvo.empty:
            st.info("Sem registos no recorte.")
        else:
            st.dataframe(formatar_df_br(df_alvo), use_container_width=True, hide_index=True)

    if formato_escolhido == "Excel (.xlsx)":
        abas_xlsx = (
            {
                "entradas_diarias": res["entradas_diarias"],
                "entradas_mensais": res["entradas_mensais"],
                "saidas_diarias": res["saidas_diarias"],
                "saidas_mensais": res["saidas_mensais"],
                "fluxo_caixa_sisbank": fluxo_sb,
            }
            if rel_escolhido == "Pacote completo (todas as abas)"
            else {slug: df_alvo}
        )
        st.download_button(
            f"Gerar e baixar {rel_escolhido} (.xlsx)",
            data=gerar_excel_relatorios(abas_xlsx),
            file_name=f"{slug}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key=f"{prefixo_key}_dl_xlsx_{slug}",
            use_container_width=True,
        )
    else:
        if rel_escolhido == "Pacote completo (todas as abas)":
            partes = []
            for nome_k, df_k in list(res.items()) + [("fluxo_caixa_sisbank", fluxo_sb)]:
                if not df_k.empty:
                    aux = formatar_df_br(df_k, formatar_moeda_cols=True).copy()
                    aux.insert(0, "relatorio", nome_k)
                    partes.append(aux)
            df_pdf_alvo = pd.concat(partes, ignore_index=True) if partes else pd.DataFrame()
        else:
            df_pdf_alvo = df_alvo

        pdf_bytes = gerar_pdf_tabela(
            f"{rel_escolhido} — Ballet Pollydiana Salazar",
            f"Recorte: {rotulo_periodo}",
            df_pdf_alvo,
            paisagem=paisagem,
        )
        st.download_button(
            f"Gerar e baixar {rel_escolhido} (.pdf)",
            data=pdf_bytes,
            file_name=f"{slug}.pdf",
            mime="application/pdf",
            key=f"{prefixo_key}_dl_pdf_{slug}",
            use_container_width=True,
        )


# ---------------------------------------------------------------------------
# Conferência (sem "Pesquisar aluna", com seletor de período + 2 uploads)
# ---------------------------------------------------------------------------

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

    dt_ini_ts = None
    dt_fim_ts = None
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
        dt_ini_ts = pd.Timestamp(dt_ini)
        dt_fim_ts = pd.Timestamp(dt_fim)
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


def ler_extrato_upload(uploaded_file) -> pd.DataFrame:
    nome = uploaded_file.name.lower()
    raw = uploaded_file.getvalue()
    if nome.endswith(".xlsx"):
        for engine in ("openpyxl", "calamine"):
            try:
                return pd.read_excel(io.BytesIO(raw), engine=engine)
            except Exception:
                pass
    if nome.endswith(".xls"):
        for engine in ("xlrd", "calamine", "openpyxl"):
            try:
                return pd.read_excel(io.BytesIO(raw), engine=engine)
            except Exception:
                pass
    for sep in (";", ",", "\t"):
        try:
            df_try = pd.read_csv(io.BytesIO(raw), sep=sep, encoding="utf-8-sig")
            if df_try.shape[1] >= 2:
                return df_try
        except Exception:
            pass
    return pd.read_csv(io.BytesIO(raw), encoding="latin1")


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
        return df_fc.groupby("data_dt", as_index=False).agg(ent=("ent_fc", "sum"), sai=("sai_fc", "sum"))

    cols = list(df_raw.columns)
    col_dt = next((c for c in cols if "data" in c.lower() or "dia" in c.lower()), cols[0])
    col_val = next((c for c in cols if "valor" in c.lower() or "total" in c.lower()), cols[-1])
    vals = parse_valor_br(df_raw[col_val])
    tmp = pd.DataFrame(
        {
            "data_dt": parse_datas_seguro(df_raw[col_dt]),
            "ent": np.where(vals >= 0, vals, 0.0),
            "sai": np.where(vals < 0, vals.abs(), 0.0),
        }
    )
    tmp = tmp[tmp["data_dt"].notna()]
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

    df_a = filtrar_df_por_periodo_conf(_resumo_diario_de_arquivo(arq_a), "data_dt", modo, dt_ini_ts, dt_fim_ts, mes_ano_str, ano_ref_int)
    df_b = filtrar_df_por_periodo_conf(_resumo_diario_de_arquivo(arq_b), "data_dt", modo, dt_ini_ts, dt_fim_ts, mes_ano_str, ano_ref_int)
    if df_a.empty and df_b.empty:
        st.warning("Não foi possível extrair datas e valores no período selecionado.")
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


def resolver_nome_aluna_row(row: dict, mapa_id_aluna: dict[int, str]) -> str:
    aluna_id = row.get("aluna_id")
    if pd.notna(aluna_id):
        try:
            nome = normalizar_texto_aluna(mapa_id_aluna.get(int(aluna_id), ""), fallback="")
            if nome:
                return nome
        except (ValueError, TypeError):
            pass
    for campo in ("aluna_nome_outros", "aluna", "responsavel_aluna"):
        txt = normalizar_texto_aluna(row.get(campo, ""), fallback="")
        if txt:
            return txt
    return "Outro"


def obter_opcoes_mes_ano(serie_datas: pd.Series) -> list[str]:
    dt = parse_datas_seguro(serie_datas)
    chaves = sorted(
        {d.strftime("%m/%Y") for d in dt.dropna()},
        key=lambda x: (int(x.split("/")[1]), int(x.split("/")[0])),
        reverse=True,
    )
    opcoes = ["Todos"] + chaves
    if dt.isna().any():
        opcoes.append("Sem data")
    return opcoes


def renderizar_pizza_matplotlib(labels: list[str], valores: list[float], titulo: str, cores: list[str] | None = None, donut: bool = True) -> None:
    dados = [(lbl, float(v)) for lbl, v in zip(labels, valores) if float(v) > 0]
    if not dados:
        st.info("Sem valores positivos para montar o gráfico.")
        return
    if len(dados) > 7:
        dados_ord = sorted(dados, key=lambda x: x[1], reverse=True)
        top = dados_ord[:6]
        outros_val = sum(v for _, v in dados_ord[6:])
        if outros_val > 0:
            top.append(("Outros", outros_val))
        dados = top
    lbls = [d[0] for d in dados]
    vals = [d[1] for d in dados]
    palette = cores or PALETA_PIZZA
    cols = [palette[i % len(palette)] for i in range(len(vals))]
    fig, ax = plt.subplots(figsize=(5.6, 3.8))
    fig.patch.set_facecolor("none")
    ax.set_facecolor("none")
    wedges, _, autotexts = ax.pie(
        vals,
        labels=None,
        autopct="%1.1f%%",
        startangle=140,
        colors=cols,
        pctdistance=0.76 if donut else 0.65,
        wedgeprops={"width": 0.44, "edgecolor": "white", "linewidth": 1.5} if donut else {"edgecolor": "white", "linewidth": 1.5},
    )
    for t in autotexts:
        t.set_color("#111827")
        t.set_fontsize(8.5)
        t.set_fontweight("bold")
    ax.set_title(titulo, fontsize=11, fontweight="bold", pad=10)
    ax.legend(wedges, [f"{l[:36]} ({formatar_moeda(v)})" for l, v in zip(lbls, vals)], loc="center left", bbox_to_anchor=(1.02, 0.5), frameon=False, fontsize=8.5)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", transparent=True, dpi=150)
    buf.seek(0)
    st.image(buf, use_container_width=True)
    plt.close(fig)


def renderizar_pagina_transferencias_admin(sb: Client, df_lancamentos: pd.DataFrame, usuario_atual: str, eh_admin: bool) -> None:
    if not eh_admin:
        st.error("Acesso restrito ao administrador.")
        return
    st.subheader("Transferências SisBank (lançamento manual — somente admin)")
    col_d, col_t, col_v = st.columns([1.1, 1.1, 1.2])
    with col_d:
        data_transf = st.date_input("Data da transferência", value=pd.Timestamp.today().date(), format="DD/MM/YYYY", key="admin_transf_data")
    with col_t:
        perna_transf = st.radio("Tipo da transferência", ["ENTRADA", "SAIDA"], horizontal=True, key="admin_transf_perna")
    with col_v:
        valor_transf = st.number_input("Valor da transferência (R$)", min_value=0.0, step=10.0, format="%.2f", value=0.0, key="admin_transf_valor_manual")
    if st.button("Lançar transferência", type="primary", key="btn_admin_gerar_transf"):
        ok, msg, _ = inserir_transferencia_manual_admin(
            sb, data_transf.strftime("%Y-%m-%d"), perna_transf, float(valor_transf), "", usuario_atual
        )
        if ok:
            st.success(msg)
            st.cache_data.clear()
            st.rerun()
        else:
            st.error(msg)


def renderizar_painel_resumo(
    df_lancamentos: pd.DataFrame,
    df_alunas: pd.DataFrame,
    df_categorias: pd.DataFrame,
    mapa_id_aluna: dict[int, str],
    mapa_id_cat: dict[int, str],
    eh_admin: bool,
) -> None:
    st.subheader("Resumo Geral")
    if df_lancamentos.empty:
        st.info("Ainda não há lançamentos registados para montar o painel.")
        return
    df_base = df_lancamentos.copy()
    df_base["_dt"] = parse_datas_seguro(df_base.get("data", pd.Series("", index=df_base.index)))
    df_base["_val"] = pd.to_numeric(df_base.get("valor"), errors="coerce").fillna(0.0)
    df_base["_tipo"] = df_base.get("tipo", pd.Series("", index=df_base.index)).fillna("").astype(str).str.upper().str.strip()
    df_base["_cat"] = df_base.get("categoria", pd.Series("", index=df_base.index)).fillna("").astype(str).str.upper().str.strip()
    df_op = df_base[df_base["_cat"] != CATEGORIA_TRANSF_SISBANK]
    entradas = float(df_op.loc[df_op["_tipo"] == "ENTRADA", "_val"].sum())
    saidas = float(df_op.loc[df_op["_tipo"] == "SAIDA", "_val"].sum())
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Alunas", len(df_alunas))
    k2.metric("Categorias", len(df_categorias))
    k3.metric("Entradas", formatar_moeda(entradas))
    k4.metric("Saídas", formatar_moeda(saidas))
    renderizar_bloco_relatorios_exportacao(df_base, rotulo_periodo="Todo o período", prefixo_key="resumo_rel")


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

        menu_paginas = ["Resumo", "Lançamentos", "Inserir aluna", "Inserir categoria", "Conferência"]
        if eh_admin:
            menu_paginas.extend(["Transferências", "Aprovações"])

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
        df_alunas = carregar_tabela(sb, "alunas")
        df_categorias = carregar_tabela(sb, "categorias")
        df_lancamentos = carregar_tabela(sb, "lancamentos")
        mapa_id_aluna = {int(r["id"]): normalizar_texto_aluna(r.get("nome", "")) for _, r in df_alunas.iterrows() if not df_alunas.empty and pd.notna(r.get("id"))}
        mapa_id_cat = {int(r["id"]): str(r.get("nome", "")).strip() for _, r in df_categorias.iterrows() if not df_categorias.empty and pd.notna(r.get("id"))}

        if pagina == "Transferências":
            renderizar_pagina_transferencias_admin(sb, df_lancamentos, usuario_atual, eh_admin)
        elif pagina == "Aprovações" and eh_admin:
            st.dataframe(formatar_df_br(carregar_tabela(sb, "solicitacoes_acesso", opcional=True)), use_container_width=True)
        elif pagina == "Resumo":
            renderizar_painel_resumo(df_lancamentos, df_alunas, df_categorias, mapa_id_aluna, mapa_id_cat, eh_admin)
        elif pagina == "Lançamentos":
            renderizar_tabela_lancamentos(df_lancamentos, eh_admin=eh_admin)
        elif pagina == "Inserir aluna":
            st.dataframe(formatar_df_br(df_alunas), use_container_width=True, hide_index=True)
        elif pagina == "Inserir categoria":
            st.dataframe(formatar_df_br(df_categorias), use_container_width=True, hide_index=True)
        elif pagina == "Conferência":
            st.subheader("Conferência, Conciliação SisBank e Exportação")
            modo_p, dt_ini_ts, dt_fim_ts, mes_ano_str, ano_ref_int = seletor_periodo_conferencia(df_lancamentos, col_data="data", prefixo_key="conf")
            tol_valor = float(st.number_input("Tolerância de valor (R$)", min_value=0.0, max_value=5.0, value=0.01, step=0.01))
            modo_comp = st.radio(
                "Modo de comparação",
                ["Sistema vs. Arquivo", "Relatório A × Relatório B (2 uploads)"],
                horizontal=True,
                key="conf_modo_comp",
            )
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
                        cat_u = df_sis.get("categoria", pd.Series("", index=df_sis.index)).fillna("").astype(str).str.upper().str.strip()
                        df_sis = df_sis[cat_u != CATEGORIA_TRANSF_SISBANK].copy()
                        df_sis["_val"] = pd.to_numeric(df_sis.get("valor"), errors="coerce").fillna(0.0).abs()
                        df_sis["_tipo"] = df_sis.get("tipo", pd.Series("", index=df_sis.index)).fillna("").astype(str).str.upper().str.strip()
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
