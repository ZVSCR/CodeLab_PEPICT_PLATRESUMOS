# Plataforma de resumos estruturados

Plataforma de resumos estruturados do PEPICT (UNIFESP). Alunos escrevem e submetem os resumos dos projetos da disciplina, professores avaliam as submissões e coordenadores selecionam trabalhos aprovados para o caderno de resumos em PDF.

O projeto começou como um [trabalho de conclusão de curso](Monografia_TCC_AndreTokumoto.pdf).

## Onboarding

1. [Primeiros passos](docs/primeiros-passos.md) — suba a aplicação, prepare os perfis de teste e acompanhe um resumo até o caderno em PDF.
2. [Arquitetura](docs/arquitetura.md) — entenda como os dados se relacionam e encontre o código de cada parte da aplicação.
3. [Funcionalidades e fluxos](docs/fluxos.md) — consulte as ações por perfil, as permissões e as regras de submissão, avaliação e seleção para o caderno.
4. [Manutenção](docs/manutencao.md) — rode os testes, trabalhe com migrações e investigue problemas no ambiente ou nos PDFs.

## Comandos do dia a dia

Depois de preparar o `.env` pelo guia de primeiros passos, rode os comandos na raiz do repositório. A aplicação fica em <http://localhost:8000/>.

```bash
docker compose up -d --build
docker compose logs -f web
docker compose exec web python manage.py test plataformaResumosAPP
docker compose down
```
