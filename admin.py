from datetime import date

import pandas as pd
import streamlit as st

from admin_auth import logout_admin, require_admin
from catalog_view import render_catalog
from database import (
    ORDER_STATUSES,
    ORDER_TRANSITIONS,
    add_finance_entry,
    add_sabao,
    adjust_stock,
    archive_sabao,
    create_order,
    get_finance_summary,
    get_monthly_finance,
    initialize_db,
    list_finance_entries,
    list_finance_years,
    list_orders,
    list_saboes,
    list_stock_movements,
    publish_catalog,
    restore_sabao,
    update_order_status,
    update_sabao,
)
from photo_storage import (
    MAX_PHOTOS_PER_PRODUCT,
    delete_photos,
    get_photo_path,
    prepare_photo,
    save_photos,
)
from ui import apply_app_styles


def format_money(value):
    formatted = f"{value:,.2f}"
    return f"R$ {formatted.replace(',', '_').replace('.', ',').replace('_', '.')}"


st.set_page_config(
    page_title="Saboaria — Administração",
    page_icon="🌿",
    layout="wide",
    initial_sidebar_state="collapsed",
)

apply_app_styles()

if not require_admin():
    st.stop()

if not st.session_state.get("admin_database_initialized"):
    initialize_db()
    st.session_state.admin_database_initialized = True
st.title("Painel da Saboaria")
st.caption("Área privada de gestão • Produtos, estoque, pedidos e financeiro")
if st.button("Sair da área administrativa"):
    logout_admin()
    st.rerun()

visao_tab, vitrine_tab, produtos_tab, estoque_tab, pedidos_tab, financeiro_tab = st.tabs(
    ["Visão geral", "Ver vitrine", "Produtos", "Estoque", "Pedidos", "Financeiro"]
)

with visao_tab:
    st.caption(
        "As alterações de produtos são publicadas automaticamente. "
        "Normalmente não é necessário sincronizar manualmente."
    )
    if st.button("Sincronizar vitrine agora (se estiver desatualizada)"):
        publish_catalog()
        st.success("Vitrine sincronizada com os produtos atuais.")
        st.rerun()

    produtos = list_saboes(include_inactive=True, include_stock=True)
    pedidos = list_orders()
    hoje = date.today()
    inicio_mes = hoje.replace(day=1)
    if hoje.month == 12:
        inicio_proximo_mes = date(hoje.year + 1, 1, 1)
    else:
        inicio_proximo_mes = date(hoje.year, hoje.month + 1, 1)
    financeiro_mes = get_finance_summary(
        inicio_mes.isoformat(), inicio_proximo_mes.isoformat()
    )
    pedidos_abertos = sum(
        pedido["status"] in ("novo", "separando", "pronto") for pedido in pedidos
    )
    estoque_baixo = sum(
        produto["ativo"] and produto["estoque"] <= 3 for produto in produtos
    )

    metricas = st.columns(4)
    metricas[0].metric(
        "Produtos ativos", sum(produto["ativo"] for produto in produtos)
    )
    metricas[1].metric("Estoque baixo", estoque_baixo)
    metricas[2].metric("Pedidos em andamento", pedidos_abertos)
    metricas[3].metric("Saldo do mês", format_money(financeiro_mes["saldo"]))

    st.subheader("Atenção da semana")
    if pedidos_abertos:
        st.info(f"Há {pedidos_abertos} pedido(s) para acompanhar.")
    if estoque_baixo:
        st.warning(f"{estoque_baixo} produto(s) ativo(s) estão com até 3 unidades.")
    if not pedidos_abertos and not estoque_baixo:
        st.success("Tudo em ordem por aqui.")

with vitrine_tab:
    st.subheader("Prévia do catálogo público")
    st.caption(
        "Esta é a mesma vitrine que os clientes veem. "
        "Ela mostra apenas produtos ativos, sem estoque nem dados de pedidos."
    )
    render_catalog()

