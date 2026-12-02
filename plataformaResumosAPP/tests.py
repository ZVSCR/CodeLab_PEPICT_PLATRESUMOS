import os
import re
import shutil
import subprocess
import tempfile
from datetime import UTC, date, datetime
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from . import topdf
from .models import (
    Usuario, Semestre, Turma, Projeto, Revista, FechamentoRevista,
    ProjetoRevista, Inscricao, Submissao, ODS, Programa,
)
from .topdf import to_pdf
from .views import TemporaryFileResponse, data_local_pepict, gera_capitulos

TEXTO_ESPECIAL = r'50% a_b [x] "q" #1 & $2 ~ ^ {c} \input{/etc/passwd}'
# Exemplo da issue #32: caracteres que o pdflatex não conhece derrubavam o PDF
TEXTO_UNICODE = 'temperatura ≥ 30 °C 🙂, CO₂ ≈ 0,04%, α → β, x ≤ 10⁶, Nguyễn'


class EscapaUnicodeTest(SimpleTestCase):
    """Issue #32: Unicode fora do que o pdflatex suporta é trocado ou removido."""

    def test_troca_simbolos_comuns_por_latex(self):
        self.assertEqual(topdf.escapa_latex('x ≥ 30'), r'x \ensuremath{\geq} 30')
        self.assertEqual(topdf.escapa_latex('CO₂'), r'CO\textsubscript{2}')
        self.assertEqual(topdf.escapa_latex('10⁶'), r'10\textsuperscript{6}')
        self.assertEqual(topdf.escapa_latex('α'), r'\ensuremath{\alpha}')

    def test_mantem_acentos_e_pontuacao_suportados(self):
        texto = 'Ação, São Paulo — “aspas” … 25 °C, x² ± 1, 5 €'
        self.assertEqual(topdf.escapa_latex(texto), texto)

    def test_junta_acento_separado_da_letra(self):
        # "e" + acento combinado (comum em texto colado) vira "é"
        self.assertEqual(topdf.escapa_latex('cafe\u0301'), 'café')

    def test_simplifica_ou_remove_o_que_nao_tem_equivalente(self):
        self.assertEqual(topdf.escapa_latex('Nguyễn'), 'Nguyên')
        self.assertEqual(topdf.escapa_latex('ﬁm'), 'fim')
        self.assertEqual(topdf.escapa_latex('ok 🙂✅'), 'ok ')

    def test_saida_so_tem_caracteres_que_o_pdflatex_aceita(self):
        texto = TEXTO_UNICODE + ''.join(chr(c) for c in range(0x80, 0x3000, 7))
        for c in topdf.escapa_latex(texto):
            self.assertIn(c, topdf.ACEITOS_PDFLATEX, f'U+{ord(c):04X}')


class ToTexTest(SimpleTestCase):
    """Issue #33: o escape acontece num lugar só, no to_tex."""

    def test_escapa_todos_os_campos_do_resumo(self):
        dados = {chave: TEXTO_ESPECIAL for chave, _ in topdf.CAMPOS_RESUMO.values()}
        dados['document_type'] = 'resumo'
        with tempfile.TemporaryDirectory() as pasta:
            tex = Path(topdf.to_tex(dados, pasta)).read_text(encoding='utf-8')
        self.assertEqual(tex.count(topdf.escapa_latex(TEXTO_ESPECIAL)), len(topdf.CAMPOS_RESUMO))
        self.assertNotIn(r'\input{', tex)

    def test_latex_pronto_entra_sem_escapar(self):
        dados = {'document_type': 'revista', 'capitulos': topdf.LatexPronto(r'\chapter{X}')}
        with tempfile.TemporaryDirectory() as pasta:
            tex = Path(topdf.to_tex(dados, pasta)).read_text(encoding='utf-8')
            self.assertEqual(len(os.listdir(pasta)), 1)  # só o .tex, sem arquivo intermediário
        self.assertIn(r'\chapter{X}', tex)

    def test_texto_comum_no_lugar_dos_capitulos_e_escapado(self):
        dados = {'document_type': 'revista', 'capitulos': r'\input{/etc/passwd}'}
        with tempfile.TemporaryDirectory() as pasta:
            tex = Path(topdf.to_tex(dados, pasta)).read_text(encoding='utf-8')
        self.assertNotIn(r'\input{', tex)


class PdfGenerationTests(SimpleTestCase):
    def test_to_pdf_uses_output_directory_and_timeout(self):
        with tempfile.TemporaryDirectory() as output_dir:
            def create_pdf(command, **kwargs):
                Path(command[-1]).with_suffix('.pdf').write_bytes(b'%PDF')

            with patch('plataformaResumosAPP.topdf.subprocess.run', side_effect=create_pdf) as run:
                pdf_path = to_pdf({'document_type': 'resumo'}, output_dir)

            self.assertEqual(os.path.dirname(pdf_path), output_dir)
            self.assertEqual(Path(pdf_path).read_bytes(), b'%PDF')
            self.assertEqual(run.call_args.kwargs['timeout'], 60)

    def test_to_pdf_reports_timeout(self):
        with tempfile.TemporaryDirectory() as output_dir:
            with patch(
                'plataformaResumosAPP.topdf.subprocess.run',
                side_effect=subprocess.TimeoutExpired('pdflatex', 60),
            ):
                with self.assertRaisesRegex(RuntimeError, 'excedeu o limite de 60 segundos'):
                    to_pdf({'document_type': 'resumo'}, output_dir)

    def test_temporary_file_response_cleans_directory_when_closed(self):
        temporary_directory = tempfile.TemporaryDirectory()
        pdf_path = Path(temporary_directory.name) / 'caderno.pdf'
        pdf_path.write_bytes(b'%PDF')

        response = TemporaryFileResponse(
            open(pdf_path, 'rb'),
            temporary_directory,
            as_attachment=True,
        )
        response.close()

        self.assertFalse(os.path.exists(temporary_directory.name))


def pasta_temporaria(test):
    """Cria uma pasta temporária que é apagada no fim do teste."""
    pasta = tempfile.TemporaryDirectory()
    test.addCleanup(pasta.cleanup)
    return pasta.name


def remove_se_existe(*caminhos):
    for caminho in caminhos:
        if os.path.exists(caminho):
            os.remove(caminho)


class CriarTurmaSemestreTest(TestCase):
    """Issue #20: a turma nova vai para o semestre mais recente, não para o de menor id."""

    def test_usa_semestre_mais_recente(self):
        coordenador = Usuario.objects.create_user('coord', password='x', tipo_usuario=3)
        professor = Usuario.objects.create_user('prof', password='x', tipo_usuario=2)
        # O antigo é cadastrado primeiro, então fica com o menor id
        Semestre.objects.create(ano=2026, semestre=1, coordenador=coordenador)
        atual = Semestre.objects.create(ano=2026, semestre=2, coordenador=coordenador)

        self.client.force_login(professor)
        self.client.post(reverse('criar_turma'), {
            'nome_turma': 'T1', 'disciplina': 'Disciplina', 'curso': 'Curso',
        })
        self.assertEqual(Turma.objects.get().semestre, atual)


