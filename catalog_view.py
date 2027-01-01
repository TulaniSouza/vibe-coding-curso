import streamlit as st
from streamlit_autorefresh import st_autorefresh

from catalog_db import list_public_saboes
from database import (
    authenticate_customer,
    create_order,
    get_customer_by_id,
    get_customer_orders,
    get_order_tracking,
    register_customer,
)
from database import ORDER_STATUSES
from photo_storage import get_photo_path
from ui import format_description


def render_catalog():
    st_autorefresh(interval=60_000, key="catalog_auto_refresh")
    if "carrinho" not in st.session_state:
        st.session_state.carrinho = {}

    st.markdown(
        """
        <style>
        .block-container { max-width: 1120px !important; }
        [data-testid="stMarkdownContainer"] p,
        [data-testid="stCaptionContainer"],
        label { font-size: 1.08rem !important; line-height: 1.55 !important; }
        [data-testid="stTextInput"] input,
        [data-testid="stTextArea"] textarea {
            min-height: 48px !important;
            font-size: 1.08rem !important;
            border-radius: 10px !important;
        }
        [data-testid="stNumberInput"] {
            max-width: 150px !important;
        }
        [data-testid="stNumberInput"] input {
            min-height: 44px !important;
            font-size: 1.05rem !important;
        }
        button {
            min-height: 44px !important;
            border-radius: 999px !important;
            font-weight: 700 !important;
        }
        [data-testid="stVerticalBlockBorderWrapper"] {
            border-radius: 18px !important;
            box-shadow: 0 8px 28px rgba(82, 109, 85, .08);
        }
        .track-card {
            background: linear-gradient(135deg, #f4eee9, #edf3e9);
            border: 1px solid #dddcca;
            border-radius: 18px;
            padding: 1.25rem;
        }
        .trust-line {
            background: #fffefa;
            border-left: 4px solid #6f8b72;
            border-radius: 10px;
            padding: .85rem 1rem;
            margin: .75rem 0;
        }
        .brand-mark { color: #526d55 !important; font-size: .78rem;
                      letter-spacing: .22em; text-transform: uppercase;
                      font-weight: 700; }
        .hero { background: #e8ede3; border-radius: 18px; padding: 2.8rem 3rem;
                margin: 1.5rem 0 2rem; }
        .hero-kicker { color: #526d55 !important; letter-spacing: .16em;
                       text-transform: uppercase; font-size: .76rem; font-weight: 700; }
        .hero-title { color: #233b30 !important; font: 2.7rem Georgia, serif;
                      line-height: 1.15; margin: .7rem 0; }
        .hero-copy { color: #43554a !important; font-size: 1.05rem;
                     max-width: 650px; }
        @media (max-width: 560px) {
            .hero { padding: 1.6rem 1.25rem; margin: 1rem 0 1.5rem; }
            .hero-title { font-size: 2rem; }
            .hero-copy { font-size: 1rem; }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    st.markdown(
        '<div class="brand-mark">Saboaria artesanal</div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        """
        <section class="hero">
          <div class="hero-kicker">Feito à mão, com cuidado</div>
          <div class="hero-title">Um cuidado simples.<br>Mais perto da natureza.</div>
          <div class="hero-copy">
            Conheça sabonetes artesanais preparados em pequenos lotes,
            com ingredientes botânicos e atenção a cada detalhe.
          </div>
        </section>
        """,
        unsafe_allow_html=True,
    )

    col_titulo, col_busca = st.columns([1.2, 1])
    with col_titulo:
        st.subheader("Conheça a coleção")
        st.caption("Explore os aromas e encontre um novo favorito.")
    with col_busca:
        busca = st.text_input(
            "Buscar na coleção",
            placeholder="Nome ou ingrediente botânico",
            label_visibility="collapsed",
            key="busca_vitrine",
        )

    saboes = list_public_saboes()
    categoria_filtro = st.segmented_control(
        "Categoria",
        options=["Todas", "Sabonete", "Kit", "Muda de planta"],
        default="Todas",
        key="categoria_vitrine",
    )
    if categoria_filtro != "Todas":
        saboes = [
            sabao
            for sabao in saboes
            if sabao["categoria"] == categoria_filtro
        ]

    termo = busca.strip().casefold()
    if termo:
        palavras = termo.split()
        saboes = [
            sabao
            for sabao in saboes
            if all(
                palavra
                in (
                    sabao["nome"].casefold()
                    + " "
                    + sabao["botanico"].casefold()
                    + " "
                    + sabao["descricao"].casefold()
                    + " "
                    + sabao["categoria"].casefold()
                )
                for palavra in palavras
            )
        ]

    if not saboes:
        st.info(
            "Não encontramos produtos com essa busca ou categoria."
            if termo
            or categoria_filtro != "Todas"
            else "A coleção está sendo preparada. Volte em breve."
        )
    else:
        for inicio in range(0, len(saboes), 3):
            colunas = st.columns(3, gap="large")
            for coluna, sabao in zip(colunas, saboes[inicio : inicio + 3]):
                with coluna:
                    with st.container(border=True):
                        if sabao["fotos"]:
                            st.image(
                                get_photo_path(sabao["fotos"][0]),
                                use_container_width=True,
                            )
                        else:
                            st.markdown(
                                "<div style='height:220px;background:#edf0e8;"
                                "border-radius:8px;display:grid;place-items:center;"
                                "color:#758472'>Imagem em breve</div>",
                                unsafe_allow_html=True,
                            )
                        st.caption(sabao["botanico"])
                        st.subheader(sabao["nome"])
                        if sabao["descricao"]:
                            st.markdown(
                                format_description(sabao["descricao"]),
                                unsafe_allow_html=False,
                            )
                        if sabao["peso_gramas"] > 0:
                            st.caption(f'{sabao["peso_gramas"]} g')
                        st.markdown(
                            f"**R$ {sabao['preco']:.2f}**".replace(".", ",")
                        )
                        if sabao["disponivel"]:
                            st.markdown(
                                "<span style='color:#3e5944;font-weight:700'>"
                                "Em estoque</span>",
                                unsafe_allow_html=True,
                            )
                        else:
                            st.markdown(
                                "<span style='color:#9b3a32;font-weight:700'>"
                                "Esgotado</span>",
                                unsafe_allow_html=True,
                            )
                        quantidade = st.number_input(
                            "Quantidade",
                            min_value=1,
                            max_value=max(1, sabao["estoque"]),
                            step=1,
                            value=1,
                            key=f"quantidade_catalogo_{sabao['id']}",
                            disabled=not sabao["disponivel"],
                        )
                        if st.button(
                            "Adicionar ao carrinho",
                            key=f"adicionar_catalogo_{sabao['id']}",
                            disabled=not sabao["disponivel"],
                        ):
                            produto_id = sabao["id"]
                            atual = st.session_state.carrinho.get(produto_id, 0)
                            nova_quantidade = atual + int(quantidade)
                            if atual >= sabao["estoque"]:
                                st.warning(
                                    f'Todas as {sabao["estoque"]} unidade(s) disponíveis '
                                    "já estão no carrinho."
                                )
                            else:
                                quantidade_adicionada = min(
                                    nova_quantidade,
                                    sabao["estoque"],
                                )
                                st.session_state.carrinho[produto_id] = (
                                    quantidade_adicionada
                                )
                                st.success(
                                    f"{sabao['nome']} adicionado ao carrinho."
                                )

    st.divider()
    st.markdown('<div id="seu-pedido"></div>', unsafe_allow_html=True)
    st.subheader("Seu pedido")
    carrinho = st.session_state.carrinho
    produtos_por_id = {
        sabao["id"]: sabao for sabao in list_public_saboes()
    }
    itens_carrinho = [
        (produto_id, quantidade)
        for produto_id, quantidade in carrinho.items()
        if quantidade > 0
        and produto_id in produtos_por_id
    ]

    if not itens_carrinho:
        st.info("Seu carrinho está vazio.")
    else:
        total = 0.0
        st.caption(
            "Confira os itens antes de finalizar. Você pode ajustar ou excluir "
            "qualquer produto."
        )
        for produto_id, quantidade in itens_carrinho:
            produto = produtos_por_id[produto_id]
            subtotal = produto["preco"] * quantidade
            total += subtotal
            with st.container(border=True):
                nome_col, preco_col = st.columns([3, 1])
                with nome_col:
                    st.markdown(f"**{produto['nome']}**")
                    st.caption(produto["categoria"])
                with preco_col:
                    st.markdown(
                        f"**R$ {subtotal:.2f}**".replace(".", ",")
                    )
                quantidade_col, remover_col = st.columns([2, 1])
                with quantidade_col:
                    quantidade_editada = st.number_input(
                        "Quantidade",
                        min_value=1,
                        max_value=max(1, produto["estoque"]),
                        value=min(quantidade, produto["estoque"]),
                        step=1,
                        key=f"carrinho_quantidade_{produto_id}",
                    )
                    if quantidade_editada != quantidade:
                        carrinho[produto_id] = quantidade_editada
                        st.rerun()
                with remover_col:
                    st.write("")
                    st.write("")
                    if st.button(
                        "Excluir",
                        key=f"remover_catalogo_{produto_id}",
                        type="secondary",
                    ):
                        carrinho.pop(produto_id, None)
                        st.rerun()
        st.markdown(
            "<div style='background:#e8ede3;border-radius:12px;"
            "padding:1rem;margin-top:.5rem;text-align:right'>"
            f"<strong style='font-size:1.25rem'>Total: R$ {total:.2f}</strong>"
            "</div>".replace(".", ","),
            unsafe_allow_html=True,
        )

        st.subheader("Conta para concluir e acompanhar")
        cliente = (
            get_customer_by_id(st.session_state.customer_id)
            if st.session_state.get("customer_id")
            else None
        )
        if cliente:
            st.success(f'Conectado como {cliente["nome"]}')
            st.caption(cliente["email"])
            if st.button("Sair da conta"):
                st.session_state.pop("customer_id", None)
                st.rerun()
        else:
            entrar_tab, cadastrar_tab = st.tabs(["Entrar", "Criar conta"])
            with entrar_tab:
                with st.form("entrar_cliente"):
                    email_login = st.text_input("E-mail")
                    senha_login = st.text_input("Senha", type="password")
                    entrar = st.form_submit_button("Entrar")
                if entrar:
                    try:
                        cliente_login = authenticate_customer(
                            email_login, senha_login
                        )
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        st.session_state.customer_id = cliente_login["id"]
                        st.success("Conta acessada.")
                        st.rerun()

            with cadastrar_tab:
                with st.form("cadastrar_cliente"):
                    novo_nome = st.text_input("Nome completo")
                    novo_email = st.text_input("E-mail")
                    novo_telefone = st.text_input("Telefone")
                    novo_cep = st.text_input("CEP", placeholder="00000-000")
                    novo_endereco = st.text_area(
                        "Endereço completo",
                        placeholder="Rua, número, bairro, cidade e complemento",
                    )
                    novo_referencia = st.text_input("Ponto de referência")
                    nova_senha = st.text_input("Senha", type="password")
                    nova_senha_confirmacao = st.text_input(
                        "Repita a senha", type="password"
                    )
                    consentimento_lgpd = st.checkbox(
                        "Autorizo o uso dos meus dados para cadastro, pedidos e "
                        "comunicações sobre minhas compras."
                    )
                    cadastrar = st.form_submit_button("Criar conta")
                if cadastrar:
                    if nova_senha != nova_senha_confirmacao:
                        st.error("As senhas não conferem.")
                    elif not consentimento_lgpd:
                        st.error("É necessário autorizar o uso dos dados.")
                    else:
                        try:
                            cliente_id = register_customer(
                                novo_nome,
                                novo_email,
                                novo_telefone,
                                novo_endereco,
                                novo_cep,
                                novo_referencia,
                                nova_senha,
                                consentimento_lgpd=True,
                            )
                        except ValueError as error:
                            st.error(str(error))
                        else:
                            st.session_state.customer_id = cliente_id
                            st.success("Conta criada. Agora finalize o pedido.")
                            st.rerun()

        if not cliente:
            st.caption(
                "Entre ou crie uma conta simples para finalizar e acompanhar seu pedido."
            )
        else:
            with st.form("finalizar_compra"):
                nome = st.text_input("Seu nome", value=cliente["nome"])
                with st.expander("Dados de entrega cadastrados", expanded=False):
                    contato = st.text_input(
                        "WhatsApp ou telefone", value=cliente["telefone"]
                    )
                    cep = st.text_input(
                        "CEP", value=cliente["cep"], placeholder="00000-000"
                    )
                    st.markdown(
                        "Não sabe seu CEP? "
                        "[Encontre pelo endereço nos Correios]("
                        "https://buscacepinterativo.correios.com.br/app/endereco/index.php)"
                    )
                    endereco = st.text_area(
                        "Rua, número, bairro e complemento",
                        value=cliente["endereco"],
                    )
                    ponto_referencia = st.text_input(
                        "Ponto de referência",
                        value=cliente["ponto_referencia"],
                    )
                forma_pagamento = st.selectbox(
                    "Forma de pagamento",
                    options=[
                        "A confirmar",
                        "PIX",
                        "Dinheiro",
                        "Cartão na entrega",
                    ],
                )
                observacao = st.text_area("Observações do pedido")
                finalizar = st.form_submit_button("Finalizar pedido")

        if cliente:
            if finalizar:
                somente_digitos = "".join(
                    caractere for caractere in contato if caractere.isdigit()
                )
                cep_somente_digitos = "".join(
                    caractere for caractere in cep if caractere.isdigit()
                )
                if (
                    not nome.strip()
                    or len(somente_digitos) < 10
                    or len(cep_somente_digitos) != 8
                    or not endereco.strip()
                ):
                    st.error(
                        "Preencha nome, WhatsApp/telefone válido, CEP com 8 dígitos "
                        "e endereço completo."
                    )
                else:
                    try:
                        pedido_id = create_order(
                            nome,
                            contato,
                            observacao,
                            itens_carrinho,
                            endereco=endereco,
                            ponto_referencia=ponto_referencia,
                            cep=cep,
                            forma_pagamento=forma_pagamento,
                            cliente_id=cliente["id"],
                        )
                    except ValueError as error:
                        st.error(str(error))
                    except Exception:
                        st.error(
                            "Não foi possível finalizar o pedido agora. "
                            "Tente novamente em instantes."
                        )
                    else:
                        st.session_state.carrinho = {}
                        st.success(
                            f"Pedido #{pedido_id} enviado! "
                            "Acompanhe o andamento na área Minha conta."
                        )
                        st.rerun()

    st.divider()
    st.markdown(
        '<div class="trust-line">'
        "<strong>Compra tranquila</strong><br>"
        "Seu pedido fica registrado na saboaria. O pagamento e a entrega "
        "serão confirmados diretamente pelo contato informado."
        "</div>",
        unsafe_allow_html=True,
    )
    if st.session_state.get("customer_id"):
        st.subheader("Minha conta — meus pedidos")
        meus_pedidos = get_customer_orders(st.session_state["customer_id"])
        if not meus_pedidos:
            st.info("Você ainda não fez pedidos.")
        for pedido in meus_pedidos:
            etapa = {
                "novo": "Pedido recebido",
                "separando": "Estamos separando",
                "pronto": "Pronto para envio",
                "enviado": "Pedido enviado",
                "cancelado": "Pedido cancelado",
            }
            with st.container(border=True):
                st.markdown(f'### Pedido #{pedido["id"]}')
                st.write(f'**Situação:** {etapa[pedido["status"]]}')
                st.write(f'**Pagamento:** {pedido["forma_pagamento"]}')
                st.write(f'**Status do pagamento:** {pedido["pagamento_status"]}')
                st.write(f'**Parcelas:** {pedido["parcelas"]}')
                st.write(f'**Total:** R$ {pedido["total"]:.2f}'.replace(".", ","))
    elif not itens_carrinho:
        st.subheader("Acompanhar meus pedidos")
        st.caption("Entre na sua conta para ver pedidos feitos por você.")
        entrar_tab, cadastrar_tab = st.tabs(["Entrar", "Criar conta"])
        with entrar_tab:
            with st.form("entrar_cliente_sem_carrinho"):
                email_login = st.text_input("E-mail")
                senha_login = st.text_input("Senha", type="password")
                entrar = st.form_submit_button("Entrar")
            if entrar:
                try:
                    cliente_login = authenticate_customer(
                        email_login, senha_login
                    )
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.session_state.customer_id = cliente_login["id"]
                    st.success("Conta acessada.")
                    st.rerun()
        with cadastrar_tab:
            with st.form("cadastrar_cliente_sem_carrinho"):
                novo_nome = st.text_input("Nome completo")
                novo_email = st.text_input("E-mail")
                novo_telefone = st.text_input("Telefone")
                novo_cep = st.text_input("CEP", placeholder="00000-000")
                novo_endereco = st.text_area(
                    "Endereço completo",
                    placeholder="Rua, número, bairro, cidade e complemento",
                )
                novo_referencia = st.text_input("Ponto de referência")
                nova_senha = st.text_input("Senha", type="password")
                nova_senha_confirmacao = st.text_input(
                    "Repita a senha", type="password"
                )
                cadastrar = st.form_submit_button("Criar conta")
            if cadastrar:
                if nova_senha != nova_senha_confirmacao:
                    st.error("As senhas não conferem.")
                else:
                    try:
                        cliente_id = register_customer(
                            novo_nome,
                            novo_email,
                            novo_telefone,
                            novo_endereco,
                            novo_cep,
                            novo_referencia,
                            nova_senha,
                        )
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        st.session_state.customer_id = cliente_id
                        st.success("Conta criada.")
                        st.rerun()
    st.caption("Saboaria artesanal • Feito em pequenos lotes")