with produtos_tab:
    st.subheader("Cadastrar produto")
    with st.form("criar_produto", clear_on_submit=True):
        novo_nome = st.text_input("Nome do sabonete")
        novo_botanico = st.text_input("Ingredientes ou ativo botânico")
        nova_descricao = st.text_area("Descrição para o catálogo público")
        nova_coluna_preco, nova_coluna_estoque = st.columns(2)
        with nova_coluna_preco:
            novo_preco = st.number_input(
                "Preço (R$)", min_value=0.01, step=1.0, value=18.0
            )
        with nova_coluna_estoque:
            novo_estoque = st.number_input(
                "Estoque inicial", min_value=0, step=1, value=0
            )
        novas_fotos = st.file_uploader(
            "Fotos do produto (até 5; JPEG, PNG ou WEBP; máx. 5 MB cada)",
            type=["jpg", "jpeg", "png", "webp"],
            accept_multiple_files=True,
            key="novas_fotos",
        )
        criar = st.form_submit_button("Cadastrar produto")

    if criar:
        if not novo_nome.strip() or not novo_botanico.strip():
            st.error("Preencha o nome e os ingredientes ou ativo botânico.")
        elif not novas_fotos:
            st.error("Adicione pelo menos uma foto para publicar o produto.")
        elif len(novas_fotos) > MAX_PHOTOS_PER_PRODUCT:
            st.error(f"Adicione no máximo {MAX_PHOTOS_PER_PRODUCT} fotos.")
        else:
            try:
                fotos_preparadas = [
                    prepare_photo(upload.getvalue()) for upload in novas_fotos
                ]
            except ValueError as error:
                st.error(str(error))
            else:
                fotos_salvas = save_photos(fotos_preparadas)
                try:
                    add_sabao(
                        novo_nome.strip(),
                        novo_botanico.strip(),
                        nova_descricao.strip(),
                        novo_preco,
                        int(novo_estoque),
                        fotos_salvas,
                    )
                except Exception:
                    delete_photos(fotos_salvas)
                    raise
                publish_catalog()
                st.success("Produto cadastrado no catálogo.")
                st.rerun()

    st.divider()
    st.subheader("Editar ou arquivar produto")
    todos_produtos = list_saboes(include_inactive=True, include_stock=True)
    if not todos_produtos:
        st.info("Ainda não há produtos cadastrados.")
    else:
        produtos_por_id = {produto["id"]: produto for produto in todos_produtos}
        produto_id = st.selectbox(
            "Selecione um produto",
            options=list(produtos_por_id),
            format_func=lambda item: (
                f'{produtos_por_id[item]["nome"]}'
                f'{" (arquivado)" if not produtos_por_id[item]["ativo"] else ""}'
            ),
        )
        produto = produtos_por_id[produto_id]
        if not produto["ativo"]:
            st.info("Produto arquivado: ele não aparece no catálogo público.")
            if st.button("Reativar produto", key=f"reativar_{produto_id}"):
                restore_sabao(produto_id)
                publish_catalog()
                st.success("Produto reativado no catálogo.")
                st.rerun()
        else:
            with st.form("editar_produto"):
                edit_nome = st.text_input("Nome", value=produto["nome"])
                edit_botanico = st.text_input(
                    "Ingredientes ou ativo botânico", value=produto["botanico"]
                )
                edit_descricao = st.text_area(
                    "Descrição pública", value=produto["descricao"]
                )
                edit_preco = st.number_input(
                    "Preço (R$)",
                    min_value=0.01,
                    step=1.0,
                    value=float(produto["preco"]),
                )
                edit_fotos = st.file_uploader(
                    "Para substituir as fotos, envie novas imagens (opcional)",
                    type=["jpg", "jpeg", "png", "webp"],
                    accept_multiple_files=True,
                    key=f"fotos_produto_{produto_id}",
                )
                salvar_edicao = st.form_submit_button("Salvar alterações")

            if salvar_edicao:
                if not edit_nome.strip() or not edit_botanico.strip():
                    st.error("Preencha o nome e os ingredientes ou ativo botânico.")
                elif len(edit_fotos) > MAX_PHOTOS_PER_PRODUCT:
                    st.error(f"Adicione no máximo {MAX_PHOTOS_PER_PRODUCT} fotos.")
                else:
                    try:
                        fotos_preparadas = (
                            [prepare_photo(upload.getvalue()) for upload in edit_fotos]
                            if edit_fotos
                            else None
                        )
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        fotos_salvas = (
                            save_photos(fotos_preparadas)
                            if fotos_preparadas is not None
                            else None
                        )
                        try:
                            fotos_antigas = update_sabao(
                                produto_id,
                                edit_nome.strip(),
                                edit_botanico.strip(),
                                edit_descricao.strip(),
                                edit_preco,
                                fotos_salvas,
                            )
                        except Exception:
                            if fotos_salvas:
                                delete_photos(fotos_salvas)
                            raise
                        publish_catalog()
                        for caminho in fotos_antigas:
                            get_photo_path(caminho).unlink(missing_ok=True)
                        st.success("Alterações salvas.")
                        st.rerun()

            st.write(
                f'Fotos atuais: {len(produto["fotos"])} • '
                f'Estoque: {produto["estoque"]} unidade(s)'
            )
            confirmar_arquivo = st.checkbox(
                "Confirmo que quero tirar este produto do catálogo público.",
                key=f"confirmar_arquivo_{produto_id}",
            )
            if st.button(
                "Arquivar produto",
                disabled=not confirmar_arquivo,
                key=f"arquivar_{produto_id}",
            ):
                archive_sabao(produto_id)
                publish_catalog()
                st.success(
                    "Produto arquivado. O registro foi preservado para o histórico."
                )
                st.rerun()

