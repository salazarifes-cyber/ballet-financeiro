import io
import pandas as pd
import streamlit as st
from supabase import Client, create_client

st.set_page_config(
    page_title="Financeiro Ballet",
    page_icon="🩰",
    layout="wide",
)


@st.cache_resource
def get_supabase() -> Client:
    url = st.secrets.get("SUPABASE_URL", "")
    key = st.secrets.get("SUPABASE_KEY", "")
    if not url or not key:
        st.error("Configure SUPABASE_URL e SUPABASE_KEY em Secrets.")
        st.stop()
    return create_client(url, key)


def carregar_tabela(sb: Client, tabela: str) -> pd.DataFrame:
    resp = sb.table(tabela).select("*").execute()
    dados = resp.data or []
    return pd.DataFrame(dados)


def formatar_moeda(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def formatar_df_br(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.copy()
    for col in out.columns:
        if "data" in col.lower():
            parsed = pd.to_datetime(out[col], errors="coerce")
            mask = parsed.notna()
            if mask.any():
                out.loc[mask, col] = parsed.loc[mask].dt.strftime("%d/%m/%Y")
    return out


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


def main() -> None:
    st.title("🩰 Controle Financeiro — Escola de Balé")

    sb = get_supabase()

    with st.sidebar:
        st.header("Navegação")
        pagina = st.radio(
            "Ir para",
            ["Resumo", "Lançamentos", "Alunas", "Categorias", "Conferência"],
        )
        if st.button("Atualizar dados", use_container_width=True):
            st.cache_data.clear()
            st.rerun()

    try:
        df_alunas = carregar_tabela(sb, "alunas")
        df_categorias = carregar_tabela(sb, "categorias")
        df_lancamentos = carregar_tabela(sb, "lancamentos")
    except Exception as exc:
        st.error(f"Erro ao consultar o Supabase: {exc}")
        st.stop()

    mapa_id_aluna: dict[int, str] = {}
    if not df_alunas.empty and "id" in df_alunas.columns and "nome" in df_alunas.columns:
        for _, row in df_alunas.iterrows():
            if pd.notna(row.get("id")):
                mapa_id_aluna[int(row["id"])] = str(row.get("nome", "")).strip()

    mapa_id_cat: dict[int, str] = {}
    if not df_categorias.empty and "id" in df_categorias.columns and "nome" in df_categorias.columns:
        for _, row in df_categorias.iterrows():
            if pd.notna(row.get("id")):
                mapa_id_cat[int(row["id"])] = str(row.get("nome", "")).strip()

    if pagina == "Resumo":
        st.subheader("Resumo Geral")
        total_lanc = len(df_lancamentos)
        total_alunas = len(df_alunas)
        total_cats = len(df_categorias)

        entradas = 0.0
        saidas = 0.0
        if not df_lancamentos.empty and "valor" in df_lancamentos.columns:
            valores = pd.to_numeric(df_lancamentos["valor"], errors="coerce").fillna(0.0)
            if "tipo" in df_lancamentos.columns:
                tipos = df_lancamentos["tipo"].astype(str).str.upper().str.strip()
                entradas = float(valores[tipos == "ENTRADA"].sum())
                saidas = float(valores[tipos == "SAIDA"].sum())
            else:
                entradas = float(valores.sum())

        saldo = entradas - saidas

        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("Alunas", total_alunas)
        c2.metric("Categorias", total_cats)
        c3.metric("Entradas", formatar_moeda(entradas))
        c4.metric("Saídas", formatar_moeda(saidas))
        c5.metric("Saldo", formatar_moeda(saldo))

        st.caption(f"Total de lançamentos registados: {total_lanc}")
        st.markdown("### Últimos lançamentos")
        st.dataframe(formatar_df_br(df_lancamentos.tail(25)), use_container_width=True)

    elif pagina == "Lançamentos":
        st.subheader("Lançamentos")

        df_view = df_lancamentos.copy()
        if not df_view.empty:
            if "aluna_id" in df_view.columns:
                ids_a = pd.to_numeric(df_view["aluna_id"], errors="coerce")
                nomes_a = ids_a.map(mapa_id_aluna).fillna("")
                if "aluna_nome_outros" in df_view.columns:
                    outros_a = df_view["aluna_nome_outros"].fillna("").astype(str).str.strip()
                    nomes_a = nomes_a.where(nomes_a != "", outros_a)
                df_view.insert(0, "aluna", nomes_a.where(nomes_a != "", "—"))

            if "categoria_id" in df_view.columns:
                ids_c = pd.to_numeric(df_view["categoria_id"], errors="coerce")
                nomes_c = ids_c.map(mapa_id_cat).fillna("")
                if "categoria_nome_outros" in df_view.columns:
                    outros_c = df_view["categoria_nome_outros"].fillna("").astype(str).str.strip()
                    nomes_c = nomes_c.where(nomes_c != "", outros_c)
                df_view.insert(1, "categoria", nomes_c.where(nomes_c != "", "—"))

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
                meses_disp = ["Todos"]
                dt_serie = (
                    pd.to_datetime(df_view["data"], errors="coerce")
                    if "data" in df_view.columns
                    else pd.Series(dtype="datetime64[ns]")
                )
                if not dt_serie.empty and dt_serie.notna().any():
                    meses_disp += sorted(
                        dt_serie.dropna().dt.strftime("%m/%Y").unique().tolist(),
                        reverse=True,
                    )
                filtro_mes = st.selectbox("Mês/Ano", meses_disp, key="filtro_lanc_mes")

            with f4:
                busca_txt = (
                    st.text_input("Buscar (nome / descrição)", key="filtro_lanc_busca")
                    .strip()
                    .lower()
                )

            if filtro_tipo != "Todos" and "tipo" in df_view.columns:
                df_view = df_view[df_view["tipo"].astype(str).str.upper() == filtro_tipo]
            if filtro_origem != "Todos" and "origem" in df_view.columns:
                df_view = df_view[df_view["origem"].astype(str).str.upper() == filtro_origem]
            if filtro_mes != "Todos" and "data" in df_view.columns:
                dt_f = pd.to_datetime(df_view["data"], errors="coerce")
                df_view = df_view[dt_f.dt.strftime("%m/%Y") == filtro_mes]
            if busca_txt:
                cols_busca = [c for c in ("aluna", "categoria", "descricao") if c in df_view.columns]
                if cols_busca:
                    mask_b = pd.Series(False, index=df_view.index)
                    for c in cols_busca:
                        mask_b = mask_b | df_view[c].fillna("").astype(str).str.lower().str.contains(
                            busca_txt, regex=False
                        )
                    df_view = df_view[mask_b]

            if "valor" in df_view.columns:
                vals = pd.to_numeric(df_view["valor"], errors="coerce").fillna(0.0)
                tipos_v = (
                    df_view["tipo"].astype(str).str.upper()
                    if "tipo" in df_view.columns
                    else pd.Series("", index=df_view.index)
                )
                e_f = float(vals[tipos_v == "ENTRADA"].sum())
                s_f = float(vals[tipos_v == "SAIDA"].sum())
                m1, m2, m3 = st.columns(3)
                m1.metric("Entradas (filtro)", formatar_moeda(e_f))
                m2.metric("Saídas (filtro)", formatar_moeda(s_f))
                m3.metric("Saldo (filtro)", formatar_moeda(e_f - s_f))

        st.dataframe(formatar_df_br(df_view), use_container_width=True)

        nomes_alunas: list[str] = []
        mapa_aluna_id: dict[str, int] = {}
        if not df_alunas.empty and "nome" in df_alunas.columns:
            for _, row in df_alunas.iterrows():
                nome = str(row.get("nome", "")).strip()
                if nome:
                    nomes_alunas.append(nome)
                    if "id" in df_alunas.columns and pd.notna(row.get("id")):
                        mapa_aluna_id[nome] = int(row["id"])

        opcoes_categorias: list[str] = []
        mapa_cat_id: dict[str, int] = {}
        if not df_categorias.empty and "nome" in df_categorias.columns:
            for _, row in df_categorias.iterrows():
                nome = str(row.get("nome", "")).strip()
                tipo = str(row.get("tipo", "")).strip()
                if nome:
                    rotulo = f"{nome} ({tipo})" if tipo else nome
                    opcoes_categorias.append(rotulo)
                    if "id" in df_categorias.columns and pd.notna(row.get("id")):
                        mapa_cat_id[rotulo] = int(row["id"])

        with st.expander("Novo lançamento", expanded=True):
            aluna_escolhida, aluna_eh_outros = select_com_busca_e_outros(
                label="Nome / Aluna",
                opcoes=nomes_alunas,
                key_select="lanc_aluna_select",
                key_outros="lanc_aluna_outros",
                placeholder_outros="Digite o nome (Outros)",
            )

            categoria_escolhida, cat_eh_outros = select_com_busca_e_outros(
                label="Categoria",
                opcoes=opcoes_categorias,
                key_select="lanc_cat_select",
                key_outros="lanc_cat_outros",
                placeholder_outros="Digite a categoria (Outros)",
            )

            col_t, col_o = st.columns(2)
            with col_t:
                tipo_lanc = st.selectbox("Tipo", ["ENTRADA", "SAIDA"])
            with col_o:
                origem_lanc = st.selectbox("Origem", ["MANUAL", "SISBANK"])

            descricao = st.text_input("Descrição")
            valor = st.number_input("Valor (R$)", min_value=0.0, step=10.0, format="%.2f")

            try:
                data_ref = st.date_input("Data", format="DD/MM/YYYY")
            except TypeError:
                data_ref = st.date_input("Data")

            if st.button("Salvar lançamento", type="primary"):
                payload: dict[str, object] = {
                    "data": data_ref.strftime("%Y-%m-%d"),
                    "tipo": tipo_lanc,
                    "origem": origem_lanc,
                    "valor": float(valor),
                }
                if descricao.strip():
                    payload["descricao"] = descricao.strip()

                if aluna_escolhida:
                    if not aluna_eh_outros and aluna_escolhida in mapa_aluna_id:
                        payload["aluna_id"] = mapa_aluna_id[aluna_escolhida]
                    else:
                        payload["aluna_nome_outros"] = aluna_escolhida

                if categoria_escolhida:
                    if not cat_eh_outros and categoria_escolhida in mapa_cat_id:
                        payload["categoria_id"] = mapa_cat_id[categoria_escolhida]
                    else:
                        payload["categoria_nome_outros"] = categoria_escolhida

                try:
                    sb.table("lancamentos").insert(payload).execute()
                    st.success(f"Lançamento salvo ({data_ref.strftime('%d/%m/%Y')}).")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Falha ao inserir: {exc}")

    elif pagina == "Alunas":
        st.subheader("Alunas")
        st.dataframe(formatar_df_br(df_alunas), use_container_width=True)

        with st.expander("Cadastrar aluna"):
            nome = st.text_input("Nome da aluna")
            ativa = st.checkbox("Ativa", value=True)
            if st.button("Salvar aluna", type="primary"):
                if not nome.strip():
                    st.warning("Informe o nome da aluna.")
                else:
                    try:
                        sb.table("alunas").insert({"nome": nome.strip(), "ativa": ativa}).execute()
                        st.success("Aluna cadastrada.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Falha ao cadastrar: {exc}")

    elif pagina == "Categorias":
        st.subheader("Categorias")
        st.dataframe(formatar_df_br(df_categorias), use_container_width=True)

        with st.expander("Nova categoria"):
            nome_cat = st.text_input("Nome da categoria")
            tipo_cat = st.selectbox("Tipo", ["ENTRADA", "SAIDA"])
            if st.button("Salvar categoria", type="primary"):
                if not nome_cat.strip():
                    st.warning("Informe o nome da categoria.")
                else:
                    try:
                        sb.table("categorias").insert({"nome": nome_cat.strip(), "tipo": tipo_cat}).execute()
                        st.success("Categoria salva.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Falha ao salvar: {exc}")

    elif pagina == "Conferência":
        st.subheader("Conferência e Exportação")
        st.write("Verifique os registros carregados do Supabase antes de conciliar.")

        tab1, tab2, tab3 = st.tabs(["Lançamentos", "Alunas", "Categorias"])
        with tab1:
            st.dataframe(formatar_df_br(df_lancamentos), use_container_width=True)
        with tab2:
            st.dataframe(formatar_df_br(df_alunas), use_container_width=True)
        with tab3:
            st.dataframe(formatar_df_br(df_categorias), use_container_width=True)

        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            formatar_df_br(df_lancamentos).to_excel(writer, sheet_name="lancamentos", index=False)
            formatar_df_br(df_alunas).to_excel(writer, sheet_name="alunas", index=False)
            formatar_df_br(df_categorias).to_excel(writer, sheet_name="categorias", index=False)
        buffer.seek(0)

        st.download_button(
            label="Baixar conferência (.xlsx)",
            data=buffer,
            file_name="ballet_financeiro_conferencia.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )


if __name__ == "__main__":
    main()