class FilaAvaliacaoTest(TestCase):
    @staticmethod
    def criar_projeto(turma, usuario, titulo, status=1, envios=(), **dados_aluno):
        aluno = Usuario.objects.create_user(usuario, tipo_usuario=1, **dados_aluno)
        projeto = Projeto.objects.create(
            turma=turma, aluno=aluno, titulo_projeto=titulo, status_projeto=status,
        )
        for dia, resultado in envios:
            envio = Submissao.objects.create(projeto=projeto, resultado_submissao=resultado)
            Submissao.objects.filter(pk=envio.pk).update(data_submissao=datetime(2026, 10, dia, tzinfo=UTC))
        return projeto

    @classmethod
    def setUpTestData(cls):
        coordenador = Usuario.objects.create_user('coord-fila', tipo_usuario=3)
        cls.professor = Usuario.objects.create_user('prof-fila', tipo_usuario=2)
        cls.outro_professor = Usuario.objects.create_user('outro-prof-fila', tipo_usuario=2)
        semestre = Semestre.objects.create(ano=2026, semestre=2, coordenador=coordenador)
        cls.turma = Turma.objects.create(
            responsavel=cls.professor, semestre=semestre, nome_turma='Turma da fila',
            codigo_acesso='FILA1', disciplina='Disciplina', curso='Curso',
        )
        outra_turma = Turma.objects.create(
            responsavel=cls.professor, semestre=semestre, nome_turma='Outra turma',
            codigo_acesso='FILA2', disciplina='Disciplina', curso='Curso',
        )

        cls.antigo = cls.criar_projeto(
            cls.turma, 'ana-fila', 'Rodas de conversa', envios=((8, 0),),
            first_name='Ana', last_name='Silva',
        )
        cls.empatado = cls.criar_projeto(cls.turma, 'caio-fila', 'Empate', envios=((8, 0),))
        cls.reenviado = cls.criar_projeto(
            cls.turma, 'bia-reenvio', 'Segunda versão', envios=((1, 2), (18, 0)),
        )
        cls.aprovado = cls.criar_projeto(
            cls.turma, 'alice-fila', 'Rodas de apoio', status=2, envios=((19, 1),),
        )
        cls.rejeitado = cls.criar_projeto(
            cls.turma, 'pedro-fila', 'Projeto rejeitado', status=3, envios=((20, 2),),
        )
        cls.criar_projeto(cls.turma, 'rascunho-fila', 'Rascunho da turma', status=0)
        cls.criar_projeto(outra_turma, 'dani-fila', 'Envio de outra turma', envios=((2, 0),))

    def setUp(self):
        self.url = reverse('painel_turma', args=[self.turma.pk])
        self.client.force_login(self.professor)

    def test_fila_padrao_ordena_pela_data_do_ultimo_envio_e_desempata_por_id(self):
        resposta = self.client.get(self.url)
        fila = list(resposta.context['projetos'])
        self.assertEqual(resposta.context['situacao'], 'em_analise')
        self.assertEqual(fila, [self.antigo, self.empatado, self.reenviado])
        self.assertEqual(fila[-1].data_envio, datetime(2026, 10, 18, tzinfo=UTC))
        self.assertEqual(resposta.context['stat_submetidos'], 5)
        self.assertEqual(resposta.context['stat_em_analise'], 3)
        self.assertEqual(resposta.context['stat_aprovados'], 1)
        self.assertContains(resposta, 'method="get"')
        self.assertContains(resposta, '<option value="em_analise" selected>')
        self.assertContains(resposta, '3 resultados nesta fila')
        self.assertContains(resposta, 'Mais antigos primeiro')
        self.assertContains(resposta, reverse('projeto_analise', args=[self.antigo.pk]))

    def test_demais_filtros_incluem_somente_enviados_e_ordem_decrescente(self):
        for situacao, esperado in (
            ('aprovado', [self.aprovado]),
            ('rejeitado', [self.rejeitado]),
            ('todos', [self.rejeitado, self.aprovado, self.reenviado, self.empatado, self.antigo]),
        ):
            with self.subTest(situacao=situacao):
                resposta = self.client.get(self.url, {'situacao': situacao})
                self.assertEqual(list(resposta.context['projetos']), esperado)
                self.assertContains(resposta, f'<option value="{situacao}" selected>')
                self.assertContains(resposta, 'Mais recentes primeiro')

    def test_busca_por_nome_completo_usuario_e_titulo_combina_com_situacao(self):
        for filtros, esperado in (
            ({'q': '  aNa SiLvA  '}, [self.antigo]),
            ({'q': 'BIA-REENVIO'}, [self.reenviado]),
            ({'q': 'rodas', 'situacao': 'aprovado'}, [self.aprovado]),
            ({'q': 'rodas', 'situacao': 'todos'}, [self.aprovado, self.antigo]),
        ):
            with self.subTest(filtros=filtros):
                resposta = self.client.get(self.url, filtros)
                self.assertEqual(list(resposta.context['projetos']), esperado)
                self.assertEqual(resposta.context['q'], filtros['q'].strip())
                self.assertEqual(resposta.context['stat_submetidos'], 5)
                self.assertContains(resposta, f'value="{filtros["q"].strip()}"')

    def test_busca_sem_resultados_preserva_totais_da_turma(self):
        resposta = self.client.get(self.url, {'q': 'Sem correspondência'})
        self.assertEqual(list(resposta.context['projetos']), [])
        self.assertEqual(resposta.context['pagina_projetos'].paginator.count, 0)
        self.assertEqual(resposta.context['stat_submetidos'], 5)
        self.assertContains(resposta, '0 resultados nesta fila')
        self.assertContains(resposta, 'Nenhum resumo encontrado nesta fila.')

    def test_parametros_invalidos_usam_fila_padrao_e_primeira_pagina(self):
        resposta = self.client.get(self.url, {'situacao': 'invalida', 'pagina': 'abc'})
        self.assertEqual(resposta.context['situacao'], 'em_analise')
        self.assertEqual(resposta.context['pagina_projetos'].number, 1)
        self.assertEqual(list(resposta.context['projetos']), [self.antigo, self.empatado, self.reenviado])

    def test_paginacao_mantem_filtros_e_ordem_em_caso_de_empate(self):
        projetos = [
            self.criar_projeto(self.turma, f'lote-{indice}', 'Projeto paginado', envios=((10, 0),))
            for indice in range(21)
        ]
        filtros = {'q': 'projeto paginado', 'situacao': 'em_analise'}
        primeira_resposta = self.client.get(self.url, filtros)
        primeira = primeira_resposta.context
        segunda = self.client.get(self.url, {**filtros, 'pagina': '2'}).context
        self.assertEqual(primeira['pagina_projetos'].paginator.count, 21)
        self.assertEqual(list(primeira['projetos']), projetos[:20])
        self.assertEqual(list(segunda['projetos']), projetos[20:])
        self.assertEqual(segunda['stat_submetidos'], 26)
        self.assertContains(
            primeira_resposta,
            'situacao=em_analise&amp;q=projeto%20paginado&amp;pagina=2',
        )
        self.assertNotContains(primeira_resposta, 'name="pagina"')

    def test_outro_professor_e_aluno_nao_consultam_fila_da_turma(self):
        self.client.force_login(self.outro_professor)
        self.assertEqual(self.client.get(self.url, {'situacao': 'todos'}).status_code, 404)
        self.client.force_login(self.antigo.aluno)
        self.assertEqual(self.client.get(self.url).status_code, 403)


class PrazoTurmaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        coordenador = Usuario.objects.create_user('coord-prazo', tipo_usuario=3)
        cls.professor = Usuario.objects.create_user('prof-prazo', tipo_usuario=2)
        cls.outro_professor = Usuario.objects.create_user('outro-prof-prazo', tipo_usuario=2)
        cls.aluno = Usuario.objects.create_user('aluno-prazo', tipo_usuario=1)
        cls.semestre = Semestre.objects.create(ano=2026, semestre=2, coordenador=coordenador)
        cls.turma = Turma.objects.create(
            responsavel=cls.professor, semestre=cls.semestre, nome_turma='Turma do prazo',
            codigo_acesso='PRAZO1', disciplina='Disciplina', curso='Curso',
        )
        cls.inscricao = Inscricao.objects.create(turma=cls.turma, aluno=cls.aluno)
        cls.url = reverse('painel_turma', args=[cls.turma.pk])

    def test_professor_define_altera_e_limpa_prazo(self):
        self.client.force_login(self.professor)
        for dados, esperado in (
            ('2026-10-20', date(2026, 10, 20)),
            ('2026-10-25', date(2026, 10, 25)),
            ('', None),
        ):
            with self.subTest(prazo=dados):
                resposta = self.client.post(self.url, {'prazo_entrega': dados})
                self.assertRedirects(resposta, self.url, fetch_redirect_response=False)
                self.turma.refresh_from_db()
                self.assertEqual(self.turma.prazo_entrega, esperado)
                painel = self.client.get(self.url)
                self.assertEqual(painel.context['prazo_form']['prazo_entrega'].value(), esperado)

    def test_prazo_invalido_preserva_data_anterior(self):
        Turma.objects.filter(pk=self.turma.pk).update(prazo_entrega=date(2026, 10, 20))
        self.client.force_login(self.professor)
        resposta = self.client.post(self.url, {'prazo_entrega': '2026-02-30'})

        self.assertEqual(resposta.status_code, 200)
        self.assertFormError(
            resposta.context['prazo_form'], 'prazo_entrega', 'Informe uma data de entrega válida.',
        )
        self.turma.refresh_from_db()
        self.assertEqual(self.turma.prazo_entrega, date(2026, 10, 20))
        self.assertContains(resposta, 'Informe uma data de entrega válida.')

    def test_so_professor_responsavel_pode_alterar_prazo(self):
        for usuario, codigo in ((self.aluno, 403), (self.outro_professor, 404)):
            with self.subTest(usuario=usuario.username):
                self.client.force_login(usuario)
                resposta = self.client.post(self.url, {'prazo_entrega': '2026-10-20'})
                self.assertEqual(resposta.status_code, codigo)
        self.turma.refresh_from_db()
        self.assertIsNone(self.turma.prazo_entrega)

    def test_painel_professor_distingue_rascunho_envio_e_outra_turma(self):
        aluno_rascunho = Usuario.objects.create_user('rascunho-prazo', tipo_usuario=1)
        aluno_com_envio = Usuario.objects.create_user('enviou-prazo', tipo_usuario=1)
        inscricao_rascunho = Inscricao.objects.create(turma=self.turma, aluno=aluno_rascunho)
        Inscricao.objects.create(turma=self.turma, aluno=aluno_com_envio)
        Projeto.objects.create(turma=self.turma, aluno=aluno_rascunho, titulo_projeto='Rascunho')
        projeto = Projeto.objects.create(
            turma=self.turma, aluno=aluno_com_envio, titulo_projeto='Entregue', status_projeto=3,
        )
        Submissao.objects.create(projeto=projeto, resultado_submissao=2)
        outra_turma = Turma.objects.create(
            responsavel=self.professor, semestre=self.semestre, nome_turma='Outra turma',
            codigo_acesso='PRAZO2', disciplina='Disciplina', curso='Curso',
        )
        projeto_outra_turma = Projeto.objects.create(
            turma=outra_turma, aluno=self.aluno, titulo_projeto='Enviado na outra turma',
        )
        Submissao.objects.create(projeto=projeto_outra_turma)
        Turma.objects.filter(pk=self.turma.pk).update(prazo_entrega=date(2026, 10, 20))
        self.client.force_login(self.professor)

        with patch('plataformaResumosAPP.views.data_local_pepict', return_value=date(2026, 10, 21)):
            resposta = self.client.get(self.url)
            contexto = resposta.context

        self.assertTrue(contexto['prazo_vencido'])
        self.assertEqual(contexto['stat_inscritos'], 3)
        self.assertEqual(contexto['stat_submetidos'], 1)
        self.assertEqual(contexto['stat_sem_envio'], 2)
        self.assertCountEqual(contexto['inscricoes_sem_envio'], [self.inscricao, inscricao_rascunho])
        self.assertContains(resposta, '20/10/2026')
        self.assertContains(resposta, 'Alunos inscritos')
        self.assertContains(resposta, 'Envios pendentes')
        self.assertContains(resposta, 'rascunho-prazo')
        self.assertContains(resposta, 'Envio pendente')
        self.assertContains(resposta, 'name="prazo_entrega"')
        self.assertContains(resposta, 'type="date"')
        self.assertContains(resposta, 'value="2026-10-20"')
        self.assertContains(resposta, 'csrfmiddlewaretoken')
        self.assertContains(resposta, f'action="{self.url}"')

    def test_dashboard_aluno_expoe_data_vencimento_e_envio(self):
        prazo = date(2026, 10, 20)
        self.client.force_login(self.aluno)
        url = reverse('dashboard_aluno')
        resposta = self.client.get(url)
        inscricao = next(iter(resposta.context['lista_inscricoes']))
        self.assertIsNone(inscricao.turma.prazo_entrega)
        self.assertFalse(inscricao.prazo_vencido)
        self.assertFalse(inscricao.ja_enviou)
        self.assertContains(resposta, 'Sem prazo definido')
        self.assertNotContains(resposta, 'Prazo vencido · envio pendente')

        Turma.objects.filter(pk=self.turma.pk).update(prazo_entrega=prazo)
        with patch('plataformaResumosAPP.views.data_local_pepict', return_value=prazo):
            resposta = self.client.get(url)
            inscricao = next(iter(resposta.context['lista_inscricoes']))
        self.assertEqual(inscricao.turma.prazo_entrega, prazo)
        self.assertFalse(inscricao.prazo_vencido)
        self.assertFalse(inscricao.ja_enviou)
        self.assertContains(resposta, '20/10/2026')
        self.assertNotContains(resposta, 'Prazo vencido · envio pendente')

        projeto = Projeto.objects.create(
            turma=self.turma, aluno=self.aluno, titulo_projeto='Rascunho no prazo', status_projeto=0,
        )
        with patch('plataformaResumosAPP.views.data_local_pepict', return_value=date(2026, 10, 21)):
            resposta = self.client.get(url)
            inscricao = next(iter(resposta.context['lista_inscricoes']))
        self.assertTrue(inscricao.prazo_vencido)
        self.assertFalse(inscricao.ja_enviou)
        self.assertContains(resposta, 'Prazo vencido · envio pendente')
        self.assertContains(resposta, 'Rascunho')
        self.assertContains(resposta, 'Editar resumo')

        projeto.status_projeto = 1
        projeto.save(update_fields=['status_projeto'])
        Submissao.objects.create(projeto=projeto)
        with patch('plataformaResumosAPP.views.data_local_pepict', return_value=date(2026, 10, 21)):
            resposta = self.client.get(url)
            inscricao = next(iter(resposta.context['lista_inscricoes']))
        self.assertTrue(inscricao.prazo_vencido)
        self.assertTrue(inscricao.ja_enviou)
        self.assertNotContains(resposta, 'Prazo vencido · envio pendente')
        self.assertContains(resposta, 'Em análise')
        self.assertContains(resposta, 'Ver resumo')


