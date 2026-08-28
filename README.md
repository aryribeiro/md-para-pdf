# 📄 Conversor de Markdown para PDF

Aplicação web em Python/Streamlit que converte **arquivos Markdown (.md) em PDF**, usando o LibreOffice em modo headless como motor de renderização.

## 🎯 O que faz

| Entrada | Saída |
| --- | --- |
| `.md` (Markdown) | **`.pdf`** |

- O Markdown é primeiro renderizado como HTML estilizado (títulos, listas, tabelas, blocos de código com realce de sintaxe, citações, links) e só então convertido em PDF pelo LibreOffice
- Interface de tela única (upload → converter → baixar)
- Processamento em diretórios temporários — nenhum arquivo é armazenado

## 🚀 Rodar localmente

Pré-requisitos: Python 3.8+ e LibreOffice instalado.

```bash
pip install -r requirements.txt
streamlit run app.py
```

Abre em `http://localhost:8501`.

## ☁️ Deploy no Streamlit Cloud

1. Faça push para o GitHub
2. Em [share.streamlit.io](https://share.streamlit.io), conecte o repositório
3. O `packages.txt` (incluído) instala o LibreOffice e as fontes automaticamente
4. Deploy

## 📋 Estrutura

```
md-para-pdf/
├── app.py            # Aplicação principal
├── requirements.txt  # Dependências Python (streamlit, markdown, pygments)
├── packages.txt      # Pacotes do sistema (LibreOffice, fontes)
└── README.md
```

## 🛠️ Tecnologias

- **Streamlit** — interface web
- **Python-Markdown** + **Pygments** — conversão do Markdown em HTML estilizado, com realce de sintaxe nos blocos de código
- **LibreOffice** (headless) — motor de conversão de HTML para PDF
- **subprocess** — execução do LibreOffice

## ⚠️ Limitações conhecidas

- Imagens referenciadas por caminho local no Markdown (`![alt](imagem.png)`) não aparecem no PDF, já que só o arquivo `.md` é enviado — use imagens em base64 embutidas no Markdown ou URLs públicas
- Listas de tarefas (`- [ ] item`) aparecem como texto (`[ ] item`), sem caixa de marcação

## 🔒 Privacidade

Os arquivos são processados em diretórios temporários e removidos após a conversão. Nada é armazenado permanentemente.

---

Desenvolvido com ❤️ usando Python e Streamlit.
