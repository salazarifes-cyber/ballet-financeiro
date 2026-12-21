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

    if pagina == "Resumo":
        st.subheader("Resumo Geral")
        total_lanc = len(df_lancamentos)
        total_alunas = len(df_alunas)
        total_cats = len(df_categorias)

        valor_total = 0.0
        if not df_lancamentos.empty:
            for col in ("valor", "amount", "valor_pago", "total"):
                if col in df_lancamentos.columns:
                    serie = pd.to_numeric(df_lancamentos[col], errors="coerce").fillna(0.0)
                    valor_total = float(serie.sum())
                    break

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Alunas", total_alunas)
        c2.metric("Categorias", total_cats)
        c3.metric("Lançamentos", total_lanc)
        c4.metric("Soma (referência)", formatar_moeda(valor_total))

        st.markdown("### Últimos lançamentos")
        st.dataframe(df_lancamentos.tail(25), use_container_width=True)

    elif pagina == "Lançamentos":
        st.subheader("Lançamentos")
        st.dataframe(df_lancamentos, use_container_width=True)

        with st.expander("Novo lançamento"):
            st.caption("Ajuste os campos conforme as colunas da tabela `lancamentos` no Supabase.")
            aluna_id = st.text_input("ID / Nome da aluna (opcional)")
            categoria_id = st.text_input("Categoria (opcional)")
            descricao = st.text_input("Descrição")
            valor = st.number_input("Valor (R$)", min_value=0.0, step=10.0, format="%.2f")
            data_ref = st.date_input("Data")

            if st.button("Salvar lançamento", type="primary"):
                payload = {
                    "descricao": descricao,
                    "valor": float(valor),
                    "data": str(data_ref),
                }
                if aluna_id.strip():
                    payload["aluna_id"] = aluna_id.strip()
                if categoria_id.strip():
                    payload["categoria_id"] = categoria_id.strip()

                try:
                    sb.table("lancamentos").insert(payload).execute()
                    st.success("Lançamento salvo no Supabase.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Falha ao inserir: {exc}")

    elif pagina == "Alunas":
        st.subheader("Alunas")
        st.dataframe(df_alunas, use_container_width=True)

        with st.expander("Cadastrar aluna"):
            nome = st.text_input("Nome da aluna")
            turma = st.text_input("Turma / Nível (opcional)")
            ativo = st.checkbox("Ativa", value=True)
            if st.button("Salvar aluna", type="primary"):
                if not nome.strip():
                    st.warning("Informe o nome da aluna.")
                else:
                    payload = {"nome": nome.strip(), "ativo": ativo}
                    if turma.strip():
                        payload["turma"] = turma.strip()
                    try:
                        sb.table("alunas").insert(payload).execute()
                        st.success("Aluna cadastrada.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Falha ao cadastrar: {exc}")

    elif pagina == "Categorias":
        st.subheader("Categorias")
        st.dataframe(df_categorias, use_container_width=True)

        with st.expander("Nova categoria"):
            nome_cat = st.text_input("Nome da categoria")
            tipo_cat = st.selectbox("Tipo", ["entrada", "saida"])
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
            st.dataframe(df_lancamentos, use_container_width=True)
        with tab2:
            st.dataframe(df_alunas, use_container_width=True)
        with tab3:
            st.dataframe(df_categorias, use_container_width=True)

        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            df_lancamentos.to_excel(writer, sheet_name="lancamentos", index=False)
            df_alunas.to_excel(writer, sheet_name="alunas", index=False)
            df_categorias.to_excel(writer, sheet_name="categorias", index=False)
        buffer.seek(0)

        st.download_button(
            label="Baixar conferência (.xlsx)",
            data=buffer,
            file_name="ballet_financeiro_conferencia.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )


if __name__ == "__main__":
    main()