class DataLocalPepictTest(SimpleTestCase):
    def test_dia_do_prazo_vira_meia_noite_em_sao_paulo(self):
        for hora_utc, dia_local in ((2, 20), (3, 21)):
            agora = datetime(2026, 10, 21, hora_utc, 0, tzinfo=UTC)
            with self.subTest(hora_utc=hora_utc), patch('plataformaResumosAPP.views.timezone.now', return_value=agora):
                self.assertEqual(data_local_pepict(), date(2026, 10, dia_local))


class RascunhoEEnvioTest(TestCase):
    """Issues #17 e #18: rascunho aceita campos vazios; envio salva, valida e só então envia."""

    def setUp(self):
        coordenador = Usuario.objects.create_user('coord', password='x', tipo_usuario=3)
        self.professor = Usuario.objects.create_user('prof', password='x', tipo_usuario=2)
        self.aluno = Usuario.objects.create_user('aluno', password='x', tipo_usuario=1)
        semestre = Semestre.objects.create(ano=2026, semestre=2, coordenador=coordenador)
        self.turma = Turma.objects.create(
            responsavel=self.professor, semestre=semestre, nome_turma='T1',
            codigo_acesso='ABC123', disciplina='Disciplina', curso='Curso',
        )
        inscricao = Inscricao.objects.create(aluno=self.aluno, turma=self.turma)
        self.url = reverse('relatorio_projeto', args=[inscricao.id])
        self.client.force_login(self.aluno)
        self.client.get(self.url)  # cria o projeto, os programas e os ODS
        self.projeto = Projeto.objects.get(aluno=self.aluno)

    def _completo(self, **mudancas):
        dados = {
            'titulo_projeto': 'Titulo', 'nome_autores': 'Aluno', 'objetivos_trabalho': 'o',
            'metodologia_projeto': 'm', 'resultados_projeto': 'r', 'justificativa_ods': 'j',
            'reflexao_projeto': 'rf', 'referencia_projeto': '',
            'programa': [self.projeto.programa.first().pk],
            'ods': [ODS.objects.get(numero=4).pk],
        }
        dados.update(mudancas)
        return dados

    def _vazio(self, **campos):
        dados = {campo: '' for campo in (
            'titulo_projeto', 'nome_autores', 'objetivos_trabalho', 'metodologia_projeto',
            'resultados_projeto', 'justificativa_ods', 'reflexao_projeto', 'referencia_projeto',
        )}
        dados.update(campos)
        return dados

    # #17 -------------------------------------------------------------------
    def test_rascunho_salva_com_campos_vazios(self):
        resposta = self.client.post(self.url, self._vazio(objetivos_trabalho='So objetivos', acao='rascunho'))
        self.assertRedirects(resposta, self.url)
        self.projeto.refresh_from_db()
        self.assertEqual(self.projeto.objetivos_trabalho, 'So objetivos')
        self.assertEqual(self.projeto.status_projeto, 0)

    def test_navegador_nao_barra_campos_vazios(self):
        # Os inputs saem com "required"; sem novalidate o navegador bloqueia o rascunho
        html = self.client.get(self.url).content.decode()
        self.assertIn('id="form-relatorio" novalidate', html)

    def test_enter_sem_acao_salva_rascunho(self):
        resposta = self.client.post(self.url, self._vazio(objetivos_trabalho='x'))
        self.assertRedirects(resposta, self.url)
        self.assertFalse(Submissao.objects.exists())

    def test_rascunho_recusa_mais_de_3_ods(self):
        ods = list(ODS.objects.values_list('pk', flat=True)[:4])
        resposta = self.client.post(self.url, self._vazio(objetivos_trabalho='x', ods=ods, acao='rascunho'))
        self.assertContains(resposta, 'Você deve selecionar entre 1 e 3 ODS.')
        self.projeto.refresh_from_db()
        self.assertNotEqual(self.projeto.objetivos_trabalho, 'x')

    # #18 -------------------------------------------------------------------
    def test_enviar_completo_salva_e_envia(self):
        resposta = self.client.post(self.url, self._completo(objetivos_trabalho='Digitado agora', acao='enviar'))
        self.assertRedirects(resposta, reverse('dashboard_aluno'))
        self.projeto.refresh_from_db()
        self.assertEqual(self.projeto.objetivos_trabalho, 'Digitado agora')  # nada digitado se perde
        self.assertEqual(self.projeto.status_projeto, 1)
        self.assertEqual(Submissao.objects.filter(projeto=self.projeto).count(), 1)

    def test_prazo_vencido_mantem_envio_disponivel(self):
        Turma.objects.filter(pk=self.turma.pk).update(prazo_entrega=date(2000, 1, 1))
        resposta = self.client.post(self.url, self._completo(acao='enviar'))
        self.assertRedirects(resposta, reverse('dashboard_aluno'))
        self.assertTrue(Submissao.objects.filter(projeto=self.projeto).exists())

    def test_enviar_incompleto_salva_rascunho_e_mostra_erros(self):
        resposta = self.client.post(self.url, self._completo(metodologia_projeto='', objetivos_trabalho='Novo', acao='enviar'))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, 'Preencha este campo para enviar.')
        self.projeto.refresh_from_db()
        self.assertEqual(self.projeto.objetivos_trabalho, 'Novo')  # rascunho salvo
        self.assertEqual(self.projeto.status_projeto, 0)
        self.assertFalse(Submissao.objects.exists())

    def test_enviar_sem_ods_mostra_erro(self):
        resposta = self.client.post(self.url, self._completo(ods=[], acao='enviar'))
        self.assertContains(resposta, 'Você deve selecionar entre 1 e 3 ODS.')
        self.assertFalse(Submissao.objects.exists())

    def test_rota_de_submissao_recusa_resumo_incompleto(self):
        self.client.post(self.url, self._vazio(objetivos_trabalho='x', acao='rascunho'))
        resposta = self.client.post(reverse('submissao_projeto', args=[self.projeto.id]))
        self.assertRedirects(resposta, self.url)
        self.projeto.refresh_from_db()
        self.assertEqual(self.projeto.status_projeto, 0)
        self.assertFalse(Submissao.objects.exists())

    def test_rota_de_submissao_envia_resumo_completo_salvo(self):
        self.client.post(self.url, self._completo(acao='rascunho'))
        resposta = self.client.post(reverse('submissao_projeto', args=[self.projeto.id]))
        self.assertRedirects(resposta, reverse('dashboard_aluno'), fetch_redirect_response=False)
        self.projeto.refresh_from_db()
        self.assertEqual(self.projeto.status_projeto, 1)
        self.assertEqual(self.projeto.submissoes.get().conteudo_enviado['titulo_projeto'], 'Titulo')

    def test_rota_de_submissao_so_aceita_post(self):
        self.assertEqual(self.client.get(reverse('submissao_projeto', args=[self.projeto.id])).status_code, 405)

    def test_reenvio_preserva_texto_classificacoes_e_parecer_do_envio_anterior(self):
        programa = self.projeto.programa.get()
        ods = ODS.objects.get(numero=4)
        self.client.post(self.url, self._completo(
            titulo_projeto='Primeira versão', referencia_projeto='Referência original', acao='enviar',
        ))
        primeiro = self.projeto.submissoes.get()

        self.client.force_login(self.professor)
        resposta = self.client.post(reverse('projeto_analise', args=[self.projeto.pk]), {
            'submissao_id': primeiro.pk, 'decisao': '2', 'feedback': 'Detalhe a metodologia.',
        })
        self.assertRedirects(resposta, reverse('painel_turma', args=[self.turma.pk]))
        programa.nome = 'Programa renomeado'
        programa.save(update_fields=['nome'])
        ods.nome = 'ODS renomeado'
        ods.save(update_fields=['nome'])

        self.client.force_login(self.aluno)
        self.client.post(self.url, self._completo(titulo_projeto='Segunda versão', acao='enviar'))
        segundo, primeiro = self.projeto.submissoes.all()
        self.assertEqual(primeiro.conteudo_enviado['titulo_projeto'], 'Primeira versão')
        self.assertEqual(primeiro.conteudo_enviado['referencia_projeto'], 'Referência original')
        self.assertEqual(primeiro.conteudo_enviado['programas'], ['Educação e Sustentabilidade'])
        self.assertEqual(primeiro.conteudo_enviado['ods'], ['ODS 4 - Objetivo de Desenvolvimento Sustentável 4'])
        self.assertEqual(primeiro.resultado_submissao, 2)
        self.assertEqual(primeiro.feedback, 'Detalhe a metodologia.')
        self.assertGreaterEqual(primeiro.data_avaliacao, primeiro.data_submissao)
        self.assertEqual(segundo.conteudo_enviado['titulo_projeto'], 'Segunda versão')
        self.assertEqual(segundo.conteudo_enviado['programas'], ['Programa renomeado'])
        self.assertEqual(segundo.resultado_submissao, 0)
        self.assertIsNone(segundo.data_avaliacao)

    def test_postagens_repetidas_nao_criam_ou_alteram_o_envio_em_analise(self):
        self.client.post(self.url, self._completo(acao='enviar'))
        self.client.post(self.url, self._completo(titulo_projeto='Outra versão', acao='enviar'))
        self.client.post(reverse('submissao_projeto', args=[self.projeto.pk]))

        submissao = self.projeto.submissoes.get()
        self.projeto.refresh_from_db()
        self.assertEqual(submissao.conteudo_enviado['titulo_projeto'], 'Titulo')
        self.assertEqual(self.projeto.titulo_projeto, 'Titulo')

    def test_parecer_enviado_de_uma_tela_antiga_nao_avalia_o_reenvio(self):
        primeira = Submissao.objects.create(projeto=self.projeto, resultado_submissao=2, feedback='Primeiro parecer')
        self.projeto.status_projeto = 3
        self.projeto.save(update_fields=['status_projeto'])
        self.client.post(self.url, self._completo(acao='enviar'))
        segunda = self.projeto.submissoes.first()

        self.client.force_login(self.professor)
        url = reverse('projeto_analise', args=[self.projeto.pk])
        self.assertContains(self.client.get(url), f'name="submissao_id" value="{segunda.pk}"')
        resposta = self.client.post(url, {
            'submissao_id': primeira.pk, 'decisao': '1', 'feedback': 'Parecer da tela antiga',
        }, follow=True)
        self.assertContains(resposta, 'Confira a submissão mais recente antes de registrar o parecer.')
        segunda.refresh_from_db()
        primeira.refresh_from_db()
        self.assertEqual(segunda.resultado_submissao, 0)
        self.assertIsNone(segunda.data_avaliacao)
        self.assertEqual(primeira.feedback, 'Primeiro parecer')


class HistoricoSubmissoesTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.aluno = Usuario.objects.create_user('aluno-historico', tipo_usuario=1)
        cls.professor = Usuario.objects.create_user('professor-historico', tipo_usuario=2)
        coordenador = Usuario.objects.create_user('coord-historico', tipo_usuario=3)
        semestre = Semestre.objects.create(ano=2026, semestre=2, coordenador=coordenador)
        turma = Turma.objects.create(
            responsavel=cls.professor, semestre=semestre, nome_turma='Turma',
            codigo_acesso='HIST', disciplina='Disciplina', curso='Curso',
        )
        inscricao = Inscricao.objects.create(aluno=cls.aluno, turma=turma)
        projeto = Projeto.objects.create(
            aluno=cls.aluno, turma=turma, titulo_projeto='Título atual', status_projeto=1,
        )
        cls.legado = Submissao.objects.create(
            projeto=projeto, resultado_submissao=2, feedback='Revise os objetivos.',
        )
        cls.arquivado = Submissao.objects.create(
            projeto=projeto, conteudo_enviado={
                'titulo_projeto': 'Título arquivado',
                'objetivos_trabalho': '<b>Objetivo enviado</b>',
                'programas': ['Programa arquivado'],
            },
        )
        Submissao.objects.filter(pk=cls.legado.pk).update(data_submissao=cls.arquivado.data_submissao)
        cls.url_aluno = reverse('relatorio_projeto', args=[inscricao.pk])
        cls.url_professor = reverse('projeto_analise', args=[projeto.pk])

    def test_historico_e_versao_enviada_aparecem_nas_duas_telas(self):
        for usuario, url in ((self.aluno, self.url_aluno), (self.professor, self.url_professor)):
            with self.subTest(perfil=usuario.tipo_usuario):
                self.client.force_login(usuario)
                resposta = self.client.get(url)
                self.assertContains(resposta, 'Histórico de submissões')
                self.assertContains(resposta, 'href="#historico-submissoes"')
                self.assertEqual(resposta.context['submissoes'], [self.arquivado, self.legado])
                self.assertContains(resposta, 'Aguardando o parecer do docente.')
                self.assertContains(resposta, 'Revise os objetivos.')
                self.assertContains(resposta, 'Título arquivado')
                self.assertContains(resposta, 'Programa arquivado')
                self.assertContains(resposta, '&lt;b&gt;Objetivo enviado&lt;/b&gt;')
                self.assertContains(resposta, 'Ver versão enviada', count=1)
                self.assertContains(resposta, 'A versão do resumo deste envio não foi arquivada.', count=1)

    def test_historico_e_restrito_ao_dono_e_ao_docente_da_turma(self):
        for tipo, url in ((1, self.url_aluno), (2, self.url_professor)):
            with self.subTest(perfil=tipo):
                usuario = Usuario.objects.create_user(f'outro-{tipo}', tipo_usuario=tipo)
                self.client.force_login(usuario)
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_ja_avaliado_exibe_parecer_e_nao_abre_formulario_de_avaliacao(self):
        Submissao.objects.filter(pk=self.arquivado.pk).update(
            resultado_submissao=1, data_avaliacao=self.arquivado.data_submissao, feedback='Resumo aprovado.',
        )
        self.client.force_login(self.professor)
        resposta = self.client.get(self.url_professor)
        self.assertContains(resposta, 'Avaliado em')
        self.assertContains(resposta, 'Resumo aprovado.')
        self.assertNotContains(resposta, 'name="decisao"')


class ParecerCriteriosTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        coordenador = Usuario.objects.create_user('coord-criterios', tipo_usuario=3)
        cls.professor = Usuario.objects.create_user('prof-criterios', tipo_usuario=2)
        cls.aluno = Usuario.objects.create_user('aluno-criterios', tipo_usuario=1)
        semestre = Semestre.objects.create(ano=2026, semestre=2, coordenador=coordenador)
        cls.turma = Turma.objects.create(
            responsavel=cls.professor, semestre=semestre, nome_turma='Turma',
            codigo_acesso='CRIT1', disciplina='Disciplina', curso='Curso',
        )
        cls.inscricao = Inscricao.objects.create(aluno=cls.aluno, turma=cls.turma)
        cls.projeto = Projeto.objects.create(
            turma=cls.turma, aluno=cls.aluno, status_projeto=1, titulo_projeto='Resumo',
            nome_autores='Aluno', objetivos_trabalho='Objetivos', metodologia_projeto='Metodologia',
            resultados_projeto='Resultados', justificativa_ods='Justificativa', reflexao_projeto='Reflexão',
        )
        cls.projeto.programa.add(Programa.objects.create(nome='Educação e Sustentabilidade'))
        cls.projeto.ods.add(ODS.objects.create(numero=4, nome='Educação de qualidade'))
        cls.submissao = Submissao.objects.create(
            projeto=cls.projeto, conteudo_enviado={'titulo_projeto': 'Resumo'},
        )

    def setUp(self):
        self.url = reverse('projeto_analise', args=[self.projeto.pk])
        self.url_turma = reverse('painel_turma', args=[self.turma.pk])
        self.client.force_login(self.professor)

    def dados_parecer(self, **alteracoes):
        return {
            'parecer_por_criterios': '1',
            'submissao_id': self.submissao.pk,
            'decisao': '1',
            'objetivos_situacao': 'atende',
            'metodologia_situacao': 'atende',
            'resultados_situacao': 'atende',
            'ods_situacao': 'atende',
            **alteracoes,
        }

    def test_get_disponibiliza_formulario_com_os_quatro_criterios(self):
        formulario = self.client.get(self.url).context['parecer_form']
        self.assertFalse(formulario.is_bound)
        self.assertEqual(
            [item['situacao'].name for item in formulario.criterios],
            ['objetivos_situacao', 'metodologia_situacao', 'resultados_situacao', 'ods_situacao'],
        )

    def test_aprova_com_sugestao_e_gera_parecer_ordenado_na_submissao(self):
        resposta = self.client.post(self.url, self.dados_parecer(
            resultados_situacao='sugestao', resultados_comentario='  Cite o produto desenvolvido.  ',
            feedback='  Boa evolução.  ',
        ))
        self.assertRedirects(resposta, self.url_turma)
        self.submissao.refresh_from_db()
        self.projeto.refresh_from_db()
        parecer = self.submissao.parecer_criterios
        self.assertEqual([item['criterio'] for item in parecer], ['objetivos', 'metodologia', 'resultados', 'ods'])
        self.assertEqual(parecer[2], {
            'criterio': 'resultados',
            'rotulo': 'Resultados',
            'situacao': 'sugestao',
            'rotulo_situacao': 'Sugestão de melhoria',
            'comentario': 'Cite o produto desenvolvido.',
        })
        self.assertEqual(self.submissao.feedback, 'Boa evolução.')
        self.assertEqual(self.submissao.resultado_submissao, 1)
        self.assertEqual(self.projeto.status_projeto, 2)
        self.assertIsNotNone(self.submissao.data_avaliacao)

    def test_solicita_ajustes_e_preserva_o_parecer_no_historico_apos_reenvio(self):
        resposta = self.client.post(self.url, self.dados_parecer(
            decisao='2', metodologia_situacao='correcao', metodologia_comentario='Informe quantas oficinas ocorreram.',
        ))
        self.assertRedirects(resposta, self.url_turma)
        self.projeto.refresh_from_db()
        self.assertEqual(self.projeto.status_projeto, 3)

        self.client.force_login(self.aluno)
        resposta = self.client.post(reverse('submissao_projeto', args=[self.projeto.pk]))
        self.assertRedirects(resposta, reverse('dashboard_aluno'))
        historico = self.client.get(reverse('relatorio_projeto', args=[self.inscricao.pk])).context['submissoes']
        novo, avaliado = historico
        self.assertIsNone(novo.parecer_criterios)
        self.assertEqual(novo.resultado_submissao, 0)
        self.assertEqual(avaliado.pk, self.submissao.pk)
        self.assertEqual(avaliado.resultado_submissao, 2)
        self.assertEqual(avaliado.parecer_criterios[1]['comentario'], 'Informe quantas oficinas ocorreram.')

        self.client.force_login(self.professor)
        self.assertRedirects(self.client.post(self.url, self.dados_parecer()), self.url)
        novo.refresh_from_db()
        self.assertEqual(novo.resultado_submissao, 0)
        self.assertIsNone(novo.parecer_criterios)

    def test_recusa_criterios_sem_situacao_ou_sem_comentario_obrigatorio(self):
        for alteracoes, campo in (
            ({'ods_situacao': ''}, 'ods_situacao'),
            ({'ods_situacao': 'outra'}, 'ods_situacao'),
            ({'objetivos_situacao': 'sugestao', 'objetivos_comentario': '  '}, 'objetivos_comentario'),
            ({'decisao': '2', 'ods_situacao': 'correcao'}, 'ods_comentario'),
        ):
            with self.subTest(alteracoes=alteracoes):
                resposta = self.client.post(self.url, self.dados_parecer(**alteracoes))
                self.assertEqual(resposta.status_code, 200)
                self.assertIn(campo, resposta.context['parecer_form'].errors)
        self.submissao.refresh_from_db()
        self.projeto.refresh_from_db()
        self.assertEqual(self.submissao.resultado_submissao, 0)
        self.assertEqual(self.projeto.status_projeto, 1)
        self.assertIsNone(self.submissao.parecer_criterios)

    def test_recusa_decisoes_incompativeis_com_as_correcoes(self):
        for alteracoes in (
            {'decisao': '2'},
            {'decisao': '1', 'objetivos_situacao': 'correcao', 'objetivos_comentario': 'Delimite o objetivo.'},
        ):
            with self.subTest(alteracoes=alteracoes):
                resposta = self.client.post(self.url, self.dados_parecer(**alteracoes))
                self.assertIn('decisao', resposta.context['parecer_form'].errors)
        self.submissao.refresh_from_db()
        self.assertEqual(self.submissao.resultado_submissao, 0)
        self.assertIsNone(self.submissao.data_avaliacao)

    def test_outro_professor_nao_registra_parecer_na_turma(self):
        outro = Usuario.objects.create_user('outro-prof-criterios', tipo_usuario=2)
        self.client.force_login(outro)
        self.assertEqual(self.client.post(self.url, self.dados_parecer()).status_code, 404)
        self.submissao.refresh_from_db()
        self.assertIsNone(self.submissao.parecer_criterios)

    def test_formulario_de_texto_livre_continua_funcionando(self):
        resposta = self.client.post(self.url, {
            'submissao_id': self.submissao.pk, 'decisao': '2', 'feedback': 'Parecer em texto livre.',
        })
        self.assertRedirects(resposta, self.url_turma)
        self.submissao.refresh_from_db()
        self.assertEqual(self.submissao.feedback, 'Parecer em texto livre.')
        self.assertIsNone(self.submissao.parecer_criterios)


