from datetime import date, timedelta

import pandas as pd
import streamlit as st
from streamlit_autorefresh import st_autorefresh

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
    update_order_payment,
    list_customers,
    list_notifications,
    list_n8n_notifications,
    resend_n8n_event,
    get_customer_by_id,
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

st_autorefresh(interval=30_000, key="admin_auto_refresh")
pedidos_notificacao = list_orders()
novos_pedidos = [
    pedido for pedido in pedidos_notificacao if pedido["status"] == "novo"
]
ids_novos = {pedido["id"] for pedido in novos_pedidos}
ids_vistos = st.session_state.setdefault("admin_pedidos_vistos", set(ids_novos))
pedidos_recebidos = ids_novos - ids_vistos
if pedidos_recebidos:
    st.toast(
        f'{len(pedidos_recebidos)} novo(s) pedido(s) recebido(s)',
        icon="🔔",
    )
    st.success(
        f'{len(pedidos_recebidos)} novo pedido foi recebido: '
        + ", ".join(f"#{pedido_id}" for pedido_id in sorted(pedidos_recebidos))
    )
st.session_state.admin_pedidos_vistos = ids_novos

if novos_pedidos:
    st.info(
        f"{len(novos_pedidos)} pedido(s) aguardando separação."
    )
if st.button("Sair da área administrativa"):
    logout_admin()
    st.rerun()

