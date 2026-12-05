import streamlit as st

from ui import apply_app_styles
from catalog_view import render_catalog


st.set_page_config(
    page_title="Saboaria Artesanal",
    page_icon="🌿",
    layout="wide",
    initial_sidebar_state="collapsed",
)
apply_app_styles()
render_catalog()