class PdfResumoCoordenadorTest(TestCase):
    """Issue #15: o coordenador baixa o PDF de qualquer resumo aprovado."""

    def setUp(self):
        self.coordenador = Usuario.objects.create_user('coord', password='x', tipo_usuario=3)
        professor = Usuario.objects.create_user('prof', password='x', tipo_usuario=2)
        aluno = Usuario.objects.create_user('aluno', password='x', tipo_usuario=1)

        semestre = Semestre.objects.create(ano=2026, semestre=2, coordenador=self.coordenador)
        turma = Turma.objects.create(
            responsavel=professor, semestre=semestre, nome_turma='T1',
            codigo_acesso='ABC123', disciplina='Disciplina', curso='Curso',
        )
        self.projeto = Projeto.objects.create(
            aluno=aluno, turma=turma, titulo_projeto='Resumo', nome_autores='Aluno',
            objetivos_trabalho='o', metodologia_projeto='m', resultados_projeto='r',
            justificativa_ods='j', reflexao_projeto='rf', status_projeto=2,
        )
        self.client.force_login(self.coordenador)

    def _baixar_pdf(self):
        # Evita depender do pdflatex: to_pdf devolve um arquivo qualquer
        pdf = tempfile.NamedTemporaryFile(suffix='.pdf', delete=False)
        pdf.write(b'%PDF-1.4')
        pdf.close()
        self.addCleanup(remove_se_existe, pdf.name)
        with patch('plataformaResumosAPP.views.to_pdf', return_value=pdf.name) as to_pdf:
            resposta = self.client.get(reverse('pdf_resumo', args=[self.projeto.id]))
        resposta.dados = to_pdf.call_args.args[0] if to_pdf.called else None
        # Lê o download até o fim para o test client fechar o arquivo (veja _pdf_real)
        resposta.conteudo = b''.join(resposta.streaming_content) if resposta.streaming else None
        return resposta

    def test_coordenador_baixa_resumo_aprovado(self):
        resposta = self._baixar_pdf()
        self.assertEqual(resposta.status_code, 200)
        self.assertIn('attachment', resposta['Content-Disposition'])
        self.assertEqual(resposta.conteudo, b'%PDF-1.4')

    def test_coordenador_nao_baixa_resumo_nao_aprovado(self):
        for status in (0, 1, 3):
            self.projeto.status_projeto = status
            self.projeto.save()
            self.assertEqual(self._baixar_pdf().status_code, 404)

    def test_escapa_texto_do_resumo(self):
        self.projeto.objetivos_trabalho = TEXTO_ESPECIAL
        self.projeto.save()

        # A view passa o texto puro; o .tex gerado sai escapado
        dados = self._baixar_pdf().dados
        self.assertEqual(dados['objetivos'], TEXTO_ESPECIAL)
        tex = Path(topdf.to_tex(dados, pasta_temporaria(self))).read_text(encoding='utf-8')
        self.assertIn(topdf.escapa_latex(TEXTO_ESPECIAL), tex)
        self.assertNotIn(r'\input{', tex)

    def test_falha_sem_referer_volta_ao_painel_do_coordenador(self):
        with patch('plataformaResumosAPP.views.to_pdf', side_effect=RuntimeError('pdflatex falhou')):
            resposta = self.client.get(reverse('pdf_resumo', args=[self.projeto.id]))
        self.assertRedirects(resposta, reverse('dashboard_coordenador'))

    @skipUnless(shutil.which('pdflatex') and shutil.which('pdftotext'), 'precisa do pdflatex e do pdftotext')
    def test_pdf_real_com_caracteres_especiais(self):
        dados = {chave: '' for chave in (
            'titulo_resumo', 'autores', 'disciplina', 'pepict', 'metodologia',
            'resultados', 'ods', 'reflexao', 'referencias',
        )}
        dados.update(document_type='resumo', objetivos=TEXTO_ESPECIAL)

        pdf = topdf.to_pdf(dados, pasta_temporaria(self))
        texto = subprocess.run(['pdftotext', pdf, '-'], capture_output=True, text=True).stdout
        self.assertIn(TEXTO_ESPECIAL, texto)

    @skipUnless(shutil.which('pdflatex') and shutil.which('pdftotext'), 'precisa do pdflatex e do pdftotext')
    def test_pdf_real_com_unicode_fora_do_padrao(self):
        # Issue #32: antes, o pdflatex falhava com "Unicode character ≥ not set up"
        self.projeto.titulo_projeto = 'Emissões de CO₂ ≥ 10⁶ t'
        self.projeto.resultados_projeto = TEXTO_UNICODE
        self.projeto.save()

        resposta = self.client.get(reverse('pdf_resumo', args=[self.projeto.id]))
        self.assertEqual(resposta.status_code, 200)
        pdf = os.path.join(pasta_temporaria(self), 'resumo.pdf')
        Path(pdf).write_bytes(b''.join(resposta.streaming_content))
        texto = subprocess.run(['pdftotext', pdf, '-'], capture_output=True, text=True).stdout
        self.assertIn('temperatura', texto)
        self.assertIn('30 °C', texto)
        self.assertIn('Nguyên', texto)


