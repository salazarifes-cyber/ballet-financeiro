import io
import re
import urllib.parse
from datetime import datetime, timezone
import numpy as np
import pandas as pd
import streamlit as st
from supabase import Client, create_client

ADMIN_EMAIL = "adm.bpsalazar@gmail.com"
SENHA_REGEX = re.compile(r"^(?=.*[^\d\s])[\d\S]+$")

st.set_page_config(
    page_title="Financeiro Ballet",
    page_icon="🩰",
    layout="wide",
)


def validar_senha_regra(senha: str) -> tuple[bool, str]:
    s = senha or ""
    if len(s) < 6:
        return False, "A senha deve ter pelo menos 6 caracteres (ex.: 12345a)."
    if not re.search(r"\d", s):
        return False, "A senha precisa conter números."
    if not re.search(r"[^\d\s]", s):
        return False, "A senha precisa conter pelo menos um caractere não numérico (ex.: letra ou símbolo)."
    if not SENHA_REGEX.match(s):
        return False, "A senha não pode conter espaços."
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
                sb.auth.set_session(access_token, refresh_token)
            except Exception as exc:
                st.warning(f"Sessão expirada ou inválida; faça login novamente. ({exc})")
                for k in ("sb_auth_session", "sb_user_email", "sb_user_id", "precisa_trocar_senha"):
                    st.session_state.pop(k, None)
                st.rerun()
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
            return False, "Não foi possível iniciar sessão. Verifique e-mail e senha."

        email_norm = (getattr(user, "email", None) or email.strip()).lower()
        user_meta = getattr(user, "user_metadata", None) or {}

        st.session_state["sb_auth_session"] = {
            "access_token": session.access_token,
            "refresh_token": session.refresh_token,
        }
        st.session_state["sb_user_email"] = email_norm
        st.session_state["sb_user_id"] = getattr(user, "id", "")

        sb_auth = get_supabase_authed()
        st.session_state["precisa_trocar_senha"] = verificar_precisa_trocar_senha(
            sb_auth, email_norm, user_meta
        )
        return True, "Login realizado."
    except Exception as exc:
        return False, f"Falha no login: {exc}"


def sair_sessao() -> None:
    try:
        sb = get_supabase_anon()
        sb.auth.sign_out()
    except Exception:
        pass
    for chave in ("sb_auth_session", "sb_user_email", "sb_user_id", "precisa_trocar_senha"):
        st.session_state.pop(chave, None)
    st.rerun()


def tela_troca_senha_obrigatoria(sb: Client, email_usuario: str) -> None:
    st.title("🩰 Controle Financeiro — Escola de Balé")
    st.subheader("Troca de senha obrigatória (primeiro acesso)")
    st.warning("Você entrou com a senha inicial. Defina uma nova senha para liberar o sistema.")
    st.caption(
        "Regra: pelo menos 6 caracteres, contendo números e pelo menos 1 caractere não numérico (sem espaços)."
    )

    with st.form("form_trocar_senha_primeiro_acesso"):
        nova_senha = st.text_input("Nova senha", type="password")
        confirmar_senha = st.text_input("Confirmar nova senha", type="password")
        col1, col2 = st.columns([1, 1])
        salvar = col1.form_submit_button("Salvar nova senha", type="primary")
        sair = col2.form_submit_button("Sair")

    if sair:
        sair_sessao()

    if salvar:
        if nova_senha != confirmar_senha:
            st.error("As senhas não conferem.")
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
                st.session_state["sb_auth_session"] = {
                    "access_token": session_upd.access_token,
                    "refresh_token": session_upd.refresh_token,
                }
            try:
                sb.table("solicitacoes_acesso").update(
                    {"precisa_trocar_senha": False}
                ).eq("email", email_usuario.lower()).execute()
            except Exception as exc_tbl:
                st.warning(
                    f"Senha atualizada no Auth, mas não foi possível atualizar a flag em solicitacoes_acesso: {exc_tbl}"
                )
            st.session_state["precisa_trocar_senha"] = False
            st.success("Senha atualizada com sucesso!")
            st.rerun()
        except Exception as exc:
            st.error(
                f"Falha ao atualizar senha no Supabase Auth: {exc}. "
                "Confira a política de senha em Authentication -> Providers -> Email."
            )


def montar_mailto_aprovacao(nome: str, email_solicitante: str, motivo: str) -> str:
    assunto = urllib.parse.quote(f"[Financeiro Ballet] Pedido de acesso — {email_solicitante}")
    corpo = urllib.parse.quote(
        f"Olá,\n\nFoi solicitada aprovação de acesso ao Controle Financeiro — Escola de Balé.\n"
        f"Nome: {nome}\n"
        f"E-mail: {email_solicitante}\n"
        f"Motivo/Função: {motivo or 'Não informado'}\n\n"
        f"Aprove ou negue na aba Aprovações do sistema."
    )
    return f"mailto:{ADMIN_EMAIL}?subject={assunto}&body={corpo}"


def tela_login() -> None:
    st.title("🩰 Controle Financeiro — Escola de Balé")

    tab_login, tab_solicitar = st.tabs(["Entrar", "Solicitar acesso"])

    with tab_login:
        st.subheader("Acesso de Operadores")
        st.caption("Entre com o e-mail e a senha inicial/aprovada pelo administrador.")

        with st.form("form_login_supabase"):
            email = st.text_input("E-mail", placeholder="operador@escoladebale.com.br")
            senha = st.text_input("Senha", type="password")
            entrar = st.form_submit_button("Entrar", type="primary")

        if entrar:
            if not email.strip() or not senha:
                st.warning("Informe e-mail e senha.")
                return
            ok, msg = fazer_login(email, senha)
            if ok:
                st.rerun()
            else:
                st.error(msg)

    with tab_solicitar:
        st.subheader("Pedido de cadastro / aprovação")
        st.caption(
            f"O pedido fica registado como PENDENTE e deve ser aprovado por {ADMIN_EMAIL}. "
            "Após a aprovação, você usará uma senha inicial e precisará trocá-la no 1.º login."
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
                st.warning("Preencha nome e um e-mail válido.")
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
        resp = sb.table(tabela).select("*").execute()
        dados = resp.data or []
        return pd.DataFrame(dados)
    except Exception:
        if opcional:
            return pd.DataFrame()
        raise


def formatar_moeda(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def formatar_df_br(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.copy()
    for col in out.columns:
        col_low = col.lower()
        if "alterado_em" in col_low or "criado_em" in col_low or "decidido_em" in col_low:
            parsed = pd.to_datetime(out[col], errors="coerce")
            mask = parsed.notna()
            if mask.any():
                out.loc[mask, col] = parsed.loc[mask].dt.strftime("%d/%m/%Y %H:%M:%S")
        elif "data" in col_low:
            parsed = pd.to_datetime(out[col], errors="coerce")
            mask = parsed.notna()
            if mask.any():
                out.loc[mask, col] = parsed.loc[mask].dt.strftime("%d/%m/%Y")
    return out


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
                        return max(tabelas,