with estoque_tab:
    st.subheader("Ajustar estoque")
    produtos_ativos = list_saboes(include_stock=True)
    if not produtos_ativos:
        st.info("Cadastre um produto antes de ajustar o estoque.")
    else:
        produtos_ativos_por_id = {
            produto["id"]: produto for produto in produtos_ativos
        }
        with st.form("ajuste_estoque"):
            estoque_id = st.selectbox(
                "Produto",
                options=list(produtos_ativos_por_id),
                format_func=lambda item: (
                    f'{produtos_ativos_por_id[item]["nome"]} '
                    f'— {produtos_ativos_por_id[item]["estoque"]} disponível(is)'
                ),
            )
            variacao = st.number_input(
                "Alteração (+ entrada / − saída)",
                min_value=-1_000_000,
                max_value=1_000_000,
                value=1,
                step=1,
            )
            motivo = st.text_input("Motivo (ex.: produção, perda, correção)")
            ajustar = st.form_submit_button("Registrar ajuste")
        if ajustar:
            try:
                novo_estoque = adjust_stock(estoque_id, int(variacao), motivo)
            except ValueError as error:
                st.error(str(error))
            else:
                st.success(f"Estoque atualizado: {novo_estoque} unidade(s).")
                st.rerun()

    st.subheader("Posição atual")
    st.dataframe(
        [
            {
                "Produto": produto["nome"],
                "Estoque": produto["estoque"],
                "Preço": f'R$ {produto["preco"]:.2f}'.replace(".", ","),
            }
            for produto in produtos_ativos
        ],
        width="stretch",
        hide_index=True,
    )
    st.subheader("Movimentações recentes")
    movimentacoes = list_stock_movements()
    st.dataframe(
        [
            {
                "Data": item["criado_em"],
                "Produto": item["produto"],
                "Variação": item["variacao"],
                "Motivo": item["motivo"],
            }
            for item in movimentacoes
        ],
        width="stretch",
        hide_index=True,
    )