class CadernoRevistaTest(TestCase):
    """Issue #16: o caderno só traz os resumos incluídos, com o texto escapado."""

    def setUp(self):
        coordenador = Usuario.objects.create_user('coord', password='x', tipo_usuario=3)
        professor = Usuario.objects.create_user('prof', password='x', tipo_usuario=2)
        semestre = Semestre.objects.create(ano=2026, semestre=2, coordenador=coordenador)
        self.turma = Turma.objects.create(
            responsavel=professor, semestre=semestre, nome_turma='T1',
            codigo_acesso='ABC123', disciplina='Disciplina', curso='Curso',
        )
        self.revista = Revista.objects.create(titulo='Caderno', semestre=semestre)

    def _projeto(self, titulo, status=2, na_revista=True, **campos):
        aluno = Usuario.objects.create_user(titulo, password='x', tipo_usuario=1)
        dados = dict(
            nome_autores='Aluno', objetivos_trabalho='o', metodologia_projeto='m',
            resultados_projeto='r', justificativa_ods='j', reflexao_projeto='rf',
        )
        dados.update(campos)
        projeto = Projeto.objects.create(
            aluno=aluno, turma=self.turma, titulo_projeto=titulo, status_projeto=status, **dados,
        )
        if na_revista:
            ProjetoRevista.objects.create(revista=self.revista, projeto=projeto)
        return projeto

    def _conteudo(self):
        return gera_capitulos(self.revista)

    def test_inclui_so_resumos_marcados(self):
        self._projeto('incluido')
        self._projeto('fora', na_revista=False)
        self._projeto('rascunho', status=0, na_revista=False)

        conteudo = self._conteudo()
        self.assertIn(r'\section{incluido}', conteudo)
        self.assertNotIn('fora', conteudo)
        self.assertNotIn('rascunho', conteudo)

    def test_turma_sem_resumo_aprovado_nao_vira_capitulo(self):
        self._projeto('incluido')
        # Projeto não aprovado que ficou na revista (ex.: dado antigo ou criado pelo admin)
        outra = Turma.objects.create(
            responsavel=self.turma.responsavel, semestre=self.turma.semestre, nome_turma='T2',
            codigo_acesso='XYZ789', disciplina='Outra disciplina', curso='Curso',
        )
        aluno = Usuario.objects.create_user('a2', password='x', tipo_usuario=1)
        projeto = Projeto.objects.create(
            aluno=aluno, turma=outra, titulo_projeto='em analise', status_projeto=1,
            nome_autores='A', objetivos_trabalho='o', metodologia_projeto='m',
            resultados_projeto='r', justificativa_ods='j', reflexao_projeto='rf',
        )
        ProjetoRevista.objects.create(revista=self.revista, projeto=projeto)

        conteudo = self._conteudo()
        self.assertEqual(conteudo.count(r'\chapter'), 1)
        self.assertNotIn('Outra disciplina', conteudo)

    def test_escapa_texto_do_aluno(self):
        self._projeto('a_b', objetivos_trabalho=TEXTO_ESPECIAL)

        conteudo = self._conteudo()
        self.assertIn(r'\section{a\_b}', conteudo)
        self.assertIn(topdf.escapa_latex(TEXTO_ESPECIAL), conteudo)
        self.assertIn(r'{[}x{]} \textquotedbl{}q\textquotedbl{}', conteudo)
        self.assertNotIn(r'\input', conteudo)


class CadernoEditavelTest(TestCase):
    """Coordenador edita introdução e expediente; o PDF usa o que foi salvo."""

    def setUp(self):
        self.coordenador = Usuario.objects.create_user(
            'coord', password='x', tipo_usuario=3, first_name='Ana', last_name='Coord',
        )
        self.professor = Usuario.objects.create_user('prof', password='x', tipo_usuario=2)
        semestre = Semestre.objects.create(ano=2026, semestre=2, coordenador=self.coordenador)
        self.turma = Turma.objects.create(
            responsavel=self.professor, semestre=semestre, nome_turma='T1',
            codigo_acesso='ABC123', disciplina='Disciplina', curso='Curso',
        )
        self.revista = Revista.objects.create(titulo='Caderno', semestre=semestre)
        self._projeto('Resumo')
        self.client.force_login(self.coordenador)

    def _projeto(self, titulo, turma=None):
        aluno = Usuario.objects.create_user(f'aluno-{titulo}', password='x', tipo_usuario=1)
        projeto = Projeto.objects.create(
            aluno=aluno, turma=turma or self.turma, titulo_projeto=titulo, nome_autores='Aluno',
            objetivos_trabalho='o', metodologia_projeto='m', resultados_projeto='r',
            justificativa_ods='j', reflexao_projeto='rf', status_projeto=2,
        )
        ProjetoRevista.objects.create(revista=self.revista, projeto=projeto)
        return projeto

    def _tex_gerado(self):
        """Gera o PDF pela view, mas captura o .tex em vez de compilar."""
        capturado = {}

        def falso_to_pdf(dados, output_dir):
            caminho = topdf.to_tex(dados, output_dir)
            with open(caminho, encoding='utf-8') as arquivo:
                capturado['tex'] = arquivo.read()
            # PDF que não existe: a view só mostra a mensagem de erro e apaga a pasta
            return caminho.replace('.tex', '.pdf')

        with patch('plataformaResumosAPP.views.to_pdf', side_effect=falso_to_pdf):
            self.client.get(reverse('pdf_revista', args=[self.revista.id]))
        return capturado['tex']

    def _pdf_real(self):
        """Gera o PDF da revista com o pdflatex e devolve o texto, página por página."""
        resposta = self.client.get(reverse('pdf_revista', args=[self.revista.id]))
        self.assertEqual(resposta.status_code, 200)
        conteudo = self._le_download(resposta)

        # A view apaga a pasta temporária depois do download: o teste salva uma cópia
        pdf = os.path.join(pasta_temporaria(self), 'caderno.pdf')
        with open(pdf, 'wb') as arquivo:
            arquivo.write(conteudo)
        texto = subprocess.run(['pdftotext', '-layout', pdf, '-'], capture_output=True, text=True).stdout
        return texto.split('\f')

    @staticmethod
    def _le_download(resposta):
        # Lê o download até o fim: assim o test client fecha o arquivo sem fechar o banco.
        # (resposta.close() dispara o sinal de fim de requisição, que fecha a conexão do
        # Postgres no meio da transação do teste e quebra os testes seguintes.)
        return b''.join(resposta.streaming_content)

    def test_download_do_caderno_apaga_a_pasta_temporaria(self):
        pastas = []

        def falso_to_pdf(dados, output_dir):
            pastas.append(output_dir)
            # Issue #33: os capítulos vêm em dados, sem arquivo intermediário na pasta
            self.assertIsInstance(dados['capitulos'], topdf.LatexPronto)
            self.assertIn(r'\section{Resumo}', dados['capitulos'])
            self.assertEqual(os.listdir(output_dir), [])
            pdf = os.path.join(output_dir, 'caderno.pdf')
            with open(pdf, 'wb') as arquivo:
                arquivo.write(b'%PDF-1.4')
            return pdf

        with patch('plataformaResumosAPP.views.to_pdf', side_effect=falso_to_pdf):
            resposta = self.client.get(reverse('pdf_revista', args=[self.revista.id]))

        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(os.path.isdir(pastas[0]))  # ainda existe enquanto o download não terminou
        self.assertEqual(self._le_download(resposta), b'%PDF-1.4')
        self.assertFalse(os.path.exists(pastas[0]))

    def test_erro_na_geracao_apaga_a_pasta_temporaria(self):
        pastas = []

        def falha(dados, output_dir):
            pastas.append(output_dir)
            raise RuntimeError('pdflatex falhou')

        with patch('plataformaResumosAPP.views.to_pdf', side_effect=falha):
            resposta = self.client.get(reverse('pdf_revista', args=[self.revista.id]))

        self.assertEqual(resposta.status_code, 302)
        self.assertFalse(os.path.exists(pastas[0]))

    def test_so_coordenador_acessa(self):
        for tipo, nome in ((1, 'a2'), (2, 'p2')):
            self.client.force_login(Usuario.objects.create_user(nome, password='x', tipo_usuario=tipo))
            self.assertEqual(self.client.get(reverse('caderno', args=[self.revista.id])).status_code, 403)

    def test_salva_campos(self):
        resposta = self.client.post(reverse('caderno', args=[self.revista.id]), {
            'titulo': 'Caderno 2026/2', 'introducao': 'Texto',
            'comissao': 'Fulano\nBeltrana', 'revisao': '',
        })
        self.assertRedirects(resposta, reverse('caderno', args=[self.revista.id]))
        self.revista.refresh_from_db()
        self.assertEqual(self.revista.titulo, 'Caderno 2026/2')
        self.assertEqual(self.revista.comissao, 'Fulano\nBeltrana')

    def test_tela_lista_resumos_na_ordem_do_pdf(self):
        # Duas turmas com a mesma disciplina e o mesmo nome não podem se misturar
        gemea = Turma.objects.create(
            responsavel=self.professor, semestre=self.turma.semestre, nome_turma='T1',
            codigo_acesso='GEMEA1', disciplina='Disciplina', curso='Curso',
        )
        self._projeto('A da gemea', turma=gemea)
        self._projeto('Z da primeira')

        html = self.client.get(reverse('caderno', args=[self.revista.id])).content.decode()
        self.assertEqual(html.count('Disciplina · T1'), 2)
        self.assertLess(html.index('Resumo'), html.index('Z da primeira'))
        self.assertLess(html.index('Z da primeira'), html.index('A da gemea'))

        tex = self._tex_gerado()
        self.assertEqual(tex.count(r'\chapter{Disciplina}'), 2)
        self.assertLess(tex.index(r'\section{Z da primeira}'), tex.index(r'\section{A da gemea}'))

    def test_pdf_usa_campos_salvos(self):
        self.revista.introducao = 'Primeiro paragrafo\nSegundo_paragrafo'
        self.revista.comissao = 'Fulano\n\nBeltrana'
        self.revista.organizadores = 'Org 100%'
        self.revista.save()

        tex = self._tex_gerado()
        self.assertIn('Primeiro paragrafo\n\nSegundo\\_paragrafo', tex)
        self.assertIn('Fulano \\\\\nBeltrana', tex)
        self.assertIn('Org 100\\%', tex)
        self.assertIn('Ana Coord', tex)  # coordenação geral em branco: usa o coordenador do semestre
        for placeholder in ('NOME_', 'ORGANIZADORES', '_INTRODUCAO_REVISTA_', '_CONTEUDO_REVISTA_'):
            self.assertNotIn(placeholder, tex)

    def test_placeholder_digitado_nao_e_substituido_de_novo(self):
        self.revista.comissao = 'Comissão dos ORGANIZADORES'
        self.revista.organizadores = 'Fulano'
        self.revista.save()

        tex = self._tex_gerado()
        self.assertIn('Comissão dos ORGANIZADORES', tex)

    @skipUnless(shutil.which('pdflatex') and shutil.which('pdftotext'), 'precisa do pdflatex e do pdftotext')
    def test_pdf_real_com_expediente_e_sumario(self):
        # "[" e "*" no começo da linha viriam logo depois de um "\\" do template
        self.revista.comissao = '[Coord.] Fulano\n* Beltrana'
        self.revista.save()

        paginas = self._pdf_real()
        texto = '\n'.join(paginas)
        self.assertIn('[Coord.] Fulano', texto)
        self.assertIn('* Beltrana', texto)
        # "Introdução" aparece no sumário e depois no capítulo
        self.assertEqual(texto.split('Sumário', 1)[1].count('Introdução'), 2)

    @skipUnless(shutil.which('pdflatex') and shutil.which('pdftotext'), 'precisa do pdflatex e do pdftotext')
    def test_pdf_real_com_unicode_fora_do_padrao(self):
        # Issue #32: um resumo com esses caracteres derrubava o caderno inteiro.
        # O título também vai para o sumário, que é reprocessado em cada passada do pdflatex.
        projeto = self._projeto('Emissões de CO₂ ≥ 10⁶ t')
        projeto.resultados_projeto = TEXTO_UNICODE
        projeto.save()

        texto = '\n'.join(self._pdf_real())
        self.assertIn('Sumário', texto)
        self.assertIn('Emissões de CO', texto)
        self.assertIn('30 °C', texto)

    @skipUnless(shutil.which('pdflatex') and shutil.which('pdftotext'), 'precisa do pdflatex e do pdftotext')
    def test_sumario_longo_tem_numeros_de_pagina_certos(self):
        # Com ~50 resumos o sumário ocupa 2 páginas e empurra o resto do caderno
        for i in range(2, 51):
            self._projeto(f'Resumo {i:02d}')

        paginas = self._pdf_real()
        entrada = re.compile(r'Resumo 50[ .]*(\d+)\s*$', re.MULTILINE)
        no_sumario = next(int(m.group(1)) for p in paginas if (m := entrada.search(p)))
        pagina_do_resumo = next(
            p for p in paginas
            if re.search(r'^\s*\d+\.\d+\s+Resumo 50\s*$', p, re.MULTILINE) and not entrada.search(p)
        )
        numero_impresso = int(pagina_do_resumo.strip().splitlines()[-1].strip())
        self.assertEqual(no_sumario, numero_impresso)