visao_tab, vitrine_tab, produtos_tab, estoque_tab, clientes_tab, pedidos_tab, financeiro_tab = st.tabs(
    [
        "Visão geral",
        "Ver vitrine",
        "Produtos",
        "Estoque",
        "Clientes",
        "Pedidos",
        "Financeiro",
    ]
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
        nova_categoria = st.selectbox(
            "Categoria",
            options=["Sabonete", "Kit", "Muda de planta"],
        )
        nova_coluna_preco, nova_coluna_estoque, nova_coluna_peso = st.columns(3)
        with nova_coluna_preco:
            novo_preco = st.number_input(
                "Preço (R$)", min_value=0.01, step=1.0, value=18.0
            )
        with nova_coluna_estoque:
            novo_estoque = st.number_input(
                "Estoque inicial", min_value=0, step=1, value=0
            )
        with nova_coluna_peso:
            novo_peso = st.number_input(
                "Peso do sabonete (gramas)",
                min_value=0,
                max_value=100_000,
                step=1,
                value=100,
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
                        categoria=nova_categoria,
                        peso_gramas=int(novo_peso),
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
                edit_categoria = st.selectbox(
                    "Categoria",
                    options=["Sabonete", "Kit", "Muda de planta"],
                    index=["Sabonete", "Kit", "Muda de planta"].index(
                        produto["categoria"]
                        if produto["categoria"] in ("Sabonete", "Kit", "Muda de planta")
                        else "Sabonete"
                    ),
                )
                edit_peso = st.number_input(
                    "Peso do sabonete (gramas)",
                    min_value=0,
                    max_value=100_000,
                    value=int(produto["peso_gramas"]),
                    step=1,
                )
                edit_estoque = st.number_input(
                    "Quantidade em estoque",
                    min_value=0,
                    max_value=1_000_000,
                    value=int(produto["estoque"]),
                    step=1,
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
                                edit_categoria,
                                int(edit_peso),
                            )
                        except Exception:
                            if fotos_salvas:
                                delete_photos(fotos_salvas)
                            raise
                        publish_catalog()
                        diferenca_estoque = int(edit_estoque) - int(produto["estoque"])
                        if diferenca_estoque:
                            adjust_stock(
                                produto_id,
                                diferenca_estoque,
                                "Correção pela edição do produto",
                            )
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

with clientes_tab:
    st.subheader("Clientes cadastrados")
    clientes = list_customers()
    if not clientes:
        st.info("Nenhum cliente criou conta na vitrine.")
    else:
        st.dataframe(
            [
                {
                    "ID": cliente["id"],
                    "Nome": cliente["nome"],
                    "E-mail": cliente["email"],
                    "Telefone": cliente["telefone"],
                    "CEP": cliente["cep"],
                    "Endereço": cliente["endereco"],
                    "Ponto de referência": cliente["ponto_referencia"],
                    "Pedidos": cliente["quantidade_pedidos"],
                    "Total comprado": format_money(cliente["total_pedidos"]),
                    "Cadastro": cliente["criado_em"],
                }
                for cliente in clientes
            ],
            width="stretch",
            hide_index=True,
        )
    st.divider()
    st.subheader("Notificações n8n")
    st.caption(
        "Falhas não cancelam pedidos. Use Reenviar após configurar ou corrigir o webhook."
    )
    n8n_logs = list_n8n_notifications()
    if not n8n_logs:
        st.info("Ainda não há tentativas de notificação pelo n8n.")
    else:
        st.dataframe(
            [
                {
                    "ID": item["id"],
                    "Pedido": f'#{item["pedido_id"]}',
                    "Evento": item["evento"],
                    "HTTP": item["status_http"] or "—",
                    "Resumo": item["payload_resumo"],
                    "Erro": item["erro"] or "—",
                    "Data": item["timestamp"],
                }
                for item in n8n_logs
            ],
            width="stretch",
            hide_index=True,
        )
        for item in n8n_logs:
            if st.button(
                f'Reenviar n8n #{item["pedido_id"]} · {item["evento"]}',
                key=f'resend_n8n_{item["id"]}',
            ):
                try:
                    result = resend_n8n_event(item["id"])
                except ValueError as error:
                    st.error(str(error))
                else:
                    if result["success"]:
                        st.success("Notificação reenviada.")
                    else:
                        st.warning(
                            f'Falha no reenvio: {result["error"] or "sem resposta"}'
                        )
                    st.rerun()

    st.divider()
    st.subheader("Notificações")
    st.caption(
        "E-mail é enviado apenas quando SMTP_HOST e SMTP_FROM estão configurados "
        "no servidor."
    )
    notificacoes = list_notifications()
    if not notificacoes:
        st.info("Ainda não há tentativas de notificação.")
    else:
        st.dataframe(
            [
                {
                    "Pedido": f'#{item["pedido_id"]}',
                    "Canal": item["canal"],
                    "Destino": item["destino"],
                    "Assunto": item["assunto"],
                    "Status": "Enviado" if item["sucesso"] else "Não enviado",
                    "Erro": item["erro"] or "—",
                    "Data": item["criado_em"],
                }
                for item in notificacoes
            ],
            width="stretch",
            hide_index=True,
        )

with pedidos_tab:
    st.subheader("Registrar pedido")
    st.caption(
        "Pedidos desta tela são lançados manualmente. Compras feitas pelos "
        "clientes na vitrine também aparecem aqui."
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
    clientes_cadastrados = list_customers()
    cliente_opcoes = {None: "Novo/sem cadastro"}
    cliente_opcoes.update(
        {
            cliente["id"]: f'{cliente["nome"]} · {cliente["telefone"]}'
            for cliente in clientes_cadastrados
        }
    )
    cliente_selecionado_id = st.selectbox(
        "Vincular a cliente cadastrado",
        options=list(cliente_opcoes),
        format_func=lambda customer_id: cliente_opcoes[customer_id],
    )
    cliente_selecionado = (
        get_customer_by_id(cliente_selecionado_id)
        if cliente_selecionado_id is not None
        else None
    )
    with st.form("novo_pedido"):
        cliente = st.text_input(
            "Nome do cliente",
            value=cliente_selecionado["nome"] if cliente_selecionado else "",
        )
        contato = st.text_input(
            "Contato para combinar a entrega",
            value=cliente_selecionado["telefone"] if cliente_selecionado else "",
        )
        endereco = st.text_input(
            "Endereço de entrega",
            value=cliente_selecionado["endereco"] if cliente_selecionado else "",
        )
        cep = st.text_input(
            "CEP",
            value=cliente_selecionado["cep"] if cliente_selecionado else "",
        )
        ponto_referencia = st.text_input(
            "Ponto de referência",
            value=(
                cliente_selecionado["ponto_referencia"]
                if cliente_selecionado
                else ""
            ),
        )
        pagamento_status_manual = st.selectbox(
            "Status do pagamento",
            options=["Pendente", "Pago", "Cancelado"],
            key="status_pagamento_manual",
        )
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
        total_pedido = sum(
            float(produtos_por_id[produto_id]["preco"]) * int(quantidade)
            for produto_id, quantidade in quantidades.items()
        )
        st.caption(f"Total do pedido: {format_money(total_pedido)}")
        forma_pagamento_manual = st.selectbox(
            "Forma de pagamento principal",
            options=[
                "PIX",
                "Dinheiro",
                "Cartão de Crédito",
                "Cartão de Débito",
                "Transferência",
            ],
            key="forma_pagamento_manual",
        )
        valor_pagamento_1 = st.number_input(
            "Valor da forma principal",
            min_value=0.01,
            max_value=float(max(total_pedido, 0.01)),
            value=float(total_pedido),
            step=1.0,
            format="%.2f",
            key="valor_pagamento_manual_1",
        )
        forma_pagamento_2 = st.selectbox(
            "Segunda forma de pagamento (opcional)",
            options=[
                "Nenhuma",
                "PIX",
                "Dinheiro",
                "Cartão de Crédito",
                "Cartão de Débito",
                "Transferência",
            ],
            key="forma_pagamento_manual_2",
        )
        valor_pagamento_2 = None
        parcelas_cartao = 1
        if forma_pagamento_2 != "Nenhuma":
            valor_pagamento_2 = st.number_input(
                "Valor da segunda forma",
                min_value=0.01,
                max_value=float(max(total_pedido - float(valor_pagamento_1), 0.01)),
                value=float(
                    max(round(total_pedido - float(valor_pagamento_1), 2), 0.01)
                ),
                step=1.0,
                format="%.2f",
                key="valor_pagamento_manual_2",
            )
        if (
            forma_pagamento_manual == "Cartão de Crédito"
            or forma_pagamento_2 == "Cartão de Crédito"
        ):
            parcelas_cartao = st.selectbox(
                "Parcelas no Cartão de Crédito",
                options=list(range(1, 13)),
                index=0,
                format_func=lambda parcelas: (
                    f"{parcelas}x de "
                    f"{format_money((valor_pagamento_1 if forma_pagamento_manual == 'Cartão de Crédito' else valor_pagamento_2 or total_pedido) / parcelas)}"
                ),
                key="parcelas_cartao_manual",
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
            pedido_id = create_order(
                cliente,
                contato,
                observacao,
                itens,
                endereco=endereco,
                ponto_referencia=ponto_referencia,
                cep=cep,
                forma_pagamento=forma_pagamento_manual,
                pagamento_status=pagamento_status_manual,
                parcelas=1,
                cliente_id=cliente_selecionado_id,
                forma_pagamento_2=(
                    "" if forma_pagamento_2 == "Nenhuma" else forma_pagamento_2
                ),
                valor_pagamento_1=float(valor_pagamento_1),
                valor_pagamento_2=(
                    float(valor_pagamento_2)
                    if valor_pagamento_2 is not None
                    else None
                ),
                parcelas_cartao=int(parcelas_cartao),
            )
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
            st.write(f'**Endereço:** {pedido["endereco"] or "Não informado"}')
            st.write(f'**CEP:** {pedido["cep"] or "Não informado"}')
            st.write(
                f'**Pagamento:** '
                f'{pedido["forma_pagamento"] or "A confirmar"}'
            )
            if pedido["forma_pagamento_2"]:
                st.write(
                    f'**Pagamento 2:** {pedido["forma_pagamento_2"]} '
                    f'— {format_money(pedido["valor_pagamento_2"] or 0)}'
                )
                st.write(
                    f'**Pagamento 1:** '
                    f'{format_money(pedido["valor_pagamento_1"] or pedido["total"])}'
                )
            if pedido["parcelas_cartao"] > 1:
                st.write(
                    f'**Cartão de crédito:** '
                    f'{pedido["parcelas_cartao"]}x'
                )
            st.write(
                f'**Status do pagamento:** '
                f'{pedido["pagamento_status"]}'
            )
            st.write(f'**Parcelas:** {pedido["parcelas"]}')
            with st.form(f'pagamento_pedido_{pedido["id"]}'):
                pagamento_forma = st.selectbox(
                    "Forma confirmada",
                    options=[
                        "PIX",
                        "Dinheiro",
                        "Cartão de Crédito",
                        "Cartão de Débito",
                        "Transferência",
                        "Cartão",
                    ],
                    index=[
                        "PIX",
                        "Dinheiro",
                        "Cartão de Crédito",
                        "Cartão de Débito",
                        "Transferência",
                        "Cartão",
                    ].index(
                        pedido["forma_pagamento"]
                        if pedido["forma_pagamento"] in (
                            "PIX",
                            "Dinheiro",
                            "Cartão de Crédito",
                            "Cartão de Débito",
                            "Transferência",
                            "Cartão",
                        )
                        else "PIX"
                    ),
                    key=f'forma_confirmada_{pedido["id"]}',
                )
                pagamento_estado = st.selectbox(
                    "Situação",
                    options=["Pendente", "Pago", "Cancelado"],
                    index=["Pendente", "Pago", "Cancelado"].index(
                        pedido["pagamento_status"]
                    ),
                    key=f'situacao_pagamento_{pedido["id"]}',
                )
                pagamento_parcelas = st.number_input(
                    "Quantidade de parcelas",
                    min_value=1,
                    max_value=24,
                    value=int(pedido["parcelas"]),
                    step=1,
                    key=f'parcelas_pedido_{pedido["id"]}',
                )
                salvar_pagamento = st.form_submit_button(
                    "Salvar dados do pagamento"
                )
            if salvar_pagamento:
                try:
                    update_order_payment(
                        pedido["id"],
                        pagamento_forma,
                        pagamento_estado,
                        int(pagamento_parcelas),
                        forma_pagamento_2=pedido["forma_pagamento_2"],
                        valor_pagamento_1=pedido["valor_pagamento_1"],
                        valor_pagamento_2=pedido["valor_pagamento_2"],
                        parcelas_cartao=int(pedido["parcelas_cartao"]),
                    )
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.success("Dados do pagamento atualizados.")
                    st.rerun()
            st.write(
                f'**Ponto de referência:** '
                f'{pedido["ponto_referencia"] or "Não informado"}'
            )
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
                        st.toast(
                            f'Pedido #{pedido["id"]}: '
                            f'{ORDER_STATUSES[novo_status]}',
                            icon="✅",
                        )
                        st.rerun()

with financeiro_tab:
    st.caption(
        "O financeiro não é alterado automaticamente ao registrar um pedido. "
        "Lance a entrada quando o pagamento for recebido e confirmado."
    )
    hoje = date.today()
    st.subheader("Consultar por período")
    periodo_tipo = st.segmented_control(
        "Período",
        options=["Dia", "Semana", "Mês", "Ano"],
        default="Mês",
        key="periodo_financeiro",
    )
    data_periodo = st.date_input(
        "Data de referência",
        value=hoje,
        key="data_periodo_financeiro",
    )
    if periodo_tipo == "Dia":
        inicio_periodo = data_periodo
        fim_periodo = data_periodo + timedelta(days=1)
        titulo_periodo = data_periodo.strftime("%d/%m/%Y")
    elif periodo_tipo == "Semana":
        inicio_periodo = data_periodo - timedelta(days=data_periodo.weekday())
        fim_periodo = inicio_periodo + timedelta(days=7)
        titulo_periodo = (
            f"{inicio_periodo.strftime('%d/%m/%Y')} a "
            f"{(fim_periodo - timedelta(days=1)).strftime('%d/%m/%Y')}"
        )
    elif periodo_tipo == "Mês":
        inicio_periodo = data_periodo.replace(day=1)
        if inicio_periodo.month == 12:
            fim_periodo = inicio_periodo.replace(year=inicio_periodo.year + 1, month=1)
        else:
            fim_periodo = inicio_periodo.replace(month=inicio_periodo.month + 1)
        titulo_periodo = data_periodo.strftime("%m/%Y")
    else:
        inicio_periodo = date(data_periodo.year, 1, 1)
        fim_periodo = date(data_periodo.year + 1, 1, 1)
        titulo_periodo = str(data_periodo.year)

    resumo_periodo = get_finance_summary(
        inicio_periodo.isoformat(), fim_periodo.isoformat()
    )
    periodo_entrada, periodo_saida, periodo_resultado = st.columns(3)
    periodo_entrada.metric(
        f"Entradas • {titulo_periodo}",
        format_money(resumo_periodo["entradas"]),
    )
    periodo_saida.metric(
        f"Saídas • {titulo_periodo}",
        format_money(resumo_periodo["saidas"]),
    )
    periodo_resultado.metric(
        f"Resultado • {titulo_periodo}",
        format_money(resumo_periodo["saldo"]),
    )

    lancamentos_periodo = list_finance_entries(
        inicio_periodo.isoformat(), fim_periodo.isoformat()
    )
    if lancamentos_periodo:
        st.dataframe(
            [
                {
                    "ID": item["id"],
                    "Data": item["data"],
                    "Tipo": "Entrada" if item["tipo"] == "entrada" else "Saída",
                    "Categoria": item["categoria"],
                    "Descrição": item["descricao"],
                    "Valor": format_money(item["valor"]),
                }
                for item in lancamentos_periodo
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("Não há lançamentos financeiros neste período.")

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
        forma_pagamento_lancamento = st.selectbox(
            "Forma de pagamento",
            options=["Não informado", "PIX", "Dinheiro", "Cartão"],
            disabled=tipo != "entrada",
        )
        parcelas_lancamento = st.number_input(
            "Parcelas",
            min_value=1,
            max_value=24,
            value=1,
            step=1,
            disabled=tipo != "entrada",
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
                forma_pagamento_lancamento,
                int(parcelas_lancamento),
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
                "Pagamento": item["forma_pagamento"],
                "Parcelas": item["parcelas"],
            }
            for item in lancamentos
        ],
        width="stretch",
        hide_index=True,
    )
