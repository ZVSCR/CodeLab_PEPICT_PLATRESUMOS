# Funcionalidades e fluxos

O login aceita nome de usuário ou e-mail e leva ao painel do perfil. O cadastro público cria uma conta de aluno. As páginas de ajuda e privacidade ficam disponíveis após o login. Para testar esses fluxos em um banco local, use o guia de [Primeiros passos](primeiros-passos.md).

## Aluno

| Ação | Por onde começar | Regras |
| --- | --- | --- |
| Entrar em uma turma | **Inscrever-se em turma** (`inscrever_em_turma`) | O aluno usa o código fornecido pelo professor. A inscrição é única por aluno e turma. |
| Criar ou salvar o resumo | **Minhas turmas** (`relatorio_projeto`) | Ao abrir o formulário pela primeira vez, o sistema cria o projeto daquela inscrição. O rascunho aceita campos vazios e até três ODS. |
| Enviar para avaliação | **Enviar para análise** (`relatorio_projeto`) | O formulário exige título, autores, programa, conteúdo e de um a três ODS. As referências são opcionais. Se o rascunho puder ser salvo e faltarem dados para o envio, o texto fica salvo e a tela mostra o que falta. |
| Acompanhar ou reenviar | Estado na lista de turmas e parecer na tela do resumo (`relatorio_projeto`) | O aluno pode editar um projeto nos estados **Rascunho** e **Rejeitado**. Nos estados **Em análise** e **Aprovado**, a tela fica em modo de leitura. Um reenvio cria outra `Submissao`. |
| Baixar o PDF individual | **Baixar PDF do Resumo**, na tela do próprio resumo (`pdf_resumo`) | O PDF usa o conteúdo salvo do projeto. |

`ProjetoForm` tem modos de rascunho e envio. A rota POST `submissao_projeto` oferece um segundo caminho de envio que valida os dados já salvos. `RascunhoEEnvioTest` cobre os dois caminhos. [Views](../plataformaResumosAPP/views.py) · [Formulários](../plataformaResumosAPP/forms.py) · [Testes](../plataformaResumosAPP/tests.py)

## Professor

| Ação | Por onde começar | Regras |
| --- | --- | --- |
| Criar turma | **Criar uma nova turma** (`criar_turma`) | A turma é associada ao semestre mais recente. O sistema gera um código de acesso único para ser compartilhado com os alunos. |
| Acompanhar submissões | **Visualizar Resumos**, na própria turma (`painel_turma`) | A lista mostra projetos que já tiveram pelo menos um envio, com a data da submissão mais recente e o estado atual. |
| Registrar parecer | **Analisar** (`projeto_analise`) | O professor responsável decide entre Aprovar e Rejeitar e pode registrar um comentário. A decisão atualiza a submissão mais recente e o estado do projeto. Cada submissão pode ser avaliada uma vez. |
| Ler ou baixar o resumo | **Ver resumo** ou **Analisar** (`projeto_analise`, `pdf_resumo`) | O professor acessa os projetos das turmas sob sua responsabilidade. |

A regra de escolha do semestre está em `criar_turma_view` e é coberta por `CriarTurmaSemestreTest`. A avaliação fica em `projeto_analise_view`. [Views](../plataformaResumosAPP/views.py) · [Testes](../plataformaResumosAPP/tests.py)

## Coordenador

| Ação | Por onde começar | Regras |
| --- | --- | --- |
| Consultar turmas e aprovados | **Ver Turmas e Projetos Aprovados** (`turmas_coordenador`, `projetos_aprovados`) | As turmas aparecem por semestre. A lista de cada turma mostra os projetos aprovados e sua inclusão no caderno. Ao abrir essa lista, o sistema obtém ou cria o caderno do semestre. |
| Ler ou baixar um aprovado | Título na lista de aprovados (`projeto_leitura`, `pdf_resumo`) | A leitura e o PDF individual estão disponíveis para projetos aprovados, inclusive antes da seleção para o caderno. |
| Incluir ou retirar um resumo | Interruptor na lista ou botão na leitura (`projetos_aprovados`) | A seleção é uma ação da coordenação. Ela cria ou remove o vínculo `ProjetoRevista` no caderno daquele semestre. |
| Editar e exportar o caderno | **Ver Caderno** (`caderno`, `pdf_revista`) | O coordenador pode editar o título, a introdução e o expediente. O PDF usa a última versão salva e inclui apenas os resumos aprovados e selecionados, agrupados por turma. A tela oferece o download quando há resumo incluído. |
| Alternar o perfil de uma conta | **Gerenciar Tipos de Usuários** (`gerenciar_tipos_usuarios`) | A busca por nome de usuário lista alunos e professores. A ação alterna a conta entre esses dois perfis. |

Os testes `LeituraResumoCoordenadorTest`, `PdfResumoCoordenadorTest`, `CadernoRevistaTest`, `CadernoEditavelTest` e `GerenciaTipoUsuarioTest` cobrem leitura, PDF, seleção, edição e troca de perfil. [Views](../plataformaResumosAPP/views.py) · [Templates da coordenação](../plataformaResumosAPP/templates/coordenador/) · [Testes](../plataformaResumosAPP/tests.py)

## Estados do projeto

| Estado | Como chega a esse estado | Próxima ação |
| --- | --- | --- |
| **Rascunho** | O aluno abre o formulário pela primeira vez. | Editar, salvar ou enviar. |
| **Em análise** | O aluno envia um resumo válido. | O professor da turma registra uma decisão. |
| **Rejeitado** | O professor rejeita a submissão. | O aluno consulta o parecer, corrige e pode reenviar. |
| **Aprovado** | O professor aprova a submissão. | O coordenador pode selecionar o resumo para o caderno. O projeto continua aprovado ao entrar ou sair da seleção. |

`Projeto.status_projeto` guarda o estado atual e `Submissao.resultado_submissao` guarda o resultado de cada envio. Os dois campos têm conjuntos próprios de valores. [Modelos Django](../plataformaResumosAPP/models.py)