with pedidos_tab:
    st.subheader("Registrar pedido")
    st.caption(
        "Pedidos são lançados manualmente por você. A vitrine ainda não tem "
        "carrinho/formulário de compra nem envia notificações automáticas."
    )
    produtos_com_estoque = [
        produto for produto in list_saboes(include_stock=True) if produto["estoque"] > 0
    ]
    produtos_por_id = {
        produto["id"]: produto for produto in produtos_com_estoque
    }
    selecionados = st.multiselect(
        "Selecione os produtos do pedido",
        options=list(produtos_por_id),
        format_func=lambda produto_id: (
            f'{produtos_por_id[produto_id]["nome"]} · '
            f'{format_money(produtos_por_id[produto_id]["preco"])} · '
            f'{produtos_por_id[produto_id]["estoque"]} em estoque'
        ),
    )
    with st.form("novo_pedido"):
        cliente = st.text_input("Nome do cliente")
        contato = st.text_input("Contato para combinar a entrega")
        observacao = st.text_area("Observações para separação")
        quantidades = {}
        for produto_id in selecionados:
            produto = produtos_por_id[produto_id]
            quantidades[produto_id] = st.number_input(
                f'Quantidade — {produto["nome"]}',
                min_value=1,
                max_value=produto["estoque"],
                value=1,
                step=1,
                key=f'quantidade_pedido_{produto["id"]}',
            )
        registrar_pedido = st.form_submit_button(
            "Confirmar pedido e baixar estoque", disabled=not selecionados
        )
    if registrar_pedido:
        itens = [
            (produto_id, int(quantidade))
            for produto_id, quantidade in quantidades.items()
        ]
        try:
            pedido_id = create_order(cliente, contato, observacao, itens)
        except ValueError as error:
            st.error(str(error))
        else:
            st.success(f"Pedido #{pedido_id} confirmado; estoque atualizado.")
            st.rerun()

    st.divider()
    st.subheader("Pedidos para separar e acompanhar")
    pedidos = list_orders()
    filtro_pedidos = st.selectbox(
        "Exibir pedidos",
        options=["Em andamento", "Todos", "Finalizados e cancelados"],
    )
    if filtro_pedidos == "Em andamento":
        pedidos = [
            pedido
            for pedido in pedidos
            if pedido["status"] in ("novo", "separando", "pronto")
        ]
    elif filtro_pedidos == "Finalizados e cancelados":
        pedidos = [
            pedido
            for pedido in pedidos
            if pedido["status"] in ("enviado", "cancelado")
        ]

    if not pedidos:
        st.info("Não há pedidos nesta lista.")
    for pedido in pedidos:
        with st.expander(
            f'Pedido #{pedido["id"]} · {pedido["cliente"]} · '
            f'{ORDER_STATUSES[pedido["status"]]} · '
            f'{format_money(pedido["total"])}'
        ):
            st.write(f'**Contato:** {pedido["contato"] or "Não informado"}')
            st.write(f'**Registrado:** {pedido["criado_em"]}')
            for item in pedido["itens"]:
                st.write(
                    f'- {item["quantidade"]} × {item["nome"]} '
                    f'({format_money(item["preco_unitario"])} cada)'
                )
            if pedido["observacao"]:
                st.write(f'**Observações:** {pedido["observacao"]}')

            proximos_status = [
                status
                for status in ORDER_STATUSES
                if status in ORDER_TRANSITIONS[pedido["status"]]
            ]
            if proximos_status:
                with st.form(f'status_pedido_{pedido["id"]}'):
                    novo_status = st.selectbox(
                        "Próxima etapa",
                        options=proximos_status,
                        format_func=lambda status: ORDER_STATUSES[status],
                    )
                    atualizar_status = st.form_submit_button("Atualizar pedido")
                if atualizar_status:
                    try:
                        update_order_status(pedido["id"], novo_status)
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        st.success("Etapa do pedido atualizada.")
                        st.rerun()