class FechamentoCadernoTest(TestCase):
    PDF_FINAL = b'%PDF-1.4\nConteudo arquivado\n%%EOF\n'

    @classmethod
    def setUpTestData(cls):
        cls.coordenador = Usuario.objects.create_user(
            'coordenador-fechamento', tipo_usuario=3, first_name='Ana', last_name='Coordenação',
        )
        cls.professor = Usuario.objects.create_user('professor-fechamento', tipo_usuario=2)
        semestre = Semestre.objects.create(ano=2026, semestre=2, coordenador=cls.coordenador)
        cls.turma = Turma.objects.create(
            responsavel=cls.professor, semestre=semestre, nome_turma='Turma A',
            codigo_acesso='FECHA1', disciplina='Disciplina A', curso='Curso',
        )
        cls.revista = Revista.objects.create(
            semestre=semestre, titulo='Edição do semestre', introducao='Introdução salva para a edição.',
        )
        cls.beta = cls.cria_projeto('beta', 'Resumo Beta')
        cls.alfa = cls.cria_projeto('alfa', 'Resumo Alfa')
        cls.fora = cls.cria_projeto('fora', 'Resumo fora da seleção')
        for projeto in (cls.beta, cls.alfa):
            ProjetoRevista.objects.create(revista=cls.revista, projeto=projeto)

    @classmethod
    def cria_projeto(cls, usuario, titulo):
        aluno = Usuario.objects.create_user(f'{usuario}-fechamento', tipo_usuario=1)
        return Projeto.objects.create(
            aluno=aluno, turma=cls.turma, titulo_projeto=titulo, nome_autores='Autoria registrada',
            objetivos_trabalho='Objetivos', metodologia_projeto='Metodologia',
            resultados_projeto='Resultados', justificativa_ods='Justificativa',
            reflexao_projeto='Reflexão', status_projeto=2,
        )

    def setUp(self):
        self.url_caderno = reverse('caderno', args=[self.revista.pk])
        self.url_fechar = reverse('fechar_revista', args=[self.revista.pk])
        self.url_pdf = reverse('pdf_revista', args=[self.revista.pk])
        self.client.force_login(self.coordenador)

    def compila_pdf_de_teste(self, dados, output_dir):
        caminho = Path(output_dir) / 'caderno.pdf'
        caminho.write_bytes(self.PDF_FINAL)
        return str(caminho)

    def test_fecha_com_pdf_auditoria_e_lista_na_ordem_da_compilacao(self):
        resposta_aberto = self.client.get(self.url_caderno)
        self.assertTrue(resposta_aberto.context['pode_fechar'])
        self.assertContains(resposta_aberto, 'Fechar caderno')
        self.assertContains(resposta_aberto, 'name="csrfmiddlewaretoken"')
        self.assertContains(resposta_aberto, 'return confirm(')
        with patch('plataformaResumosAPP.views.to_pdf', side_effect=self.compila_pdf_de_teste) as compila:
            self.assertRedirects(self.client.post(self.url_fechar), self.url_caderno)
        compila.assert_called_once()
        dados, diretorio = compila.call_args.args
        self.assertFalse(Path(diretorio).exists())
        self.assertEqual(dados['introducao'], 'Introdução salva para a edição.')
        self.assertLess(dados['capitulos'].index('Resumo Alfa'), dados['capitulos'].index('Resumo Beta'))
        self.assertNotIn('Resumo fora da seleção', dados['capitulos'])

        fechamento = FechamentoRevista.objects.get(revista=self.revista)
        self.assertEqual(bytes(fechamento.pdf), self.PDF_FINAL)
        self.assertEqual(fechamento.fechado_por, self.coordenador)
        self.assertEqual(fechamento.nome_responsavel, 'Ana Coordenação')
        self.assertEqual(fechamento.titulo, self.revista.titulo)
        self.assertIsNotNone(fechamento.fechado_em)
        self.assertEqual([resumo['projeto_id'] for resumo in fechamento.resumos], [self.alfa.pk, self.beta.pk])

        resposta_fechado = self.client.get(self.url_caderno)
        contexto = resposta_fechado.context
        self.assertTrue(contexto['caderno_fechado'])
        self.assertFalse(contexto['pode_fechar'])
        self.assertEqual(contexto['fechamento'], fechamento)
        self.assertIn('pdf', contexto['fechamento'].get_deferred_fields())
        self.assertContains(resposta_fechado, 'Edição fechada')
        self.assertContains(resposta_fechado, 'Edição do semestre')
        self.assertContains(resposta_fechado, 'Ana Coordenação')
        self.assertContains(resposta_fechado, 'Resumo Alfa')
        self.assertContains(resposta_fechado, 'Autoria registrada')
        self.assertContains(resposta_fechado, 'Turma A')
        self.assertContains(resposta_fechado, 'Disciplina A')
        self.assertContains(resposta_fechado, f'Projeto #{self.alfa.pk}')
        self.assertContains(resposta_fechado, 'Baixar PDF final')
        self.assertContains(resposta_fechado, f'href="{self.url_pdf}"')
        self.assertNotContains(resposta_fechado, 'form-caderno')
        self.assertNotContains(resposta_fechado, 'Salvar alterações')
        self.assertNotContains(resposta_fechado, 'Fechar caderno')

    def test_download_e_post_repetido_usam_o_mesmo_arquivo_final(self):
        with patch('plataformaResumosAPP.views.to_pdf', side_effect=self.compila_pdf_de_teste):
            self.client.post(self.url_fechar)
        registro = FechamentoRevista.objects.get(revista=self.revista)

        Projeto.objects.filter(pk=self.alfa.pk).update(titulo_projeto='Título atualizado na origem')
        with patch('plataformaResumosAPP.views.to_pdf') as compila:
            self.assertRedirects(self.client.post(self.url_fechar), self.url_caderno)
            for _ in range(2):
                resposta = self.client.get(self.url_pdf)
                self.assertEqual(resposta['Content-Type'], 'application/pdf')
                self.assertIn(f'caderno_{self.revista.pk}.pdf', resposta['Content-Disposition'])
                self.assertEqual(b''.join(resposta.streaming_content), self.PDF_FINAL)
        compila.assert_not_called()
        fechamento = FechamentoRevista.objects.get(revista=self.revista)
        self.assertEqual(fechamento.fechado_em, registro.fechado_em)
        self.assertEqual(fechamento.resumos[0]['titulo'], 'Resumo Alfa')

    def test_impede_editar_o_caderno_e_alterar_a_selecao_apos_fechar(self):
        with patch('plataformaResumosAPP.views.to_pdf', side_effect=self.compila_pdf_de_teste):
            self.client.post(self.url_fechar)

        self.assertRedirects(
            self.client.post(self.url_caderno, {'titulo': 'Tentativa de edição'}), self.url_caderno,
        )
        self.revista.refresh_from_db()
        self.assertEqual(self.revista.titulo, 'Edição do semestre')

        url_selecao = reverse('projetos_aprovados', args=[self.turma.pk])
        self.client.post(url_selecao, {'projeto_id': self.alfa.pk})
        self.client.post(url_selecao, {'projeto_id': self.fora.pk, 'incluir': '1'})
        self.assertCountEqual(
            ProjetoRevista.objects.filter(revista=self.revista).values_list('projeto_id', flat=True),
            [self.alfa.pk, self.beta.pk],
        )
        resposta_selecao = self.client.get(url_selecao)
        contexto_selecao = resposta_selecao.context
        self.assertTrue(contexto_selecao['caderno_fechado'])
        self.assertEqual(contexto_selecao['total_incluidos'], 2)
        self.assertContains(resposta_selecao, 'Incluído na edição fechada')
        self.assertContains(resposta_selecao, 'Não entrou na edição')
        self.assertNotContains(resposta_selecao, 'name="incluir"')

        resposta_leitura = self.client.get(reverse('projeto_leitura', args=[self.alfa.pk]))
        contexto_leitura = resposta_leitura.context
        self.assertTrue(contexto_leitura['caderno_fechado'])
        self.assertTrue(contexto_leitura['na_revista'])
        self.assertContains(resposta_leitura, 'Incluído na edição fechada')
        self.assertContains(resposta_leitura, 'Edição fechada')
        self.assertNotContains(resposta_leitura, 'Retirar do caderno de resumos')
        self.assertNotContains(resposta_leitura, 'Adicionar ao caderno de resumos')

    def test_exige_pelo_menos_um_resumo_aprovado_incluido(self):
        Projeto.objects.filter(pk__in=[self.alfa.pk, self.beta.pk]).update(status_projeto=3)
        with patch('plataformaResumosAPP.views.to_pdf') as compila:
            resposta = self.client.post(self.url_fechar, follow=True)
        self.assertContains(resposta, 'Inclua pelo menos um resumo aprovado')
        self.assertFalse(resposta.context['pode_fechar'])
        self.assertNotContains(resposta, 'Fechar caderno')
        compila.assert_not_called()
        self.assertFalse(FechamentoRevista.objects.exists())

    def test_falha_na_compilacao_preserva_rascunho_para_nova_tentativa(self):
        with patch('plataformaResumosAPP.views.to_pdf', side_effect=RuntimeError('Falha de compilação')):
            resposta = self.client.post(self.url_fechar, follow=True)
        self.assertContains(resposta, 'Não foi possível gerar o PDF final')
        self.assertFalse(FechamentoRevista.objects.exists())
        self.assertTrue(resposta.context['pode_fechar'])
        self.assertEqual(ProjetoRevista.objects.filter(revista=self.revista).count(), 2)
        with patch('plataformaResumosAPP.views.to_pdf', side_effect=self.compila_pdf_de_teste):
            self.assertRedirects(self.client.post(self.url_fechar), self.url_caderno)
        self.assertTrue(FechamentoRevista.objects.filter(revista=self.revista).exists())

    def test_fechamento_exige_post_e_permissao_da_coordenacao(self):
        self.assertEqual(self.client.get(self.url_fechar).status_code, 405)
        self.client.force_login(self.professor)
        with patch('plataformaResumosAPP.views.to_pdf') as compila:
            self.assertEqual(self.client.post(self.url_fechar).status_code, 403)
        compila.assert_not_called()
        self.assertFalse(FechamentoRevista.objects.exists())

    @skipUnless(shutil.which('pdflatex') and shutil.which('pdftotext'), 'precisa do pdflatex e do pdftotext')
    def test_pdf_final_real_fica_disponivel_apos_limpeza_dos_temporarios(self):
        self.assertRedirects(self.client.post(self.url_fechar), self.url_caderno)
        fechamento = FechamentoRevista.objects.get(revista=self.revista)
        with patch('plataformaResumosAPP.views.to_pdf') as compila:
            resposta = self.client.get(self.url_pdf)
            conteudo = b''.join(resposta.streaming_content)
        compila.assert_not_called()
        self.assertEqual(conteudo, bytes(fechamento.pdf))
        pdf = Path(pasta_temporaria(self)) / 'caderno-final.pdf'
        pdf.write_bytes(conteudo)
        texto = subprocess.run(['pdftotext', str(pdf), '-'], text=True, capture_output=True, check=True).stdout
        self.assertIn('Resumo Alfa', texto)
        self.assertIn('Resumo Beta', texto)
        self.assertNotIn('Resumo fora da seleção', texto)


