elif pagina == "Conferência":
    st.header("Conferência e Histórico")
    df = carregar_lancamentos()
    if df.empty:
        st.info("Sem lançamentos.")
    else:
        st.dataframe(df, use_container_width=True, hide_index=True)
        col1, col2, col3 = st.columns([1, 1, 2])
        id_edit = col1.number_input("ID", min_value=1, step=1)
        status = col2.selectbox("Novo status", ["OK", "LANÇADO", "ERRO"])
        obs = col3.text_input("Observação (opcional)")
        if st.button("Atualizar"):
            payload = {"conferencia": status}
            if obs:
                payload["descricao_erro"] = obs
            supabase.table("lancamentos").update(payload).eq("id", int(id_edit)).execute()
            st.success("Atualizado!")
            st.rerun()

else:
    st.header("Relatório Mensal")
    df = carregar_lancamentos()
    if df.empty:
        st.info("Sem lançamentos.")
    else:
        df["mes"] = pd.to_datetime(df["data"]).dt.strftime("%Y-%m")
        mes = st.selectbox("Mês", sorted(df["mes"].unique(), reverse=True))
        d = df[df["mes"] == mes]
        ent = d[d["tipo"] == "ENTRADA"]["valor"].sum()
        sai = d[d["tipo"] == "SAIDA"]["valor"].sum()
        m1, m2, m3 = st.columns(3)
        m1.metric("Entradas", f"R$ {ent:,.2f}")
        m2.metric("Saídas", f"R$ {sai:,.2f}")
        m3.metric("Resultado", f"R$ {ent - sai:,.2f}")
