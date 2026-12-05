import streamlit as st

from catalog_db import list_public_saboes
from photo_storage import get_photo_path
from ui import format_description


def render_catalog():
    st.markdown(
        """
        <style>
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
    termo = busca.strip().casefold()
    if termo:
        saboes = [
            sabao
            for sabao in saboes
            if termo in sabao["nome"].casefold()
            or termo in sabao["botanico"].casefold()
            or termo in sabao["descricao"].casefold()
        ]

    if not saboes:
        st.info(
            "Não encontramos produtos com essa busca."
            if termo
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
                        st.markdown(
                            f"**R$ {sabao['preco']:.2f}**".replace(".", ",")
                        )

    st.divider()
    st.caption("Saboaria artesanal • Feito em pequenos lotes")
