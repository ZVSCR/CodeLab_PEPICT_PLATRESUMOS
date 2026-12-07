# Primeiros passos

Este guia parte de um banco local vazio e termina com um caderno em PDF. Use contas e resumos fictícios para experimentar os três perfis da plataforma.

## 1. Subir o ambiente local

Você precisa de Git e Docker com o Docker Compose. O Python, o PostgreSQL e as ferramentas de PDF rodam nos containers. [Instalação do Docker](https://docs.docker.com/get-docker/)

Em um clone novo, copie o arquivo de exemplo na raiz do projeto.

**PowerShell**

```powershell
Copy-Item .env.example .env
```

**Bash**

```bash
cp .env.example .env
```

No `.env`, defina `DEBUG=True`. Os valores de `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` e `POSTGRES_PORT` do exemplo servem para um teste local. O Compose configura a conexão do Django com o serviço `db` a partir desses valores. Mantenha o `.env` fora do Git. [Arquivo de exemplo](../.env.example) · [Compose de desenvolvimento](../docker-compose.yml)

```bash
docker compose up -d --build
docker compose ps
```

Quando o banco estiver saudável e o serviço `web` estiver rodando, abra <http://localhost:8000/>. Na inicialização, o `web` aplica as migrações e inicia o servidor Django. Alterações em Python e nos templates são lidas da cópia local do repositório. Se a página não carregar, consulte os [problemas comuns de manutenção](manutencao.md#problemas-comuns).

## 2. Preparar as contas e o semestre

1. Em <http://localhost:8000/cadastro/>, cadastre três contas fictícias, por exemplo `aluno_teste`, `professor_teste` e `coordenador_teste`. O cadastro público começa com o perfil Aluno. Se preencher o RA, use um valor diferente para cada conta.
2. Crie uma quarta conta, que será usada para acessar a administração do Django.

   ```bash
   docker compose exec web python manage.py createsuperuser
   ```

3. Entre em <http://localhost:8000/admin/> com a conta de superusuário. Na lista de `Usuario`, edite `professor_teste` e `coordenador_teste` para definir os tipos Professor e Coordenador. Mantenha `aluno_teste` como Aluno.
4. Ainda no admin, adicione um `Semestre` com o ano e período de teste e associe `coordenador_teste` como coordenador. A criação de turmas usa o semestre cadastrado mais recente.

O superusuário dá acesso ao admin. As telas acadêmicas usam o campo `tipo_usuario` para decidir a qual perfil cada conta pertence. Saia da conta anterior a cada troca de perfil ou use perfis separados no navegador.

## 3. Percorrer o fluxo do resumo ao caderno

1. **Professor.** Entre em <http://localhost:8000/login/>, clique em **Criar uma nova turma** e informe o nome da turma, a unidade curricular e o curso de graduação. Copie o código de acesso exibido após salvar.
2. **Aluno.** Entre com a conta de aluno. Em **Inscrever-se em turma**, informe o código. Abra **Iniciar resumo** na turma criada, digite parte do conteúdo e clique em **Salvar rascunho**. Confirme que o texto continua lá quando você reabre a página.
3. **Aluno.** Complete título, autores, programa PEPICT, objetivos, metodologia, resultados, justificativa dos ODS e reflexão. Selecione de 1 a 3 Objetivos de Desenvolvimento Sustentável (ODS). As referências são opcionais. Clique em **Enviar para análise** e confirme o estado **Em análise** no painel.
4. **Professor.** Na turma, clique em **Visualizar Resumos**. Em **Resumos Submetidos**, clique em **Analisar**, registre um parecer de teste e clique em **Aprovar**. O resumo fica disponível para a coordenação.
5. **Coordenador.** Abra **Ver Turmas e Projetos Aprovados** e, na turma de teste, clique em **Ver Resumos Aprovados**. Ative **Incluído no Caderno de Resumos** no trabalho aprovado.
6. **Coordenador.** Volte ao painel e abra **Ver Caderno**. Edite a introdução ou o expediente, clique em **Salvar alterações** e então em **Baixar PDF do Caderno**. Abra o arquivo e confirme que ele contém o resumo selecionado e o texto que você salvou.

Para experimentar a devolução, inscreva o aluno em uma segunda turma de teste e envie um resumo. Escolha **Rejeitar** na avaliação e volte ao perfil de aluno. Em **Continuar resumo**, confira o parecer, altere o texto e envie novamente. As regras de cada transição estão em [Funcionalidades e fluxos](fluxos.md).

## 4. Encerrar e retomar

```bash
docker compose down
```

O Compose preserva a base local no volume `pgdata`. Na próxima sessão, `docker compose up -d` reaproveita as contas e os resumos de teste. Para encontrar o código de uma tela ou regra, siga para [Arquitetura](arquitetura.md#mapa-do-repositório).
