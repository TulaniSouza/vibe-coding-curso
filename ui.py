import streamlit as st


def format_description(text):
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return normalized.replace("\n", "  \n")


def apply_app_styles():
    st.markdown(
        """
        <style>
        :root { color-scheme: light; }
        [data-testid="stAppViewContainer"],
        [data-testid="stMain"],
        [data-testid="stHeader"] {
            background: #f7f5ef !important;
            color: #29372e !important;
        }
        [data-testid="stHeader"] { background: rgba(247, 245, 239, .96) !important; }
        [data-testid="stToolbar"] { display: none !important; }
        .block-container { max-width: 1180px; padding: 2rem 1.5rem 3rem; }
        h1, h2, h3, h4, p, label,
        [data-testid="stMarkdownContainer"],
        [data-testid="stCaptionContainer"] {
            color: #29372e !important;
        }
        h1, h2, h3 { color: #233b30 !important; font-family: Georgia, serif; }
        [data-testid="stVerticalBlockBorderWrapper"] {
            background: #fffefa !important;
            border-color: #e5e2d9 !important;
            border-radius: 14px;
        }
        [data-testid="stTextInput"] input,
        [data-testid="stNumberInput"] input,
        [data-testid="stTextArea"] textarea,
        [data-testid="stSelectbox"] [role="combobox"],
        [data-testid="stMultiSelect"] [role="combobox"] {
            background: #fffefa !important;
            color: #29372e !important;
            border-color: #c9cfc5 !important;
        }
        [data-testid="stTextInput"] input::placeholder,
        [data-testid="stTextArea"] textarea::placeholder {
            color: #68766d !important;
            opacity: 1;
        }
        [data-testid="stNumberInput"] {
            max-width: 220px;
        }
        [data-testid="stImage"] img {
            display: block;
            width: 100%;
            max-width: 100%;
            height: auto;
            object-fit: cover;
            border-radius: 8px;
        }
        button[kind="primary"] {
            background: #526d55 !important;
            border-color: #526d55 !important;
            color: #ffffff !important;
        }
        button[kind="primary"]:hover {
            background: #3e5944 !important;
            border-color: #3e5944 !important;
        }
        [data-testid="stTabs"] button[role="tab"] {
            color: #435b49 !important;
        }
        @media (max-width: 900px) {
            [data-testid="stHorizontalBlock"] > [data-testid="column"] {
                flex: 1 1 calc(50% - .75rem) !important;
                width: calc(50% - .75rem) !important;
                min-width: calc(50% - .75rem) !important;
            }
        }
        @media (max-width: 560px) {
            .block-container { padding: 1.25rem 1rem 2rem; }
            [data-testid="stHorizontalBlock"] {
                flex-wrap: wrap;
                gap: .75rem;
            }
            [data-testid="stHorizontalBlock"] > [data-testid="column"] {
                flex: 1 1 100% !important;
                width: 100% !important;
                min-width: 100% !important;
            }
            [data-testid="stTabs"] [role="tablist"] {
                overflow-x: auto;
                flex-wrap: nowrap;
            }
            [data-testid="stTabs"] button[role="tab"] {
                flex: 0 0 auto;
                white-space: nowrap;
            }
            button, [role="button"], [data-testid="stFormSubmitButton"] button {
                min-height: 44px !important;
                width: 100%;
            }
            [data-testid="stDataFrame"] {
                max-width: 100%;
                overflow-x: auto;
            }
            [data-testid="stHorizontalBlock"],
            [data-testid="stForm"],
            [data-testid="stExpander"] {
                max-width: 100%;
            }
        }
        @media (min-width: 361px) and (max-width: 430px) {
            .block-container { padding-left: .75rem !important; padding-right: .75rem !important; }
            h1 { font-size: 1.75rem !important; }
            h2 { font-size: 1.35rem !important; }
            [data-testid="stNumberInput"] { max-width: 100%; }
        }
        @media (max-width: 360px) {
            .block-container { padding-left: .5rem !important; padding-right: .5rem !important; }
            h1 { font-size: 1.55rem !important; }
            h2 { font-size: 1.25rem !important; }
        }
        @media (min-width: 768px) and (max-width: 900px) {
            .block-container { max-width: 760px; padding-left: 1.25rem; padding-right: 1.25rem; }
            [data-testid="stHorizontalBlock"] > [data-testid="column"] {
                flex: 1 1 calc(50% - .75rem) !important;
            }
        }
        @media (min-width: 1366px) {
            .block-container { max-width: 1180px; }
            button, [role="button"] { min-height: 40px; }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
