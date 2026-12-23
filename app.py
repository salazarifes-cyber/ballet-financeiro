import base64
import hashlib
import hmac
import io
import json
import re
import time
import unicodedata
import urllib.parse
from datetime import datetime, timezone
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
_RE_MOEDA = re.compile(r"-?R\$\s*[\d.,]+")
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


def calcular_transf_automatica_dia(df_lancamentos: pd.DataFrame, data_iso: str) -> tuple[float, float]:
    """Calcula entrada e saída automáticas de transferência do dia com abatimento de saída SisBank."""
    if df_lancamentos.empty:
        return 0.0, 0.0
    dt_s = parse_datas_seguro(df_lancamentos.get("data", pd.Series("", index=df_lancamentos.index)))
    df_d = df_lancamentos[dt_s.dt.strftime("%Y-%m-%d") == data_iso]
    if df_d.empty:
        return 0.0, 0.0

    cat_u = df_d.get("categoria", pd.Series("", index=df_d.index)).fillna("").astype(str).str.upper().str.strip()
    tipo_u = df_d.get("tipo", pd.Series("", index=df_d.index)).fillna("").astype(str).str.upper().str.strip()
    orig_u = df_d.get("origem", pd.Series("", index=df_d.index)).fillna("").astype(str).str.upper().str.strip()
    vals = pd.to_numeric(df_d.get("valor", 0), errors="coerce").fillna(0.0).abs()

    mask_op = (orig_u == "SISBANK") & (cat_u != CATEGORIA_TRANSF_SISBANK)
    ent_sb = float(vals[mask_op & (tipo_u == "ENTRADA")].sum())
    sai_sb = float(vals[mask_op & (tipo_u == "SAIDA")].sum())

    base_transf = max(0.0, round(ent_sb - sai_sb, 2))
    return base_transf, base_transf


def calcular_resumo_dia_sisbank(
    df_lancamentos: pd.DataFrame,
    data_iso: str,
    transf_entrada_dia: float = 0.0,
    transf_saida_dia: float = 0.0,
) -> dict:
    if df_lancamentos.empty:
        ent_op = sai_op = 0.0
        ent_sb_op = sai_sb_op = 0.0
        linhas_transf_ent = 0.0
        linhas_transf_sai = 0.0
    else:
        dt_serie = parse_datas_seguro(df_lancamentos.get("data", pd.Series("", index=df_lancamentos.index)))
        mask_dia = dt_serie.dt.strftime("%Y-%m-%d") == data_iso
        df_dia = df_lancamentos[mask_dia]

        cat_u = df_dia.get("categoria", pd.Series("", index=df_dia.index)).fillna("").astype(str).str.upper().str.strip()
        tipo_u = df_dia.get("tipo", pd.Series("", index=df_dia.index)).fillna("").astype(str).str.upper().str.strip()
        orig_u = df_dia.get("origem", pd.Series("", index=df_dia.index)).fillna("").astype(str).str.upper().str.strip()
        vals = pd.to_numeric(df_dia.get("valor", 0), errors="coerce").fillna(0.0).abs()

        mask_transf = cat_u == CATEGORIA_TRANSF_SISBANK
        mask_op = ~mask_transf

        ent_op = float(vals[mask_op & (tipo_u == "ENTRADA")].sum())
        sai_op = float(vals[mask_op & (tipo_u == "SAIDA")].sum())
        ent_sb_op = float(vals[mask_op & (tipo_u == "ENTRADA") & (orig_u == "SISBANK")].sum())
        sai_sb_op = float(vals[mask_op & (tipo_u == "SAIDA") & (orig_u == "SISBANK")].sum())
        linhas_transf_ent = float(vals[mask_transf & (tipo_u == "ENTRADA")].sum())
        linhas_transf_sai = float(vals[mask_transf & (tipo_u == "SAIDA")].sum())

    t_ent = float(transf_entrada_dia or 0.0)
    t_sai = float(transf_saida_dia or 0.0)
    return {
        "entradas_operacionais": ent_op,
        "saidas_operacionais": sai_op,
        "entradas_sisbank_operacionais": ent_sb_op,
        "saidas_sisbank_operacionais": sai_sb_op,
        "transf_entrada": t_ent,
        "transf_saida": t_sai,
        "dif_transf": t_ent - t_sai,
        "linhas_transf_entrada_registradas": linhas_transf_ent,
        "linhas_transf_saida_registradas": linhas_transf_sai,
        "saldo_operacional": ent_op - sai_op,
    }


def calcular_sugestao_entrada_dia(df_lancamentos: pd.DataFrame, data_iso: str) -> float:
    """Retorna o total de entradas operacionais SisBank do dia como sugestão inicial."""
    res = calcular_resumo_dia_sisbank(df_lancamentos, data_iso)
    return round(float(res.get("entradas_sisbank_operacionais", 0.0) or 0.0), 2)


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


def sincronizar_transferencias_sisbank_dia(
    sb: Client,
    df_lancamentos: pd.DataFrame,
    data_iso: str,
    transf_entrada: float,
    transf_saida: float,
    usuario: str,
    gravar_auditoria: bool = True,
    acao_auditoria: str = "EDITAR",
) -> tuple[bool, str]:
    """Atualiza ou cria os lançamentos técnicos de transferência do dia sem duplicar."""
    t_ent = round(float(transf_entrada or 0.0), 2)
    t_sai = round(float(transf_saida or 0.0), 2)

    existentes_ent: list[int] = []
    existentes_sai: list[int] = []
    if not df_lancamentos.empty and "id" in df_lancamentos.columns:
        dt_s = parse_datas_seguro(df_lancamentos.get("data", pd.Series("", index=df_lancamentos.index)))
        cat_s = df_lancamentos.get("categoria", pd.Series("", index=df_lancamentos.index)).fillna("").astype(str).str.upper().str.strip()
        sub = df_lancamentos[(dt_s.dt.strftime("%Y-%m-%d") == data_iso) & (cat_s == CATEGORIA_TRANSF_SISBANK)]
        for _, r in sub.iterrows():
            lid = int(r["id"])
            if str(r.get("tipo", "")).upper().strip() == "ENTRADA":
                existentes_ent.append(lid)
            elif str(r.get("tipo", "")).upper().strip() == "SAIDA":
                existentes_sai.append(lid)

    def _upsert_perna(tipo_perna: str, valor_perna: float, ids_existentes: list[int]) -> None:
        if valor_perna <= 0:
            for lid in ids_existentes:
                sb.table("lancamentos").delete().eq("id", lid).execute()
            return

        payload = {
            "data": data_iso,
            "tipo": tipo_perna,
            "origem": "SISBANK",
            "forma_pagamento": "TRANSFERENCIA",
            "categoria": CATEGORIA_TRANSF_SISBANK,
            "aluna_nome_outros": "SISBANK",
            "descricao": f"Transferência SisBank ({tipo_perna.lower()}) — resumo diário",
            "valor": float(valor_perna),
            "conferencia": "OK",
        }
        if ids_existentes:
            alvo_id = ids_existentes[0]
            sb.table("lancamentos").update(payload).eq("id", alvo_id).execute()
            for extra_id in ids_existentes[1:]:
                sb.table("lancamentos").delete().eq("id", extra_id).execute()
        else:
            sb.table("lancamentos").insert(payload).execute()

    try:
        _upsert_perna("ENTRADA", t_ent, existentes_ent)
        _upsert_perna("SAIDA", t_sai, existentes_sai)
        dt_br = datetime.strptime(data_iso, "%Y-%m-%d").strftime("%d/%m/%Y")
        if gravar_auditoria:
            registrar_auditoria(
                sb=sb,
                lancamento_id=None,
                titulo_snapshot=f"Transf. SisBank {dt_br}",
                acao=acao_auditoria,
                usuario=usuario,
                resumo_alteracoes=f"Entrada={formatar_moeda(t_ent)} | Saída={formatar_moeda(t_sai)}",
            )
        return True, f"Transferências do dia {dt_br} sincronizadas (Entrada: {formatar_moeda(t_ent)} | Saída: {formatar_moeda(t_sai)})."
    except Exception as exc:
        return False, f"Falha ao sincronizar transferências do dia: {exc}"


