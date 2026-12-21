import io
from datetime import datetime, timezone
import numpy as np
import pandas as pd
import streamlit as st
from supabase import Client, create_client

st.set_page_config(
    page_title="Financeiro Ballet",
    page_icon="🩰",
    layout="wide",
)


def get_supabase_config() -> tuple[str, str]:
    url = str(st.secrets.get("SUPABASE_URL", "") or "").strip()
    key = str(st.secrets.get("SUPABASE_KEY", "") or "").strip()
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
            except Exception:
                pass
    return sb


def fazer_login(email: str, senha: str) -> tuple[bool, str]:
    sb = get_supabase_anon()
    try:
        resp = sb.auth.sign_in_with_password({"email": email.strip(), "password": senha})
        session = getattr(resp, "session", None)
        user = getattr(resp, "user", None)
        if not session or not user:
            return False, "Não foi possível iniciar sessão. Verifique e-mail e senha."

        st.session_state["sb_auth_session"] = {
            "access_token": session.access_token,
            "refresh_token": session.refresh_token,
        }
        st.session_state["sb_user_email"] = getattr(user, "email", None) or email.strip()
        st.session_state["sb_user_id"] = getattr(user, "id", "")
        return True, "Login realizado."
    except Exception as exc:
        return False, f"Falha no login: {exc}"


def sair_sessao() -> None:
    sb = get_supabase_anon()
    try:
        sb.auth.sign_out()
    except Exception:
        pass
    for chave in ("sb_auth_session", "sb_user_email", "sb_user_id"):
        st.session_state.pop(chave, None)
    st.rerun()


def tela_login() -> None:
    st.title("🩰 Controle Financeiro — Escola de Balé")
    st.subheader("Acesso de Operadores")
    st.caption("Entre com o e-mail e a senha cadastrados no Supabase Auth.")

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
        if "alterado_em" in col_low or "criado_em" in col_low:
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
            placeholder="Digite para buscar ou selecione...",
            accept_new_options=True,
            key=key_select,
        )
    except TypeError:
        escolha = st.selectbox(
            label,
            options=lista,
            index=None,
            placeholder="Digite para buscar ou selecione...",
            key=key_select,
        )

    if escolha == "Outros":
        texto_outros = st.text_input(placeholder_outros, key=key_outros).strip()
        return texto_outros, True

    return (escolha or "").strip(), False


def resolver_nome_aluna_row(row: dict, mapa_id_aluna: dict[int, str]) -> str:
    aluna_id = row.get("aluna_id")
    if pd.notna(aluna_id):
        try:
            nome = mapa_id_aluna.get(int(aluna_id), "").strip()
            if nome:
                return nome
        except (ValueError, TypeError):
            pass
    outros = str(row.get("aluna_nome_outros", "") or "").strip()
    if outros:
        return outros
    aluna_txt = str(row.get("aluna", "") or "").strip()
    return aluna_txt if aluna_txt else "Sem aluna"


def montar_titulo_lancamento(row: dict, mapa_id_aluna: dict[int, str]) -> str:
    lid = row.get("id", "?")
    dt_txt = str(row.get("data", "") or "")
    try:
        dt_txt = pd.to_datetime(dt_txt).strftime("%d/%m/%Y")
    except Exception:
        pass
    nome_aluna = resolver_nome_aluna_row(row, mapa_id_aluna)
    tipo_txt = str(row.get("tipo", "") or "").upper()
    val_num = float(pd.to_numeric(row.get("valor", 0), errors="coerce") or 0.0)
    desc_txt = str(row.get("descricao", "") or "").strip()
    base = f"#{lid} — {dt_txt} | {nome_aluna} | {tipo_txt} | {formatar_moeda(val_num)}"
    return f"{base} | {desc_txt}" if desc_txt else base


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
        st.warning(f"Lançamento salvo, mas não foi possível gravar o histórico: {exc}")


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


def main() -> None:
    if not st.session_state.get("sb_auth_session"):
        tela_login()
        return

    st.title("🩰 Controle Financeiro — Escola de Balé")

    sb = get_supabase_authed()
    usuario_atual = str(st.session_state.get("sb_user_email") or "Operador").strip()

    if "lanc_form_seq" not in st.session_state:
        st.session_state["lanc_form_seq"] = 0

    with st.sidebar:
        st.header("Sessão")
        st.write(f"**Operador:** {usuario_atual}")
        if st.button("Sair", use_container_width=True):
            sair_sessao()

        st.divider()
        st.header("Navegação")
        pagina = st.radio(
            "Ir para",
            ["Resumo", "Lançamentos", "Alunas", "Categorias", "Conferência"],
        )
        if st.button("Atualizar dados", use_container_width=True):
            st.cache_data.clear()
            st
