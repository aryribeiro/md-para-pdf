import streamlit as st
import subprocess
import os
import tempfile
import shutil
import uuid
import html
import re
from pathlib import Path
import platform
import threading
import time
import random
from xml.sax.saxutils import escape

import markdown as md_lib

# ---------------------------------------------------------------------------
# SETUP DO PATH DO LIBREOFFICE
# ---------------------------------------------------------------------------
def setup_libreoffice_path():
    """Adiciona o LibreOffice ao PATH do sistema se necessário."""
    if platform.system() == "Windows":
        possible_paths = [
            r"C:\Program Files\LibreOffice\program",
            r"C:\Program Files (x86)\LibreOffice\program",
        ]
    elif platform.system() == "Darwin":
        possible_paths = ["/Applications/LibreOffice.app/Contents/MacOS"]
    else:
        possible_paths = ["/usr/bin", "/usr/local/bin"]

    for path in possible_paths:
        if os.path.exists(path) and path not in os.environ.get("PATH", ""):
            os.environ["PATH"] = path + os.pathsep + os.environ.get("PATH", "")
            break

setup_libreoffice_path()

# ---------------------------------------------------------------------------
# CONFIGURAÇÃO DE PÁGINA E CSS (compacto, para caber no lightbox do AtlasDocs)
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="Conversor MD para PDF",
    page_icon="📄",
    layout="centered",
    initial_sidebar_state="collapsed",
)