def upsert_transferencia_perna_admin(
    sb: Client,
    df_lancamentos: pd.DataFrame,
    data_iso: str,
    tipo_perna: str,
    valor_perna: float,
    descricao_perna: str,
    usuario: str,
    lancamento_id_alvo: int | None = None,
) -> tuple[bool, str]:
    """Cria ou atualiza uma única perna (ENTRADA ou SAIDA) de TRANSFERENCIA_SISBANK."""
    tipo_norm = str(tipo_perna or "").upper().strip()
    if tipo_norm not in ("ENTRADA", "SAIDA"):
        return False, "Tipo de transferência inválido."

    val_limpo = round(float(valor_perna or 0.0), 2)
    if val_limpo <= 0:
        return False, "Informe um valor maior que R$ 0,00."

    desc_final = (
        descricao_perna.strip()
        or f"Transferência SisBank ({tipo_norm.lower()}) — confirmação admin"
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
                return False, f"Transferência #{lancamento_id_alvo} não atualizada (verifique RLS)."
            alvo_id = int(lancamento_id_alvo)
            acao_txt = "Atualizada"
        else:
            existentes: list[int] = []
            if not df_lancamentos.empty and "id" in df_lancamentos.columns:
                dt_s = parse_datas_seguro(
                    df_lancamentos.get("data", pd.Series("", index=df_lancamentos.index))
                )
                cat_s = (
                    df_lancamentos.get("categoria", pd.Series("", index=df_lancamentos.index))
                    .fillna("")
                    .astype(str)
                    .str.upper()
                    .str.strip()
                )
                tipo_s = (
                    df_lancamentos.get("tipo", pd.Series("", index=df_lancamentos.index))
                    .fillna("")
                    .astype(str)
                    .str.upper()
                    .str.strip()
                )
                sub = df_lancamentos[
                    (dt_s.dt.strftime("%Y-%m-%d") == data_iso)
                    & (cat_s == CATEGORIA_TRANSF_SISBANK)
                    & (tipo_s == tipo_norm)
                ]
                existentes = [int(v) for v in sub["id"].dropna().tolist()]

            if existentes:
                alvo_id = existentes[0]
                resp = sb.table("lancamentos").update(payload).eq("id", alvo_id).execute()
                if not resp.data:
                    return False, f"Transferência #{alvo_id} não atualizada (verifique RLS)."
                acao_txt = "Atualizada"
            else:
                resp = sb.table("lancamentos").insert(payload).execute()
                alvo_id = int(resp.data[0]["id"]) if resp.data else 0
                acao_txt = "Gerada"

        dt_br = datetime.strptime(data_iso, "%Y-%m-%d").strftime("%d/%m/%Y")
        registrar_auditoria(
            sb=sb,
            lancamento_id=alvo_id or None,
            titulo_snapshot=f"Transf. {tipo_norm} #{alvo_id} — {dt_br}",
            acao="EDITAR",
            usuario=usuario,
            resumo_alteracoes=f"{acao_txt} {tipo_norm}: {formatar_moeda(val_limpo)} | {desc_final}",
        )
        return True, f"Transferência {tipo_norm} ({dt_br}) {acao_txt.lower()}: {formatar_moeda(val_limpo)}."
    except Exception as exc:
        return False, f"Falha ao gravar transferência: {exc}"


def listar_dias_sisbank_periodo(
    df_lancamentos: pd.DataFrame,
    mes_ano: str | None = None,
) -> list[str]:
    if df_lancamentos.empty:
        return []
    dt_s = parse_datas_seguro(df_lancamentos.get("data", pd.Series("", index=df_lancamentos.index)))
    orig_u = df_lancamentos.get("origem", pd.Series("", index=df_lancamentos.index)).fillna("").astype(str).str.upper().str.strip()
    cat_u = df_lancamentos.get("categoria", pd.Series("", index=df_lancamentos.index)).fillna("").astype(str).str.upper().str.strip()

    mask = dt_s.notna() & (orig_u == "SISBANK") & (cat_u != CATEGORIA_TRANSF_SISBANK)
    if mes_ano and mes_ano not in ("Todos", "Sem data"):
        mask = mask & (dt_s.dt.strftime("%m/%Y") == mes_ano)

    return sorted(dt_s.loc[mask].dt.strftime("%Y-%m-%d").unique().tolist())


def sincronizar_transferencias_lote(
    sb: Client,
    df_lancamentos: pd.DataFrame,
    dias_iso: list[str],
    usuario: str,
) -> tuple[int, list[str]]:
    aplicados = 0
    erros: list[str] = []
    df_base = df_lancamentos.copy()

    for dia_iso in dias_iso:
        t_ent, t_sai = calcular_transf_automatica_dia(df_base, dia_iso)
        ok, msg = sincronizar_transferencias_sisbank_dia(
            sb=sb,
            df_lancamentos=df_base,
            data_iso=dia_iso,
            transf_entrada=t_ent,
            transf_saida=t_sai,
            usuario=usuario,
            gravar_auditoria=False,
        )
        if ok:
            aplicados += 1
        else:
            erros.append(f"{dia_iso}: {msg}")

    if aplicados > 0:
        registrar_auditoria(
            sb=sb,
            lancamento_id=None,
            titulo_snapshot=f"Lote SisBank ({aplicados} dia(s))",
            acao="EDITAR",
            usuario=usuario,
            resumo_alteracoes=f"Sincronização retroativa em {aplicados} dia(s)",
        )

    return aplicados, erros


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

    itens_a = [
        (i, *_chave(r.get(col_tipo_a), r.get(col_val_a)))
        for i, (_, r) in enumerate(df_a.iterrows())
    ]
    itens_b = [
        (j, *_chave(r.get(col_tipo_b), r.get(col_val_b)))
        for j, (_, r) in enumerate(df_b.iterrows())
    ]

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
    st.caption(
        "Exporte a relação de alunas do SisDança (.csv, .xlsx ou .xls) ou cole os nomes abaixo para "
        "identificar quem falta registar aqui ou quem está divergente."
    )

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
                    "Coluna com o nome da aluna",
                    cols_sd,
                    index=sugestao,
                    key="sisdanca_col_nome",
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

    mapa_sd: dict[str, str] = {}
    for n in nomes_sisdanca:
        chave = normalizar_nome_chave(n)
        if chave and chave not in mapa_sd:
            mapa_sd[chave] = n

    mapa_app: dict[str, str] = {}
    if not base_alunas.empty and "nome" in base_alunas.columns:
        for _, r in base_alunas.iterrows():
            n = normalizar_texto_aluna(r.get("nome", ""), fallback="")
            chave = normalizar_nome_chave(n)
            if chave and chave not in mapa_app:
                mapa_app[chave] = n

    chaves_sd = set(mapa_sd.keys())
    chaves_app = set(mapa_app.keys())

    nos_dois = sorted(chaves_sd & chaves_app, key=lambda k: mapa_sd[k])
    so_sisdanca = sorted(chaves_sd - chaves_app, key=lambda k: mapa_sd[k])
    so_app = sorted(chaves_app - chaves_sd, key=lambda k: mapa_app[k])

    c1, c2, c3 = st.columns(3)
    c1.metric("Nos dois (OK)", len(nos_dois))
    c2.metric("Só no SisDança (faltam aqui)", len(so_sisdanca))
    c3.metric("Só neste sistema", len(so_app))

    t_faltam, t_ok, t_extra = st.tabs(
        [
            f"Só no SisDança ({len(so_sisdanca)})",
            f"Nos dois ({len(nos_dois)})",
            f"Só no sistema ({len(so_app)})",
        ]
    )

    with t_faltam:
        if not so_sisdanca:
            st.success("Todas as alunas do SisDança já estão registadas neste sistema.")
        else:
            df_faltam = pd.DataFrame([{"nome_sisdanca": mapa_sd[k]} for k in so_sisdanca])
            st.dataframe(df_faltam, use_container_width=True, hide_index=True)
            if sb is not None and st.button(
                "Importar todas as faltantes para o sistema",
                type="primary",
                key="btn_importar_alunas_sisdanca",
            ):
                try:
                    payload = [{"nome": mapa_sd[k], "ativa": True} for k in so_sisdanca]
                    sb.table("alunas").insert(payload).execute()
                    st.success(f"{len(payload)} aluna(s) importada(s) com sucesso.")
                    st.cache_data.clear()
                    st.rerun()
                except Exception as exc:
                    st.error(f"Falha ao importar alunas: {exc}")

    with t_ok:
        df_ok = pd.DataFrame([{"nome": mapa_sd[k]} for k in nos_dois])
        st.dataframe(df_ok, use_container_width=True, hide_index=True)

    with t_extra:
        df_extra = pd.DataFrame([{"nome_sistema": mapa_app[k]} for k in so_app])
        st.dataframe(df_extra, use_container_width=True, hide_index=True)

    linhas_exp = (
        [{"status": "NOS_DOIS", "nome": mapa_sd[k]} for k in nos_dois]
        + [{"status": "SO_NO_SISDANCA", "nome": mapa_sd[k]} for k in so_sisdanca]
        + [{"status": "SO_NO_SISTEMA", "nome": mapa_app[k]} for k in so_app]
    )
    buf_comp = io.BytesIO()
    with pd.ExcelWriter(buf_comp, engine="openpyxl") as writer:
        pd.DataFrame(linhas_exp).to_excel(writer, sheet_name="comparacao_alunas", index=False)
    buf_comp.seek(0)
    st.download_button(
        label="Transferir comparação SisDança (.xlsx)",
        data=buf_comp,
        file_name="comparacao_alunas_sisdanca.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key="dl_comp_sisdanca",
    )


def renderizar_pagina_transferencias_admin(
    sb: Client,
    df_lancamentos: pd.DataFrame,
    usuario_atual: str,
    eh_admin: bool,
) -> None:
    if not eh_admin:
        st.error("Acesso restrito ao administrador.")
        return

    st.subheader("Transferências SisBank (somente admin)")
    st.caption(
        "Gere uma transferência por vez (Entrada ou Saída) para o dia escolhido. "
        "O campo já inicia com o valor das entradas do dia e pode ser editado diretamente antes da confirmação."
    )

    if "transf_feedback" in st.session_state:
        st.success(st.session_state.pop("transf_feedback"))

    col_d, col_t = st.columns([1.2, 1.2])
    with col_d:
        try:
            data_transf = st.date_input(
                "Data da transferência",
                value=pd.Timestamp.today().date(),
                format="DD/MM/YYYY",
                key="admin_transf_data",
            )
        except TypeError:
            data_transf = st.date_input(
                "Data da transferência",
                value=pd.Timestamp.today().date(),
                key="admin_transf_data",
            )
    with col_t:
        perna_transf = st.radio(
            "Tipo da transferência",
            ["ENTRADA", "SAIDA"],
            horizontal=True,
            key="admin_transf_perna",
        )

    data_iso = data_transf.strftime("%Y-%m-%d")
    sugestao_entrada = calcular_sugestao_entrada_dia(df_lancamentos, data_iso)
    chave_valor = f"admin_transf_valor_{data_iso}_{perna_transf}"
    if chave_valor not in st.session_state:
        st.session_state[chave_valor] = float(sugestao_entrada)

    valor_transf = st.number_input(
        "Valor da transferência (R$)",
        min_value=0.0,
        step=10.0,
        format="%.2f",
        key=chave_valor,
    )

    confirmar_geracao = st.checkbox(
        f"Está tudo OK? Posso gerar a transferência de {perna_transf} ({formatar_moeda(float(valor_transf))}) em {data_transf.strftime('%d/%m/%Y')}?",
        key=f"admin_transf_confirmar_{data_iso}_{perna_transf}",
    )

    if st.button("Confirmar e gerar transferência", type="primary", key="btn_admin_gerar_transf"):
        if not confirmar_geracao:
            st.warning("Marque a confirmação ('Está tudo OK? Posso gerar a transferência?') antes de continuar.")
        else:
            ok, msg = upsert_transferencia_perna_admin(
                sb=sb,
                df_lancamentos=df_lancamentos,
                data_iso=data_iso,
                tipo_perna=perna_transf,
                valor_perna=float(valor_transf),
                descricao_perna=f"Transferência SisBank ({perna_transf.lower()}) — {data_transf.strftime('%d/%m/%Y')}",
                usuario=usuario_atual,
            )
            if ok:
                st.session_state["transf_feedback"] = msg
                st.cache_data.clear()
                st.rerun()
            else:
                st.error(msg)

    st.divider()
    st.markdown("### Transferências registadas (alteração/exclusão restrita ao admin)")

    if df_lancamentos.empty or "categoria" not in df_lancamentos.columns:
        st.info("Nenhuma transferência registada.")
        return

    cat_u = df_lancamentos["categoria"].fillna("").astype(str).str.upper().str.strip()
    df_transf = df_lancamentos[cat_u == CATEGORIA_TRANSF_SISBANK].copy()
    if df_transf.empty:
        st.info("Nenhuma transferência SisBank registada até o momento.")
        return

    df_transf["_dt"] = parse_datas_seguro(df_transf.get("data", pd.Series("", index=df_transf.index)))
    df_transf = df_transf.sort_values(by=["_dt", "id"], ascending=[False, False], na_position="last")

    cols_exibir = [
        c for c in ("id", "data", "tipo", "origem", "forma_pagamento", "descricao", "valor", "conferencia")
        if c in df_transf.columns
    ]
    st.dataframe(
        formatar_df_br(df_transf[cols_exibir]),
        use_container_width=True,
        hide_index=True,
    )

    opcoes_ids = {
        f"#{int(r['id'])} — {parse_datas_seguro(pd.Series([r.get('data')])).iloc[0].strftime('%d/%m/%Y') if pd.notna(parse_datas_seguro(pd.Series([r.get('data')])).iloc[0]) else '?'} | {str(r.get('tipo', '')).upper()} | {formatar_moeda(float(pd.to_numeric(r.get('valor', 0), errors='coerce') or 0.0))}": int(r["id"])
        for _, r in df_transf.iterrows()
        if pd.notna(r.get("id"))
    }

    escolha_rotulo = st.selectbox(
        "Selecionar transferência para alterar ou excluir",
        options=list(opcoes_ids.keys()),
        index=None,
        placeholder="Escolha uma transferência...",
        key="admin_transf_edit_select",
    )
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
                ok, msg = upsert_transferencia_perna_admin(
                    sb=sb,
                    df_lancamentos=df_lancamentos,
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
                        registrar_auditoria(
                            sb=sb,
                            lancamento_id=tid,
                            titulo_snapshot=escolha_rotulo,
                            acao="EXCLUIR",
                            usuario=usuario_atual,
                            resumo_alteracoes="Transferência excluída pelo admin",
                        )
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
    nomes_res = [
        resolver_nome_aluna_row(r.to_dict(), mapa_id_aluna) for _, r in df_base.iterrows()
    ]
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
        df_base["categoria_resolvida"] = (
            df_base["categoria"].fillna("").astype(str).str.strip().replace("", "Outro")
        )
    else:
        df_base["categoria_resolvida"] = "Outro"

    desc_raw = df_base.get("descricao", pd.Series("", index=df_base.index)).fillna("").astype(str).str.strip()
    desc_limpa = desc_raw.where(~desc_raw.str.lower().isin(VALORES_INVALIDOS_ALUNA), "")
    df_base["_desc_limpa"] = desc_limpa
    df_base["_referencia_saida"] = desc_limpa.where(desc_limpa != "", df_base["categoria_resolvida"])

    df_base["_dt"] = parse_datas_seguro(df_base.get("data", pd.Series("", index=df_base.index)))
    df_base["_val"] = pd.to_numeric(df_base.get("valor"), errors="coerce").fillna(0.0)
    df_base["_tipo"] = (
        df_base.get("tipo", pd.Series("", index=df_base.index))
        .fillna("")
        .astype(str)
        .str.upper()
        .str.strip()
    )
    df_base["_origem"] = (
        df_base.get("origem", pd.Series("", index=df_base.index))
        .fillna("")
        .astype(str)
        .str.upper()
        .str.strip()
    )

    c_modo, c_det1, c_det2, c_orig, c_tipo = st.columns([1.2, 1.1, 1.1, 1.0, 1.0])
    with c_modo:
        modo_periodo = st.selectbox(
            "Modo do resumo",
            ["Mês/Ano", "Período personalizado", "Últimos 30 dias", "Todo o período"],
            key="resumo_modo_periodo",
        )

    meses_disp = obter_opcoes_mes_ano(df_base["data"]) if "data" in df_base.columns else ["Todos"]
    meses_reais = [m for m in meses_disp if m not in ("Todos", "Sem data")]
    df_filtrado = df_base.copy()
    df_anterior = pd.DataFrame()
    rotulo_periodo = "Todo o período"

    datas_validas = df_base["_dt"].dropna()
    data_min_base = datas_validas.min().date() if not datas_validas.empty else pd.Timestamp.today().date()
    data_max_base = datas_validas.max().date() if not datas_validas.empty else pd.Timestamp.today().date()

    with c_det1:
        if modo_periodo == "Mês/Ano":
            opcoes_mes_res = meses_reais if meses_reais else ["Todos"]
            mes_sel = st.selectbox("Mês/Ano", opcoes_mes_res, key="resumo_mes_ano")
            if mes_sel != "Todos":
                rotulo_periodo = f"Mês {mes_sel}"
                df_filtrado = df_base[df_base["_dt"].dt.strftime("%m/%Y") == mes_sel].copy()
                mm, aa = map(int, mes_sel.split("/"))
                prev_m, prev_a = (12, aa - 1) if mm == 1 else (mm - 1, aa)
                chave_prev = f"{prev_m:02d}/{prev_a}"
                df_anterior = df_base[df_base["_dt"].dt.strftime("%m/%Y") == chave_prev].copy()
        elif modo_periodo == "Período personalizado":
            try:
                dt_ini = st.date_input(
                    "Data inicial",
                    value=data_min_base,
                    format="DD/MM/YYYY",
                    key="resumo_dt_ini",
                )
            except TypeError:
                dt_ini = st.date_input("Data inicial", value=data_min_base, key="resumo_dt_ini")
        elif modo_periodo == "Últimos 30 dias":
            dt_fim_30 = data_max_base
            dt_ini_30 = (pd.Timestamp(dt_fim_30) - pd.Timedelta(days=29)).date()
            rotulo_periodo = f"{dt_ini_30.strftime('%d/%m/%Y')} a {dt_fim_30.strftime('%d/%m/%Y')}"
            df_filtrado = df_base[
                (df_base["_dt"].dt.date >= dt_ini_30) & (df_base["_dt"].dt.date <= dt_fim_30)
            ].copy()
            st.caption(f"Janela: {rotulo_periodo}")
        else:
            st.caption("A considerar todo o histórico")

    with c_det2:
        if modo_periodo == "Período personalizado":
            try:
                dt_fim = st.date_input(
                    "Data final",
                    value=data_max_base,
                    format="DD/MM/YYYY",
                    key="resumo_dt_fim",
                )
            except TypeError:
                dt_fim = st.date_input("Data final", value=data_max_base, key="resumo_dt_fim")
            if dt_ini > dt_fim:
                st.warning("Data inicial superior à final; ajuste o intervalo.")
            else:
                rotulo_periodo = f"{dt_ini.strftime('%d/%m/%Y')} a {dt_fim.strftime('%d/%m/%Y')}"
                df_filtrado = df_base[
                    (df_base["_dt"].dt.date >= dt_ini) & (df_base["_dt"].dt.date <= dt_fim)
                ].copy()
                dias_janela = (dt_fim - dt_ini).days + 1
                prev_fim = (pd.Timestamp(dt_ini) - pd.Timedelta(days=1)).date()
                prev_ini = (pd.Timestamp(prev_fim) - pd.Timedelta(days=dias_janela - 1)).date()
                df_anterior = df_base[
                    (df_base["_dt"].dt.date >= prev_ini) & (df_base["_dt"].dt.date <= prev_fim)
                ].copy()
        else:
            st.write("")

    with c_orig:
        origens_res = ["Todos"] + sorted([o for o in df_base["_origem"].unique() if o])
        origem_res = st.selectbox("Origem", origens_res, key="resumo_origem")

    with c_tipo:
        tipo_res = st.selectbox("Tipo", ["Todos", "ENTRADA", "SAIDA"], key="resumo_tipo")

    f_modo, f_alvo, f_texto = st.columns([1.0, 1.8, 1.4])
    with f_modo:
        foco_filtro = st.selectbox(
            "Filtrar por",
            ["Todos", "Aluna", "Categoria", "Descrição"],
            key="resumo_foco_filtro",
        )

    lista_alunas_base = sorted(
        set(mapa_id_aluna.values())
        | set(normalizar_aluna_serie(df_base["aluna"], fallback="Outro").unique())
    )
    lista_cats_base = sorted(
        set(mapa_id_cat.values())
        | set(df_base["categoria_resolvida"].dropna().astype(str).str.strip().unique())
    )
    lista_desc_base = sorted(set(df_base["_desc_limpa"].unique()) - {""})

    with f_alvo:
        aluna_sel = None
        cat_sel = None
        desc_sel = None
        if foco_filtro == "Aluna":
            aluna_sel = select_pesquisavel_opcional(
                "Escolha ou digite o nome da aluna",
                lista_alunas_base,
                key_select="resumo_aluna_select",
                placeholder="Comece a digitar o nome da aluna...",
            )
        elif foco_filtro == "Categoria":
            cat_sel = select_pesquisavel_opcional(
                "Escolha ou digite a categoria",
                lista_cats_base,
                key_select="resumo_cat_select",
                placeholder="Comece a digitar a categoria...",
            )
        elif foco_filtro == "Descrição":
            desc_sel = select_pesquisavel_opcional(
                "Escolha ou digite a descrição",
                lista_desc_base,
                key_select="resumo_desc_select",
                placeholder="Comece a digitar a descrição...",
            )
        else:
            st.caption("A mostrar alunas, categorias e descrições em conjunto")

    with f_texto:
        busca_res = (
            st.text_input(
                "Pesquisa livre (descrição / extra)",
                placeholder="Ex.: PIX, espetáculo...",
                key="resumo_busca",
            )
            .strip()
            .lower()
        )

    if origem_res != "Todos":
        df_filtrado = df_filtrado[df_filtrado["_origem"] == origem_res].copy()
        if not df_anterior.empty:
            df_anterior = df_anterior[df_anterior["_origem"] == origem_res].copy()

    if tipo_res != "Todos":
        df_filtrado = df_filtrado[df_filtrado["_tipo"] == tipo_res].copy()
        if not df_anterior.empty:
            df_anterior = df_anterior[df_anterior["_tipo"] == tipo_res].copy()

    if foco_filtro == "Aluna" and aluna_sel:
        df_filtrado = df_filtrado[
            normalizar_aluna_serie(df_filtrado["aluna"], fallback="Outro") == aluna_sel
        ].copy()
    elif foco_filtro == "Categoria" and cat_sel:
        df_filtrado = df_filtrado[df_filtrado["categoria_resolvida"] == cat_sel].copy()
    elif foco_filtro == "Descrição" and desc_sel:
        df_filtrado = df_filtrado[df_filtrado["_desc_limpa"] == desc_sel].copy()

    if busca_res:
        alvo = (
            df_filtrado["aluna"].astype(str)
            + " "
            + df_filtrado["categoria_resolvida"].astype(str)
            + " "
            + df_filtrado["_desc_limpa"]
        ).str.lower()
        df_filtrado = df_filtrado[alvo.str.contains(busca_res, regex=False)].copy()

    mask_op_res = (
        df_filtrado["categoria_resolvida"].astype(str).str.upper().str.strip()
        != CATEGORIA_TRANSF_SISBANK
    )
    df_res_op = df_filtrado[mask_op_res]

    entradas = float(df_res_op.loc[df_res_op["_tipo"] == "ENTRADA", "_val"].sum())
    saidas = float(df_res_op.loc[df_res_op["_tipo"] == "SAIDA", "_val"].sum())
    saldo = entradas - saidas
    qtd_ent = int((df_res_op["_tipo"] == "ENTRADA").sum())
    qtd_sai = int((df_res_op["_tipo"] == "SAIDA").sum())
    ticket_ent = entradas / qtd_ent if qtd_ent > 0 else 0.0

    delta_saldo_txt = None
    if not df_anterior.empty:
        cat_ant = (
            df_anterior.get("categoria", pd.Series("", index=df_anterior.index))
            .fillna("")
            .astype(str)
            .str.upper()
            .str.strip()
        )
        df_ant_op = df_anterior[cat_ant != CATEGORIA_TRANSF_SISBANK]
        ent_ant = float(df_ant_op.loc[df_ant_op["_tipo"] == "ENTRADA", "_val"].sum())
        sai_ant = float(df_ant_op.loc[df_ant_op["_tipo"] == "SAIDA", "_val"].sum())
        saldo_ant = ent_ant - sai_ant
        diff_saldo = saldo - saldo_ant
        sinal = "+" if diff_saldo >= 0 else ""
        delta_saldo_txt = f"{sinal}{formatar_moeda(diff_saldo)} vs ant."

    extra_foco = ""
    if foco_filtro == "Aluna" and aluna_sel:
        extra_foco = f" | Aluna: **{aluna_sel}**"
    elif foco_filtro == "Categoria" and cat_sel:
        extra_foco = f" | Categoria: **{cat_sel}**"
    elif foco_filtro == "Descrição" and desc_sel:
        extra_foco = f" | Descrição: **{desc_sel}**"
    if tipo_res != "Todos":
        extra_foco += f" | Tipo: **{tipo_res}**"

    st.caption(
        f"Recorte ativo: **{rotulo_periodo}**{extra_foco} | Base total: {total_lanc_base} lançamentos (transferências SisBank isoladas)"
    )

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Alunas", total_alunas)
    k2.metric("Categorias", total_cats)
    k3.metric("Entradas", formatar_moeda(entradas), delta=f"{qtd_ent} lanç.")
    k4.metric("Saídas", formatar_moeda(saidas), delta=f"{qtd_sai} lanç.", delta_color="inverse")
    k5.metric("Saldo", formatar_moeda(saldo), delta=delta_saldo_txt)

    if "conferencia" in df_filtrado.columns:
        status_s = df_filtrado["conferencia"].fillna("LANÇADO").astype(str).str.upper().str.strip()
        s1, s2, s3 = st.columns(3)
        s1.markdown(
            "<span style='background-color:#ffa07a;color:#4a150b;padding:4px 10px;"
            f"border-radius:6px;font-weight:700;'>LANÇADO: {int(status_s.isin(['LANÇADO', 'LANCADO']).sum())}</span>",
            unsafe_allow_html=True,
        )
        s2.markdown(
            "<span style='background-color:#dcfce7;color:#166534;padding:4px 10px;"
            f"border-radius:6px;font-weight:700;'>OK: {int((status_s == 'OK').sum())}</span>",
            unsafe_allow_html=True,
        )
        s3.markdown(
            "<span style='background-color:#fee2e2;color:#991b1b;padding:4px 10px;"
            f"border-radius:6px;font-weight:700;'>ERRO: {int((status_s == 'ERRO').sum())}</span>",
            unsafe_allow_html=True,
        )

    st.caption(f"Ticket médio de entrada no recorte: **{formatar_moeda(ticket_ent)}**")

    g1, g2, g3 = st.columns(3)
    with g1:
        labels_es = []
        vals_es = []
        cores_es = []
        if entradas > 0:
            labels_es.append("Entradas")
            vals_es.append(entradas)
            cores_es.append("#22c55e")
        if saidas > 0:
            labels_es.append("Saídas")
            vals_es.append(saidas)
            cores_es.append("#ef4444")
        renderizar_pizza_matplotlib(
            labels=labels_es,
            valores=vals_es,
            titulo="Entradas vs. Saídas",
            cores=cores_es,
            donut=True,
        )

    with g2:
        if tipo_res == "SAIDA":
            st.info("Filtro em SAIDA: entradas não incluídas neste recorte.")
        else:
            df_e_pizza = df_res_op[df_res_op["_tipo"] == "ENTRADA"]
            grp_e = df_e_pizza.groupby("categoria_resolvida")["_val"].sum()
            renderizar_pizza_matplotlib(
                labels=list(grp_e.index),
                valores=list(grp_e.values),
                titulo="Entradas por categoria",
                cores=["#16a34a", "#0ea5e9", "#f59e0b", "#8b5cf6", "#ec4899", "#14b8a6", "#64748b"],
                donut=False,
            )

    with g3:
        df_s_pizza = df_res_op[df_res_op["_tipo"] == "SAIDA"]
        if df_s_pizza.empty:
            st.info("Sem saídas no período.")
        else:
            grp_s = df_s_pizza.groupby("_referencia_saida")["_val"].sum()
            renderizar_pizza_matplotlib(
                labels=list(grp_s.index),
                valores=list(grp_s.values),
                titulo="Saídas por descrição / ref.",
                cores=["#dc2626", "#f97316", "#eab308", "#a855f7", "#06b6d4", "#6366f1", "#78716c"],
                donut=False,
            )

    e_col, s_col = st.columns(2)
    with e_col:
        st.markdown("#### Resumo de Entradas por categoria")
        df_e = df_res_op[df_res_op["_tipo"] == "ENTRADA"]
        if df_e.empty:
            st.info("Sem entradas no período.")
        else:
            res_e = (
                df_e.groupby("categoria_resolvida", as_index=False)
                .agg(qtd=("_val", "count"), total=("_val", "sum"))
                .sort_values("total", ascending=False)
            )
            res_e["%_total"] = (res_e["total"] / entradas * 100).round(1) if entradas > 0 else 0.0
            res_e["total"] = res_e["total"].map(formatar_moeda)
            res_e["%_total"] = res_e["%_total"].map(lambda x: f"{x:.1f}%")
            st.dataframe(res_e, use_container_width=True, hide_index=True)

    with s_col:
        st.markdown("#### Resumo de Saídas por descrição / categoria")
        df_s = df_res_op[df_res_op["_tipo"] == "SAIDA"]
        if df_s.empty:
            st.info("Sem saídas no período.")
        else:
            res_s = (
                df_s.groupby("_referencia_saida", as_index=False)
                .agg(qtd=("_val", "count"), total=("_val", "sum"))
                .sort_values("total", ascending=False)
                .rename(columns={"_referencia_saida": "descricao_ou_categoria"})
            )
            res_s["%_total"] = (res_s["total"] / saidas * 100).round(1) if saidas > 0 else 0.0
            res_s["total"] = res_s["total"].map(formatar_moeda)
            res_s["%_total"] = res_s["%_total"].map(lambda x: f"{x:.1f}%")
            st.dataframe(res_s, use_container_width=True, hide_index=True)

    buf_res = io.BytesIO()
    cols_drop_aux = [c for c in df_filtrado.columns if c.startswith("_")]
    with pd.ExcelWriter(buf_res, engine="openpyxl") as writer:
        ocultar_exp = set()
        formatar_df_br(
            df_filtrado.drop(columns=cols_drop_aux, errors="ignore"),
            ocultar_colunas=ocultar_exp,
            formatar_moeda_cols=False,
        ).to_excel(writer, sheet_name="resumo_lancamentos", index=False)
    buf_res.seek(0)
    st.download_button(
        label="Transferir resumo filtrado (.xlsx)",
        data=buf_res,
        file_name="resumo_financeiro_ballet.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    st.markdown("### Últimos lançamentos")
    qtd_linhas = st.selectbox(
        "Quantidade exibida",
        [25, 50, 100, "Todos"],
        index=0,
        key="resumo_qtd_linhas",
    )
    df_tab = df_filtrado.sort_values(by=["_dt", "id"], ascending=[False, False], na_position="last")
    if qtd_linhas != "Todos":
        df_tab = df_tab.head(int(qtd_linhas))
    df_tab = df_tab.drop(columns=cols_drop_aux, errors="ignore")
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

        menu_paginas = [
            "Resumo",
            "Lançamentos",
            "Inserir aluna",
            "Inserir categoria",
            "Conferência",
        ]
        if eh_admin:
            menu_paginas.append("Transferências")
            menu_paginas.append("Aprovações")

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

        try:
            df_alunas = carregar_tabela(sb, "alunas")
            df_categorias = carregar_tabela(sb, "categorias")
            df_lancamentos = carregar_tabela(sb, "lancamentos")
            df_auditoria = carregar_tabela(sb, "lancamentos_auditoria", opcional=True)
        except Exception as exc:
            st.error(f"Erro ao consultar o Supabase: {exc}")
            st.stop()

        mapa_id_aluna: dict[int, str] = {}
        if not df_alunas.empty and "id" in df_alunas.columns and "nome" in df_alunas.columns:
            for _, row in df_alunas.iterrows():
                if pd.notna(row.get("id")):
                    mapa_id_aluna[int(row["id"])] = normalizar_texto_aluna(
                        row.get("nome", ""), fallback="Outro"
                    )

        mapa_id_cat: dict[int, str] = {}
        if not df_categorias.empty and "id" in df_categorias.columns and "nome" in df_categorias.columns:
            for _, row in df_categorias.iterrows():
                if pd.notna(row.get("id")):
                    mapa_id_cat[int(row["id"])] = str(row.get("nome", "")).strip()

        if pagina == "Transferências":
            renderizar_pagina_transferencias_admin(
                sb=sb,
                df_lancamentos=df_lancamentos,
                usuario_atual=usuario_atual,
                eh_admin=eh_admin,
            )

        elif pagina == "Aprovações" and eh_admin:
            st.subheader("Aprovações de acesso")
            st.caption(
                f"Pedidos enviados para aprovação de {ADMIN_EMAIL}. "
                "Ao aprovar, crie o utilizador no Supabase Auth com uma palavra-passe inicial (ex.: 12345a) e marque 'precisa_trocar_senha' como true."
            )
            df_solic = carregar_tabela(sb, "solicitacoes_acesso", opcional=True)
            if df_solic.empty:
                st.info("Nenhuma solicitação registada.")
            else:
                st.dataframe(formatar_df_br(df_solic), use_container_width=True)
                pendentes = (
                    df_solic[df_solic["status"] == "PENDENTE"]
                    if "status" in df_solic.columns
                    else pd.DataFrame()
                )
                for _, req in pendentes.iterrows():
                    req_id = int(req["id"])
                    col_a, col_b, col_c = st.columns([4, 1, 1])
                    col_a.write(f"**{req.get('nome', '')}** — {req.get('email', '')}")
                    if col_b.button("Aprovar", key=f"aprov_{req_id}"):
                        sb.table("solicitacoes_acesso").update(
                            {
                                "status": "APROVADO",
                                "precisa_trocar_senha": True,
                                "decidido_em": datetime.now(timezone.utc).isoformat(),
                                "decidido_por": usuario_atual,
                            }
                        ).eq("id", req_id).execute()
                        st.success(
                            f"Aprovado: {req.get('email')}. Crie a palavra-passe inicial no Supabase Auth."
                        )
                        st.rerun()
                    if col_c.button("Negar", key=f"negar_{req_id}"):
                        sb.table("solicitacoes_acesso").update(
                            {
                                "status": "NEGADO",
                                "decidido_em": datetime.now(timezone.utc).isoformat(),
                                "decidido_por": usuario_atual,
                            }
                        ).eq("id", req_id).execute()
                        st.rerun()

        elif pagina == "Resumo":
            renderizar_painel_resumo(
                df_lancamentos=df_lancamentos,
                df_alunas=df_alunas,
                df_categorias=df_categorias,
                mapa_id_aluna=mapa_id_aluna,
                mapa_id_cat=mapa_id_cat,
                eh_admin=eh_admin,
            )

        elif pagina == "Lançamentos":
            st.subheader("Lançamentos")

            if "lanc_feedback" in st.session_state:
                st.success(st.session_state.pop("lanc_feedback"))

            nomes_alunas: list[str] = []
            mapa_aluna_id: dict[str, int] = {}
            if not df_alunas.empty and "nome" in df_alunas.columns:
                for _, row in df_alunas.iterrows():
                    nome = normalizar_texto_aluna(row.get("nome", ""), fallback="")
                    if nome:
                        nomes_alunas.append(nome)
                        if "id" in df_alunas.columns and pd.notna(row.get("id")):
                            mapa_aluna_id[nome] = int(row["id"])

            mapa_cats_por_tipo: dict[str, list[str]] = {"ENTRADA": [], "SAIDA": []}
            mapa_cat_id_por_tipo: dict[tuple[str, str], int] = {}
            if not df_categorias.empty and "nome" in df_categorias.columns:
                for _, row in df_categorias.iterrows():
                    nome = str(row.get("nome", "")).strip()
                    tipo_c = str(row.get("tipo", "")).strip().upper()
                    if nome and tipo_c in ("ENTRADA", "SAIDA"):
                        if nome not in mapa_cats_por_tipo[tipo_c]:
                            mapa_cats_por_tipo[tipo_c].append(nome)
                        if "id" in df_categorias.columns and pd.notna(row.get("id")):
                            mapa_cat_id_por_tipo[(tipo_c, nome)] = int(row["id"])

            formas_pgto = [
                "PIX",
                "DINHEIRO",
                "CARTAO_CREDITO",
                "CARTAO_DEBITO",
                "BOLETO",
                "TRANSFERENCIA",
                "SISTEMA",
                "OUTROS",
            ]

            seq = st.session_state["lanc_form_seq"]
            st.session_state.setdefault("lanc_painel_ativo", None)

            col_p1, col_p2, col_p3 = st.columns(3)
            paineis_lanc = [
                ("novo", "➕ Novo lançamento", col_p1),
                ("editar", "✏️ Editar / Excluir por ID", col_p2),
                ("historico", "🕒 Histórico de modificações", col_p3),
            ]
            for chave_p, rotulo_p, col_p in paineis_lanc:
                with col_p:
                    ativo = st.session_state["lanc_painel_ativo"] == chave_p
                    if st.button(
                        rotulo_p,
                        key=f"btn_painel_lanc_{chave_p}",
                        type="primary" if ativo else "secondary",
                        use_container_width=True,
                    ):
                        st.session_state["lanc_painel_ativo"] = None if ativo else chave_p
                        st.rerun()

            painel_ativo = st.session_state["lanc_painel_ativo"]

            if painel_ativo == "novo":
                with st.container(border=True):
                    st.markdown("#### Novo lançamento")

                    tipo_lanc = renderizar_seletor_tipo_lado_a_lado(seq)

                    aluna_escolhida, aluna_eh_outros = select_com_busca_e_outros(
                        label="Nome / Aluna",
                        opcoes=nomes_alunas,
                        key_select=f"lanc_aluna_select_{seq}",
                        key_outros=f"lanc_aluna_outros_{seq}",
                        placeholder_outros="Digite o nome (Outros)",
                    )

                    opcoes_cats_tipo = mapa_cats_por_tipo.get(tipo_lanc, [])
                    categoria_escolhida, cat_eh_outros = select_com_busca_e_outros(
                        label=f"Categoria ({tipo_lanc})",
                        opcoes=opcoes_cats_tipo,
                        key_select=f"lanc_cat_select_{seq}_{tipo_lanc}",
                        key_outros=f"lanc_cat_outros_{seq}_{tipo_lanc}",
                        placeholder_outros="Digite a categoria (Outros)",
                    )

                    descricao = st.text_input("Descrição", key=f"lanc_desc_{seq}")

                    col_o, col_p, col_v, col_d = st.columns([1.0, 1.2, 1.15, 1.1])
                    with col_o:
                        origem_lanc = st.selectbox("Origem", ["MANUAL", "SISBANK"], key=f"lanc_origem_{seq}")
                    with col_p:
                        forma_pgto = st.selectbox(
                            "Forma de pagamento", formas_pgto, key=f"lanc_forma_{seq}"
                        )
                    with col_v:
                        valor = renderizar_campo_valor_moeda_br(seq)
                    with col_d:
                        try:
                            data_ref = st.date_input("Data", format="DD/MM/YYYY", key=f"lanc_data_{seq}")
                        except TypeError:
                            data_ref = st.date_input("Data", key=f"lanc_data_{seq}")

                    if origem_lanc == "SISBANK":
                        data_iso_ref = data_ref.strftime("%Y-%m-%d")
                        res_sb = calcular_resumo_dia_sisbank(df_lancamentos, data_iso_ref)
                        base_auto = max(
                            0.0,
                            round(
                                res_sb["entradas_sisbank_operacionais"]
                                - res_sb["saidas_sisbank_operacionais"],
                                2,
                            ),
                        )
                        with st.container(border=True):
                            st.markdown(f"**Transferências SisBank do dia ({data_ref.strftime('%d/%m/%Y')})**")
                            st.caption(
                                "Ao guardar um lançamento SISBANK, o sistema calcula automaticamente a transferência "
                                "abatendo saídas SisBank operacionais e sincroniza entrada e saída de transferência."
                            )
                            ts1, ts2, ts3 = st.columns(3)
                            ts1.metric("Entradas SisBank (op.)", formatar_moeda(res_sb["entradas_sisbank_operacionais"]))
                            ts2.metric("Saídas SisBank (op.)", formatar_moeda(res_sb["saidas_sisbank_operacionais"]))
                            ts3.metric("Base transf. automática", formatar_moeda(base_auto))

                            tc1, tc2, tc3 = st.columns([1.2, 1.2, 1.2])
                            with tc1:
                                transf_ent_input = st.number_input(
                                    "Entrada transf. (R$)",
                                    min_value=0.0,
                                    step=10.0,
                                    format="%.2f",
                                    value=float(base_auto),
                                    key=f"transf_ent_dia_{data_iso_ref}",
                                )
                            with tc2:
                                transf_sai_input = st.number_input(
                                    "Saída transf. (R$, livre)",
                                    min_value=0.0,
                                    step=10.0,
                                    format="%.2f",
                                    value=float(base_auto),
                                    key=f"transf_sai_dia_{data_iso_ref}",
                                )
                            with tc3:
                                st.write("")
                                st.write("")
                                if st.button(
                                    "Sincronizar transf. do dia",
                                    key=f"btn_sync_transf_{data_iso_ref}",
                                    use_container_width=True,
                                ):
                                    ok_s, msg_s = sincronizar_transferencias_sisbank_dia(
                                        sb=sb,
                                        df_lancamentos=df_lancamentos,
                                        data_iso=data_iso_ref,
                                        transf_entrada=transf_ent_input,
                                        transf_saida=transf_sai_input,
                                        usuario=usuario_atual,
                                    )
                                    if ok_s:
                                        st.session_state["lanc_feedback"] = msg_s
                                        st.cache_data.clear()
                                        st.rerun()
                                    else:
                                        st.error(msg_s)

                    if st.button("Guardar lançamento", type="primary", key=f"btn_salvar_lanc_{seq}"):
                        nome_aluna_final = normalizar_texto_aluna(aluna_escolhida, fallback="Outro")
                        data_iso_lanc = data_ref.strftime("%Y-%m-%d")
                        payload: dict[str, object] = {
                            "data": data_iso_lanc,
                            "tipo": tipo_lanc,
                            "origem": origem_lanc,
                            "forma_pagamento": forma_pgto,
                            "valor": float(valor),
                            "conferencia": "LANÇADO",
                        }
                        if descricao.strip():
                            payload["descricao"] = descricao.strip()

                        if not aluna_eh_outros and nome_aluna_final in mapa_aluna_id:
                            payload["aluna_id"] = mapa_aluna_id[nome_aluna_final]
                        else:
                            payload["aluna_nome_outros"] = nome_aluna_final

                        if categoria_escolhida:
                            cat_id_match = mapa_cat_id_por_tipo.get((tipo_lanc, categoria_escolhida))
                            if not cat_eh_outros and cat_id_match is not None:
                                payload["categoria_id"] = cat_id_match
                                payload["categoria"] = categoria_escolhida
                            else:
                                payload["categoria_nome_outros"] = categoria_escolhida
                                payload["categoria"] = categoria_escolhida
                        else:
                            payload["categoria"] = "Outro"

                        try:
                            resp_ins = sb.table("lancamentos").insert(payload).execute()
                            novo_id = None
                            if resp_ins.data and isinstance(resp_ins.data, list):
                                novo_id = resp_ins.data[0].get("id")
                            desc_snap = f" | {descricao.strip()}" if descricao.strip() else ""
                            titulo_snap = (
                                f"#{novo_id or '?'} — {data_ref.strftime('%d/%m/%Y')} | "
                                f"{nome_aluna_final} | {tipo_lanc} | {formatar_moeda(float(valor))}{desc_snap}"
                            )
                            registrar_auditoria(
                                sb=sb,
                                lancamento_id=int(novo_id) if novo_id is not None else None,
                                titulo_snapshot=titulo_snap,
                                acao="CRIAR",
                                usuario=usuario_atual,
                                resumo_alteracoes=(
                                    f"Criado ({origem_lanc}, {forma_pgto}, "
                                    f"categoria={payload.get('categoria')})"
                                ),
                            )

                            msg_extra_transf = ""
                            if origem_lanc == "SISBANK":
                                df_atualizado = carregar_tabela(sb, "lancamentos")
                                t_ent_auto, t_sai_auto = calcular_transf_automatica_dia(
                                    df_atualizado, data_iso_lanc
                                )
                                ok_t, msg_t = sincronizar_transferencias_sisbank_dia(
                                    sb=sb,
                                    df_lancamentos=df_atualizado,
                                    data_iso=data_iso_lanc,
                                    transf_entrada=t_ent_auto,
                                    transf_saida=t_sai_auto,
                                    usuario=usuario_atual,
                                )
                                msg_extra_transf = f" {msg_t}" if ok_t else f" (Aviso transf.: {msg_t})"

                            st.session_state["lanc_form_seq"] = seq + 1
                            st.session_state["lanc_feedback"] = (
                                f"Lançamento guardado ({data_ref.strftime('%d/%m/%Y')}).{msg_extra_transf}"
                            )
                            st.cache_data.clear()
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Falha ao inserir: {exc}")

            elif painel_ativo == "editar":
                with st.container(border=True):
                    st.markdown("#### Editar ou excluir lançamento (pesquisa por ID)")
                    if df_lancamentos.empty or "id" not in df_lancamentos.columns:
                        st.info("Ainda não há lançamentos para editar.")
                    else:
                        mapa_lanc: dict[int, dict] = {}
                        for _, row in df_lancamentos.iterrows():
                            if pd.notna(row.get("id")):
                                mapa_lanc[int(row["id"])] = row.to_dict()

                        col_id, col_limpar = st.columns([4, 1])
                        with col_id:
                            lanc_id_busca = int(
                                st.number_input(
                                    "Digite o ID do lançamento (0 = em branco)",
                                    min_value=0,
                                    step=1,
                                    value=0,
                                    key="edit_lanc_id_input",
                                )
                            )
                        with col_limpar:
                            st.write("")
                            st.write("")
                            if st.button("Limpar", key="btn_limpar_edit_lanc"):
                                st.session_state["edit_lanc_id_input"] = 0
                                st.rerun()

                        atual = mapa_lanc.get(lanc_id_busca) if lanc_id_busca > 0 else None
                        if lanc_id_busca == 0:
                            st.caption("Nenhum lançamento selecionado. Digite um ID para editar ou excluir.")
                        elif not atual:
                            st.info(f"Nenhum lançamento encontrado com o ID #{lanc_id_busca}.")
                        else:
                            st.caption(montar_titulo_lancamento(atual, mapa_id_aluna))

                            try:
                                data_atual = parse_datas_seguro(pd.Series([atual.get("data")])).iloc[0].date()
                            except Exception:
                                data_atual = pd.Timestamp.today().date()

                            col_e1, col_e2, col_e3 = st.columns(3)
                            with col_e1:
                                tipos_e = ["ENTRADA", "SAIDA"]
                                tipo_atual = str(atual.get("tipo", "ENTRADA")).upper()
                                idx_t = tipos_e.index(tipo_atual) if tipo_atual in tipos_e else 0
                                novo_tipo = st.selectbox(
                                    "Tipo", tipos_e, index=idx_t, key=f"edit_lanc_tipo_{lanc_id_busca}"
                                )
                            with col_e2:
                                origens_e = ["MANUAL", "SISBANK"]
                                origem_atual = str(atual.get("origem", "MANUAL")).upper()
                                idx_o = origens_e.index(origem_atual) if origem_atual in origens_e else 0
                                nova_origem = st.selectbox(
                                    "Origem",
                                    origens_e,
                                    index=idx_o,
                                    key=f"edit_lanc_origem_{lanc_id_busca}",
                                )
                            with col_e3:
                                forma_atual = str(atual.get("forma_pagamento", "PIX")).upper()
                                idx_p = formas_pgto.index(forma_atual) if forma_atual in formas_pgto else 0
                                nova_forma = st.selectbox(
                                    "Forma de pagamento",
                                    formas_pgto,
                                    index=idx_p,
                                    key=f"edit_lanc_forma_{lanc_id_busca}",
                                )

                            desc_atual = str(atual.get("descricao", "") or "")
                            nova_desc = st.text_input(
                                "Descrição",
                                value=desc_atual,
                                key=f"edit_lanc_desc_{lanc_id_busca}",
                            )
                            valor_atual = float(
                                pd.to_numeric(atual.get("valor", 0), errors="coerce") or 0.0
                            )
                            novo_valor = st.number_input(
                                "Valor (R$)",
                                min_value=0.0,
                                value=valor_atual,
                                step=10.0,
                                format="%.2f",
                                key=f"edit_lanc_valor_{lanc_id_busca}",
                            )

                            try:
                                nova_data = st.date_input(
                                    "Data",
                                    value=data_atual,
                                    format="DD/MM/YYYY",
                                    key=f"edit_lanc_data_{lanc_id_busca}",
                                )
                            except TypeError:
                                nova_data = st.date_input(
                                    "Data", value=data_atual, key=f"edit_lanc_data_{lanc_id_busca}"
                                )

                            status_atual = str(atual.get("conferencia", "LANÇADO") or "LANÇADO").upper()
                            desc_erro_atual = str(atual.get("descricao_erro", "") or "")
                            if desc_erro_atual.lower() in VALORES_INVALIDOS_ALUNA:
                                desc_erro_atual = ""

                            novo_status = status_atual
                            nova_desc_erro = desc_erro_atual

                            if eh_admin:
                                st.markdown("**Controlo administrativo (apenas admin)**")
                                ca1, ca2 = st.columns(2)
                                with ca1:
                                    opts_s = list(
                                        dict.fromkeys(
                                            OPCOES_CONFERENCIA + ([status_atual] if status_atual else [])
                                        )
                                    )
                                    idx_s = opts_s.index(status_atual) if status_atual in opts_s else 0
                                    novo_status = st.selectbox(
                                        "Estado (OK = verde / ERRO = vermelho / LANÇADO = salmão)",
                                        opts_s,
                                        index=idx_s,
                                        key=f"edit_lanc_status_{lanc_id_busca}",
                                    )
                                    if novo_status == "OK":
                                        st.markdown(":green[**Estado selecionado: OK**]")
                                    elif novo_status == "ERRO":
                                        st.markdown(":red[**Estado selecionado: ERRO**]")
                                    elif novo_status in {"LANÇADO", "LANCADO"}:
                                        st.markdown(
                                            "<span style='background-color:#ffa07a;color:#4a150b;"
                                            "padding:2px 8px;border-radius:4px;font-weight:700;'>"
                                            "Estado selecionado: LANÇADO</span>",
                                            unsafe_allow_html=True,
                                        )
                                with ca2:
                                    nova_desc_erro = st.text_input(
                                        "Descrição do erro",
                                        value=desc_erro_atual,
                                        key=f"edit_lanc_desc_erro_{lanc_id_busca}",
                                    )

                            b1, b2 = st.columns(2)
                            with b1:
                                if st.button(
                                    "Guardar alterações",
                                    type="primary",
                                    key=f"btn_atualizar_lanc_{lanc_id_busca}",
                                ):
                                    payload_upd: dict[str, object] = {
                                        "data": nova_data.strftime("%Y-%m-%d"),
                                        "tipo": novo_tipo,
                                        "origem": nova_origem,
                                        "forma_pagamento": nova_forma,
                                        "valor": float(novo_valor),
                                        "descricao": nova_desc.strip() or None,
                                    }
                                    diffs = []
                                    if data_atual.strftime("%Y-%m-%d") != payload_upd["data"]:
                                        diffs.append(
                                            f"data: {data_atual.strftime('%d/%m/%Y')} -> {nova_data.strftime('%d/%m/%Y')}"
                                        )
                                    if tipo_atual != novo_tipo:
                                        diffs.append(f"tipo: {tipo_atual} -> {novo_tipo}")
                                    if origem_atual != nova_origem:
                                        diffs.append(f"origem: {origem_atual} -> {nova_origem}")
                                    if forma_atual != nova_forma:
                                        diffs.append(f"pagamento: {forma_atual} -> {nova_forma}")
                                    if round(valor_atual, 2) != round(float(novo_valor), 2):
                                        diffs.append(
                                            f"valor: {formatar_moeda(valor_atual)} -> {formatar_moeda(float(novo_valor))}"
                                        )
                                    if desc_atual.strip() != (nova_desc.strip() or ""):
                                        diffs.append(
                                            f"descrição: '{desc_atual.strip()}' -> '{nova_desc.strip()}'"
                                        )

                                    if eh_admin:
                                        payload_upd["conferencia"] = novo_status
                                        payload_upd["descricao_erro"] = nova_desc_erro.strip() or None
                                        if status_atual != novo_status:
                                            diffs.append(f"estado: {status_atual} -> {novo_status}")
                                        if desc_erro_atual.strip() != (nova_desc_erro.strip() or ""):
                                            diffs.append(
                                                f"descrição_erro: '{desc_erro_atual.strip()}' -> '{nova_desc_erro.strip()}'"
                                            )

                                    try:
                                        resp_upd = (
                                            sb.table("lancamentos")
                                            .update(payload_upd)
                                            .eq("id", lanc_id_busca)
                                            .execute()
                                        )
                                        if not resp_upd.data:
                                            st.error(
                                                f"Nenhuma linha do lançamento #{lanc_id_busca} foi alterada (verifique a política RLS de UPDATE no Supabase)."
                                            )
                                        else:
                                            titulo_snap = montar_titulo_lancamento(atual, mapa_id_aluna)
                                            registrar_auditoria(
                                                sb=sb,
                                                lancamento_id=lanc_id_busca,
                                                titulo_snapshot=titulo_snap,
                                                acao="EDITAR",
                                                usuario=usuario_atual,
                                                resumo_alteracoes="; ".join(diffs)
                                                if diffs
                                                else "Guardado sem alteração de campos",
                                            )
                                            st.session_state["lanc_feedback"] = (
                                                f"Lançamento #{lanc_id_busca} atualizado."
                                            )
                                            st.cache_data.clear()
                                            st.rerun()
                                    except Exception as exc:
                                        st.error(f"Falha ao atualizar: {exc}")

                            with b2:
                                confirmar_exc = st.checkbox(
                                    "Confirmar exclusão definitiva",
                                    key=f"chk_exc_lanc_{lanc_id_busca}",
                                )
                                if st.button(
                                    "Excluir lançamento", key=f"btn_excluir_lanc_{lanc_id_busca}"
                                ):
                                    if not confirmar_exc:
                                        st.warning("Marque a confirmação antes de excluir.")
                                    else:
                                        try:
                                            titulo_snap = montar_titulo_lancamento(atual, mapa_id_aluna)
                                            resp_del = (
                                                sb.table("lancamentos")
                                                .delete()
                                                .eq("id", lanc_id_busca)
                                                .execute()
                                            )
                                            if not resp_del.data:
                                                st.error(
                                                    f"Nenhuma linha do lançamento #{lanc_id_busca} foi excluída (verifique a política RLS de DELETE no Supabase)."
                                                )
                                            else:
                                                registrar_auditoria(
                                                    sb=sb,
                                                    lancamento_id=lanc_id_busca,
                                                    titulo_snapshot=titulo_snap,
                                                    acao="EXCLUIR",
                                                    usuario=usuario_atual,
                                                    resumo_alteracoes="Registo excluído definitivamente",
                                                )
                                                st.session_state["lanc_feedback"] = (
                                                    f"Lançamento #{lanc_id_busca} excluído."
                                                )
                                                st.cache_data.clear()
                                                st.rerun()
                                        except Exception as exc:
                                            st.error(f"Falha ao excluir: {exc}")

            elif painel_ativo == "historico":
                with st.container(border=True):
                    st.markdown("#### Histórico de modificações (pesquisar por ID ou título)")
                    if df_auditoria.empty:
                        st.info("Ainda não há registos de auditoria (ou a tabela ainda não foi criada).")
                    else:
                        busca_hist = (
                            st.text_input(
                                "Pesquisar no histórico (ID, nome da aluna, descrição ou utilizador)",
                                key="filtro_hist_busca",
                            )
                            .strip()
                            .lower()
                        )

                        df_h = df_auditoria.copy()
                        if "alterado_em" in df_h.columns:
                            df_h = df_h.sort_values(by="alterado_em", ascending=False)

                        if busca_hist:
                            cols_h = [
                                c
                                for c in (
                                    "lancamento_id",
                                    "titulo_snapshot",
                                    "acao",
                                    "usuario",
                                    "resumo_alteracoes",
                                )
                                if c in df_h.columns
                            ]
                            if cols_h:
                                mask_h = pd.Series(False, index=df_h.index)
                                for c in cols_h:
                                    mask_h = mask_h | df_h[c].fillna("").astype(str).str.lower().str.contains(
                                        busca_hist, regex=False
                                    )
                                df_h = df_h[mask_h]

                        cols_ordem = [
                            c
                            for c in (
                                "alterado_em",
                                "lancamento_id",
                                "acao",
                                "usuario",
                                "titulo_snapshot",
                                "resumo_alteracoes",
                            )
                            if c in df_h.columns
                        ]
                        df_h_exibir = df_h[cols_ordem] if cols_ordem else df_h
                        st.dataframe(
                            formatar_df_br(df_h_exibir), use_container_width=True, hide_index=True
                        )

            st.markdown("### Pesquisar lançamentos")
            df_view = df_lancamentos.copy()
            if not df_view.empty:
                nomes_resolvidos = [
                    resolver_nome_aluna_row(r.to_dict(), mapa_id_aluna) for _, r in df_view.iterrows()
                ]
                if "aluna" in df_view.columns:
                    df_view["aluna"] = nomes_resolvidos
                else:
                    df_view.insert(0, "aluna", nomes_resolvidos)

                if "categoria_id" in df_view.columns:
                    ids_c = pd.to_numeric(df_view["categoria_id"], errors="coerce")
                    nomes_c = ids_c.map(mapa_id_cat).fillna("")
                    if "categoria_nome_outros" in df_view.columns:
                        outros_c = df_view["categoria_nome_outros"].fillna("").astype(str).str.strip()
                        nomes_c = nomes_c.where(nomes_c != "", outros_c)
                    if "categoria" in df_view.columns:
                        cat_txt = df_view["categoria"].fillna("").astype(str).str.strip()
                        nomes_c = nomes_c.where(nomes_c != "", cat_txt)
                    df_view.insert(1, "categoria_resolvida", nomes_c.where(nomes_c != "", "Outro"))

                f1, f2, f3, f4 = st.columns(4)
                with f1:
                    tipos_disp = ["Todos"] + (
                        sorted(df_view["tipo"].dropna().astype(str).str.upper().unique().tolist())
                        if "tipo" in df_view.columns
                        else []
                    )
                    filtro_tipo = st.selectbox("Tipo", tipos_disp, key="filtro_lanc_tipo")

                with f2:
                    origens_disp = ["Todos"] + (
                        sorted(df_view["origem"].dropna().astype(str).str.upper().unique().tolist())
                        if "origem" in df_view.columns
                        else []
                    )
                    filtro_origem = st.selectbox("Origem", origens_disp, key="filtro_lanc_origem")

                with f3:
                    meses_disp = (
                        obter_opcoes_mes_ano(df_view["data"])
                        if "data" in df_view.columns
                        else ["Todos"]
                    )
                    filtro_mes = st.selectbox("Mês/Ano", meses_disp, key="filtro_lanc_mes")

                with f4:
                    busca_aluna = (
                        st.text_input(
                            "Pesquisar aluna",
                            placeholder="Ex.: Maria, Outro...",
                            key="filtro_lanc_aluna",
                        )
                        .strip()
                        .lower()
                    )

                busca_txt = (
                    st.text_input(
                        "Pesquisar descrição / categoria",
                        placeholder="Ex.: ESPETACULO, PIX, TELAO...",
                        key="filtro_lanc_busca",
                    )
                    .strip()
                    .lower()
                )

                if filtro_tipo != "Todos" and "tipo" in df_view.columns:
                    df_view = df_view[df_view["tipo"].astype(str).str.upper() == filtro_tipo]
                if filtro_origem != "Todos" and "origem" in df_view.columns:
                    df_view = df_view[df_view["origem"].astype(str).str.upper() == filtro_origem]
                if filtro_mes != "Todos" and "data" in df_view.columns:
                    dt_f = parse_datas_seguro(df_view["data"])
                    if filtro_mes == "Sem data":
                        df_view = df_view[dt_f.isna()]
                    else:
                        df_view = df_view[dt_f.dt.strftime("%m/%Y") == filtro_mes]
                if busca_aluna:
                    cols_aluna = [
                        c for c in ("aluna", "aluna_nome_outros", "responsavel_aluna") if c in df_view.columns
                    ]
                    if cols_aluna:
                        mask_a = pd.Series(False, index=df_view.index)
                        for c in cols_aluna:
                            serie_a = normalizar_aluna_serie(df_view[c], fallback="Outro").str.lower()
                            mask_a = mask_a | serie_a.str.contains(busca_aluna, regex=False)
                        df_view = df_view[mask_a]
                if busca_txt:
                    cols_busca = [
                        c
                        for c in ("categoria_resolvida", "categoria", "descricao", "forma_pagamento")
                        if c in df_view.columns
                    ]
                    if cols_busca:
                        mask_b = pd.Series(False, index=df_view.index)
                        for c in cols_busca:
                            mask_b = mask_b | df_view[c].fillna("").astype(str).str.lower().str.contains(
                                busca_txt, regex=False
                            )
                        df_view = df_view[mask_b]

            renderizar_tabela_lancamentos(df_view, eh_admin=eh_admin)

        elif pagina == "Inserir aluna":
            st.subheader("Inserir aluna")

            st.session_state.setdefault("aluna_painel_ativo", None)
            col_a1, col_a2 = st.columns(2)
            for chave_a, rotulo_a, col_a in [
                ("registar", "➕ Registar aluna", col_a1),
                ("excluir", "🗑️ Excluir aluna", col_a2),
            ]:
                with col_a:
                    ativo_a = st.session_state["aluna_painel_ativo"] == chave_a
                    if st.button(
                        rotulo_a,
                        key=f"btn_painel_aluna_{chave_a}",
                        type="primary" if ativo_a else "secondary",
                        use_container_width=True,
                    ):
                        st.session_state["aluna_painel_ativo"] = None if ativo_a else chave_a
                        st.rerun()

            painel_aluna = st.session_state["aluna_painel_ativo"]

            if painel_aluna == "registar":
                with st.container(border=True):
                    st.markdown("#### Registar aluna")
                    nome = st.text_input("Nome da aluna")
                    ativa = st.checkbox("Ativa", value=True)
                    if st.button("Guardar aluna", type="primary"):
                        if not nome.strip():
                            st.warning("Informe o nome da aluna.")
                        else:
                            try:
                                sb.table("alunas").insert({"nome": nome.strip(), "ativa": ativa}).execute()
                                st.success("Aluna registada.")
                                st.cache_data.clear()
                                st.rerun()
                            except Exception as exc:
                                st.error(f"Falha ao registar: {exc}")

            elif painel_aluna == "excluir":
                with st.container(border=True):
                    st.markdown("#### Excluir aluna")
                    if not df_alunas.empty and "id" in df_alunas.columns and "nome" in df_alunas.columns:
                        opcoes_alunas_exc = {
                            f"#{int(r['id'])} — {normalizar_texto_aluna(r.get('nome', ''), fallback='Outro')}": int(r["id"])
                            for _, r in df_alunas.iterrows()
                            if pd.notna(r.get("id"))
                        }
                        rotulo_aluna_exc = st.selectbox(
                            "Escolha a aluna para excluir",
                            options=list(opcoes_alunas_exc.keys()),
                            index=None,
                            placeholder="Digite para pesquisar...",
                            key="exc_aluna_select",
                        )
                        if rotulo_aluna_exc:
                            aluna_id_exc = opcoes_alunas_exc[rotulo_aluna_exc]
                            qtd_lanc_aluna = 0
                            if not df_lancamentos.empty and "aluna_id" in df_lancamentos.columns:
                                ids_l = pd.to_numeric(df_lancamentos["aluna_id"], errors="coerce")
                                qtd_lanc_aluna = int((ids_l == aluna_id_exc).sum())
                            if qtd_lanc_aluna > 0:
                                st.warning(
                                    f"Esta aluna possui {qtd_lanc_aluna} lançamento(s) associado(s). "
                                    "Se a base de dados bloquear FK, remova ou reatribua os lançamentos antes."
                                )
                            conf_aluna = st.checkbox(
                                "Confirmar exclusão definitiva da aluna",
                                key="chk_exc_aluna",
                            )
                            if st.button("Excluir aluna", key="btn_exc_aluna"):
                                if not conf_aluna:
                                    st.warning("Marque a confirmação antes de excluir.")
                                else:
                                    try:
                                        resp_del = (
                                            sb.table("alunas")
                                            .delete()
                                            .eq("id", aluna_id_exc)
                                            .execute()
                                        )
                                        if not resp_del.data:
                                            st.error(
                                                "Nenhuma aluna foi excluída (verifique RLS/FK no Supabase)."
                                            )
                                        else:
                                            registrar_auditoria(
                                                sb=sb,
                                                lancamento_id=None,
                                                titulo_snapshot=rotulo_aluna_exc,
                                                acao="EXCLUIR",
                                                usuario=usuario_atual,
                                                resumo_alteracoes=f"Aluna excluída: {rotulo_aluna_exc}",
                                            )
                                            st.success("Aluna excluída.")
                                            st.cache_data.clear()
                                            st.rerun()
                                    except Exception as exc:
                                        st.error(f"Falha ao excluir aluna: {exc}")
                    else:
                        st.info("Nenhuma aluna registada para excluir.")

            renderizar_comparador_sisdanca(df_alunas_sistema=df_alunas, sb=sb)

            st.markdown("### Alunas registadas")
            st.dataframe(formatar_df_br(df_alunas), use_container_width=True, hide_index=True)

        elif pagina == "Inserir categoria":
            st.subheader("Inserir categoria")

            st.session_state.setdefault("cat_painel_ativo", None)
            col_c1, col_c2 = st.columns(2)
            for chave_c, rotulo_c, col_c in [
                ("nova", "➕ Nova categoria", col_c1),
                ("excluir", "🗑️ Excluir categoria", col_c2),
            ]:
                with col_c:
                    ativo_c = st.session_state["cat_painel_ativo"] == chave_c
                    if st.button(
                        rotulo_c,
                        key=f"btn_painel_cat_{chave_c}",
                        type="primary" if ativo_c else "secondary",
                        use_container_width=True,
                    ):
                        st.session_state["cat_painel_ativo"] = None if ativo_c else chave_c
                        st.rerun()

            painel_cat = st.session_state["cat_painel_ativo"]

            if painel_cat == "nova":
                with st.container(border=True):
                    st.markdown("#### Nova categoria")
                    nome_cat = st.text_input("Nome da categoria")
                    tipo_cat = st.selectbox("Tipo", ["ENTRADA", "SAIDA"])
                    if st.button("Guardar categoria", type="primary"):
                        if not nome_cat.strip():
                            st.warning("Informe o nome da categoria.")
                        else:
                            try:
                                sb.table("categorias").insert(
                                    {"nome": nome_cat.strip(), "tipo": tipo_cat}
                                ).execute()
                                st.success("Categoria guardada.")
                                st.cache_data.clear()
                                st.rerun()
                            except Exception as exc:
                                st.error(f"Falha ao guardar: {exc}")

            elif painel_cat == "excluir":
                with st.container(border=True):
                    st.markdown("#### Excluir categoria")
                    if not df_categorias.empty and "id" in df_categorias.columns and "nome" in df_categorias.columns:
                        opcoes_cat_exc = {
                            f"#{int(r['id'])} — {str(r.get('nome', '')).strip()} ({str(r.get('tipo', '')).strip()})": int(r["id"])
                            for _, r in df_categorias.iterrows()
                            if pd.notna(r.get("id"))
                        }
                        rotulo_cat_exc = st.selectbox(
                            "Escolha a categoria para excluir",
                            options=list(opcoes_cat_exc.keys()),
                            index=None,
                            placeholder="Digite para pesquisar...",
                            key="exc_cat_select",
                        )
                        if rotulo_cat_exc:
                            cat_id_exc = opcoes_cat_exc[rotulo_cat_exc]
                            qtd_lanc_cat = 0
                            if not df_lancamentos.empty and "categoria_id" in df_lancamentos.columns:
                                ids_c = pd.to_numeric(df_lancamentos["categoria_id"], errors="coerce")
                                qtd_lanc_cat = int((ids_c == cat_id_exc).sum())
                            if qtd_lanc_cat > 0:
                                st.warning(
                                    f"Esta categoria possui {qtd_lanc_cat} lançamento(s) associado(s). "
                                    "Se a base de dados bloquear FK, reatribua os lançamentos antes."
                                )
                            conf_cat = st.checkbox(
                                "Confirmar exclusão definitiva da categoria",
                                key="chk_exc_cat",
                            )
                            if st.button("Excluir categoria", key="btn_exc_cat"):
                                if not conf_cat:
                                    st.warning("Marque a confirmação antes de excluir.")
                                else:
                                    try:
                                        resp_del = (
                                            sb.table("categorias")
                                            .delete()
                                            .eq("id", cat_id_exc)
                                            .execute()
                                        )
                                        if not resp_del.data:
                                            st.error(
                                                "Nenhuma categoria foi excluída (verifique RLS/FK no Supabase)."
                                            )
                                        else:
                                            registrar_auditoria(
                                                sb=sb,
                                                lancamento_id=None,
                                                titulo_snapshot=rotulo_cat_exc,
                                                acao="EXCLUIR",
                                                usuario=usuario_atual,
                                                resumo_alteracoes=f"Categoria excluída: {rotulo_cat_exc}",
                                            )
                                            st.success("Categoria excluída.")
                                            st.cache_data.clear()
                                            st.rerun()
                                    except Exception as exc:
                                        st.error(f"Falha ao excluir categoria: {exc}")
                    else:
                        st.info("Nenhuma categoria registada para excluir.")

            st.markdown("### Categorias registadas")
            st.dataframe(formatar_df_br(df_categorias), use_container_width=True, hide_index=True)

        elif pagina == "Conferência":
            st.subheader("Conferência, Conciliação SisBank e Exportação")

            tab1, tab2, tab3, tab4, tab5 = st.tabs(
                ["Conciliação SisBank", "Lançamentos", "Alunas", "Categorias", "Histórico"]
            )

            df_conc_final = pd.DataFrame()
            df_comp_op_export = pd.DataFrame()

            with tab1:
                st.write(
                    "Escolha o mês/ano e envie o relatório PDF (`pagamento_por_dia.pdf`) "
                    "ou folha de cálculo (.csv, .xlsx ou .xls, incluindo `fluxo_caixa.xls`) para comparar."
                )

                with st.expander(
                    "⚡ Gerar / sincronizar transferências SisBank retroativas (fechamento do mês)",
                    expanded=True,
                ):
                    meses_retro = (
                        obter_opcoes_mes_ano(df_lancamentos["data"])
                        if not df_lancamentos.empty and "data" in df_lancamentos.columns
                        else ["Todos"]
                    )
                    default_idx = meses_retro.index("10/2026") if "10/2026" in meses_retro else 0
                    mes_retro = st.selectbox(
                        "Mês/Ano para retroagir", meses_retro, index=default_idx, key="retro_mes_sb"
                    )

                    dias_alvo = listar_dias_sisbank_periodo(df_lancamentos, mes_retro)
                    if not dias_alvo:
                        st.info("Nenhum dia com lançamentos SISBANK encontrado para esse recorte.")
                    else:
                        linhas_previa = []
                        for d_iso in dias_alvo:
                            res_d = calcular_resumo_dia_sisbank(df_lancamentos, d_iso)
                            t_ent, t_sai = calcular_transf_automatica_dia(df_lancamentos, d_iso)
                            linhas_previa.append(
                                {
                                    "data": datetime.strptime(d_iso, "%Y-%m-%d").strftime("%d/%m/%Y"),
                                    "ent_sb_op": res_d["entradas_sisbank_operacionais"],
                                    "sai_sb_op": res_d["saidas_sisbank_operacionais"],
                                    "transf_ent_gerar": t_ent,
                                    "transf_sai_gerar": t_sai,
                                    "transf_ent_atual": res_d["linhas_transf_entrada_registradas"],
                                    "transf_sai_atual": res_d["linhas_transf_saida_registradas"],
                                }
                            )
                        st.dataframe(
                            formatar_df_br(pd.DataFrame(linhas_previa)),
                            use_container_width=True,
                            hide_index=True,
                        )

                        if st.button(
                            f"Gerar/atualizar transferências de {len(dias_alvo)} dia(s) em {mes_retro}",
                            type="primary",
                            key="btn_gerar_retro_sb",
                        ):
                            ok_qtd, err_list = sincronizar_transferencias_lote(
                                sb, df_lancamentos, dias_alvo, usuario_atual
                            )
                            st.cache_data.clear()
                            if err_list:
                                st.warning(
                                    f"Sincronizados {ok_qtd} dia(s) com avisos: {' | '.join(err_list)}"
                                )
                            else:
                                st.success(
                                    f"Transferências retroativas sincronizadas em {ok_qtd} dia(s) de {mes_retro}."
                                )
                            st.rerun()

                meses_conf = (
                    obter_opcoes_mes_ano(df_lancamentos["data"])
                    if not df_lancamentos.empty and "data" in df_lancamentos.columns
                    else ["Todos"]
                )

                col_f1, col_f2 = st.columns(2)
                with col_f1:
                    mes_conf = st.selectbox("Mês/Ano para comparar", meses_conf, key="conf_mes_ano")
                with col_f2:
                    busca_aluna_conf = (
                        st.text_input(
                            "Pesquisar aluna na conferência",
                            placeholder="Ex.: Maria, Outro...",
                            key="conf_busca_aluna",
                        )
                        .strip()
                        .lower()
                    )

                arquivo_ext = st.file_uploader(
                    "Relatório PDF ou Extrato / Folha para comparar",
                    type=["pdf", "csv", "xlsx", "xls"],
                    key="upload_extrato_sisbank",
                )

                col_cfg1, col_cfg2, col_cfg3 = st.columns(3)
                with col_cfg1:
                    base_origens = st.selectbox(
                        "Cruzar sistema com",
                        ["TODOS", "MANUAL"],
                        key="conc_base_origens",
                    )
                with col_cfg2:
                    janela_dias = int(
                        st.number_input("Tolerância de data (± dias)", min_value=0, max_value=10, value=1)
                    )
                with col_cfg3:
                    tol_valor = float(
                        st.number_input(
                            "Tolerância de valor (R$)", min_value=0.0, max_value=5.0, value=0.01, step=0.01
                        )
                    )

                if arquivo_ext is not None:
                    nome_arq = arquivo_ext.name.lower()

                    if nome_arq.endswith(".pdf"):
                        try:
                            df_pdf = parse_pagamento_por_dia_pdf(arquivo_ext)
                        except Exception as exc:
                            st.error(f"Falha ao ler o PDF: {exc}")
                            df_pdf = pd.DataFrame()

                        if df_pdf.empty:
                            st.warning(
                                "Nenhuma linha operacional foi reconhecida no PDF (ou todas eram transferências)."
                            )
                            amostra_pdf = extrair_linhas_brutas_pdf(arquivo_ext, max_linhas=30)
                            if amostra_pdf:
                                with st.expander("Prévia bruta do PDF (diagnóstico)"):
                                    st.code("\n".join(amostra_pdf), language="text")
                        else:
                            if mes_conf != "Todos":
                                if mes_conf == "Sem data":
                                    df_pdf = df_pdf[df_pdf["data_dt"].isna()].copy()
                                else:
                                    df_pdf = df_pdf[
                                        df_pdf["data_dt"].dt.strftime("%m/%Y") == mes_conf
                                    ].copy()

                            if busca_aluna_conf:
                                df_pdf = df_pdf[
                                    df_pdf["aluno"]
                                    .fillna("")
                                    .astype(str)
                                    .str.lower()
                                    .str.contains(busca_aluna_conf, regex=False)
                                ].copy()

                            df_sis = df_lancamentos.copy()
                            if not df_sis.empty:
                                df_sis["data_dt"] = parse_datas_seguro(
                                    df_sis.get("data", pd.Series("", index=df_sis.index))
                                )
                                if mes_conf != "Todos":
                                    if mes_conf == "Sem data":
                                        df_sis = df_sis[df_sis["data_dt"].isna()].copy()
                                    else:
                                        df_sis = df_sis[
                                            df_sis["data_dt"].dt.strftime("%m/%Y") == mes_conf
                                        ].copy()

                                if base_origens == "MANUAL" and "origem" in df_sis.columns:
                                    df_sis = df_sis[
                                        df_sis["origem"].fillna("").astype(str).str.upper() == "MANUAL"
                                    ].copy()

                                df_sis["_aluna_norm"] = [
                                    resolver_nome_aluna_row(r.to_dict(), mapa_id_aluna)
                                    for _, r in df_sis.iterrows()
                                ]
                                if busca_aluna_conf:
                                    df_sis = df_sis[
                                        df_sis["_aluna_norm"]
                                        .str.lower()
                                        .str.contains(busca_aluna_conf, regex=False)
                                    ].copy()

                                df_sis["_val"] = pd.to_numeric(
                                    df_sis.get("valor"), errors="coerce"
                                ).fillna(0.0).abs()
                                df_sis["_tipo"] = (
                                    df_sis.get("tipo", pd.Series("", index=df_sis.index))
                                    .fillna("")
                                    .astype(str)
                                    .str.upper()
                                    .str.strip()
                                )
                                txt_sis_ref = (
                                    df_sis.get("categoria", pd.Series("", index=df_sis.index))
                                    .fillna("")
                                    .astype(str)
                                    + " "
                                    + df_sis.get("descricao", pd.Series("", index=df_sis.index))
                                    .fillna("")
                                    .astype(str)
                                    + " "
                                    + df_sis.get("forma_pagamento", pd.Series("", index=df_sis.index))
                                    .fillna("")
                                    .astype(str)
                                )
                                mask_sis_transf = txt_sis_ref.apply(_tem_transf) | (
                                    df_sis.get("categoria", pd.Series("", index=df_sis.index))
                                    .fillna("")
                                    .astype(str)
                                    .str.upper()
                                    .str.strip()
                                    == CATEGORIA_TRANSF_SISBANK
                                )
                                df_sis = df_sis[~mask_sis_transf].copy()
                            else:
                                df_sis = pd.DataFrame(columns=["data_dt", "_val", "_tipo"])

                            ent_pdf = _agrupar_por_data_dt(
                                df_pdf[df_pdf["tipo"] == "ENTRADA"], "valor"
                            )
                            sai_pdf = _agrupar_por_data_dt(
                                df_pdf[df_pdf["tipo"] == "SAIDA"], "valor"
                            )
                            ent_sis = _agrupar_por_data_dt(
                                df_sis[df_sis["_tipo"] == "ENTRADA"], "_val"
                            )
                            sai_sis = _agrupar_por_data_dt(
                                df_sis[df_sis["_tipo"] == "SAIDA"], "_val"
                            )

                            comp_op = (
                                pd.DataFrame(
                                    {
                                        "ent_pdf": ent_pdf,
                                        "ent_sis": ent_sis,
                                        "sai_pdf": sai_pdf,
                                        "sai_sis": sai_sis,
                                    }
                                )
                                .fillna(0.0)
                                .reset_index()
                            )
                            if "index" in comp_op.columns and "data_dt" not in comp_op.columns:
                                comp_op = comp_op.rename(columns={"index": "data_dt"})

                            if comp_op.empty or "data_dt" not in comp_op.columns:
                                st.info("Sem linhas operacionais para comparar no período.")
                            else:
                                comp_op["data_dt"] = pd.to_datetime(comp_op["data_dt"], errors="coerce")
                                comp_op = comp_op.sort_values("data_dt")
                                comp_op["dif_ent"] = comp_op["ent_sis"] - comp_op["ent_pdf"]
                                comp_op["dif_sai"] = comp_op["sai_sis"] - comp_op["sai_pdf"]
                                comp_op["dif_liq"] = (
                                    comp_op["ent_sis"] - comp_op["sai_sis"]
                                ) - (comp_op["ent_pdf"] - comp_op["sai_pdf"])
                                comp_op["status"] = np.where(
                                    (comp_op["dif_ent"].abs() <= tol_valor)
                                    & (comp_op["dif_sai"].abs() <= tol_valor),
                                    "OK",
                                    "DIVERGENTE",
                                )
                                comp_op["data"] = comp_op["data_dt"].dt.strftime("%d/%m/%Y")

                                cols_comp = [
                                    "data",
                                    "ent_pdf",
                                    "ent_sis",
                                    "dif_ent",
                                    "sai_pdf",
                                    "sai_sis",
                                    "dif_sai",
                                    "dif_liq",
                                    "status",
                                ]
                                df_comp_op_export = comp_op[cols_comp].copy()

                                st.markdown("### Conferência diária operacional (sem transferências)")
                                st.dataframe(
                                    formatar_df_br(df_comp_op_export),
                                    use_container_width=True,
                                    hide_index=True,
                                )

                                divergentes = comp_op[comp_op["status"] == "DIVERGENTE"]
                                if not divergentes.empty:
                                    st.markdown("### Detalhes dos dias DIVERGENTE (clique para abrir)")
                                    st.caption(
                                        "Linhas destacadas a **verde claro e negrito** existem apenas num dos lados (PDF ou Sistema) para o mesmo tipo e valor."
                                    )
                                    chave_div_ativa = "conf_dia_divergente_ativo"
                                    dias_div_lista = divergentes["data"].tolist()

                                    cols_btns = st.columns(min(len(dias_div_lista), 5))
                                    for idx_d, dia_str in enumerate(dias_div_lista):
                                        with cols_btns[idx_d % len(cols_btns)]:
                                            ativo = st.session_state.get(chave_div_ativa) == dia_str
                                            if st.button(
                                                f"🔴 {dia_str} — DIVERGENTE",
                                                key=f"btn_div_{dia_str}",
                                                type="primary" if ativo else "secondary",
                                                use_container_width=True,
                                            ):
                                                st.session_state[chave_div_ativa] = (
                                                    None if ativo else dia_str
                                                )
                                                st.rerun()

                                    for _, row_div in divergentes.iterrows():
                                        dia_str = row_div["data"]
                                        dt_ref = row_div["data_dt"]
                                        expandido = st.session_state.get(chave_div_ativa) == dia_str
                                        titulo_exp = (
                                            f"{dia_str} — DIVERGENTE | "
                                            f"dif_ent: {formatar_moeda(float(row_div['dif_ent']))} | "
                                            f"dif_sai: {formatar_moeda(float(row_div['dif_sai']))} | "
                                            f"dif_liq: {formatar_moeda(float(row_div['dif_liq']))}"
                                        )
                                        with st.expander(titulo_exp, expanded=expandido):
                                            m_d1, m_d2, m_d3 = st.columns(3)
                                            m_d1.metric(
                                                "Dif. Entradas (Sis - PDF)",
                                                formatar_moeda(float(row_div["dif_ent"])),
                                                delta=f"PDF {formatar_moeda(float(row_div['ent_pdf']))} | Sis {formatar_moeda(float(row_div['ent_sis']))}",
                                            )
                                            m_d2.metric(
                                                "Dif. Saídas (Sis - PDF)",
                                                formatar_moeda(float(row_div["dif_sai"])),
                                                delta=f"PDF {formatar_moeda(float(row_div['sai_pdf']))} | Sis {formatar_moeda(float(row_div['sai_sis']))}",
                                            )
                                            m_d3.metric(
                                                "Dif. Líquida",
                                                formatar_moeda(float(row_div["dif_liq"])),
                                            )

                                            df_pdf_dia = df_pdf[df_pdf["data_dt"] == dt_ref].copy()
                                            if df_sis.empty or "data_dt" not in df_sis.columns:
                                                df_sis_dia = pd.DataFrame()
                                            else:
                                                df_sis_dia = df_sis[df_sis["data_dt"] == dt_ref].copy()

                                            mask_pdf_excl, mask_sis_excl = _marcar_linhas_exclusivas(
                                                df_pdf_dia,
                                                df_sis_dia,
                                                col_tipo_a="tipo",
                                                col_val_a="valor",
                                                col_tipo_b="_tipo",
                                                col_val_b="_val",
                                                tol_valor=tol_valor,
                                            )

                                            col_pdf_d, col_sis_d = st.columns(2)
                                            with col_pdf_d:
                                                st.markdown("**PDF (sem transferências)**")
                                                if df_pdf_dia.empty:
                                                    st.info("Sem linhas no PDF para este dia.")
                                                else:
                                                    df_pdf_fmt = formatar_df_br(
                                                        df_pdf_dia[
                                                            ["tipo", "referencia", "forma", "valor"]
                                                        ]
                                                    )
                                                    renderizar_tabela_destaque_exclusivos(
                                                        df_pdf_fmt, mask_pdf_excl
                                                    )
                                            with col_sis_d:
                                                st.markdown("**Sistema**")
                                                if df_sis_dia.empty:
                                                    st.info("Sem lançamentos no sistema para este dia.")
                                                else:
                                                    cols_s_dia = [
                                                        c
                                                        for c in (
                                                            "id",
                                                            "tipo",
                                                            "origem",
                                                            "_aluna_norm",
                                                            "categoria",
                                                            "descricao",
                                                            "valor",
                                                        )
                                                        if c in df_sis_dia.columns
                                                    ]
                                                    df_sis_fmt = formatar_df_br(
                                                        df_sis_dia[cols_s_dia].rename(
                                                            columns={"_aluna_norm": "aluna"}
                                                        )
                                                    )
                                                    renderizar_tabela_destaque_exclusivos(
                                                        df_sis_fmt, mask_sis_excl
                                                    )

                            with st.expander("Diagnóstico de linhas operacionais do PDF"):
                                st.caption(f"PDF operacionais: {len(df_pdf)}")
                                st.dataframe(
                                    df_pdf[["data_dt", "tipo", "referencia", "forma", "valor"]],
                                    use_container_width=True,
                                    hide_index=True,
                                )

                    else:
                        try:
                            df_ext = ler_extrato_upload(arquivo_ext)
                        except Exception as exc:
                            st.error(f"Falha ao ler o ficheiro: {exc}")
                            df_ext = pd.DataFrame()

                        if not df_ext.empty:
                            if eh_planilha_fluxo_caixa_diario(df_ext):
                                st.info(
                                    "Formato **Fluxo de Caixa diário** detectado — "
                                    "comparando totais operacionais por dia (transferências SisBank excluídas do sistema)."
                                )
                                df_fc = parse_fluxo_caixa_diario(df_ext)

                                if mes_conf != "Todos":
                                    if mes_conf == "Sem data":
                                        df_fc = df_fc[df_fc["data_dt"].isna()].copy()
                                    else:
                                        df_fc = df_fc[
                                            df_fc["data_dt"].dt.strftime("%m/%Y") == mes_conf
                                        ].copy()

                                df_sis = df_lancamentos.copy()
                                if not df_sis.empty:
                                    df_sis["data_dt"] = parse_datas_seguro(
                                        df_sis.get("data", pd.Series("", index=df_sis.index))
                                    )
                                    if mes_conf != "Todos":
                                        if mes_conf == "Sem data":
                                            df_sis = df_sis[df_sis["data_dt"].isna()].copy()
                                        else:
                                            df_sis = df_sis[
                                                df_sis["data_dt"].dt.strftime("%m/%Y") == mes_conf
                                            ].copy()

                                    if base_origens == "MANUAL" and "origem" in df_sis.columns:
                                        df_sis = df_sis[
                                            df_sis["origem"].fillna("").astype(str).str.upper() == "MANUAL"
                                        ].copy()

                                    df_sis["_aluna_norm"] = [
                                        resolver_nome_aluna_row(r.to_dict(), mapa_id_aluna)
                                        for _, r in df_sis.iterrows()
                                    ]
                                    if busca_aluna_conf:
                                        df_sis = df_sis[
                                            df_sis["_aluna_norm"]
                                            .str.lower()
                                            .str.contains(busca_aluna_conf, regex=False)
                                        ].copy()

                                    df_sis["_val"] = pd.to_numeric(
                                        df_sis.get("valor"), errors="coerce"
                                    ).fillna(0.0).abs()
                                    df_sis["_tipo"] = (
                                        df_sis.get("tipo", pd.Series("", index=df_sis.index))
                                        .fillna("")
                                        .astype(str)
                                        .str.upper()
                                        .str.strip()
                                    )
                                    cat_u_sis = (
                                        df_sis.get("categoria", pd.Series("", index=df_sis.index))
                                        .fillna("")
                                        .astype(str)
                                        .str.upper()
                                        .str.strip()
                                    )
                                    df_sis_op = df_sis[cat_u_sis != CATEGORIA_TRANSF_SISBANK].copy()
                                else:
                                    df_sis = pd.DataFrame(columns=["data_dt", "_val", "_tipo"])
                                    df_sis_op = df_sis.copy()

                                ent_fc = _agrupar_por_data_dt(df_fc, "ent_fc")
                                sai_fc = _agrupar_por_data_dt(df_fc, "sai_fc")
                                ent_sis = _agrupar_por_data_dt(
                                    df_sis_op[df_sis_op["_tipo"] == "ENTRADA"], "_val"
                                )
                                sai_sis = _agrupar_por_data_dt(
                                    df_sis_op[df_sis_op["_tipo"] == "SAIDA"], "_val"
                                )

                                comp_op = (
                                    pd.DataFrame(
                                        {
                                            "ent_fc": ent_fc,
                                            "ent_sis": ent_sis,
                                            "sai_fc": sai_fc,
                                            "sai_sis": sai_sis,
                                        }
                                    )
                                    .fillna(0.0)
                                    .reset_index()
                                )
                                if "index" in comp_op.columns and "data_dt" not in comp_op.columns:
                                    comp_op = comp_op.rename(columns={"index": "data_dt"})

                                if comp_op.empty or "data_dt" not in comp_op.columns:
                                    st.info("Sem linhas para comparar no período.")
                                else:
                                    comp_op["data_dt"] = pd.to_datetime(comp_op["data_dt"], errors="coerce")
                                    comp_op = comp_op.sort_values("data_dt")
                                    comp_op["dif_ent"] = comp_op["ent_sis"] - comp_op["ent_fc"]
                                    comp_op["dif_sai"] = comp_op["sai_sis"] - comp_op["sai_fc"]
                                    comp_op["dif_liq"] = (
                                        comp_op["ent_sis"] - comp_op["sai_sis"]
                                    ) - (comp_op["ent_fc"] - comp_op["sai_fc"])
                                    comp_op["status"] = np.where(
                                        (comp_op["dif_ent"].abs() <= tol_valor)
                                        & (comp_op["dif_sai"].abs() <= tol_valor),
                                        "OK",
                                        "DIVERGENTE",
                                    )
                                    comp_op["data"] = comp_op["data_dt"].dt.strftime("%d/%m/%Y")

                                    cols_comp = [
                                        "data",
                                        "ent_fc",
                                        "ent_sis",
                                        "dif_ent",
                                        "sai_fc",
                                        "sai_sis",
                                        "dif_sai",
                                        "dif_liq",
                                        "status",
                                    ]
                                    df_comp_op_export = comp_op[cols_comp].copy()

                                    st.markdown("### Conferência diária — Fluxo de Caixa vs. Sistema")
                                    st.dataframe(
                                        formatar_df_br(df_comp_op_export),
                                        use_container_width=True,
                                        hide_index=True,
                                    )

                                    divergentes = comp_op[comp_op["status"] == "DIVERGENTE"]
                                    if not divergentes.empty:
                                        st.markdown(
                                            "### Detalhes dos dias DIVERGENTE (clique para abrir)"
                                        )
                                        chave_div_fc = "conf_dia_div_fc_ativo"
                                        dias_div_fc = divergentes["data"].tolist()
                                        cols_btns_fc = st.columns(min(len(dias_div_fc), 5))
                                        for idx_d, dia_str in enumerate(dias_div_fc):
                                            with cols_btns_fc[idx_d % len(cols_btns_fc)]:
                                                ativo = st.session_state.get(chave_div_fc) == dia_str
                                                if st.button(
                                                    f"🔴 {dia_str} — DIVERGENTE",
                                                    key=f"btn_div_fc_{dia_str}",
                                                    type="primary" if ativo else "secondary",
                                                    use_container_width=True,
                                                ):
                                                    st.session_state[chave_div_fc] = (
                                                        None if ativo else dia_str
                                                    )
                                                    st.rerun()

                                        for _, row_div in divergentes.iterrows():
                                            dia_str = row_div["data"]
                                            dt_ref = row_div["data_dt"]
                                            expandido = st.session_state.get(chave_div_fc) == dia_str
                                            titulo_exp = (
                                                f"{dia_str} — DIVERGENTE | "
                                                f"dif_ent: {formatar_moeda(float(row_div['dif_ent']))} | "
                                                f"dif_sai: {formatar_moeda(float(row_div['dif_sai']))} | "
                                                f"dif_liq: {formatar_moeda(float(row_div['dif_liq']))}"
                                            )
                                            with st.expander(titulo_exp, expanded=expandido):
                                                m_d1, m_d2, m_d3 = st.columns(3)
                                                m_d1.metric(
                                                    "Dif. Entradas (Sis - Fluxo)",
                                                    formatar_moeda(float(row_div["dif_ent"])),
                                                    delta=f"Fluxo {formatar_moeda(float(row_div['ent_fc']))} | Sis {formatar_moeda(float(row_div['ent_sis']))}",
                                                )
                                                m_d2.metric(
                                                    "Dif. Saídas (Sis - Fluxo)",
                                                    formatar_moeda(float(row_div["dif_sai"])),
                                                    delta=f"Fluxo {formatar_moeda(float(row_div['sai_fc']))} | Sis {formatar_moeda(float(row_div['sai_sis']))}",
                                                )
                                                m_d3.metric(
                                                    "Dif. Líquida",
                                                    formatar_moeda(float(row_div["dif_liq"])),
                                                )

                                                df_sis_dia = (
                                                    df_sis[df_sis["data_dt"] == dt_ref].copy()
                                                    if not df_sis.empty and "data_dt" in df_sis.columns
                                                    else pd.DataFrame()
                                                )
                                                st.markdown("**Lançamentos do Sistema neste dia**")
                                                if df_sis_dia.empty:
                                                    st.info("Sem lançamentos no sistema para este dia.")
                                                else:
                                                    cols_s_dia = [
                                                        c
                                                        for c in (
                                                            "id",
                                                            "tipo",
                                                            "origem",
                                                            "_aluna_norm",
                                                            "categoria",
                                                            "descricao",
                                                            "valor",
                                                        )
                                                        if c in df_sis_dia.columns
                                                    ]
                                                    st.dataframe(
                                                        formatar_df_br(
                                                            df_sis_dia[cols_s_dia].rename(
                                                                columns={"_aluna_norm": "aluna"}
                                                            )
                                                        ),
                                                        use_container_width=True,
                                                        hide_index=True,
                                                    )
                            else:
                                cols_ext = list(df_ext.columns)
                                m1, m2, m3, m4 = st.columns(4)
                                with m1:
                                    col_data = st.selectbox("Coluna Data", cols_ext, key="ext_col_data")
                                with m2:
                                    default_val_idx = 1 if len(cols_ext) > 1 else 0
                                    col_valor = st.selectbox(
                                        "Coluna Valor", cols_ext, index=default_val_idx, key="ext_col_valor"
                                    )
                                with m3:
                                    col_desc = st.selectbox(
                                        "Coluna Descrição", ["(nenhuma)"] + cols_ext, key="ext_col_desc"
                                    )
                                with m4:
                                    col_tipo = st.selectbox(
                                        "Coluna Tipo (opcional)",
                                        ["(inferir pelo sinal)"] + cols_ext,
                                        key="ext_col_tipo",
                                    )

                                valores_raw = parse_valor_br(df_ext[col_valor])
                                datas_raw = parse_datas_seguro(df_ext[col_data])

                                if col_tipo != "(inferir pelo sinal)":
                                    tipos_ext = (
                                        df_ext[col_tipo]
                                        .fillna("")
                                        .astype(str)
                                        .str.upper()
                                        .apply(
                                            lambda x: "SAIDA"
                                            if any(k in x for k in ("SAID", "DEB", "PAG", "DÉB"))
                                            else "ENTRADA"
                                        )
                                    )
                                else:
                                    tipos_ext = np.where(valores_raw < 0, "SAIDA", "ENTRADA")

                                df_ext_norm = pd.DataFrame(
                                    {
                                        "_dt": datas_raw,
                                        "_val_abs": valores_raw.abs(),
                                        "_tipo": tipos_ext,
                                        "_desc": df_ext[col_desc].fillna("").astype(str)
                                        if col_desc != "(nenhuma)"
                                        else "",
                                    }
                                )

                                if mes_conf != "Todos":
                                    if mes_conf == "Sem data":
                                        df_ext_norm = df_ext_norm[df_ext_norm["_dt"].isna()].copy()
                                    else:
                                        df_ext_norm = df_ext_norm[
                                            df_ext_norm["_dt"].dt.strftime("%m/%Y") == mes_conf
                                        ].copy()

                                df_sis = df_lancamentos.copy()
                                if not df_sis.empty:
                                    if base_origens == "MANUAL" and "origem" in df_sis.columns:
                                        df_sis = df_sis[
                                            df_sis["origem"].fillna("").astype(str).str.upper() == "MANUAL"
                                        ]

                                    df_sis["_dt"] = parse_datas_seguro(
                                        df_sis.get("data", pd.Series("", index=df_sis.index))
                                    )
                                    if mes_conf != "Todos":
                                        if mes_conf == "Sem data":
                                            df_sis = df_sis[df_sis["_dt"].isna()].copy()
                                        else:
                                            df_sis = df_sis[
                                                df_sis["_dt"].dt.strftime("%m/%Y") == mes_conf
                                            ].copy()

                                    df_sis["_aluna_norm"] = [
                                        resolver_nome_aluna_row(r.to_dict(), mapa_id_aluna)
                                        for _, r in df_sis.iterrows()
                                    ]
                                    if busca_aluna_conf:
                                        df_sis = df_sis[
                                            df_sis["_aluna_norm"]
                                            .str.lower()
                                            .str.contains(busca_aluna_conf, regex=False)
                                        ].copy()

                                    df_sis["_val_abs"] = pd.to_numeric(
                                        df_sis.get("valor"), errors="coerce"
                                    ).fillna(0.0).abs()
                                    df_sis["_tipo"] = (
                                        df_sis.get("tipo", pd.Series("", index=df_sis.index))
                                        .fillna("")
                                        .astype(str)
                                        .str.upper()
                                    )
                                    df_sis["_titulo_curto"] = [
                                        montar_titulo_lancamento(r.to_dict(), mapa_id_aluna)
                                        for _, r in df_sis.iterrows()
                                    ]

                                    df_conc_final = conciliar_extrato(
                                        df_sistema=df_sis,
                                        df_extrato_norm=df_ext_norm,
                                        janela_dias=janela_dias,
                                        tol_valor=tol_valor,
                                    )

                                    qtd_ok = int((df_conc_final["status"] == "CONCILIADO").sum())
                                    qtd_sis = int((df_conc_final["status"] == "SO_NO_SISTEMA").sum())
                                    qtd_ext = int((df_conc_final["status"] == "SO_NO_EXTRATO").sum())

                                    k1, k2, k3 = st.columns(3)
                                    k1.metric("Conciliados", qtd_ok)
                                    k2.metric("Só no sistema", qtd_sis)
                                    k3.metric("Só no extrato", qtd_ext)

                                    filtro_conc = st.selectbox(
                                        "Mostrar",
                                        ["Todos", "SO_NO_SISTEMA", "SO_NO_EXTRATO", "CONCILIADO"],
                                        key="filtro_conc_status",
                                    )
                                    df_conc_view = (
                                        df_conc_final
                                        if filtro_conc == "Todos"
                                        else df_conc_final[df_conc_final["status"] == filtro_conc]
                                    )
                                    st.dataframe(
                                        formatar_df_br(df_conc_view),
                                        use_container_width=True,
                                        hide_index=True,
                                    )

            with tab2:
                df_tab2 = df_lancamentos.copy()
                if not df_tab2.empty:
                    nomes_t2 = [
                        resolver_nome_aluna_row(r.to_dict(), mapa_id_aluna)
                        for _, r in df_tab2.iterrows()
                    ]
                    if "aluna" in df_tab2.columns:
                        df_tab2["aluna"] = nomes_t2
                    else:
                        df_tab2.insert(1, "aluna", nomes_t2)
                renderizar_tabela_lancamentos(df_tab2, eh_admin=eh_admin)
            with tab3:
                st.dataframe(formatar_df_br(df_alunas), use_container_width=True, hide_index=True)
            with tab4:
                st.dataframe(formatar_df_br(df_categorias), use_container_width=True, hide_index=True)
            with tab5:
                st.dataframe(formatar_df_br(df_auditoria), use_container_width=True, hide_index=True)

            buffer = io.BytesIO()
            with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
                ocultar_exp = set()
                formatar_df_br(
                    df_lancamentos, ocultar_colunas=ocultar_exp, formatar_moeda_cols=False
                ).to_excel(writer, sheet_name="lancamentos", index=False)
                formatar_df_br(df_alunas, formatar_moeda_cols=False).to_excel(
                    writer, sheet_name="alunas", index=False
                )
                formatar_df_br(df_categorias, formatar_moeda_cols=False).to_excel(
                    writer, sheet_name="categorias", index=False
                )
                formatar_df_br(df_auditoria, formatar_moeda_cols=False).to_excel(
                    writer, sheet_name="historico", index=False
                )
                if not df_conc_final.empty:
                    df_conc_final.to_excel(writer, sheet_name="conciliacao", index=False)
                if not df_comp_op_export.empty:
                    df_comp_op_export.to_excel(writer, sheet_name="comparativo_diario_op", index=False)
            buffer.seek(0)

            st.download_button(
                label="Transferir conferência (.xlsx)",
                data=buffer,
                file_name="ballet_financeiro_conferencia.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
    except Exception as exc:
        st.error(f"Erro inesperado na aplicação: {exc}")
        st.exception(exc)


if __name__ == "__main__":
    main()
