import io
from datetime import datetime, timezone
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


def main() -> None:
    st.title("🩰 Controle Financeiro — Escola de Balé")

    sb = get_supabase()

    if "lanc_form_seq" not in st.session_state:
        st.session_state["lanc_form_seq"] = 0

    with st.sidebar:
        st.header("Operador")
        usuario_atual = st.text_input(
            "Quem está lançando/editando",
            value=st.session_state.get("usuario_operador", ""),
            placeholder="Ex.: Polydiana / Christopher",
            key="usuario_operador",
        ).strip()
        st.caption("Futuro: login individual com senha via Supabase Auth.")

        st.divider()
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
        df_auditoria = carregar_tabela(sb, "lancamentos_auditoria", opcional=True)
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

        if "lanc_feedback" in st.session_state:
            st.success(st.session_state.pop("lanc_feedback"))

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
                df_view.insert(1, "categoria_resolvida", nomes_c.where(nomes_c != "", "—"))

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
                cols_busca = [
                    c
                    for c in ("aluna", "categoria_resolvida", "categoria", "descricao")
                    if c in df_view.columns
                ]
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
        mapa_cat_nome_puro: dict[str, str] = {}
        if not df_categorias.empty and "nome" in df_categorias.columns:
            for _, row in df_categorias.iterrows():
                nome = str(row.get("nome", "")).strip()
                tipo = str(row.get("tipo", "")).strip()
                if nome:
                    rotulo = f"{nome} ({tipo})" if tipo else nome
                    opcoes_categorias.append(rotulo)
                    mapa_cat_nome_puro[rotulo] = nome
                    if "id" in df_categorias.columns and pd.notna(row.get("id")):
                        mapa_cat_id[rotulo] = int(row["id"])

        formas_pgto = [
            "PIX",
            "DINHEIRO",
            "CARTAO_CREDITO",
            "CARTAO_DEBITO",
            "BOLETO",
            "TRANSFERENCIA",
            "OUTROS",
        ]

        seq = st.session_state["lanc_form_seq"]

        with st.expander("Novo lançamento", expanded=True):
            aluna_escolhida, aluna_eh_outros = select_com_busca_e_outros(
                label="Nome / Aluna",
                opcoes=nomes_alunas,
                key_select=f"lanc_aluna_select_{seq}",
                key_outros=f"lanc_aluna_outros_{seq}",
                placeholder_outros="Digite o nome (Outros)",
            )

            categoria_escolhida, cat_eh_outros = select_com_busca_e_outros(
                label="Categoria",
                opcoes=opcoes_categorias,
                key_select=f"lanc_cat_select_{seq}",
                key_outros=f"lanc_cat_outros_{seq}",
                placeholder_outros="Digite a categoria (Outros)",
            )

            col_t, col_o, col_p = st.columns(3)
            with col_t:
                tipo_lanc = st.selectbox("Tipo", ["ENTRADA", "SAIDA"], key=f"lanc_tipo_{seq}")
            with col_o:
                origem_lanc = st.selectbox("Origem", ["MANUAL", "SISBANK"], key=f"lanc_origem_{seq}")
            with col_p:
                forma_pgto = st.selectbox(
                    "Forma de pagamento", formas_pgto, key=f"lanc_forma_{seq}"
                )

            descricao = st.text_input("Descrição", key=f"lanc_desc_{seq}")
            valor = st.number_input(
                "Valor (R$)", min_value=0.0, step=10.0, format="%.2f", key=f"lanc_valor_{seq}"
            )

            try:
                data_ref = st.date_input("Data", format="DD/MM/YYYY", key=f"lanc_data_{seq}")
            except TypeError:
                data_ref = st.date_input("Data", key=f"lanc_data_{seq}")

            if st.button("Salvar lançamento", type="primary", key=f"btn_salvar_lanc_{seq}"):
                payload: dict[str, object] = {
                    "data": data_ref.strftime("%Y-%m-%d"),
                    "tipo": tipo_lanc,
                    "origem": origem_lanc,
                    "forma_pagamento": forma_pgto,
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
                        payload["categoria"] = mapa_cat_nome_puro.get(
                            categoria_escolhida, categoria_escolhida
                        )
                    else:
                        payload["categoria_nome_outros"] = categoria_escolhida
                        payload["categoria"] = categoria_escolhida
                else:
                    payload["categoria"] = "Outros"

                try:
                    resp_ins = sb.table("lancamentos").insert(payload).execute()
                    novo_id = None
                    if resp_ins.data and isinstance(resp_ins.data, list):
                        novo_id = resp_ins.data[0].get("id")
                    nome_snap = aluna_escolhida or "Sem aluna"
                    desc_snap = f" | {descricao.strip()}" if descricao.strip() else ""
                    titulo_snap = (
                        f"#{novo_id or '?'} — {data_ref.strftime('%d/%m/%Y')} | "
                        f"{nome_snap} | {tipo_lanc} | {formatar_moeda(float(valor))}{desc_snap}"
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
                    st.session_state["lanc_form_seq"] = seq + 1
                    st.session_state["lanc_feedback"] = (
                        f"Lançamento salvo ({data_ref.strftime('%d/%m/%Y')})."
                    )
                    st.rerun()
                except Exception as exc:
                    st.error(f"Falha ao inserir: {exc}")

        if not df_lancamentos.empty and "id" in df_lancamentos.columns:
            with st.expander("Editar ou excluir lançamento (busca por ID)"):
                mapa_lanc: dict[int, dict] = {}
                for _, row in df_lancamentos.iterrows():
                    if pd.notna(row.get("id")):
                        mapa_lanc[int(row["id"])] = row.to_dict()

                lanc_id_busca = int(
                    st.number_input(
                        "Digite o ID do lançamento",
                        min_value=1,
                        step=1,
                        value=int(sorted(mapa_lanc.keys())[-1]) if mapa_lanc else 1,
                        key="edit_lanc_id_input",
                    )
                )

                atual = mapa_lanc.get(lanc_id_busca)
                if not atual:
                    st.info(f"Nenhum lançamento encontrado com o ID #{lanc_id_busca}.")
                else:
                    st.caption(montar_titulo_lancamento(atual, mapa_id_aluna))

                    try:
                        data_atual = pd.to_datetime(atual.get("data")).date()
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

                    b1, b2 = st.columns(2)
                    with b1:
                        if st.button(
                            "Guardar alterações",
                            type="primary",
                            key=f"btn_atualizar_lanc_{lanc_id_busca}",
                        ):
                            payload_upd = {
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

                            try:
                                sb.table("lancamentos").update(payload_upd).eq(
                                    "id", lanc_id_busca
                                ).execute()
                                titulo_snap = montar_titulo_lancamento(atual, mapa_id_aluna)
                                registrar_auditoria(
                                    sb=sb,
                                    lancamento_id=lanc_id_busca,
                                    titulo_snapshot=titulo_snap,
                                    acao="EDITAR",
                                    usuario=usuario_atual,
                                    resumo_alteracoes="; ".join(diffs)
                                    if diffs
                                    else "Salvo sem alteração de campos",
                                )
                                st.session_state["lanc_feedback"] = (
                                    f"Lançamento #{lanc_id_busca} atualizado."
                                )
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
                                    sb.table("lancamentos").delete().eq(
                                        "id", lanc_id_busca
                                    ).execute()
                                    registrar_auditoria(
                                        sb=sb,
                                        lancamento_id=lanc_id_busca,
                                        titulo_snapshot=titulo_snap,
                                        acao="EXCLUIR",
                                        usuario=usuario_atual,
                                        resumo_alteracoes="Registro excluído definitivamente",
                                    )
                                    st.session_state["lanc_feedback"] = (
                                        f"Lançamento #{lanc_id_busca} excluído."
                                    )
                                    st.rerun()
                                except Exception as exc:
                                    st.error(f"Falha ao excluir: {exc}")

        with st.expander("Histórico de modificações (buscar por ID ou título)"):
            if df_auditoria.empty:
                st.info("Ainda não há registros de auditoria (ou a tabela ainda não foi criada).")
            else:
                busca_hist = st.text_input(
                    "Buscar no histórico (ID, nome da aluna, descrição ou usuário)",
                    key="filtro_hist_busca",
                ).strip().lower()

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
                st.dataframe(formatar_df_br(df_h_exibir), use_container_width=True)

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
                        sb.table("categorias").insert(
                            {"nome": nome_cat.strip(), "tipo": tipo_cat}
                        ).execute()
                        st.success("Categoria salva.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Falha ao salvar: {exc}")

    elif pagina == "Conferência":
        st.subheader("Conferência e Exportação")
        st.write("Verifique os registros carregados do Supabase antes de conciliar.")

        tab1, tab2, tab3, tab4 = st.tabs(
            ["Lançamentos", "Alunas", "Categorias", "Histórico"]
        )
        with tab1:
            st.dataframe(formatar_df_br(df_lancamentos), use_container_width=True)
        with tab2:
            st.dataframe(formatar_df_br(df_alunas), use_container_width=True)
        with tab3:
            st.dataframe(formatar_df_br(df_categorias), use_container_width=True)
        with tab4:
            st.dataframe(formatar_df_br(df_auditoria), use_container_width=True)

        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            formatar_df_br(df_lancamentos).to_excel(writer, sheet_name="lancamentos", index=False)
            formatar_df_br(df_alunas).to_excel(writer, sheet_name="alunas", index=False)
            formatar_df_br(df_categorias).to_excel(writer, sheet_name="categorias", index=False)
            formatar_df_br(df_auditoria).to_excel(writer, sheet_name="historico", index=False)
        buffer.seek(0)

        st.download_button(
            label="Baixar conferência (.xlsx)",
            data=buffer,
            file_name="ballet_financeiro_conferencia.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )


if __name__ == "__main__":
    main()
