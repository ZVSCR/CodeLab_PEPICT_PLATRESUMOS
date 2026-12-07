# Arquitetura

A plataforma usa um projeto Django com um app principal. O servidor renderiza HTML com templates Django e Bootstrap, grava dados no PostgreSQL e usa LaTeX para gerar o PDF de um resumo ou de um caderno. No ambiente local, o Compose sobe os serviços `web` e `db`.

## Mapa do repositório

| Local | O que você encontra |
| --- | --- |
| [`plataformaResumosAPI/`](../plataformaResumosAPI/) | Configurações do projeto, URLs raiz e entradas ASGI e WSGI. |
| [`plataformaResumosAPP/`](../plataformaResumosAPP/) | URLs do app, views, formulários, modelos, registros do admin, testes e geração de PDF. |
| [`plataformaResumosAPP/templates/`](../plataformaResumosAPP/templates/) | Páginas por perfil (`aluno`, `professor`, `coordenador`) e páginas compartilhadas. `base.html` é a base de `base_app.html` e `base_auth.html`. |
| [`plataformaResumosAPP/static/plataformaResumosAPP/`](../plataformaResumosAPP/static/plataformaResumosAPP/) | CSS da aplicação e imagens. |
| [`plataformaResumosAPP/migrations/`](../plataformaResumosAPP/migrations/) | Histórico das alterações do banco, aplicado pelo Django. |
| [`plataformaResumosAPP/arquivosTEX/`](../plataformaResumosAPP/arquivosTEX/) | Templates LaTeX de resumo individual e caderno. |
| Raiz do repositório | `manage.py`, `Pipfile`, `Pipfile.lock`, `.env.example`, `Dockerfile`, `entrypoint.sh` e arquivos Compose. |
| [`docs/`](.) | Guias de entrada, arquitetura, fluxos e manutenção. |

## Da tela ao banco

Ao clicar em **Enviar para análise**, a página do aluno envia um POST para `relatorio_projeto`, com o ID da inscrição e `acao=enviar`. As URLs raiz encaminham a requisição para as URLs do app, que resolvem a view `relatorio_view`. [URLs raiz](../plataformaResumosAPI/urls.py) · [URLs do app](../plataformaResumosAPP/urls.py) · [Template do resumo](../plataformaResumosAPP/templates/aluno/relatorio.html)

A view busca a inscrição do usuário e o projeto daquela turma. O `ProjetoForm` valida e salva o rascunho, depois aplica as regras de envio. Quando a validação passa, `envia_para_analise` atualiza o estado do projeto e cria uma `Submissao` na mesma transação. A view redireciona para o painel em caso de sucesso ou renderiza o formulário com os erros de validação. [Views](../plataformaResumosAPP/views.py) · [Formulários](../plataformaResumosAPP/forms.py)

## Modelo de dados

```mermaid
erDiagram
    Usuario ||..o{ Semestre : coordena
    Semestre ||..o{ Turma : agrupa
    Usuario ||..o{ Turma : leciona
    Usuario ||..o{ Inscricao : realiza
    Turma ||..o{ Inscricao : recebe
    Usuario ||..o{ Projeto : escreve
    Turma ||..o{ Projeto : recebe
    Projeto ||..o{ Submissao : registra
    Projeto }o..o{ Programa : vincula
    Projeto }o..o{ ODS : relaciona
    Semestre ||..o| Revista : tem
    Revista ||..o{ ProjetoRevista : seleciona
    Projeto ||..o{ ProjetoRevista : integra
```

- **`Usuario`** estende o usuário do Django. `tipo_usuario` indica Aluno (`1`), Professor (`2`) ou Coordenador (`3`). O login abre o painel do perfil. As views checam o perfil e, quando a ação depende da conta, filtram pelo aluno ou professor vinculado ao objeto.
- **`Inscricao` e `Projeto`** são registros distintos ligados ao mesmo par aluno–turma. Cada modelo permite um registro por par. O projeto guarda o conteúdo atual e seu estado. Programas PEPICT e ODS se relacionam com o projeto.
- **`Submissao`** registra cada envio e guarda data, resultado e feedback. A tela de análise combina a submissão mais recente com o conteúdo do projeto.
- **`Revista`** é o nome do modelo do caderno. Pode existir um caderno por semestre. **`ProjetoRevista`** registra cada inclusão de projeto no caderno.

[Modelos Django](../plataformaResumosAPP/models.py) · [Regras e permissões dos fluxos](fluxos.md)

## Geração dos PDFs

As views `pdf_resumo_view` e `gera_revista_view` carregam os dados e chamam `to_pdf` em `topdf.py`. Esse módulo preenche o template `.tex` correspondente, escapa o texto dos formulários e chama `pdflatex`. No caderno, `gera_capitulos` monta um capítulo por turma com os resumos aprovados e selecionados. A compilação pode rodar mais de uma vez para atualizar o sumário, com limite de 60 segundos por passada.

O PDF é gerado em um diretório temporário por requisição e enviado como anexo. A view limpa o diretório em caso de erro e `TemporaryFileResponse` o limpa quando a resposta é fechada. [Conversor para PDF](../plataformaResumosAPP/topdf.py) · [Templates LaTeX](../plataformaResumosAPP/arquivosTEX/) · [Diagnóstico de PDF](manutencao.md#problemas-comuns)