with financeiro_tab:
    st.caption(
        "O financeiro não é alterado automaticamente ao registrar um pedido. "
        "Lance a entrada quando o pagamento for recebido e confirmado."
    )
    hoje = date.today()
    anos_disponiveis = sorted(
        set(list_finance_years() + [hoje.year]), reverse=True
    )
    ano_selecionado = st.selectbox(
        "Ano do relatório",
        options=anos_disponiveis,
        format_func=str,
    )
    meses = [
        "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
        "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
    ]
    totais_mensais = get_monthly_finance(ano_selecionado)
    totais_ano = {
        "entradas": sum(mes["entradas"] for mes in totais_mensais),
        "saidas": sum(mes["saidas"] for mes in totais_mensais),
        "resultado": sum(mes["resultado"] for mes in totais_mensais),
    }
    st.subheader(f"Resumo financeiro de {ano_selecionado}")
    st.caption(
        "O resultado é entradas menos saídas lançadas. Para calcular lucro real, "
        "registre todos os custos, taxas e tributos."
    )
    col_entrada_ano, col_saida_ano, col_resultado_ano = st.columns(3)
    col_entrada_ano.metric("Entradas no ano", format_money(totais_ano["entradas"]))
    col_saida_ano.metric("Saídas no ano", format_money(totais_ano["saidas"]))
    col_resultado_ano.metric(
        "Resultado no ano", format_money(totais_ano["resultado"])
    )

    chart_data = pd.DataFrame(
        [
            {
                "Mês": meses[mes["mes"] - 1],
                "Entradas": mes["entradas"],
                "Saídas": mes["saidas"],
            }
            for mes in totais_mensais
        ]
    ).set_index("Mês")
    st.markdown("#### Entradas e saídas por mês")
    st.bar_chart(chart_data, height=320)
    st.markdown("#### Resultado mensal (entradas − saídas)")
    st.line_chart(
        pd.Series(
            [mes["resultado"] for mes in totais_mensais],
            index=meses,
            name="Resultado",
        ),
        height=240,
    )
    st.dataframe(
        [
            {
                "Mês": meses[mes["mes"] - 1],
                "Lançamentos": mes["quantidade_lancamentos"],
                "Entradas": format_money(mes["entradas"]),
                "Saídas": format_money(mes["saidas"]),
                "Resultado": format_money(mes["resultado"]),
            }
            for mes in totais_mensais
        ],
        width="stretch",
        hide_index=True,
    )

    mes_selecionado = st.selectbox(
        "Mês para consultar detalhes",
        options=list(range(1, 13)),
        index=hoje.month - 1 if ano_selecionado == hoje.year else 0,
        format_func=lambda mes: meses[mes - 1],
    )
    inicio_mes = date(ano_selecionado, mes_selecionado, 1)
    fim_mes = (
        date(ano_selecionado + 1, 1, 1)
        if mes_selecionado == 12 and ano_selecionado < 9999
        else date(ano_selecionado, mes_selecionado + 1, 1)
        if mes_selecionado < 12
        else None
    )
    resumo = get_finance_summary(
        inicio_mes.isoformat(),
        fim_mes.isoformat() if fim_mes else "9999-12-32",
    )
    col_entrada, col_saida, col_saldo = st.columns(3)
    col_entrada.metric("Entradas do mês", format_money(resumo["entradas"]))
    col_saida.metric("Saídas do mês", format_money(resumo["saidas"]))
    col_saldo.metric("Resultado do mês", format_money(resumo["saldo"]))

    st.subheader("Registrar entrada ou saída")
    tipo = st.selectbox(
        "Tipo de lançamento",
        options=["entrada", "saida"],
        format_func=lambda value: "Entrada" if value == "entrada" else "Saída",
    )
    categorias = (
        ["Venda", "Outras entradas"]
        if tipo == "entrada"
        else ["Matéria-prima", "Embalagem", "Frete", "Despesas", "Outras saídas"]
    )
    with st.form("lancamento_financeiro"):
        categoria = st.selectbox("Categoria", options=categorias)
        descricao = st.text_input("Descrição")
        valor = st.number_input("Valor (R$)", min_value=0.01, step=1.0, value=1.0)
        data_lancamento = st.date_input("Data", value=hoje)
        pedidos_financeiros = list_orders()
        pedidos_por_id = {
            pedido["id"]: pedido for pedido in pedidos_financeiros
        }
        pedido_id = st.selectbox(
            "Pedido relacionado (opcional)",
            options=[None, *pedidos_por_id],
            format_func=lambda item: (
                "Sem vínculo"
                if item is None
                else f'Pedido #{item} — {pedidos_por_id[item]["cliente"]}'
            ),
        )
        registrar_lancamento = st.form_submit_button("Registrar lançamento")
    if registrar_lancamento:
        try:
            add_finance_entry(
                tipo,
                categoria,
                descricao,
                valor,
                data_lancamento.isoformat(),
                pedido_id,
            )
        except ValueError as error:
            st.error(str(error))
        else:
            st.success("Lançamento financeiro registrado.")
            st.rerun()

    st.subheader(f"Lançamentos de {meses[mes_selecionado - 1]} de {ano_selecionado}")
    lancamentos = list_finance_entries(
        inicio_mes.isoformat(), fim_mes.isoformat()
    )
    if not lancamentos:
        st.info("Não há lançamentos financeiros neste mês.")
    else:
        total_por_categoria = {}
        for lancamento in lancamentos:
            chave = (lancamento["tipo"], lancamento["categoria"])
            total_por_categoria[chave] = (
                total_por_categoria.get(chave, 0) + lancamento["valor"]
            )
        st.markdown("#### Totais por categoria")
        st.dataframe(
            [
                {
                    "Tipo": "Entrada" if tipo == "entrada" else "Saída",
                    "Categoria": categoria,
                    "Total": format_money(total),
                }
                for (tipo, categoria), total in sorted(total_por_categoria.items())
            ],
            width="stretch",
            hide_index=True,
        )

    st.dataframe(
        [
            {
                "ID": item["id"],
                "Data": item["data"],
                "Tipo": "Entrada" if item["tipo"] == "entrada" else "Saída",
                "Categoria": item["categoria"],
                "Descrição": item["descricao"],
                "Valor": format_money(item["valor"]),
                "Pedido": f'#{item["pedido_id"]}' if item["pedido_id"] else "—",
            }
            for item in lancamentos
        ],
        width="stretch",
        hide_index=True,
    )