class LeituraResumoCoordenadorTest(TestCase):
    """Tela de leitura: o botão alterna entre adicionar e retirar do caderno."""

    def setUp(self):
        coordenador = Usuario.objects.create_user('coord', password='x', tipo_usuario=3)
        professor = Usuario.objects.create_user('prof', password='x', tipo_usuario=2)
        aluno = Usuario.objects.create_user('aluno', password='x', tipo_usuario=1)
        self.semestre = Semestre.objects.create(ano=2026, semestre=2, coordenador=coordenador)
        self.turma = Turma.objects.create(
            responsavel=professor, semestre=self.semestre, nome_turma='T1',
            codigo_acesso='ABC123', disciplina='Disciplina', curso='Curso',
        )
        self.projeto = Projeto.objects.create(
            aluno=aluno, turma=self.turma, titulo_projeto='Resumo', nome_autores='Aluno',
            objetivos_trabalho='o', metodologia_projeto='m', resultados_projeto='r',
            justificativa_ods='j', reflexao_projeto='rf', status_projeto=2,
        )
        self.url_leitura = reverse('projeto_leitura', args=[self.projeto.id])
        self.client.force_login(coordenador)

    def _alterna(self, incluir):
        dados = {'projeto_id': self.projeto.id, 'voltar': 'leitura'}
        if incluir:
            dados['incluir'] = '1'
        return self.client.post(reverse('projetos_aprovados', args=[self.turma.id]), dados)

    def test_botao_alterna_e_volta_para_a_leitura(self):
        html = self.client.get(self.url_leitura).content.decode()
        self.assertIn('Adicionar ao caderno de resumos', html)
        self.assertNotIn('Retirar do caderno de resumos', html)

        self.assertRedirects(self._alterna(incluir=True), self.url_leitura)
        self.assertTrue(ProjetoRevista.objects.filter(projeto=self.projeto).exists())
        html = self.client.get(self.url_leitura).content.decode()
        self.assertIn('Retirar do caderno de resumos', html)
        self.assertNotIn('Adicionar ao caderno de resumos', html)
        self.assertIn(reverse('caderno', args=[Revista.objects.get().id]), html)

        self.assertRedirects(self._alterna(incluir=False), self.url_leitura)
        self.assertFalse(ProjetoRevista.objects.filter(projeto=self.projeto).exists())

    def test_leitura_nao_cria_revista(self):
        self.client.get(self.url_leitura)
        self.assertFalse(Revista.objects.exists())

    def test_interruptor_da_lista_continua_voltando_para_a_lista(self):
        resposta = self.client.post(
            reverse('projetos_aprovados', args=[self.turma.id]),
            {'projeto_id': self.projeto.id, 'incluir': '1'},
        )
        self.assertRedirects(
            resposta, reverse('projetos_aprovados', args=[self.turma.id]) + f'#projeto-{self.projeto.id}',
            fetch_redirect_response=False,
        )

    def test_mostra_o_semestre(self):
        html = self.client.get(self.url_leitura).content.decode()
        self.assertIn('2026.2', html)


class GerenciaTipoUsuarioTest(TestCase):
    """Busca e troca aluno <-> professor; coordenador fica de fora."""

    def setUp(self):
        self.coordenador = Usuario.objects.create_user('coord-ana', password='x', tipo_usuario=3)
        self.aluno = Usuario.objects.create_user('ana aluna', password='x', tipo_usuario=1)
        self.professor = Usuario.objects.create_user('ana prof', password='x', tipo_usuario=2)
        semestre = Semestre.objects.create(ano=2026, semestre=2, coordenador=self.coordenador)
        Turma.objects.create(
            responsavel=self.professor, semestre=semestre, nome_turma='T1',
            codigo_acesso='ABC123', disciplina='Disciplina', curso='Curso',
        )
        self.url = reverse('gerenciar_tipos_usuarios')
        self.client.force_login(self.coordenador)

    def test_busca_lista_aluno_e_professor_sem_coordenador(self):
        resposta = self.client.get(self.url, {'username': 'ana'})
        usuarios = list(resposta.context['usuarios'])
        self.assertEqual([u.username for u in usuarios], ['ana aluna', 'ana prof'])
        self.assertEqual(usuarios[1].num_turmas, 1)
        self.assertContains(resposta, 'Tornar professor')
        self.assertContains(resposta, 'confirm(this.dataset.confirmar)')  # professor com turma confirma antes

    def test_troca_tipo_e_mantem_a_busca(self):
        resposta = self.client.post(f'{self.url}?username=ana+aluna', {'usuario_id': self.aluno.id})
        self.assertRedirects(resposta, f'{self.url}?username=ana+aluna')
        self.aluno.refresh_from_db()
        self.assertEqual(self.aluno.tipo_usuario, 2)

    def test_coordenador_nao_pode_ser_alterado(self):
        resposta = self.client.post(self.url, {'usuario_id': self.coordenador.id})
        self.assertEqual(resposta.status_code, 404)
        self.coordenador.refresh_from_db()
        self.assertEqual(self.coordenador.tipo_usuario, 3)

    def test_so_coordenador_acessa(self):
        self.client.force_login(self.professor)
        self.assertEqual(self.client.get(self.url).status_code, 403)


class AvaliacaoPlataformaTest(TestCase):
    def test_pagina_exige_login(self):
        resposta = self.client.get(reverse('avaliacao'))
        self.assertRedirects(resposta, f"{reverse('login')}?next={reverse('avaliacao')}")

    def test_exibe_perguntas_escalas_e_campos_opcionais(self):
        aluno = Usuario.objects.create_user('aluno-avaliacao', password='x', tipo_usuario=1)
        self.client.force_login(aluno)

        resposta = self.client.get(reverse('avaliacao'))

        self.assertEqual(resposta.status_code, 200)
        html = resposta.content.decode()
        self.assertEqual(html.count('type="radio"'), 20)
        for campo in ('navegacao', 'clareza', 'tarefa', 'estabilidade'):
            self.assertEqual(html.count(f'name="{campo}"'), 5)
        self.assertContains(resposta, 'Foi fácil encontrar a tela ou opção que você precisava?')
        self.assertContains(resposta, 'Ficou claro o que você precisava fazer em cada etapa?')
        self.assertContains(resposta, 'Foi fácil realizar o que você veio fazer na plataforma?')
        self.assertContains(resposta, 'Com que frequência a plataforma funcionou sem erros durante esse uso?')
        self.assertContains(resposta, 'Por exemplo: salvar ou enviar um resumo.')
        self.assertContains(resposta, 'name="problema"')
        self.assertContains(resposta, 'name="melhoria"')
        self.assertContains(resposta, 'disabled>Enviar avaliação')

    def test_exemplo_da_tarefa_corresponde_ao_perfil(self):
        exemplos = (
            (2, 'Por exemplo: avaliar uma submissão.'),
            (3, 'Por exemplo: montar o Caderno de Resumos.'),
        )
        for tipo_usuario, exemplo in exemplos:
            with self.subTest(tipo_usuario=tipo_usuario):
                usuario = Usuario.objects.create_user(
                    f'perfil-{tipo_usuario}', password='x', tipo_usuario=tipo_usuario,
                )
                self.client.force_login(usuario)
                self.assertContains(self.client.get(reverse('avaliacao')), exemplo)
