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
SESSION_TTL_SECONDS = 60 * 60 * 24  # 24h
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
    payload = {
        "exp": int(time.time()) + SESSION_TTL_SECONDS,
        "s": session_dict,
    }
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

        salvar_sessao_persistente(
            {
                "access_token": session.access_token,
                "refresh_token": session.refresh_token,
            }
        )
        st.session_state["sb_user_email"] = email_norm
        st.session_state["sb_user_id"] = getattr(user, "id", "")

        sb_auth = get_supabase_authed()
        st.session_state["precisa_trocar_senha"] = verificar_precisa_trocar_senha(
            sb_auth, email_norm, user_meta
        )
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
    st.caption(
        "Regra: pelo menos 6 caracteres, contendo números e pelo menos 1 carácter não numérico (sem espaços)."
    )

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
            resp_upd = sb.auth.update_user(
                {
                    "password": nova_senha,
                    "data": {"precisa_trocar_senha": False},
                }
            )
            session_upd = getattr(resp_upd, "session", None)
            if session_upd and getattr(session_upd, "access_token", None):
                salvar_sessao_persistente(
                    {
                        "access_token": session_upd.access_token,
                        "refresh_token": session_upd.refresh_token,
                    }
                )
            try:
                sb.table("solicitacoes_acesso").update(
                    {"precisa_trocar_senha": False}
                ).eq("email", email_usuario.lower()).execute()
            except Exception as exc_tbl:
                st.warning(
                    f"Palavra-passe atualizada no Auth, mas não foi possível atualizar a flag em solicitacoes_acesso: {exc_tbl}"
                )
            st.session_state["precisa_trocar_senha"] = False
            st.success("Palavra-passe atualizada com sucesso!")
            st.rerun()
        except Exception as exc:
            st.error(
                f"Falha ao atualizar palavra-passe no Supabase Auth: {exc}. "
                "Confira a política de palavra-passe em Authentication -> Providers -> Email."
            )


def montar_mailto_aprovacao(nome: str, email_solicitante: str, motivo: str) -> str:
    assunto = urllib.parse.quote(f"[Financeiro Ballet] Pedido de acesso — {email_solicitante}")
    corpo = urllib.parse.quote(
        f"Olá,\n\nFoi solicitada aprovação de acesso ao Controle Financeiro — Ballet - Pollydiana Salazar.\n"
        f"Nome: {nome}\n"
        f"E-mail: {email_solicitante}\n"
        f"Motivo/Função: {motivo or 'Não informado'}\n\n"
        f"Aprove ou negue no separador Aprovações do sistema."
    )
    return f"mailto:{ADMIN_EMAIL}?subject={assunto}&body={corpo}"


def tela_login() -> None:
    renderizar_cabecalho_marca()

    tab_login, tab_solicitar = st.tabs(["Entrar", "Solicitar acesso"])

    with tab_login:
        st.subheader("Acesso de Operadores")
        st.caption("Entre com o e-mail e a palavra-passe inicial/aprovada pelo administrador.")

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
        st.caption(
            f"O pedido fica registado como PENDENTE e deve ser aprovado por {ADMIN_EMAIL}. "
            "Após a aprovação, usará uma palavra-passe inicial e precisará de alterá-la no 1.º acesso."
        )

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
                st.success(
                    f"Pedido registado como PENDENTE. Envie o aviso para {ADMIN_EMAIL} "
                    f"usando o botão abaixo:"
                )
                link_mailto = montar_mailto_aprovacao(nome_clean, email_clean, motivo_clean)
                st.link_button(f"Notificar {ADMIN_EMAIL} por e-mail", link_mailto)
            except Exception as exc:
                st.error(
                    f"Não foi possível registar o pedido (verifique se o e-mail já foi solicitado): {exc}"
                )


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
    txt = re.sub(r"\s+", " ", txt)
    return txt