st.markdown("""
<style>
    .main {
        background-color: #ffffff;
        color: #333333;
    }
    .block-container {
        padding-top: 0rem !important;
        padding-bottom: 0rem !important;
        max-width: 28rem !important;
    }
    header {display: none !important;}
    footer {display: none !important;}
    #MainMenu {display: none !important;}
    div[data-testid="stAppViewBlockContainer"] {
        padding-top: 0 !important;
        padding-bottom: 0 !important;
    }
    div[data-testid="stVerticalBlock"] {
        gap: 0 !important;
        padding-top: 0 !important;
        padding-bottom: 0 !important;
    }
    .element-container {
        margin-top: 0 !important;
        margin-bottom: 0 !important;
    }
    .stDownloadButton button {
        width: 100% !important;
        padding: 0.6rem 2rem;
    }
</style>
""", unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# GERENCIAMENTO DE FONTES E FONTCONFIG COM TTL CACHE (24 HORAS)
# (mesma técnica do app irmão "libreoffice": fontes embarcadas em
# static/fonts + fonts.conf próprio + env passado ao subprocess)
# ---------------------------------------------------------------------------
STATIC_FONTS_DIR = Path(__file__).resolve().parent / "static" / "fonts"
FONT_EXTENSIONS = {".ttf", ".otf", ".ttc", ".otc"}

# A Noto Emoji entra SEMPRE como fallback (accept), nunca como preferência:
# ela tem glifos para dígitos (keycaps) e sequestraria os números do texto
# se fosse consultada antes das fontes de texto.
EMOJI_FALLBACK_FAMILIES = [
    "Liberation Sans",
    "Liberation Mono",
    "DejaVu Sans",
    "Arial",
    "sans-serif",
    "monospace",
]


@st.cache_resource(ttl=86400, show_spinner=False)
def prepare_font_environment():
    """Instala as fontes embarcadas (Noto Emoji) no ambiente do usuário e
    gera um fonts.conf que faz qualquer glifo ausente nas fontes de texto
    (emojis como U+2705/U+1F9EA) cair na Noto Emoji. Executa 1x a cada 24h."""
    user_fonts = Path.home() / ".fonts"
    user_share_fonts = Path.home() / ".local" / "share" / "fonts"

    for d in [user_fonts, user_share_fonts]:
        d.mkdir(parents=True, exist_ok=True)

    if STATIC_FONTS_DIR.is_dir():
        for font_path in STATIC_FONTS_DIR.rglob("*"):
            if font_path.is_file() and font_path.suffix.lower() in FONT_EXTENSIONS:
                for target_dir in [user_fonts, user_share_fonts]:
                    dest = target_dir / font_path.name
                    if not dest.exists() or dest.stat().st_size != font_path.stat().st_size:
                        try:
                            shutil.copy2(font_path, dest)
                        except OSError:
                            pass

    config_dir = Path.home() / ".config" / "fontconfig"
    config_dir.mkdir(parents=True, exist_ok=True)
    conf_file = config_dir / "fonts.conf"

    xml_lines = [
        '<?xml version="1.0"?>',
        '<!DOCTYPE fontconfig SYSTEM "fonts.dtd">',
        '<fontconfig>',
        '  <include ignore_missing="yes">/etc/fonts/fonts.conf</include>',
        f'  <dir>{escape(str(STATIC_FONTS_DIR))}</dir>',
        f'  <dir>{escape(str(user_fonts))}</dir>',
        f'  <dir>{escape(str(user_share_fonts))}</dir>',
        '',
        '  <!-- Fallback de emoji: acrescenta a Noto Emoji DEPOIS das fontes de texto -->',
    ]
    for family in EMOJI_FALLBACK_FAMILIES:
        xml_lines.extend([
            '  <alias binding="weak">',
            f'    <family>{escape(family)}</family>',
            '    <accept><family>Noto Emoji</family></accept>',
            '  </alias>',
        ])
    xml_lines.append('</fontconfig>')

    conf_file.write_text("\n".join(xml_lines), encoding="utf-8")

    if platform.system() == "Linux":
        try:
            subprocess.run(
                ["fc-cache", "-f", str(STATIC_FONTS_DIR), str(user_fonts)],
                capture_output=True, timeout=15,
            )
        except Exception:
            pass

    env = os.environ.copy()
    env["FONTCONFIG_FILE"] = str(conf_file)
    env["FONTCONFIG_PATH"] = str(config_dir)
    env["SAL_VCL_FONTPATH"] = os.pathsep.join(
        str(p) for p in [STATIC_FONTS_DIR, user_fonts, user_share_fonts]
    )
    return env

# ---------------------------------------------------------------------------
# TEMPLATE HTML PARA O PDF
# ---------------------------------------------------------------------------
# Placeholders com "%%...%%" em vez de {..} porque o CSS abaixo usa chaves
# literais — .format()/f-string entrariam em conflito com elas.
PDF_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<title>%%TITLE%%</title>
<style>
    @page {
        size: A4;
        margin: 2cm;
    }
    body {
        font-family: 'Liberation Sans', Arial, 'Noto Emoji', sans-serif;
        font-size: 11pt;
        line-height: 1.55;
        color: #222222;
    }
    h1, h2, h3, h4, h5, h6 {
        font-family: 'Liberation Sans', Arial, 'Noto Emoji', sans-serif;
        color: #111111;
        line-height: 1.25;
        margin-top: 1.3em;
        margin-bottom: 0.4em;
    }
    h1 { font-size: 22pt; border-bottom: 2px solid #dddddd; padding-bottom: 0.2em; }
    h2 { font-size: 17pt; border-bottom: 1px solid #eaeaea; padding-bottom: 0.15em; }
    h3 { font-size: 14pt; }
    h4 { font-size: 12pt; }
    h5, h6 { font-size: 11pt; }
    p, ul, ol, dl { margin: 0.6em 0; }
    li { margin: 0.2em 0; }
    a { color: #1a56db; text-decoration: none; }
    strong { color: #111111; }
    code {
        font-family: 'Liberation Mono', 'Courier New', monospace;
        font-size: 0.9em;
        background-color: #f2f2f2;
        padding: 0.1em 0.35em;
        border-radius: 3px;
    }
    pre {
        background-color: #f5f5f5;
        border: 1px solid #e0e0e0;
        border-radius: 4px;
        padding: 0.8em 1em;
        overflow-x: auto;
        line-height: 1.4;
    }
    pre code {
        background: none;
        padding: 0;
        border-radius: 0;
        font-size: 0.85em;
    }
    blockquote {
        margin: 0.8em 0;
        padding: 0.3em 1em;
        border-left: 4px solid #cccccc;
        color: #555555;
        background-color: #fafafa;
    }
    table {
        border-collapse: collapse;
        width: 100%;
        margin: 0.8em 0;
        font-size: 0.95em;
    }
    th, td {
        border: 1px solid #dddddd;
        padding: 0.4em 0.7em;
        text-align: left;
    }
    th {
        background-color: #f2f2f2;
    }
    img {
        max-width: 100%;
    }
    hr {
        border: none;
        border-top: 1px solid #dddddd;
        margin: 1.6em 0;
    }
</style>
</head>
<body>
%%CONTENT%%
</body>
</html>
"""

# O filtro HTML -> PDF do LibreOffice (writer_web_pdf_Export) não aplica de
# forma confiável bordas/fundo de TABELA vindos de um bloco <style> — mas
# respeita o atributo HTML "border=" e estilos inline nos próprios
# elementos. Por isso as tabelas passam por este pós-processamento depois
# do Markdown virar HTML (validado empiricamente antes de fechar o app).
_TAG_STYLE_RE = {tag: re.compile(rf'<{tag}(\s+style="([^"]*)")?\s*>') for tag in ("th", "td")}


def _merge_style(match, extra_style):
    existing = (match.group(2) or "").strip()
    if existing and not existing.endswith(";"):
        existing += ";"
    tag = match.group(0).lstrip("<").split(" ", 1)[0].rstrip(">")
    return f'<{tag} style="{existing}{extra_style}">'


def _style_tables_for_libreoffice(html_body):
    """Garante que as tabelas geradas pelo Markdown fiquem com bordas e
    cabeçalho visíveis no PDF final, preservando qualquer alinhamento de
    coluna que o Markdown já tenha definido (style="text-align: ...")."""
    html_body = html_body.replace(
        "<table>",
        '<table border="1" cellspacing="0" width="100%" '
        'style="border-collapse: collapse; width: 100%;">',
    )
    html_body = _TAG_STYLE_RE["th"].sub(
        lambda m: _merge_style(
            m,
            "border:1px solid #cccccc; padding:0.4em 0.7em; background-color:#f2f2f2;",
        ),
        html_body,
    )
    html_body = _TAG_STYLE_RE["td"].sub(
        lambda m: _merge_style(m, "border:1px solid #cccccc; padding:0.4em 0.7em;"),
        html_body,
    )
    return html_body


def markdown_to_html(md_text, title):
    """Renderiza o Markdown como um documento HTML completo e estilizado,
    pronto para ser convertido em PDF pelo LibreOffice."""
    html_body = md_lib.markdown(
        md_text,
        extensions=["extra", "codehilite", "sane_lists", "toc"],
        extension_configs={
            "codehilite": {"guess_lang": False, "noclasses": True},
        },
    )
    html_body = _style_tables_for_libreoffice(html_body)
    return (
        PDF_HTML_TEMPLATE
        .replace("%%TITLE%%", html.escape(title))
        .replace("%%CONTENT%%", html_body)
    )

# ---------------------------------------------------------------------------
# RESILIÊNCIA: LIMITE DE PROCESSOS CONCORRENTES E LIMPEZA DE ÓRFÃOS
# ---------------------------------------------------------------------------
@st.cache_resource(show_spinner=False)
def get_conversion_slots():
    """Semáforo global do processo: no máximo 2 instâncias simultâneas do
    LibreOffice. Cada soffice consome ~200-300 MB; sem este limite, N
    usuários simultâneos = N processos e o container do Streamlit Cloud
    (1 GB) morre por falta de memória. Usuários excedentes aguardam a vez."""
    return threading.BoundedSemaphore(2)


@st.cache_resource(show_spinner=False)
def cleanup_stale_artifacts():
    """Remove perfis lo_profile_* órfãos (de execuções que morreram no meio)
    com mais de 1h, evitando encher o disco do container. Roda 1x por boot."""
    cutoff = time.time() - 3600
    tmp = Path(tempfile.gettempdir())
    for path in tmp.glob("lo_profile_*"):
        try:
            if path.stat().st_mtime < cutoff:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass
    return True

# ---------------------------------------------------------------------------
# EXECUÇÃO DO LIBREOFFICE COM BACKOFF EXPONENCIAL
# ---------------------------------------------------------------------------
def run_lo_subprocess_with_backoff(cmd_args, env, max_retries=3, base_delay=0.5, max_delay=3.0):
    for attempt in range(max_retries):
        try:
            result = subprocess.run(
                cmd_args,
                capture_output=True,
                text=True,
                timeout=120,
                env=env,
            )
            if result.returncode == 0:
                return result
        except (subprocess.TimeoutExpired, OSError):
            pass

        if attempt < max_retries - 1:
            calculated_delay = min(max_delay, base_delay * (2 ** attempt))
            jitter = random.uniform(0, 0.3)
            time.sleep(calculated_delay + jitter)

    return None

# ---------------------------------------------------------------------------
# CONVERSÃO DE MARKDOWN PARA PDF
# ---------------------------------------------------------------------------
def convert_md_to_pdf(input_file, output_dir):
    """Converte um arquivo Markdown (.md) em PDF: o Markdown é primeiro
    renderizado como HTML estilizado e, em seguida, o LibreOffice
    (headless) transforma esse HTML em PDF."""
    input_path = Path(input_file)
    profile_dir = Path(tempfile.gettempdir()) / f"lo_profile_{uuid.uuid4().hex}"

    try:
        md_bytes = input_path.read_bytes()
        try:
            md_text = md_bytes.decode("utf-8")
        except UnicodeDecodeError:
            md_text = md_bytes.decode("latin-1")

        html_content = markdown_to_html(md_text, title=input_path.stem)

        html_path = input_path.with_suffix(".html")
        html_path.write_text(html_content, encoding="utf-8")

        env = prepare_font_environment()
        result = None
        with get_conversion_slots():
            for cmd in ("soffice", "libreoffice"):
                cmd_args = [
                    cmd,
                    "--headless",
                    "--norestore",
                    # as_uri() gera file:///C:/... no Windows e file:///tmp/... no
                    # Linux; "file://" + caminho cru falha silenciosamente no Windows
                    f"-env:UserInstallation={profile_dir.as_uri()}",
                    "--convert-to", "pdf",
                    "--outdir", str(output_dir),
                    str(html_path),
                ]
                result = run_lo_subprocess_with_backoff(cmd_args, env=env)
                if result and result.returncode == 0:
                    break

        if result is None or result.returncode != 0:
            error_msg = result.stderr.strip() if result and result.stderr else "Erro na conversão"
            st.error(f"❌ Erro na conversão: {error_msg}")
            return None

        output_file = Path(output_dir) / (html_path.stem + ".pdf")
        if output_file.exists() and output_file.stat().st_size > 0:
            return str(output_file)

        return None

    except Exception as e:
        st.error(f"❌ Erro ao converter: {str(e)}")
        return None
    finally:
        shutil.rmtree(profile_dir, ignore_errors=True)

# ---------------------------------------------------------------------------
# CACHE DE CONVERSÃO (TTL 1h)
# ---------------------------------------------------------------------------
class ConversionError(RuntimeError):
    """Falha de conversão — o erro já foi exibido na interface."""


@st.cache_data(ttl=3600, max_entries=8, show_spinner=False)
def convert_md_bytes_to_pdf(file_name: str, md_bytes: bytes) -> bytes:
    """Converte com cache por conteúdo: clicar em "Baixar PDF" dispara um
    rerun do script e, sem cache, o mesmo arquivo seria reconvertido do
    zero pelo LibreOffice a cada clique. Falhas levantam exceção de
    propósito — exceção não entra no cache, então erros transientes não
    ficam "grudados" por 1h."""
    with tempfile.TemporaryDirectory() as temp_dir:
        input_path = Path(temp_dir) / (Path(file_name).name or "documento.md")
        input_path.write_bytes(md_bytes)
        output_path = convert_md_to_pdf(str(input_path), temp_dir)
        if output_path is None:
            raise ConversionError(file_name)
        return Path(output_path).read_bytes()

# ---------------------------------------------------------------------------
# INTERFACE PRINCIPAL
# ---------------------------------------------------------------------------
def main():
    cleanup_stale_artifacts()
    uploaded_file = st.file_uploader(
        "Arraste e solte seu arquivo aqui",
        type=["md"],
        help="Arquivos Markdown (.md). Máximo: 200MB",
        label_visibility="collapsed",
    )

    if uploaded_file is None:
        return

    if (uploaded_file.size / (1024 * 1024)) > 200:
        st.error("❌ Arquivo muito grande! Máximo: 200MB")
        st.stop()

    ext = Path(uploaded_file.name).suffix.lower()
    if ext != ".md":
        st.error("❌ Formato não suportado.")
        return

    with st.spinner("Convertendo para PDF..."):
        try:
            output_bytes = convert_md_bytes_to_pdf(uploaded_file.name, uploaded_file.getvalue())
        except ConversionError:
            return

    st.success("✅ Conversão concluída!")
    st.download_button(
        label="📥 Baixar PDF",
        data=output_bytes,
        file_name=Path(uploaded_file.name).stem + ".pdf",
        mime="application/pdf",
        type="primary",
        use_container_width=True,
    )

if __name__ == "__main__":
    main()
