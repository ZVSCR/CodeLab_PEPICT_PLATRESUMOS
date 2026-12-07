# Manutenção

## Testes e migrações

Rode os comandos na raiz do repositório, com o ambiente local iniciado. [Primeiros passos](primeiros-passos.md)

```bash
docker compose exec web python manage.py check
docker compose exec web python manage.py test plataformaResumosAPP
```

A imagem de desenvolvimento inclui `pdflatex` e `pdftotext`. Os testes de integração que compilam e leem PDFs são pulados quando algum desses executáveis está ausente. Em `tests.py`, use `SimpleTestCase` para lógica que dispensa o banco e `TestCase` para fluxos com dados. Ao mudar uma regra de acesso, submissão ou PDF, cubra o cenário correspondente. [Testes do app](../plataformaResumosAPP/tests.py) · [Dockerfile](../Dockerfile)

Ao mudar os modelos, gere e revise a migração. Depois de aplicá-la no banco local, inclua o arquivo gerado no mesmo PR que a mudança de modelo.

```bash
docker compose exec web python manage.py makemigrations plataformaResumosAPP
docker compose exec web python manage.py migrate
docker compose exec web python manage.py showmigrations plataformaResumosAPP
```

Na inicialização, o `entrypoint.sh` roda `migrate --noinput` por padrão. Mantenha `Pipfile` e `Pipfile.lock` juntos ao atualizar dependências Python. Registre dependências de sistema usadas pelo LaTeX no `Dockerfile`. Após mudanças nesses arquivos, rode `docker compose up -d --build`. [Script de inicialização](../entrypoint.sh) · [Dependências Python](../Pipfile) · [Dockerfile](../Dockerfile)

## Problemas comuns

| Sintoma | Onde começar |
| --- | --- |
| A página local não abre | Rode `docker compose ps` e `docker compose logs --tail=100 web`. Em caso de falha na conexão ao banco, confira `docker compose logs --tail=100 db` e os valores `POSTGRES_*` do `.env`. Se a porta publicada do banco estiver ocupada, use uma porta livre em `POSTGRES_PORT`. |
| O `web` para ao executar `entrypoint.sh` no Windows | Confira `git ls-files --eol entrypoint.sh`. Se o arquivo aparecer como `w/crlf` e os logs indicarem erro de shell, use uma cópia de trabalho com o script em LF. Em um novo clone, `git -c core.autocrlf=input clone` seguido da URL do repositório preserva LF no checkout. |
| O professor não consegue criar uma turma | Confira se a conta está no perfil Professor e se há um `Semestre` cadastrado no `/admin/`. |
| Um resumo não aparece para o professor | Confira se o aluno clicou em **Enviar para análise** e se o professor é responsável pela turma. O painel da turma lista projetos com pelo menos uma submissão. |
| Um aprovado não aparece no caderno | Abra a lista de aprovados da turma e confira o interruptor **Incluído no Caderno de Resumos**. Para baixar após editar o expediente, salve as alterações primeiro. |
| A geração do PDF falha | Confira a mensagem exibida na tela, `docker compose logs --tail=100 web` e `docker compose exec web pdflatex --version`. Para alterações no layout, revise o `.tex` correspondente e rode os testes de PDF. O conversor limita cada passada do `pdflatex` a 60 segundos. |

## Início e fim do semestre

Antes que os professores criem turmas, a equipe cadastra o novo `Semestre` no admin e vincula a conta de coordenador. A tela de criação usa o semestre mais recente em ordem de ano e período. Cada professor cria as próprias turmas e distribui os códigos de inscrição.

Quando os pareceres estiverem registrados, a coordenação revisa a seleção de aprovados por turma, edita o caderno e confere o PDF baixado. O sistema gera o arquivo a cada download com os dados salvos naquele momento. Para recuperar uma edição tal como foi entregue, guarde o PDF exportado no destino definido pela equipe. [Regras do caderno](fluxos.md#coordenador)

## Configuração de produção versionada

O Compose de produção sobe o `web` com Gunicorn na VPS e usa o PostgreSQL do Neon via `DATABASE_URL`. A porta do container é publicada em `127.0.0.1:8000` no servidor. O acesso externo passa por um proxy HTTPS. [Compose de produção](../docker-compose.prod.yml) · [Configurações Django](../plataformaResumosAPI/settings.py)

O `.env` do servidor usa `DEBUG=False`, uma `SECRET_KEY` própria, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` e a `DATABASE_URL` de produção. O exemplo descreve o formato dos valores. Confirme com a equipe a VPS, o banco e o proxy em uso antes de aplicar o comando de atualização. [Arquivo de exemplo](../.env.example)

```bash
docker compose -f docker-compose.prod.yml up -d --build
```

## Atualizar a documentação junto com o código

Ao revisar um PR, confira se a mudança altera algum passo de configuração, permissão por perfil, estado do resumo ou comportamento do PDF. Atualize o guia correspondente na mesma mudança para que o roteiro de entrada continue reproduzível.