def _remover_acentos_lower(texto: str) -> str:
    txt = unicodedata.normalize("NFKD", str(texto or ""))
    txt = "".join(ch for ch in txt if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", txt).strip().lower()


def _tem_transf(texto: str) -> bool:
    norm = _remover_acentos_lower(texto)
    return bool(re.search(r"\btransf\w*\b", norm))


def parse_datas_seguro(serie: pd.Series) -> pd.Series:
    s = serie.where(serie.notna(), other="").astype(str).str.strip()
    s = s.str.slice(0, 10)
    dt = pd.to_datetime(s, format="%Y-%m-%d", errors="coerce")
    faltando = dt.isna()
    if faltando.any():
        dt.loc[faltando] = pd.to_datetime(
            s.loc[faltando], format="%d/%m/%Y", errors="coerce"
        )
    faltando2 = dt.isna()
    if faltando2.any():
        dt.loc[faltando2] = pd.to_datetime(
            serie.loc[faltando2], errors="coerce", dayfirst=True
        )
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
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def parse_moeda_digitada(valor: object) -> float:
    if valor is None:
        return 0.0
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return 0.0 if np.isnan(valor) else float(valor)
    txt = str(valor).replace("R$", "").replace("\u00a0", "").strip()
    if not txt:
        return 0.0
    txt = re.sub(r"[^\d,.-]", "", txt)
    if not txt:
        return 0.0
    if "," in txt and "." in txt:
        txt = txt.replace(".", "").replace(",", ".")
    elif "," in txt:
        txt = txt.replace(",", ".")
    elif re.fullmatch(r"-?\d+\.\d{1,2}", txt):
        pass
    elif "." in txt:
        txt = txt.replace(".", "")
    try:
        num = float(txt)
        return 0.0 if np.isnan(num) else float(num)
    except ValueError:
        return 0.0


def renderizar_campo_valor_moeda_br(seq: int) -> float:
    chave_txt = f"lanc_valor_txt_{seq}"
    if chave_txt not in st.session_state:
        st.session_state[chave_txt] = ""

    def _formatar_ao_alterar() -> None:
        atual_txt = str(st.session_state.get(chave_txt, "") or "").strip()
        if not atual_txt:
            return
        parsed = parse_moeda_digitada(atual_txt)
        st.session_state[chave_txt] = formatar_moeda(parsed)

    valor_digitado = st.text_input(
        "Valor (R$)",
        placeholder="Ex.: 250 ou 1250,50",
        key=chave_txt,
        on_change=_formatar_ao_alterar,
    )
    valor_num = parse_moeda_digitada(valor_digitado)
    if valor_digitado.strip():
        st.caption(f"Formatado: **{formatar_moeda(valor_num)}**")
    return valor_num


def formatar_df_br(
    df: pd.DataFrame,
    ocultar_colunas: set[str] | None = None,
    formatar_moeda_cols: bool = True,
) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.copy()
    if "aluna" in out.columns:
        out["aluna"] = normalizar_aluna_serie(out["aluna"], fallback="Outro")

    for col in out.columns:
        col_low = col.lower()
        if "alterado_em" in col_low or "criado_em" in col_low or "decidido_em" in col_low:
            parsed = pd.to_datetime(out[col], errors="coerce")
            mask = parsed.notna()
            if mask.any():
                out.loc[mask, col] = parsed.loc[mask].dt.strftime("%d/%m/%Y %H:%M:%S")
        elif "data" in col_low:
            parsed = parse_datas_seguro(out[col])
            mask = parsed.notna()
            if mask.any():
                out.loc[mask, col] = parsed.loc[mask].dt.strftime("%d/%m/%Y")
        elif formatar_moeda_cols and (
            col_low == "valor"
            or col_low.startswith("valor_")
            or col_low.startswith("ent_")
            or col_low.startswith("sai_")
            or col_low.startswith("dif_")
            or col_low.startswith("transf_")
            or col_low.startswith("saldo_")
            or col_low.startswith("total_")
        ):
            nums = pd.to_numeric(out[col], errors="coerce")
            mask = nums.notna()
            if mask.any():
                out[col] = out[col].astype(object)
                out.loc[mask, col] = nums.loc[mask].map(formatar_moeda)

    if ocultar_colunas:
        cols_drop = [c for c in out.columns if c in ocultar_colunas]
        if cols_drop:
            out = out.drop(columns=cols_drop)
    return out


def renderizar_tabela_lancamentos(
    df: pd.DataFrame,
    eh_admin: bool,
    ocultar_extra: set[str] | None = None,
) -> None:
    ocultar = set(COLUNAS_OCULTAS_TELA)
    if ocultar_extra:
        ocultar |= ocultar_extra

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

    styled = df_fmt.style.map(_estilo_status, subset=["conferencia"])
    st.dataframe(styled, use_container_width=True, hide_index=True)


def parse_valor_br(serie: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(serie):
        return pd.to_numeric(serie, errors="coerce").fillna(0.0)
    limpo = (
        serie.fillna("")
        .astype(str)
        .str.replace("R$", "", regex=False)
        .str.replace("\u00a0", "", regex=False)
        .str.strip()
    )
    ambos = limpo.str.contains(",", regex=False) & limpo.str.contains(".", regex=False)
    res = pd.Series(0.0, index=serie.index)

    idx_ambos = limpo[ambos].index
    if len(idx_ambos) > 0:
        s_a = limpo.loc[idx_ambos].str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
        res.loc[idx_ambos] = pd.to_numeric(s_a, errors="coerce").fillna(0.0)

    rest = ~ambos
    idx_rest = limpo[rest].index
    if len(idx_rest) > 0:
        s_r = limpo.loc[idx_rest].str.replace(",", ".", regex=False)
        res.loc[idx_rest] = pd.to_numeric(s_r, errors="coerce").fillna(0.0)

    return res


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


def inserir_transferencia_manual_admin(
    sb: Client,
    data_iso: str,
    tipo_perna: str,
    valor_perna: float,
    descricao_perna: str,
    usuario: str,
    lancamento_id_alvo: int | None = None,
) -> tuple[bool, str, int | None]:
    """Cria ou atualiza um lançamento manual de TRANSFERENCIA_SISBANK (sem cálculo automático)."""
    tipo_norm = str(tipo_perna or "").upper().strip()
    if tipo_norm not in ("ENTRADA", "SAIDA"):
        return False, "Tipo de transferência inválido.", None

    val_limpo = round(float(valor_perna or 0.0), 2)
    if val_limpo <= 0:
        return False, "Informe um valor maior que R$ 0,00.", None

    dt_br = datetime.strptime(data_iso, "%Y-%m-%d").strftime("%d/%m/%Y")
    desc_final = (
        descricao_perna.strip()
        or f"Transferência SisBank ({tipo_norm.lower()}) — {dt_br}"
    )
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
            resp = (
                sb.table("lancamentos")
                .update(payload)
                .eq("id", int(lancamento_id_alvo))
                .execute()
            )
            if not resp.data:
                return False, f"Transferência #{lancamento_id_alvo} não atualizada (verifique RLS).", None
            alvo_id = int(lancamento_id_alvo)
            acao_txt = "Atualizada"
        else:
            resp = sb.table("lancamentos").insert(payload).execute()
            alvo_id = int(resp.data[0]["id"]) if resp.data else 0
            acao_txt = "Lançada"

        registrar_auditoria(
            sb=sb,
            lancamento_id=alvo_id or None,
            titulo_snapshot=f"Transf. {tipo_norm} #{alvo_id} — {dt_br}",
            acao="EDITAR" if lancamento_id_alvo is not None else "CRIAR",
            usuario=usuario,
            resumo_alteracoes=f"{acao_txt} {tipo_norm}: {formatar_moeda(val_limpo)} | {desc_final}",
        )
        return True, f"Transferência {tipo_norm} ({dt_br}) {acao_txt.lower()}: {formatar_moeda(val_limpo)}.", alvo_id
    except Exception as exc:
        return False, f"Falha ao gravar transferência: {exc}", None


def excluir_todas_transferencias_admin(
    sb: Client,
    df_lancamentos: pd.DataFrame,
    usuario: str,
) -> tuple[bool, str]:
    """Remove todos os lançamentos com categoria TRANSFERENCIA_SISBANK."""
    if df_lancamentos.empty or "categoria" not in df_lancamentos.columns:
        return True, "Não havia transferências para excluir."

    cat_u = df_lancamentos["categoria"].fillna("").astype(str).str.upper().str.strip()
    df_t = df_lancamentos[cat_u == CATEGORIA_TRANSF_SISBANK]
    if df_t.empty:
        return True, "Não havia transferências para excluir."

    ids = [int(v) for v in df_t["id"].dropna().tolist()] if "id" in df_t.columns else []
    try:
        if ids:
            for i in range(0, len(ids), 200):
                lote = ids[i : i + 200]
                sb.table("lancamentos").delete().in_("id", lote).execute()
        else:
            sb.table("lancamentos").delete().eq("categoria", CATEGORIA_TRANSF_SISBANK).execute()

        registrar_auditoria(
            sb=sb,
            lancamento_id=None,
            titulo_snapshot=f"Limpeza total TRANSFERENCIA_SISBANK ({len(ids)} reg.)",
            acao="EXCLUIR",
            usuario=usuario,
            resumo_alteracoes=f"Removidas {len(ids)} transferência(s) automáticas/anteriores.",
        )
        return True, f"{len(ids)} transferência(s) excluída(s) com sucesso."
    except Exception as exc:
        return False, f"Falha ao excluir transferências: {exc}"


# ---------------------------------------------------------------------------
# Relatórios: Entradas diárias/mensais, Fluxo de Caixa SisBank, Excel e PDF
# ---------------------------------------------------------------------------

def construir_resumos_entradas(df_lancamentos: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Retorna (entradas_diarias, entradas_mensais) excluindo transferências internas."""
    if df_lancamentos.empty:
        return pd.DataFrame(), pd.DataFrame()

    df = df_lancamentos.copy()
    df["_dt"] = parse_datas_seguro(df.get("data", pd.Series("", index=df.index)))
    df["_tipo"] = df.get("tipo", pd.Series("", index=df.index)).fillna("").astype(str).str.upper().str.strip()
    df["_cat"] = df.get("categoria", pd.Series("", index=df.index)).fillna("").astype(str).str.upper().str.strip()
    df["_val"] = pd.to_numeric(df.get("valor", 0), errors="coerce").fillna(0.0).abs()

    df_ent = df[
        (df["_dt"].notna())
        & (df["_tipo"] == "ENTRADA")
        & (df["_cat"] != CATEGORIA_TRANSF_SISBANK)
    ].copy()
    if df_ent.empty:
        return pd.DataFrame(), pd.DataFrame()

    df_ent["_dia_iso"] = df_ent["_dt"].dt.strftime("%Y-%m-%d")
    diario = (
        df_ent.groupby("_dia_iso", as_index=False)
        .agg(qtd_entradas=("_val", "count"), total_entradas=("_val", "sum"))
        .sort_values("_dia_iso")
    )
    diario["data"] = pd.to_datetime(diario["_dia_iso"]).dt.strftime("%d/%m/%Y")
    diario = diario[["data", "qtd_entradas", "total_entradas"]]

    df_ent["_mes_iso"] = df_ent["_dt"].dt.strftime("%Y-%m")
    mensal = (
        df_ent.groupby("_mes_iso", as_index=False)
        .agg(qtd_entradas=("_val", "count"), total_entradas=("_val", "sum"))
        .sort_values("_mes_iso")
    )
    mensal["mes_ano"] = pd.to_datetime(mensal["_mes_iso"] + "-01").dt.strftime("%m/%Y")
    mensal = mensal[["mes_ano", "qtd_entradas", "total_entradas"]]
    return diario, mensal


def gerar_fluxo_caixa_sisbank(df_lancamentos: pd.DataFrame, saldo_inicial: float = 0.0) -> pd.DataFrame:
    """Gera relatório diário no formato do Fluxo de Caixa (SisBank / SisDança)."""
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
    base["Saldo"] = float(saldo_inicial) + base["Saldo do Dia"].cumsum()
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


def gerar_pdf_tabela(titulo: str, subtitulo: str, df: pd.DataFrame, paisagem: bool = True) -> bytes | None:
    if SimpleDocTemplate is None:
        return None

    buf = io.BytesIO()
    pagesize = landscape(A4) if paisagem else A4
    doc = SimpleDocTemplate(
        buf, pagesize=pagesize, leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24
    )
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
    diario_ent, mensal_ent = construir_resumos_entradas(df_lancamentos)

    col_si, col_info = st.columns([1.2, 2.8])
    with col_si:
        saldo_inicial_fc = st.number_input(
            "Saldo inicial Fluxo de Caixa (R$)",
            value=0.0,
            step=50.0,
            format="%.2f",
            key=f"{prefixo_key}_saldo_inicial_fc",
        )
    with col_info:
        st.caption(
            "Gere planilhas (.xlsx) e relatórios (.pdf) de entradas diárias, entradas mensais "
            "e o relatório de Fluxo de Caixa no formato SisBank."
        )

    fluxo_sb = gerar_fluxo_caixa_sisbank(df_lancamentos, saldo_inicial=float(saldo_inicial_fc))

    t_d, t_m, t_fc = st.tabs(
        ["Entradas diárias", "Entradas mensais", "Fluxo de Caixa (SisBank)"]
    )
    with t_d:
        if diario_ent.empty:
            st.info("Sem entradas no recorte.")
        else:
            st.dataframe(formatar_df_br(diario_ent), use_container_width=True, hide_index=True)
    with t_m:
        if mensal_ent.empty:
            st.info("Sem entradas mensais no recorte.")
        else:
            st.dataframe(formatar_df_br(mensal_ent), use_container_width=True, hide_index=True)
    with t_fc:
        if fluxo_sb.empty:
            st.info("Sem movimentos para o Fluxo de Caixa.")
        else:
            st.dataframe(formatar_df_br(fluxo_sb), use_container_width=True, hide_index=True)

    excel_bytes = gerar_excel_relatorios(
        {
            "entradas_diarias": diario_ent,
            "entradas_mensais": mensal_ent,
            "fluxo_caixa_sisbank": fluxo_sb,
        }
    )

    c_b1, c_b2, c_b3, c_b4 = st.columns(4)
    with c_b1:
        st.download_button(
            "Baixar pacote (.xlsx)",
            data=excel_bytes,
            file_name="relatorios_ballet_sisbank.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key=f"{prefixo_key}_dl_xlsx",
            use_container_width=True,
        )

    pdf_diario = gerar_pdf_tabela(
        "Entradas Diárias — Ballet Pollydiana Salazar",
        f"Recorte: {rotulo_periodo}",
        diario_ent,
        paisagem=False,
    )
    pdf_mensal = gerar_pdf_tabela(
        "Entradas Mensais — Ballet Pollydiana Salazar",
        f"Recorte: {rotulo_periodo}",
        mensal_ent,
        paisagem=False,
    )
    pdf_fc = gerar_pdf_tabela(
        "Fluxo de Caixa (Formato SisBank) — Ballet Pollydiana Salazar",
        f"Recorte: {rotulo_periodo} | Saldo inicial: {formatar_moeda(float(saldo_inicial_fc))}",
        fluxo_sb,
        paisagem=True,
    )

    with c_b2:
        if pdf_diario:
            st.download_button(
                "Entradas diárias (.pdf)",
                data=pdf_diario,
                file_name="entradas_diarias.pdf",
                mime="application/pdf",
                key=f"{prefixo_key}_dl_pdf_d",
                use_container_width=True,
            )
        else:
            st.caption("Instale `reportlab` para PDF.")
    with c_b3:
        if pdf_mensal:
            st.download_button(
                "Entradas mensais (.pdf)",
                data=pdf_mensal,
                file_name="entradas_mensais.pdf",
                mime="application/pdf",
                key=f"{prefixo_key}_dl_pdf_m",
                use_container_width=True,
            )
    with c_b4:
        if pdf_fc:
            st.download_button(
                "Fluxo SisBank (.pdf)",
                data=pdf_fc,
                file_name="fluxo_caixa_sisbank.pdf",
                mime="application/pdf",
                key=f"{prefixo_key}_dl_pdf_fc",
                use_container_width=True,
            )


# ---------------------------------------------------------------------------
# Seletor de período da Conferência (sem "Pesquisar aluna")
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
            dt_ini = st.date_input(
                "Data inicial", value=inicio_padrao, format="DD/MM/YYYY", key=f"{prefixo_key}_dt_ini"
            )
        with c_param2:
            dt_fim = st.date_input(
                "Data final", value=hoje, format="DD/MM/YYYY", key=f"{prefixo_key}_dt_fim"
            )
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
    erros: list[str] = []

    if nome.endswith(".xlsx"):
        for engine in ("openpyxl", "calamine"):
            try:
                return pd.read_excel(io.BytesIO(raw), engine=engine)
            except Exception as exc:
                erros.append(f"{engine}: {exc}")

    if nome.endswith(".xls"):
        for engine in ("xlrd", "calamine", "openpyxl"):
            try:
                return pd.read_excel(io.BytesIO(raw), engine=engine)
            except Exception as exc:
                erros.append(f"{engine}: {exc}")

        for enc in ("utf-8-sig", "latin1"):
            try:
                texto = raw.decode(enc, errors="ignore")
                if "<table" in texto.lower():
                    tabelas = pd.read_html(io.StringIO(texto))
                    if tabelas:
                        return max(tabelas, key=lambda t: t.shape[0] * t.shape[1])
            except Exception as exc:
                erros.append(f"html-{enc}: {exc}")

    for sep in (";", ",", "\t"):
        try:
            df_try = pd.read_csv(io.BytesIO(raw), sep=sep, encoding="utf-8-sig")
            if df_try.shape[1] >= 2:
                return df_try
        except Exception as exc:
            erros.append(f"csv-{sep}: {exc}")

    try:
        return pd.read_csv(io.BytesIO(raw), encoding="latin1")
    except Exception as exc:
        erros.append(f"csv-latin1: {exc}")

    raise RuntimeError(" ; ".join(erros[-3:]) if erros else "Formato de ficheiro não suportado.")


def extrair_linhas_brutas_pdf(uploaded_file, max_linhas: int = 40) -> list[str]:
    if PdfReader is None:
        return []
    reader = PdfReader(io.BytesIO(uploaded_file.getvalue()))
    amostra: list[str] = []
    for page in reader.pages:
        texto = page.extract_text() or ""
        for raw_line in texto.splitlines():
            linha = " ".join(raw_line.split())
            if linha:
                amostra.append(linha)
                if len(amostra) >= max_linhas:
                    return amostra
    return amostra


def parse_pagamento_por_dia_pdf(uploaded_file) -> pd.DataFrame:
    if PdfReader is None:
        raise RuntimeError("Instale 'pypdf' no requirements.txt para ler PDF.")
    reader = PdfReader(io.BytesIO(uploaded_file.getvalue()))
    linhas: list[dict] = []

    for page in reader.pages:
        texto = page.extract_text() or ""
        for raw_line in texto.splitlines():
            linha = " ".join(raw_line.split())
            if not linha:
                continue

            if linha.startswith(
                ("Pagamentos para a data", "Registro dos pagamentos", "Vencimen Valor", "Gerado em:")
            ) or "Saldo Pago:" in linha:
                continue

            datas = list(_RE_DATA.finditer(linha))
            if len(datas) < 2:
                continue

            ref_inicial = linha[: datas[0].start()].strip()
            dt_pgto_str = datas[1].group(0)
            apos_pgto = linha[datas[1].end() :].strip()

            moedas = list(_RE_MOEDA_PDF.finditer(apos_pgto))
            if not moedas:
                continue

            rec_val = 0.0
            desp_val = 0.0
            fim_moedas = 0

            for m_val in moedas:
                token = m_val.group(1).replace(" ", "")
                eh_neg = token.startswith("-")
                val_num = float(parse_valor_br(pd.Series([token.lstrip("-")])).iloc[0])
                if eh_neg:
                    desp_val += abs(val_num)
                else:
                    rec_val += abs(val_num)
                fim_moedas = max(fim_moedas, m_val.end())

            cauda = apos_pgto[fim_moedas:].strip()
            m_num = re.search(r"(\d{5,})\s*$", cauda)
            numero = m_num.group(1) if m_num else ""
            forma_aluno = cauda[: m_num.start()].strip() if m_num else cauda

            if _tem_transf(f"{ref_inicial} {forma_aluno}"):
                continue

            data_dt = parse_datas_seguro(pd.Series([dt_pgto_str])).iloc[0]
            if pd.isna(data_dt):
                continue

            if rec_val > 0:
                linhas.append(
                    {
                        "numero": numero,
                        "referencia": ref_inicial,
                        "data_dt": data_dt,
                        "tipo": "ENTRADA",
                        "forma": forma_aluno,
                        "aluno": forma_aluno,
                        "valor": float(rec_val),
                    }
                )
            if desp_val > 0:
                linhas.append(
                    {
                        "numero": numero,
                        "referencia": ref_inicial,
                        "data_dt": data_dt,
                        "tipo": "SAIDA",
                        "forma": forma_aluno,
                        "aluno": forma_aluno,
                        "valor": float(desp_val),
                    }
                )

    return pd.DataFrame(linhas)


def _agrupar_por_data_dt(df: pd.DataFrame, col_val: str) -> pd.Series:
    if df.empty or "data_dt" not in df.columns:
        return pd.Series(dtype=float, name=col_val)
    d_valid = df[df["data_dt"].notna()]
    if d_valid.empty:
        return pd.Series(dtype=float, name=col_val)
    s = d_valid.groupby("data_dt")[col_val].sum()
    s.index.name = "data_dt"
    return s


def eh_planilha_fluxo_caixa_diario(df: pd.DataFrame) -> bool:
    if df is None or df.empty:
        return False
    cols_norm = {_remover_acentos_lower(str(c)) for c in df.columns}
    tem_dia = any("dia da transacao" in c or c == "dia" for c in cols_norm)
    tem_rec = any("total recebimentos" in c or "recebimentos" in c for c in cols_norm)
    tem_pag = any("total pagamentos" in c or "pagamentos" in c for c in cols_norm)
    return tem_dia and tem_rec and tem_pag


def parse_fluxo_caixa_diario(df: pd.DataFrame) -> pd.DataFrame:
    mapa_cols = {_remover_acentos_lower(str(c)): c for c in df.columns}

    def _achar(termos: tuple[str, ...]) -> str | None:
        for k, orig in mapa_cols.items():
            if any(t in k for t in termos):
                return orig
        return None

    col_dia = _achar(("dia da transacao", "dia"))
    col_rec = _achar(("total recebimentos", "recebimentos"))
    col_pag = _achar(("total pagamentos", "pagamentos"))
    col_saldo_dia = _achar(("saldo do dia",))
    col_saldo = _achar(("saldo",))

    if not col_dia or not col_rec or not col_pag:
        return pd.DataFrame()

    out = pd.DataFrame(
        {
            "data_dt": parse_datas_seguro(df[col_dia]),
            "ent_fc": parse_valor_br(df[col_rec]).abs(),
            "sai_fc": parse_valor_br(df[col_pag]).abs(),
        }
    )
    if col_saldo_dia:
        out["saldo_dia_fc"] = parse_valor_br(df[col_saldo_dia])
    if col_saldo and col_saldo != col_saldo_dia:
        out["saldo_acum_fc"] = parse_valor_br(df[col_saldo])

    return out[out["data_dt"].notna()].copy()


def _resumo_diario_de_arquivo(uploaded_file) -> pd.DataFrame:
    nome = uploaded_file.name.lower()
    if nome.endswith(".pdf"):
        df_pdf = parse_pagamento_por_dia_pdf(uploaded_file)
        if df_pdf.empty:
            return pd.DataFrame(columns=["data_dt", "ent", "sai"])
        ent = df_pdf[df_pdf["tipo"] == "ENTRADA"].groupby("data_dt")["valor"].sum()
        sai = df_pdf[df_pdf["tipo"] == "SAIDA"].groupby("data_dt")["valor"].sum()
        out = pd.DataFrame({"ent": ent, "sai": sai}).fillna(0.0).reset_index()
        return out.rename(columns={"index": "data_dt"})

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

    df_a = filtrar_df_por_periodo_conf(
        _resumo_diario_de_arquivo(arq_a), "data_dt", modo, dt_ini_ts, dt_fim_ts, mes_ano_str, ano_ref_int
    )
    df_b = filtrar_df_por_periodo_conf(
        _resumo_diario_de_arquivo(arq_b), "data_dt", modo, dt_ini_ts, dt_fim_ts, mes_ano_str, ano_ref_int
    )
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
    m["status"] = np.where(
        (m["dif_ent"].abs() <= tol_valor) & (m["dif_sai"].abs() <= tol_valor),
        "OK",
        "DIVERGENTE",
    )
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


def _marcar_linhas_exclusivas(
    df_a: pd.DataFrame,
    df_b: pd.DataFrame,
    col_tipo_a: str = "tipo",
    col_val_a: str = "valor",
    col_tipo_b: str = "tipo",
    col_val_b: str = "valor",
    tol_valor: float = 0.01,
) -> tuple[list[bool], list[bool]]:
    if df_a.empty and df_b.empty:
        return [], []

    def _chave(tipo_v, val_v):
        t = str(tipo_v or "").strip().upper()
        try:
            v = float(pd.to_numeric(val_v, errors="coerce") or 0.0)
        except Exception:
            v = 0.0
        return t, round(abs(v), 2)

    itens_a = [(i, *_chave(r.get(col_tipo_a), r.get(col_val_a))) for i, (_, r) in enumerate(df_a.iterrows())]
    itens_b = [(j, *_chave(r.get(col_tipo_b), r.get(col_val_b))) for j, (_, r) in enumerate(df_b.iterrows())]

    usados_b: set[int] = set()
    excl_a = [True] * len(itens_a)
    excl_b = [True] * len(itens_b)

    for pos_a, (_, tipo_a, val_a) in enumerate(itens_a):
        melhor_j = None
        melhor_diff = None
        for pos_b, (j_real, tipo_b, val_b) in enumerate(itens_b):
            if j_real in usados_b:
                continue
            if tipo_a and tipo_b and tipo_a != tipo_b:
                continue
            diff = abs(val_a - val_b)
            if diff <= max(tol_valor, 0.01):
                if melhor_diff is None or diff < melhor_diff:
                    melhor_diff = diff
                    melhor_j = (pos_b, j_real)
        if melhor_j is not None:
            pos_b, j_real = melhor_j
            usados_b.add(j_real)
            excl_a[pos_a] = False
            excl_b[pos_b] = False

    return excl_a, excl_b


def renderizar_tabela_destaque_exclusivos(
    df_exibir: pd.DataFrame,
    mascara_exclusivos: list[bool],
) -> None:
    if df_exibir.empty:
        st.info("Sem linhas para exibir.")
        return

    df_reset = df_exibir.reset_index(drop=True)
    mask_arr = (
        list(mascara_exclusivos)[: len(df_reset)]
        if mascara_exclusivos
        else [False] * len(df_reset)
    )
    if len(mask_arr) < len(df_reset):
        mask_arr.extend([False] * (len(df_reset) - len(mask_arr)))

    def _estilo_linha(row: pd.Series) -> list[str]:
        if mask_arr[row.name]:
            return [
                "background-color: #dcfce7; color: #14532d; font-weight: 700;"
            ] * len(row)
        return [""] * len(row)

    st.dataframe(
        df_reset.style.apply(_estilo_linha, axis=1),
        use_container_width=True,
        hide_index=True,
    )


def renderizar_seletor_tipo_lado_a_lado(seq: int) -> str:
    chave_tipo = f"lanc_tipo_valor_{seq}"
    if chave_tipo not in st.session_state:
        st.session_state[chave_tipo] = "ENTRADA"
    tipo_atual = st.session_state[chave_tipo]

    st.caption("Tipo")
    col_ent, col_sai = st.columns(2)
    with col_ent:
        label_ent = "✅ ENTRADA" if tipo_atual == "ENTRADA" else "ENTRADA"
        if st.button(
            label_ent,
            key=f"btn_tipo_entrada_{seq}",
            use_container_width=True,
            type="primary" if tipo_atual == "ENTRADA" else "secondary",
        ):
            st.session_state[chave_tipo] = "ENTRADA"
            st.rerun()
    with col_sai:
        label_sai = "🛑 SAÍDA" if tipo_atual == "SAIDA" else "SAÍDA"
        if st.button(
            label_sai,
            key=f"btn_tipo_saida_{seq}",
            use_container_width=True,
            type="primary" if tipo_atual == "SAIDA" else "secondary",
        ):
            st.session_state[chave_tipo] = "SAIDA"
            st.rerun()

    cor_indicador = "#16a34a" if st.session_state[chave_tipo] == "ENTRADA" else "#dc2626"
    bg_indicador = "#dcfce7" if st.session_state[chave_tipo] == "ENTRADA" else "#fee2e2"
    st.markdown(
        f"<div style='margin-top:4px;font-size:0.82rem;color:{cor_indicador};"
        f"background:{bg_indicador};padding:3px 8px;border-radius:6px;font-weight:700;text-align:center;'>"
        f"Selecionado: {st.session_state[chave_tipo]}</div>",
        unsafe_allow_html=True,
    )
    return st.session_state[chave_tipo]


def select_com_busca_e_outros(
    label: str,
    opcoes: list[str],
    key_select: str,
    key_outros: str,
    placeholder_outros: str,
) -> tuple[str, bool]:
    lista = ["Outros"] + [o for o in opcoes if o and o != "Outros"]
    try:
        escolha = st.selectbox(
            label,
            options=lista,
            index=None,
            placeholder="Digite para pesquisar ou selecione...",
            accept_new_options=True,
            key=key_select,
        )
    except TypeError:
        escolha = st.selectbox(
            label,
            options=lista,
            index=None,
            placeholder="Digite para pesquisar ou selecione...",
            key=key_select,
        )

    if escolha == "Outros":
        texto_outros = st.text_input(placeholder_outros, key=key_outros).strip()
        return texto_outros, True

    return (escolha or "").strip(), False


def select_pesquisavel_opcional(
    label: str,
    opcoes: list[str],
    key_select: str,
    placeholder: str = "Digite para pesquisar...",
) -> str | None:
    opcoes_limpas = sorted({o.strip() for o in opcoes if o and o.strip()})
    try:
        escolha = st.selectbox(
            label,
            options=opcoes_limpas,
            index=None,
            placeholder=placeholder,
            key=key_select,
        )
    except TypeError:
        lista = ["(Todos)"] + opcoes_limpas
        escolha = st.selectbox(label, options=lista, index=0, key=key_select)
        if escolha == "(Todos)":
            return None
    return escolha


def resolver_nome_aluna_row(row: dict, mapa_id_aluna: dict[int, str]) -> str:
    aluna_id = row.get("aluna_id")
    if pd.notna(aluna_id):
        try:
            nome = normalizar_texto_aluna(mapa_id_aluna.get(int(aluna_id), ""), fallback="")
            if nome:
                return nome
        except (ValueError, TypeError):
            pass
    outros = normalizar_texto_aluna(row.get("aluna_nome_outros", ""), fallback="")
    if outros:
        return outros
    aluna_txt = normalizar_texto_aluna(row.get("aluna", ""), fallback="")
    if aluna_txt:
        return aluna_txt
    resp_txt = normalizar_texto_aluna(row.get("responsavel_aluna", ""), fallback="")
    return resp_txt if resp_txt else "Outro"


def montar_titulo_lancamento(row: dict, mapa_id_aluna: dict[int, str]) -> str:
    lid = row.get("id", "?")
    dt_txt = str(row.get("data", "") or "")
    try:
        parsed = parse_datas_seguro(pd.Series([dt_txt])).iloc[0]
        if pd.notna(parsed):
            dt_txt = parsed.strftime("%d/%m/%Y")
    except Exception:
        pass
    nome_aluna = resolver_nome_aluna_row(row, mapa_id_aluna)
    tipo_txt = str(row.get("tipo", "") or "").upper()
    val_num = float(pd.to_numeric(row.get("valor", 0), errors="coerce") or 0.0)
    desc_txt = str(row.get("descricao", "") or "").strip()
    if desc_txt.lower() in VALORES_INVALIDOS_ALUNA:
        desc_txt = ""
    base = f"#{lid} — {dt_txt} | {nome_aluna} | {tipo_txt} | {formatar_moeda(val_num)}"
    return f"{base} | {desc_txt}" if desc_txt else base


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


def renderizar_pizza_matplotlib(
    labels: list[str],
    valores: list[float],
    titulo: str,
    cores: list[str] | None = None,
    donut: bool = True,
) -> None:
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
        wedgeprops={"width": 0.44, "edgecolor": "white", "linewidth": 1.5}
        if donut
        else {"edgecolor": "white", "linewidth": 1.5},
    )
    for t in autotexts:
        t.set_color("#111827")
        t.set_fontsize(8.5)
        t.set_fontweight("bold")

    ax.set_title(titulo, fontsize=11, fontweight="bold", pad=10)
    ax.legend(
        wedges,
        [f"{l[:36]} ({formatar_moeda(v)})" for l, v in zip(lbls, vals)],
        loc="center left",
        bbox_to_anchor=(1.02, 0.5),
        frameon=False,
        fontsize=8.5,
    )
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", transparent=True, dpi=150)
    buf.seek(0)
    st.image(buf, use_container_width=True)
    plt.close(fig)


def conciliar_extrato(
    df_sistema: pd.DataFrame,
    df_extrato_norm: pd.DataFrame,
    janela_dias: int = 1,
    tol_valor: float = 0.01,
) -> pd.DataFrame:
    usados_ext: set[int] = set()
    linhas: list[dict] = []

    for _, s_row in df_sistema.iterrows():
        s_dt = s_row["_dt"]
        s_val = float(s_row["_val_abs"])
        s_tipo = s_row["_tipo"]
        s_aluna = normalizar_texto_aluna(s_row.get("_aluna_norm"), fallback="Outro")

        melhor_idx = None
        melhor_diff_dias = None

        for e_idx, e_row in df_extrato_norm.iterrows():
            if e_idx in usados_ext:
                continue
            e_dt = e_row["_dt"]
            e_val = float(e_row["_val_abs"])
            e_tipo = e_row["_tipo"]

            if pd.isna(s_dt) or pd.isna(e_dt):
                continue
            if abs(s_val - e_val) > tol_valor:
                continue
            if s_tipo and e_tipo and s_tipo != e_tipo:
                continue

            diff_dias = abs((s_dt - e_dt).days)
            if diff_dias <= janela_dias:
                if melhor_diff_dias is None or diff_dias < melhor_diff_dias:
                    melhor_diff_dias = diff_dias
                    melhor_idx = e_idx

        if melhor_idx is not None:
            usados_ext.add(melhor_idx)
            e_match = df_extrato_norm.loc[melhor_idx]
            linhas.append(
                {
                    "status": "CONCILIADO",
                    "id_sistema": s_row.get("id"),
                    "aluna": s_aluna,
                    "data_sistema": s_dt.strftime("%d/%m/%Y") if pd.notna(s_dt) else "",
                    "data_extrato": e_match["_dt"].strftime("%d/%m/%Y")
                    if pd.notna(e_match["_dt"])
                    else "",
                    "diff_dias": melhor_diff_dias,
                    "tipo": s_tipo or e_match["_tipo"],
                    "aluna_descricao_sistema": s_row.get("_titulo_curto", ""),
                    "descricao_extrato": e_match["_desc"],
                    "valor_sistema": s_val,
                    "valor_extrato": float(e_match["_val_abs"]),
                }
            )
        else:
            linhas.append(
                {
                    "status": "SO_NO_SISTEMA",
                    "id_sistema": s_row.get("id"),
                    "aluna": s_aluna,
                    "data_sistema": s_dt.strftime("%d/%m/%Y") if pd.notna(s_dt) else "",
                    "data_extrato": "",
                    "diff_dias": np.nan,
                    "tipo": s_tipo,
                    "aluna_descricao_sistema": s_row.get("_titulo_curto", ""),
                    "descricao_extrato": "",
                    "valor_sistema": s_val,
                    "valor_extrato": 0.0,
                }
            )

    for e_idx, e_row in df_extrato_norm.iterrows():
        if e_idx in usados_ext:
            continue
        e_dt = e_row["_dt"]
        linhas.append(
            {
                "status": "SO_NO_EXTRATO",
                "id_sistema": np.nan,
                "aluna": "Outro",
                "data_sistema": "",
                "data_extrato": e_dt.strftime("%d/%m/%Y") if pd.notna(e_dt) else "",
                "diff_dias": np.nan,
                "tipo": e_row["_tipo"],
                "aluna_descricao_sistema": "",
                "descricao_extrato": e_row["_desc"],
                "valor_sistema": 0.0,
                "valor_extrato": float(e_row["_val_abs"]),
            }
        )

    return pd.DataFrame(linhas)


def renderizar_comparador_sisdanca(
    df_alunas_sistema: pd.DataFrame | None = None,
    sb: Client | None = None,
    df_alunas: pd.DataFrame | None = None,
) -> None:
    base_alunas = df_alunas_sistema if df_alunas_sistema is not None else df_alunas
    if base_alunas is None:
        base_alunas = pd.DataFrame()

    st.markdown("### Comparar alunas com o SisDança")
    modo_ext = st.radio(
        "Fonte dos nomes do SisDança",
        ["Carregamento de ficheiro (.csv / .xlsx / .xls)", "Colar lista de nomes"],
        horizontal=True,
        key="sisdanca_modo_fonte",
    )

    nomes_sisdanca: list[str] = []
    if modo_ext == "Carregamento de ficheiro (.csv / .xlsx / .xls)":
        arq_sd = st.file_uploader(
            "Ficheiro exportado do SisDança",
            type=["csv", "xlsx", "xls"],
            key="upload_alunas_sisdanca",
        )
        if arq_sd is not None:
            try:
                df_sd = ler_extrato_upload(arq_sd)
            except Exception as exc:
                st.error(f"Falha ao ler ficheiro do SisDança: {exc}")
                df_sd = pd.DataFrame()
            if not df_sd.empty:
                cols_sd = list(df_sd.columns)
                sugestao = 0
                for idx, c in enumerate(cols_sd):
                    if any(k in str(c).lower() for k in ("nome", "aluna", "aluno")):
                        sugestao = idx
                        break
                col_nome_sd = st.selectbox(
                    "Coluna com o nome da aluna", cols_sd, index=sugestao, key="sisdanca_col_nome"
                )
                nomes_sisdanca = [
                    normalizar_texto_aluna(v, fallback="")
                    for v in df_sd[col_nome_sd].tolist()
                    if normalizar_texto_aluna(v, fallback="")
                ]
    else:
        texto_sd = st.text_area(
            "Cole um nome por linha",
            height=140,
            placeholder="Ana Clara Silva\nBeatriz Souza...",
            key="texto_alunas_sisdanca",
        )
        if texto_sd.strip():
            nomes_sisdanca = [
                normalizar_texto_aluna(linha, fallback="")
                for linha in texto_sd.splitlines()
                if normalizar_texto_aluna(linha, fallback="")
            ]

    if not nomes_sisdanca:
        return

    mapa_sd = {normalizar_nome_chave(n): n for n in nomes_sisdanca if normalizar_nome_chave(n)}
    mapa_app = {}
    if not base_alunas.empty and "nome" in base_alunas.columns:
        for _, r in base_alunas.iterrows():
            n = normalizar_texto_aluna(r.get("nome", ""), fallback="")
            k = normalizar_nome_chave(n)
            if k and k not in mapa_app:
                mapa_app[k] = n

    nos_dois = sorted(set(mapa_sd) & set(mapa_app), key=lambda k: mapa_sd[k])
    so_sisdanca = sorted(set(mapa_sd) - set(mapa_app), key=lambda k: mapa_sd[k])
    so_app = sorted(set(mapa_app) - set(mapa_sd), key=lambda k: mapa_app[k])

    c1, c2, c3 = st.columns(3)
    c1.metric("Nos dois (OK)", len(nos_dois))
    c2.metric("Só no SisDança (faltam aqui)", len(so_sisdanca))
    c3.metric("Só neste sistema", len(so_app))

    t_faltam, t_ok, t_extra = st.tabs(
        [f"Só no SisDança ({len(so_sisdanca)})", f"Nos dois ({len(nos_dois)})", f"Só no sistema ({len(so_app)})"]
    )
    with t_faltam:
        if not so_sisdanca:
            st.success("Todas as alunas do SisDança já estão registadas neste sistema.")
        else:
            st.dataframe(pd.DataFrame([{"nome_sisdanca": mapa_sd[k]} for k in so_sisdanca]), use_container_width=True, hide_index=True)
            if sb is not None and st.button("Importar todas as faltantes para o sistema", type="primary", key="btn_importar_alunas_sisdanca"):
                try:
                    payload = [{"nome": mapa_sd[k], "ativa": True} for k in so_sisdanca]
                    sb.table("alunas").insert(payload).execute()
                    st.success(f"{len(payload)} aluna(s) importada(s) com sucesso.")
                    st.cache_data.clear()
                    st.rerun()
                except Exception as exc:
                    st.error(f"Falha ao importar alunas: {exc}")
    with t_ok:
        st.dataframe(pd.DataFrame([{"nome": mapa_sd[k]} for k in nos_dois]), use_container_width=True, hide_index=True)
    with t_extra:
        st.dataframe(pd.DataFrame([{"nome_sistema": mapa_app[k]} for k in so_app]), use_container_width=True, hide_index=True)


def renderizar_pagina_transferencias_admin(
    sb: Client,
    df_lancamentos: pd.DataFrame,
    usuario_atual: str,
    eh_admin: bool,
) -> None:
    if not eh_admin:
        st.error("Acesso restrito ao administrador.")
        return

    st.subheader("Transferências SisBank (lançamento manual — somente admin)")
    st.caption(
        "Sem cálculo automático. Informe a data, o tipo e o valor; ao lançar uma ENTRADA, "
        "o sistema pergunta se deseja lançar também uma SAÍDA de transferência com o mesmo valor."
    )

    if "transf_feedback" in st.session_state:
        st.success(st.session_state.pop("transf_feedback"))

    pendente_saida = st.session_state.get("transf_pendente_saida")
    if isinstance(pendente_saida, dict):
        data_pend_iso = str(pendente_saida.get("data_iso", ""))
        val_pend = float(pendente_saida.get("valor", 0.0) or 0.0)
        try:
            dt_pend_br = datetime.strptime(data_pend_iso, "%Y-%m-%d").strftime("%d/%m/%Y")
        except Exception:
            dt_pend_br = data_pend_iso

        with st.container(border=True):
            st.warning(
                f"Você acabou de lançar uma **ENTRADA** de transferência de **{formatar_moeda(val_pend)}** "
                f"em **{dt_pend_br}**."
            )
            st.markdown(
                f"**Deseja lançar uma SAÍDA de transferência com o mesmo valor ({formatar_moeda(val_pend)})?**"
            )
            conf_esp = st.checkbox("Sim, confirmo lançar a SAÍDA de transferência espelho", key="chk_transf_espelho_saida")
            col_s1, col_s2 = st.columns(2)
            with col_s1:
                if st.button("Lançar SAÍDA espelho", type="primary", key="btn_lancar_saida_espelho"):
                    if not conf_esp:
                        st.warning("Marque a confirmação para lançar a SAÍDA espelho.")
                    else:
                        ok_s, msg_s, _ = inserir_transferencia_manual_admin(
                            sb=sb,
                            data_iso=data_pend_iso,
                            tipo_perna="SAIDA",
                            valor_perna=val_pend,
                            descricao_perna=f"Transferência SisBank (saida) — {dt_pend_br}",
                            usuario=usuario_atual,
                        )
                        if ok_s:
                            st.session_state.pop("transf_pendente_saida", None)
                            st.session_state["transf_feedback"] = msg_s
                            st.cache_data.clear()
                            st.rerun()
                        else:
                            st.error(msg_s)
            with col_s2:
                if st.button("Não, manter só a ENTRADA", key="btn_dispensar_saida_espelho"):
                    st.session_state.pop("transf_pendente_saida", None)
                    st.rerun()

    col_d, col_t, col_v = st.columns([1.1, 1.1, 1.2])
    with col_d:
        try:
            data_transf = st.date_input(
                "Data da transferência", value=pd.Timestamp.today().date(), format="DD/MM/YYYY", key="admin_transf_data"
            )
        except TypeError:
            data_transf = st.date_input("Data da transferência", value=pd.Timestamp.today().date(), key="admin_transf_data")
    with col_t:
        perna_transf = st.radio("Tipo da transferência", ["ENTRADA", "SAIDA"], horizontal=True, key="admin_transf_perna")
    with col_v:
        valor_transf = st.number_input("Valor da transferência (R$)", min_value=0.0, step=10.0, format="%.2f", value=0.0, key="admin_transf_valor_manual")

    data_iso = data_transf.strftime("%Y-%m-%d")
    confirmar_geracao = st.checkbox(
        f"Confirmo lançar {perna_transf} de {formatar_moeda(float(valor_transf))} em {data_transf.strftime('%d/%m/%Y')}",
        key="admin_transf_confirmar",
    )

    if st.button("Lançar transferência", type="primary", key="btn_admin_gerar_transf"):
        if not confirmar_geracao:
            st.warning("Marque a confirmação antes de lançar.")
        elif float(valor_transf) <= 0:
            st.warning("Informe um valor maior que R$ 0,00.")
        else:
            ok, msg, _ = inserir_transferencia_manual_admin(
                sb=sb,
                data_iso=data_iso,
                tipo_perna=perna_transf,
                valor_perna=float(valor_transf),
                descricao_perna=f"Transferência SisBank ({perna_transf.lower()}) — {data_transf.strftime('%d/%m/%Y')}",
                usuario=usuario_atual,
            )
            if ok:
                st.session_state["transf_feedback"] = msg
                if perna_transf == "ENTRADA":
                    st.session_state["transf_pendente_saida"] = {"data_iso": data_iso, "valor": round(float(valor_transf), 2)}
                st.cache_data.clear()
                st.rerun()
            else:
                st.error(msg)

    st.divider()
    st.markdown("### Transferências registadas (alteração/exclusão restrita ao admin)")

    cat_u = (
        df_lancamentos["categoria"].fillna("").astype(str).str.upper().str.strip()
        if (not df_lancamentos.empty and "categoria" in df_lancamentos.columns)
        else pd.Series(dtype=str)
    )
    df_transf = df_lancamentos[cat_u == CATEGORIA_TRANSF_SISBANK].copy() if not df_lancamentos.empty else pd.DataFrame()

    with st.expander("🗑️ Retirar TODAS as transferências registadas", expanded=False):
        qtd_t = len(df_transf)
        if qtd_t == 0:
            st.info("Não há transferências para remover.")
        else:
            st.warning(f"Isso removerá **{qtd_t}** transferência(s) da base de dados para você lançar tudo manualmente.")
            c_limpa_1 = st.checkbox("Confirmo remover todas as transferências", key="chk_limpar_transf_1")
            c_limpa_2 = st.checkbox("Entendo que esta exclusão é definitiva", key="chk_limpar_transf_2")
            if st.button("Excluir todas as transferências", key="btn_limpar_todas_transf"):
                if not (c_limpa_1 and c_limpa_2):
                    st.warning("Marque as duas confirmações antes de excluir.")
                else:
                    ok_l, msg_l = excluir_todas_transferencias_admin(sb, df_lancamentos, usuario_atual)
                    if ok_l:
                        st.session_state.pop("transf_pendente_saida", None)
                        st.session_state["transf_feedback"] = msg_l
                        st.cache_data.clear()
                        st.rerun()
                    else:
                        st.error(msg_l)

    if df_transf.empty:
        st.info("Nenhuma transferência SisBank registada até o momento.")
        return

    df_transf["_dt"] = parse_datas_seguro(df_transf.get("data", pd.Series("", index=df_transf.index)))
    df_transf = df_transf.sort_values(by=["_dt", "id"], ascending=[False, False], na_position="last")

    cols_exibir = [c for c in ("id", "data", "tipo", "origem", "forma_pagamento", "descricao", "valor", "conferencia") if c in df_transf.columns]
    st.dataframe(formatar_df_br(df_transf[cols_exibir]), use_container_width=True, hide_index=True)

    opcoes_ids = {
        f"#{int(r['id'])} — {parse_datas_seguro(pd.Series([r.get('data')])).iloc[0].strftime('%d/%m/%Y') if pd.notna(parse_datas_seguro(pd.Series([r.get('data')])).iloc[0]) else '?'} | {str(r.get('tipo', '')).upper()} | {formatar_moeda(float(pd.to_numeric(r.get('valor', 0), errors='coerce') or 0.0))}": int(r["id"])
        for _, r in df_transf.iterrows()
        if pd.notna(r.get("id"))
    }
    escolha_rotulo = st.selectbox("Selecionar transferência para alterar ou excluir", options=list(opcoes_ids.keys()), index=None, placeholder="Escolha uma transferência...", key="admin_transf_edit_select")
    if not escolha_rotulo:
        return

    tid = opcoes_ids[escolha_rotulo]
    linha = df_transf[df_transf["id"] == tid].iloc[0].to_dict()
    try:
        dt_atual = parse_datas_seguro(pd.Series([linha.get("data")])).iloc[0].date()
    except Exception:
        dt_atual = pd.Timestamp.today().date()
    tipo_atual = str(linha.get("tipo", "ENTRADA")).upper().strip()
    if tipo_atual not in ("ENTRADA", "SAIDA"):
        tipo_atual = "ENTRADA"
    val_atual = float(pd.to_numeric(linha.get("valor", 0), errors="coerce") or 0.0)
    desc_atual = str(linha.get("descricao", "") or "")

    c1, c2, c3 = st.columns(3)
    with c1:
        try:
            nova_dt = st.date_input("Nova data", value=dt_atual, format="DD/MM/YYYY", key=f"t_dt_{tid}")
        except TypeError:
            nova_dt = st.date_input("Nova data", value=dt_atual, key=f"t_dt_{tid}")
    with c2:
        novo_tipo = st.selectbox("Tipo", ["ENTRADA", "SAIDA"], index=0 if tipo_atual == "ENTRADA" else 1, key=f"t_tp_{tid}")
    with c3:
        novo_val = st.number_input("Valor (R$)", min_value=0.0, step=10.0, format="%.2f", value=val_atual, key=f"t_vl_{tid}")
    nova_desc = st.text_input("Descrição", value=desc_atual, key=f"t_ds_{tid}")

    col_upd, col_del = st.columns(2)
    with col_upd:
        conf_upd = st.checkbox("Confirmar alteração desta transferência", key=f"t_conf_upd_{tid}")
        if st.button("Guardar alteração", type="primary", key=f"t_btn_upd_{tid}"):
            if not conf_upd:
                st.warning("Marque a confirmação antes de guardar.")
            else:
                ok, msg, _ = inserir_transferencia_manual_admin(
                    sb=sb,
                    data_iso=nova_dt.strftime("%Y-%m-%d"),
                    tipo_perna=novo_tipo,
                    valor_perna=float(novo_val),
                    descricao_perna=nova_desc,
                    usuario=usuario_atual,
                    lancamento_id_alvo=tid,
                )
                if ok:
                    st.session_state["transf_feedback"] = msg
                    st.cache_data.clear()
                    st.rerun()
                else:
                    st.error(msg)
    with col_del:
        conf_del = st.checkbox("Confirmar exclusão definitiva", key=f"t_conf_del_{tid}")
        if st.button("Excluir transferência", key=f"t_btn_del_{tid}"):
            if not conf_del:
                st.warning("Marque a confirmação antes de excluir.")
            else:
                try:
                    resp = sb.table("lancamentos").delete().eq("id", tid).execute()
                    if not resp.data:
                        st.error("Nenhuma transferência foi excluída (verifique RLS).")
                    else:
                        registrar_auditoria(sb=sb, lancamento_id=tid, titulo_snapshot=escolha_rotulo, acao="EXCLUIR", usuario=usuario_atual, resumo_alteracoes="Transferência excluída pelo admin")
                        st.session_state["transf_feedback"] = f"Transferência #{tid} excluída."
                        st.cache_data.clear()
                        st.rerun()
                except Exception as exc:
                    st.error(f"Falha ao excluir transferência: {exc}")


def renderizar_painel_resumo(
    df_lancamentos: pd.DataFrame,
    df_alunas: pd.DataFrame,
    df_categorias: pd.DataFrame,
    mapa_id_aluna: dict[int, str],
    mapa_id_cat: dict[int, str],
    eh_admin: bool,
) -> None:
    st.subheader("Resumo Geral")
    total_alunas = len(df_alunas)
    total_cats = len(df_categorias)
    total_lanc_base = len(df_lancamentos)

    if df_lancamentos.empty:
        st.info("Ainda não há lançamentos registados para montar o painel.")
        return

    df_base = df_lancamentos.copy()
    nomes_res = [resolver_nome_aluna_row(r.to_dict(), mapa_id_aluna) for _, r in df_base.iterrows()]
    if "aluna" in df_base.columns:
        df_base["aluna"] = nomes_res
    else:
        df_base.insert(1, "aluna", nomes_res)

    if "categoria_id" in df_base.columns:
        ids_c = pd.to_numeric(df_base["categoria_id"], errors="coerce")
        nomes_c = ids_c.map(mapa_id_cat).fillna("")
        if "categoria_nome_outros" in df_base.columns:
            outros_c = df_base["categoria_nome_outros"].fillna("").astype(str).str.strip()
            nomes_c = nomes_c.where(nomes_c != "", outros_c)
        if "categoria" in df_base.columns:
            cat_txt = df_base["categoria"].fillna("").astype(str).str.strip()
            nomes_c = nomes_c.where(nomes_c != "", cat_txt)
        df_base["categoria_resolvida"] = nomes_c.where(nomes_c != "", "Outro")
    elif "categoria" in df_base.columns:
        df_base["categoria_resolvida"] = df_base["categoria"].fillna("").astype(str).str.strip().replace("", "Outro")
    else:
        df_base["categoria_resolvida"] = "Outro"

    desc_raw = df_base.get("descricao", pd.Series("", index=df_base.index)).fillna("").astype(str).str.strip()
    df_base["_desc_limpa"] = desc_raw.where(~desc_raw.str.lower().isin(VALORES_INVALIDOS_ALUNA), "")
    df_base["_referencia_saida"] = df_base["_desc_limpa"].where(df_base["_desc_limpa"] != "", df_base["categoria_resolvida"])
    df_base["_dt"] = parse_datas_seguro(df_base.get("data", pd.Series("", index=df_base.index)))
    df_base["_val"] = pd.to_numeric(df_base.get("valor"), errors="coerce").fillna(0.0)
    df_base["_tipo"] = df_base.get("tipo", pd.Series("", index=df_base.index)).fillna("").astype(str).str.upper().str.strip()
    df_base["_origem"] = df_base.get("origem", pd.Series("", index=df_base.index)).fillna("").astype(str).str.upper().str.strip()

    c_modo, c_det1, c_det2, c_orig, c_tipo = st.columns([1.2, 1.1, 1.1, 1.0, 1.0])
    with c_modo:
        modo_periodo = st.selectbox("Modo do resumo", ["Mês/Ano", "Período personalizado", "Últimos 30 dias", "Todo o período"], key="resumo_modo_periodo")

    meses_disp = obter_opcoes_mes_ano(df_base["data"]) if "data" in df_base.columns else ["Todos"]
    meses_reais = [m for m in meses_disp if m not in ("Todos", "Sem data")]
    df_filtrado = df_base.copy()
    rotulo_periodo = "Todo o período"

    datas_validas = df_base["_dt"].dropna()
    data_min_base = datas_validas.min().date() if not datas_validas.empty else pd.Timestamp.today().date()
    data_max_base = datas_validas.max().date() if not datas_validas.empty else pd.Timestamp.today().date()

    with c_det1:
        if modo_periodo == "Mês/Ano":
            mes_sel = st.selectbox("Mês/Ano", meses_reais if meses_reais else ["Todos"], key="resumo_mes_ano")
            if mes_sel != "Todos":
                rotulo_periodo = f"Mês {mes_sel}"
                df_filtrado = df_base[df_base["_dt"].dt.strftime("%m/%Y") == mes_sel].copy()
        elif modo_periodo == "Período personalizado":
            dt_ini = st.date_input("Data inicial", value=data_min_base, format="DD/MM/YYYY", key="resumo_dt_ini")
        elif modo_periodo == "Últimos 30 dias":
            dt_fim_30 = data_max_base
            dt_ini_30 = (pd.Timestamp(dt_fim_30) - pd.Timedelta(days=29)).date()
            rotulo_periodo = f"{dt_ini_30.strftime('%d/%m/%Y')} a {dt_fim_30.strftime('%d/%m/%Y')}"
            df_filtrado = df_base[(df_base["_dt"].dt.date >= dt_ini_30) & (df_base["_dt"].dt.date <= dt_fim_30)].copy()
            st.caption(f"Janela: {rotulo_periodo}")
    with c_det2:
        if modo_periodo == "Período personalizado":
            dt_fim = st.date_input("Data final", value=data_max_base, format="DD/MM/YYYY", key="resumo_dt_fim")
            if dt_ini <= dt_fim:
                rotulo_periodo = f"{dt_ini.strftime('%d/%m/%Y')} a {dt_fim.strftime('%d/%m/%Y')}"
                df_filtrado = df_base[(df_base["_dt"].dt.date >= dt_ini) & (df_base["_dt"].dt.date <= dt_fim)].copy()
    with c_orig:
        origem_res = st.selectbox("Origem", ["Todos"] + sorted([o for o in df_base["_origem"].unique() if o]), key="resumo_origem")
    with c_tipo:
        tipo_res = st.selectbox("Tipo", ["Todos", "ENTRADA", "SAIDA"], key="resumo_tipo")

    if origem_res != "Todos":
        df_filtrado = df_filtrado[df_filtrado["_origem"] == origem_res].copy()
    if tipo_res != "Todos":
        df_filtrado = df_filtrado[df_filtrado["_tipo"] == tipo_res].copy()

    mask_op_res = df_filtrado["categoria_resolvida"].astype(str).str.upper().str.strip() != CATEGORIA_TRANSF_SISBANK
    df_res_op = df_filtrado[mask_op_res]
    entradas = float(df_res_op.loc[df_res_op["_tipo"] == "ENTRADA", "_val"].sum())
    saidas = float(df_res_op.loc[df_res_op["_tipo"] == "SAIDA", "_val"].sum())
    saldo = entradas - saidas
    qtd_ent = int((df_res_op["_tipo"] == "ENTRADA").sum())
    qtd_sai = int((df_res_op["_tipo"] == "SAIDA").sum())

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Alunas", total_alunas)
    k2.metric("Categorias", total_cats)
    k3.metric("Entradas", formatar_moeda(entradas), delta=f"{qtd_ent} lanç.")
    k4.metric("Saídas", formatar_moeda(saidas), delta=f"{qtd_sai} lanç.", delta_color="inverse")
    k5.metric("Saldo", formatar_moeda(saldo))

    g1, g2, g3 = st.columns(3)
    with g1:
        renderizar_pizza_matplotlib(
            labels=["Entradas", "Saídas"],
            valores=[entradas, saidas],
            titulo="Entradas vs. Saídas",
            cores=["#22c55e", "#ef4444"],
            donut=True,
        )
    with g2:
        grp_e = df_res_op[df_res_op["_tipo"] == "ENTRADA"].groupby("categoria_resolvida")["_val"].sum()
        renderizar_pizza_matplotlib(list(grp_e.index), list(grp_e.values), "Entradas por categoria", donut=False)
    with g3:
        grp_s = df_res_op[df_res_op["_tipo"] == "SAIDA"].groupby("_referencia_saida")["_val"].sum()
        renderizar_pizza_matplotlib(list(grp_s.index), list(grp_s.values), "Saídas por descrição / ref.", donut=False)

    renderizar_bloco_relatorios_exportacao(df_filtrado, rotulo_periodo=rotulo_periodo, prefixo_key="resumo_rel")

    st.markdown("### Últimos lançamentos")
    cols_drop_aux = [c for c in df_filtrado.columns if c.startswith("_")]
    df_tab = df_filtrado.sort_values(by=["_dt", "id"], ascending=[False, False], na_position="last").head(50).drop(columns=cols_drop_aux, errors="ignore")
    renderizar_tabela_lancamentos(df_tab, eh_admin=eh_admin)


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

        if "lanc_form_seq" not in st.session_state:
            st.session_state["lanc_form_seq"] = 0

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
        df_auditoria = carregar_tabela(sb, "lancamentos_auditoria", opcional=True)

        mapa_id_aluna = {
            int(r["id"]): normalizar_texto_aluna(r.get("nome", ""), fallback="Outro")
            for _, r in df_alunas.iterrows()
            if not df_alunas.empty and pd.notna(r.get("id"))
        }
        mapa_id_cat = {
            int(r["id"]): str(r.get("nome", "")).strip()
            for _, r in df_categorias.iterrows()
            if not df_categorias.empty and pd.notna(r.get("id"))
        }

        if pagina == "Transferências":
            renderizar_pagina_transferencias_admin(sb, df_lancamentos, usuario_atual, eh_admin)
        elif pagina == "Aprovações" and eh_admin:
            df_solic = carregar_tabela(sb, "solicitacoes_acesso", opcional=True)
            st.dataframe(formatar_df_br(df_solic), use_container_width=True)
        elif pagina == "Resumo":
            renderizar_painel_resumo(df_lancamentos, df_alunas, df_categorias, mapa_id_aluna, mapa_id_cat, eh_admin)
        elif pagina == "Lançamentos":
            st.subheader("Lançamentos")
            renderizar_tabela_lancamentos(df_lancamentos, eh_admin=eh_admin)
        elif pagina == "Inserir aluna":
            st.subheader("Inserir aluna")
            renderizar_comparador_sisdanca(df_alunas_sistema=df_alunas, sb=sb)
            st.dataframe(formatar_df_br(df_alunas), use_container_width=True, hide_index=True)
        elif pagina == "Inserir categoria":
            st.subheader("Inserir categoria")
            st.dataframe(formatar_df_br(df_categorias), use_container_width=True, hide_index=True)
        elif pagina == "Conferência":
            st.subheader("Conferência, Conciliação SisBank e Exportação")
            modo_p, dt_ini_ts, dt_fim_ts, mes_ano_str, ano_ref_int = seletor_periodo_conferencia(
                df_lancamentos, col_data="data", prefixo_key="conf"
            )
            tol_valor = float(
                st.number_input("Tolerância de valor (R$)", min_value=0.0, max_value=5.0, value=0.01, step=0.01)
            )
            modo_comp = st.radio(
                "Modo de comparação",
                ["Sistema vs. Arquivo", "Relatório A × Relatório B (2 uploads)"],
                horizontal=True,
                key="conf_modo_comp",
            )

            df_comp_op_export = pd.DataFrame()
            if modo_comp == "Relatório A × Relatório B (2 uploads)":
                df_comp_op_export = comparar_dois_relatorios_ui(
                    modo_p, dt_ini_ts, dt_fim_ts, mes_ano_str, ano_ref_int, tol_valor=tol_valor
                )
            else:
                arquivo_ext = st.file_uploader(
                    "Relatório PDF ou Extrato / Folha para comparar",
                    type=["pdf", "csv", "xlsx", "xls"],
                    key="upload_extrato_sisbank",
                )
                if arquivo_ext is not None:
                    df_arq = _resumo_diario_de_arquivo(arquivo_ext)
                    df_arq = filtrar_df_por_periodo_conf(
                        df_arq, "data_dt", modo_p, dt_ini_ts, dt_fim_ts, mes_ano_str, ano_ref_int
                    )

                    df_sis = df_lancamentos.copy()
                    if not df_sis.empty:
                        df_sis["data_dt"] = parse_datas_seguro(df_sis.get("data", pd.Series("", index=df_sis.index)))
                        df_sis = filtrar_df_por_periodo_conf(
                            df_sis, "data_dt", modo_p, dt_ini_ts, dt_fim_ts, mes_ano_str, ano_ref_int
                        )
                        cat_u = df_sis.get("categoria", pd.Series("", index=df_sis.index)).fillna("").astype(str).str.upper().str.strip()
                        df_sis = df_sis[cat_u != CATEGORIA_TRANSF_SISBANK].copy()
                        df_sis["_val"] = pd.to_numeric(df_sis.get("valor"), errors="coerce").fillna(0.0).abs()
                        df_sis["_tipo"] = df_sis.get("tipo", pd.Series("", index=df_sis.index)).fillna("").astype(str).str.upper().str.strip()
                        ent_sis = _agrupar_por_data_dt(df_sis[df_sis["_tipo"] == "ENTRADA"], "_val")
                        sai_sis = _agrupar_por_data_dt(df_sis[df_sis["_tipo"] == "SAIDA"], "_val")
                        df_sis_d = pd.DataFrame({"ent_sis": ent_sis, "sai_sis": sai_sis}).fillna(0.0).reset_index()
                    else:
                        df_sis_d = pd.DataFrame(columns=["data_dt", "ent_sis", "sai_sis"])

                    m = (
                        pd.merge(
                            df_arq.rename(columns={"ent": "ent_arq", "sai": "sai_arq"}),
                            df_sis_d,
                            on="data_dt",
                            how="outer",
                        )
                        .fillna(0.0)
                        .sort_values("data_dt")
                    )
                    if not m.empty:
                        m["dif_ent"] = m["ent_sis"] - m["ent_arq"]
                        m["dif_sai"] = m["sai_sis"] - m["sai_arq"]
                        m["dif_liq"] = (m["ent_sis"] - m["sai_sis"]) - (m["ent_arq"] - m["sai_arq"])
                        m["status"] = np.where(
                            (m["dif_ent"].abs() <= tol_valor) & (m["dif_sai"].abs() <= tol_valor),
                            "OK",
                            "DIVERGENTE",
                        )
                        m["data"] = pd.to_datetime(m["data_dt"]).dt.strftime("%d/%m/%Y")
                        cols = ["data", "ent_arq", "ent_sis", "dif_ent", "sai_arq", "sai_sis", "dif_sai", "dif_liq", "status"]
                        df_comp_op_export = m[cols].copy()
                        st.dataframe(formatar_df_br(df_comp_op_export), use_container_width=True, hide_index=True)

            rotulo_conf = mes_ano_str or (str(ano_ref_int) if ano_ref_int else modo_p)
            renderizar_bloco_relatorios_exportacao(df_lancamentos, rotulo_periodo=rotulo_conf, prefixo_key="conf_rel")
    except Exception as exc:
        st.error(f"Erro inesperado na aplicação: {exc}")
        st.exception(exc)


if __name__ == "__main__":
    main()
