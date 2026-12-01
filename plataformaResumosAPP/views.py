import os
import random
import string
import tempfile
from io import BytesIO
from itertools import groupby
from zoneinfo import ZoneInfo
from .topdf import LatexPronto, to_pdf, escapa_latex
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout, get_user_model
from .forms import (
    LoginForm, UsuarioCreationForm, CriacaoTurma, InscricaoEmTurma,
    PrazoTurmaForm, ProjetoForm, ParecerCriteriosForm, BuscaUsuarioForm, RevistaForm,
)
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.views.decorators.http import require_http_methods, require_POST
from django.http import FileResponse, HttpResponseForbidden
from .models import (
    Turma, Semestre, Inscricao, Projeto, Programa, ODS, Submissao, Revista,
    FechamentoRevista, ProjetoRevista, Usuario,
)
from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, F, Max, OuterRef, Prefetch, Q, Subquery, Value
from django.db.models.functions import Concat
from django.urls import reverse
from django.utils import timezone
from urllib.parse import urlencode

User = get_user_model()


def data_local_pepict():
    return timezone.localdate(timezone=ZoneInfo('America/Sao_Paulo'))


class TemporaryFileResponse(FileResponse):
    def __init__(self, file_to_stream, temporary_directory, **kwargs):
        self.temporary_directory = temporary_directory
        super().__init__(file_to_stream, **kwargs)

    def close(self):
        try:
            super().close()
        finally:
            self.temporary_directory.cleanup()


def login_view(request):

    form = LoginForm(request.POST or None)

    if request.method == 'POST':

        if form.is_valid():

            username_input = form.cleaned_data['username']
            password = form.cleaned_data['password']

            # Login usando email
            if '@' in username_input:
                try:
                    user_obj = User.objects.get(
                        email=username_input
                    )
                    username = user_obj.username

                except User.DoesNotExist:
                    username = username_input

            else:
                username = username_input

            user = authenticate(
                request,
                username=username,
                password=password
            )

            if user:

                login(request, user)

                #Redirecionamento para dashboard por tipo de usuario
                if user.tipo_usuario == 1:
                    return redirect('dashboard_aluno')
                elif user.tipo_usuario == 2:
                    return redirect('dashboard_professor')
                elif user.tipo_usuario == 3:
                    return redirect('dashboard_coordenador')
            else:
                form.add_error(None, "Usuário ou senha incorretos.")

    return render(request, 'login.html', {'form': form})


def cadastro_view(request):
    if request.method == 'POST':
        form = UsuarioCreationForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Cadastro realizado com sucesso! Faça o login.")
            return redirect('login')
    else:
        form = UsuarioCreationForm()
    return render(request, 'cadastro.html', {'form': form})


@login_required
def dashboard_aluno(request):
    if request.user.tipo_usuario != 1:
        return HttpResponseForbidden()
    
   
    lista_inscricoes = Inscricao.objects.filter(aluno=request.user).select_related('turma')
    projetos_aluno = Projeto.objects.filter(aluno=request.user)
    projetos_por_turma = {
        projeto.turma_id: projeto
        for projeto in projetos_aluno.annotate(
            ja_enviou=Exists(Submissao.objects.filter(projeto_id=OuterRef('pk'))),
        )
    }
    hoje = data_local_pepict()
    

    for inscricao in lista_inscricoes:
        projeto = projetos_por_turma.get(inscricao.turma_id)
        inscricao.projeto_vinculado = projeto
        inscricao.ja_enviou = projeto is not None and projeto.ja_enviou
        inscricao.prazo_vencido = inscricao.turma.prazo_vencido(hoje)

    # Contadores do painel: turmas do semestre mais recente,
    # resumos editáveis (Rascunho/Rejeitado) e resumos aguardando avaliação (Em análise)
    semestre_atual = Semestre.objects.order_by('-ano', '-semestre').first()

    return render(request, 'aluno/dashboard_aluno.html', {
        'lista_inscricoes': lista_inscricoes,
        'stat_turmas_inscritas': lista_inscricoes.filter(turma__semestre=semestre_atual).count(),
        'stat_resumos_andamento': projetos_aluno.filter(status_projeto__in=[0, 3]).count(),
        'stat_resumos_submetidos': projetos_aluno.filter(status_projeto=1).count(),
    })


@login_required
def dashboard_professor(request):
    if request.user.tipo_usuario != 2:
        return HttpResponseForbidden()
    
    semestre_atual = Semestre.objects.order_by('-ano', '-semestre').first()

    # Semestre mais recente primeiro; cada turma já vem com o nº de resumos aguardando parecer
    lista_turmas = (
        Turma.objects
        .filter(responsavel=request.user)
        .select_related('semestre')
        .annotate(num_em_analise=Count('projetos', filter=Q(projetos__status_projeto=1)))
        .order_by('-semestre__ano', '-semestre__semestre', 'nome_turma')
    )
    projetos_professor = Projeto.objects.filter(turma__responsavel=request.user)

    return render(request, 'professor/dashboard_professor.html', {
        'lista_turmas': lista_turmas,
        'semestre_atual': semestre_atual,
        'stat_turmas': lista_turmas.filter(semestre=semestre_atual).count(),
        'stat_em_analise': projetos_professor.filter(status_projeto=1).count(),
        'stat_avaliados': projetos_professor.filter(status_projeto__in=[2, 3]).count(),
    })


@login_required
def dashboard_coordenador(request):
    if request.user.tipo_usuario != 3:
        return HttpResponseForbidden()
    
    semestre_atual = Semestre.objects.order_by('-ano', '-semestre').first()

    # Mais recentes primeiro + já conta os projetos de cada caderno numa query só
    revistas = (
        Revista.objects
        .select_related('semestre')
        .annotate(num_projetos=Count('projetos_revista'))
        .order_by('-semestre__ano', '-semestre__semestre')
    )

    return render(request, 'coordenador/dashboard_coordenador.html', {
        'revistas': revistas,
        'semestre_atual': semestre_atual,
        'stat_turmas': Turma.objects.filter(semestre=semestre_atual).count(),
        'stat_aprovados': Projeto.objects.filter(turma__semestre=semestre_atual, status_projeto=2).count(),
        'stat_cadernos': revistas.count(),
    })


def logout_view(request):
    logout(request)
    return redirect('login')


@login_required
def criar_turma_view(request):
    if request.user.tipo_usuario != 2:
        return HttpResponseForbidden()

    if request.method == 'POST':
        form = CriacaoTurma(request.POST)
        if form.is_valid():
            turma = form.save(commit=False)
            
            
            turma.responsavel = request.user
            # Semestre mais recente, como nos painéis (first() sem ordem pegava o de menor id)
            semestre_atual = Semestre.objects.order_by('-ano', '-semestre').first()
            if not semestre_atual:
                messages.error(request, "Nenhum semestre cadastrado no sistema.")
                return render(request, 'professor/criar_turma.html', {'form': form})
            
            turma.semestre = semestre_atual
            
            while True:
                codigo = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
                if not Turma.objects.filter(codigo_acesso=codigo).exists():
                    break
            
            turma.codigo_acesso = codigo
            turma.save()
            messages.success(request, f"Turma criada com sucesso! Código de acesso: {codigo}")
            return redirect('dashboard_professor')
    else:
        form = CriacaoTurma()

    return render(request, 'professor/criar_turma.html', {'form': form})


@login_required
def inscrever_em_turma_view(request):
    if request.user.tipo_usuario != 1:
        return HttpResponseForbidden()

    if request.method == 'POST':
        form = InscricaoEmTurma(request.POST)
        if form.is_valid():
            codigo = form.cleaned_data['codigo_acesso']
            try:
                turma = Turma.objects.get(codigo_acesso=codigo)
                
                Inscricao.objects.create(aluno=request.user, turma=turma)
                messages.success(request, f"Inscrição realizada com sucesso na turma: {turma.nome_turma}")
                return redirect('dashboard_aluno')
                
            except Turma.DoesNotExist:
                messages.error(request, "Código de acesso inválido.")
            except IntegrityError:
                messages.error(request, "Você já está inscrito nesta turma.")
    else:
        form = InscricaoEmTurma()

    return render(request, 'aluno/inscricao_turma.html', {'form': form})


@login_required
def relatorio_view(request, inscricao_id):
    inscricao = get_object_or_404(Inscricao, id=inscricao_id, aluno=request.user)

    prog1, _ = Programa.objects.get_or_create(nome="Educação e Sustentabilidade")
    prog2, _ = Programa.objects.get_or_create(nome="Tecnologia e Inovação para o Desenvolvimento Social")
    
    for i in range(1, 18):
        ODS.objects.get_or_create(numero=i, defaults={'nome': f'Objetivo de Desenvolvimento Sustentável {i}'})

    projeto, criado = Projeto.objects.get_or_create(
        aluno=request.user,
        turma=inscricao.turma,
        defaults={
            'titulo_projeto': f"Projeto - {inscricao.turma.nome_turma}",
            'nome_autores': request.user.get_full_name(),
        }
    )

    if criado:
        projeto.programa.add(prog1)

    if request.method == 'POST':
        with transaction.atomic():
            projeto = Projeto.objects.select_for_update().get(pk=projeto.pk)
            if projeto.status_projeto not in [0, 3]:
                messages.error(request, "Este relatório não pode ser editado pois já foi submetido.")
                return redirect('relatorio_projeto', inscricao_id=inscricao.id)

            # Salva mesmo incompleto antes de validar os requisitos para envio.
            form = ProjetoForm(request.POST, instance=projeto, rascunho=True)
            if form.is_valid():
                form.save()
                if request.POST.get('acao') != 'enviar':
                    messages.success(request, "Dados do relatório salvos com sucesso!")
                    return redirect('relatorio_projeto', inscricao_id=inscricao.id)

                form = ProjetoForm(request.POST, instance=projeto)
                if form.is_valid():
                    envia_para_analise(projeto)
                    messages.success(request, "Projeto submetido com sucesso!")
                    return redirect('dashboard_aluno')

                messages.error(
                    request,
                    "Rascunho salvo, mas o resumo ainda não pode ser enviado. Preencha os campos indicados.",
                )
            else:
                messages.error(request, "Erro ao salvar. Verifique os campos (ODS: no máximo 3).")
    else:
        form = ProjetoForm(instance=projeto)

    submissoes = list(projeto.submissoes.all())

    return render(request, "aluno/relatorio.html", {
        "projeto": projeto,
        "form": form,
        "submissao": next(iter(submissoes), None),
        "submissoes": submissoes,
        "editavel": projeto.status_projeto in [0, 3],
        # (id da seção no template, nome mostrado no card de progresso)
        "secoes_progresso": [
            ('identificacao', 'Identificação'),
            ('caracteristicas', 'Características'),
            ('conteudo', 'Conteúdo'),
            ('referencia', 'Referência'),
        ],
    })


def envia_para_analise(projeto):
    """Registra a versão enviada com o projeto bloqueado pela transação do chamador."""
    conteudo_enviado = {
        'titulo_projeto': projeto.titulo_projeto,
        'nome_autores': projeto.nome_autores,
        'objetivos_trabalho': projeto.objetivos_trabalho,
        'metodologia_projeto': projeto.metodologia_projeto,
        'resultados_projeto': projeto.resultados_projeto,
        'justificativa_ods': projeto.justificativa_ods,
        'reflexao_projeto': projeto.reflexao_projeto,
        'referencia_projeto': projeto.referencia_projeto,
        'programas': list(projeto.programa.order_by('nome', 'pk').values_list('nome', flat=True)),
        'ods': [str(ods) for ods in projeto.ods.order_by('numero', 'pk')],
    }
    Submissao.objects.create(projeto=projeto, conteudo_enviado=conteudo_enviado)
    projeto.status_projeto = 1
    projeto.save(update_fields=['status_projeto'])


# A tela de edição envia pelo relatorio_view (acao=enviar). Esta rota continua
# para envios diretos, mas só aceita POST e valida o que já está salvo.
@login_required
@require_POST
@transaction.atomic
def submissao_view(request, projeto_id):
    if request.user.tipo_usuario != 1:
        return HttpResponseForbidden()
    
    projeto = get_object_or_404(Projeto.objects.select_for_update(), id=projeto_id, aluno=request.user)

    if projeto.status_projeto not in [0, 3]:
        messages.error(request, "Este projeto não pode ser submetido no momento.")
        return redirect('dashboard_aluno')

    if not ProjetoForm(ProjetoForm.dados_salvos(projeto), instance=projeto).is_valid():
        messages.error(request, "Complete o resumo antes de enviar: preencha todos os campos e de 1 a 3 ODS.")
        inscricao = Inscricao.objects.filter(aluno=request.user, turma=projeto.turma).first()
        if inscricao:
            return redirect('relatorio_projeto', inscricao_id=inscricao.id)
        return redirect('dashboard_aluno')

    envia_para_analise(projeto)
    messages.success(request, "Projeto submetido com sucesso!")
    return redirect('dashboard_aluno')

@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def painel_turma_view(request, turma_id):
    if request.user.tipo_usuario != 2:
        return HttpResponseForbidden()

    turma = get_object_or_404(
        Turma.objects.select_related('semestre', 'responsavel'),
        id=turma_id,
        responsavel=request.user
    )

    prazo_form = PrazoTurmaForm(
        request.POST if request.method == 'POST' else None,
        instance=turma,
    )
    if request.method == 'POST' and prazo_form.is_valid():
        turma = prazo_form.save(commit=False)
        turma.save(update_fields=['prazo_entrega'])
        messages.success(request, "Prazo de entrega atualizado.")
        return redirect('painel_turma', turma_id=turma.pk)

    submissoes_projeto = Submissao.objects.filter(projeto_id=OuterRef('pk'))
    projetos_submetidos = Projeto.objects.filter(turma=turma).filter(Exists(submissoes_projeto))
    totais = projetos_submetidos.aggregate(
        stat_submetidos=Count('pk'),
        stat_em_analise=Count('pk', filter=Q(status_projeto=1)),
        stat_aprovados=Count('pk', filter=Q(status_projeto=2)),
    )

    situacoes = {'em_analise': 1, 'aprovado': 2, 'rejeitado': 3, 'todos': None}
    situacao = request.GET.get('situacao', 'em_analise')
    if situacao not in situacoes:
        situacao = 'em_analise'
    q = request.GET.get('q', '').strip()

    fila = projetos_submetidos
    if situacoes[situacao] is not None:
        fila = fila.filter(status_projeto=situacoes[situacao])
    if q:
        fila = fila.alias(
            nome_aluno=Concat('aluno__first_name', Value(' '), 'aluno__last_name'),
        ).filter(
            Q(nome_aluno__icontains=q) | Q(aluno__username__icontains=q) | Q(titulo_projeto__icontains=q)
        )

    # A data mais recente da submissão é também a entrada na fila em caso de reenvio.
    ordem = ('data_envio', 'pk') if situacao == 'em_analise' else ('-data_envio', '-pk')
    fila = fila.select_related('aluno').annotate(
        data_envio=Subquery(submissoes_projeto.values('data_submissao')[:1]),
    ).order_by(*ordem)
    pagina_projetos = Paginator(fila, 20).get_page(request.GET.get('pagina'))

    inscricoes = Inscricao.objects.filter(turma=turma)
    alunos_com_envio = set(projetos_submetidos.values_list('aluno_id', flat=True))
    inscricoes_sem_envio = list(
        inscricoes.exclude(aluno_id__in=alunos_com_envio)
        .select_related('aluno')
        .order_by('aluno__first_name', 'aluno__last_name', 'aluno__username')
    )

    return render(request, 'professor/painel_turma.html', {
        'turma': turma,
        'projetos': pagina_projetos.object_list,
        'pagina_projetos': pagina_projetos,
        'situacao': situacao,
        'q': q,
        'prazo_form': prazo_form,
        'prazo_vencido': turma.prazo_vencido(data_local_pepict()),
        'inscricoes_sem_envio': inscricoes_sem_envio,
        'stat_inscritos': inscricoes.count(),
        'stat_sem_envio': len(inscricoes_sem_envio),
        **totais,
    })

@login_required
@transaction.atomic
def projeto_analise_view(request, projeto_id):
    if request.user.tipo_usuario != 2:
        return HttpResponseForbidden()
 
    projetos = Projeto.objects.select_related('aluno', 'turma__responsavel')
    if request.method == 'POST':
        projetos = projetos.select_for_update(of=('self',))
    projeto = get_object_or_404(projetos, id=projeto_id, turma__responsavel=request.user)

    submissoes = projeto.submissoes.all()
    if request.method == 'POST':
        submissao = submissoes.first()
    else:
        submissoes = list(submissoes)
        submissao = next(iter(submissoes), None)
 
    if not submissao:
        messages.error(request, "Este projeto não possui submissões.")
        return redirect('painel_turma', turma_id=projeto.turma.id)
 
    ja_avaliado = submissao.resultado_submissao != 0
    contexto = {
        'projeto': projeto,
        'submissao': submissao,
        'submissoes': submissoes,
        'ja_avaliado': ja_avaliado,
    }

    if request.method == 'POST':
        if request.POST.get('submissao_id') != str(submissao.pk):
            messages.error(request, "Confira a submissão mais recente antes de registrar o parecer.")
            return redirect('projeto_analise', projeto_id=projeto.id)

        if ja_avaliado:
            messages.error(request, "Esta submissão já foi avaliada e não pode ser alterada.")
            return redirect('projeto_analise', projeto_id=projeto.id)
 
        parecer_criterios = None
        if 'parecer_por_criterios' in request.POST:
            parecer_form = ParecerCriteriosForm(request.POST)
            if not parecer_form.is_valid():
                contexto['parecer_form'] = parecer_form
                return render(request, 'professor/projeto_aluno.html', contexto)
            feedback = parecer_form.cleaned_data['feedback']
            decisao = parecer_form.cleaned_data['decisao']
            parecer_criterios = parecer_form.cleaned_data['parecer_criterios']
        else:
            # O formulário de texto livre continua disponível durante a integração da interface.
            feedback = request.POST.get('feedback', '').strip()
            decisao = request.POST.get('decisao')
            if decisao not in ['1', '2']:
                messages.error(request, "Avaliação inválida.")
                return redirect('projeto_analise', projeto_id=projeto.id)

        submissao.feedback = feedback
        submissao.resultado_submissao = int(decisao)
        submissao.data_avaliacao = timezone.now()
        submissao.parecer_criterios = parecer_criterios
        submissao.save(update_fields=[
            'feedback', 'resultado_submissao', 'data_avaliacao', 'parecer_criterios',
        ])
 
        projeto.status_projeto = 2 if decisao == '1' else 3
        projeto.save(update_fields=['status_projeto'])
 
        messages.success(request, "Avaliação registrada com sucesso.")
        return redirect('painel_turma', turma_id=projeto.turma.id)
 
    contexto['parecer_form'] = ParecerCriteriosForm()
    return render(request, 'professor/projeto_aluno.html', contexto)

@login_required
def turmas_coordenador_view(request):
    if request.user.tipo_usuario != 3:
        return HttpResponseForbidden()
 
    # Cada turma já vem com: professor, nº de resumos aprovados e
    # quantos deles estão na revista do próprio semestre
    turmas = (
        Turma.objects
        .select_related('responsavel')
        .annotate(
            num_aprovados=Count('projetos', filter=Q(projetos__status_projeto=2), distinct=True),
            num_na_revista=Count(
                'projetos__revistas',
                filter=Q(projetos__revistas__revista__semestre=F('semestre')),
                distinct=True,
            ),
        )
        .order_by('nome_turma')
    )

    semestres = (
        Semestre.objects
        .select_related('revista')
        .prefetch_related(Prefetch('turmas', queryset=turmas))
        .annotate(
            num_projetos_revista=Count('revista__projetos_revista', distinct=True),
            num_aprovados=Count('turmas__projetos', filter=Q(turmas__projetos__status_projeto=2), distinct=True),
        )
        .order_by('-ano', '-semestre')
    )

    return render(request, 'coordenador/turmas_coordenador.html', {
        'semestres': semestres,
    })
 
 
@login_required
def projetos_aprovados_view(request, turma_id):
    if request.user.tipo_usuario != 3:
        return HttpResponseForbidden()
 
    turma = get_object_or_404(Turma.objects.select_related('semestre', 'responsavel'), id=turma_id)

    # data_envio = data da última submissão (o sistema não guarda a data da aprovação)
    projetos = (
        Projeto.objects
        .filter(turma=turma, status_projeto=2)
        .select_related('aluno')
        .prefetch_related('programa', 'ods')
        .annotate(data_envio=Max('submissoes__data_submissao'))
        .order_by(F('data_envio').desc(nulls_last=True), '-id')
    )

    revista, _ = Revista.objects.get_or_create(
        semestre=turma.semestre,
        defaults={'titulo': f'Revista {turma.semestre}'}
    )

    # Cada interruptor da tela envia um projeto por vez: incluir=1 liga, sem incluir desliga
    if request.method == 'POST':
        projeto = get_object_or_404(Projeto, id=request.POST.get('projeto_id'), turma=turma, status_projeto=2)
        with transaction.atomic():
            revista = get_object_or_404(Revista.objects.select_for_update(), pk=revista.pk)
            if FechamentoRevista.objects.filter(revista=revista).exists():
                messages.error(request, 'A seleção de resumos do caderno fechado está disponível para consulta.')
            elif request.POST.get('incluir') == '1':
                _, criado = ProjetoRevista.objects.get_or_create(revista=revista, projeto=projeto)
                if criado:
                    messages.success(request, f'"{projeto.titulo_projeto}" foi incluído na {revista.titulo}.')
            else:
                removidos, _ = ProjetoRevista.objects.filter(revista=revista, projeto=projeto).delete()
                if removidos:
                    messages.info(request, f'"{projeto.titulo_projeto}" foi retirado da {revista.titulo}.')

        # O botão da tela de leitura volta para ela mesma
        if request.POST.get('voltar') == 'leitura':
            return redirect('projeto_leitura', projeto_id=projeto.id)

        # volta para o mesmo card em vez do topo da página
        return redirect(reverse('projetos_aprovados', args=[turma.id]) + f'#projeto-{projeto.id}')

    fechamento = fechamento_do_caderno(revista)
    if fechamento:
        projetos_na_revista = {resumo['projeto_id'] for resumo in fechamento.resumos}
    else:
        projetos_na_revista = set(
            ProjetoRevista.objects.filter(revista=revista).values_list('projeto_id', flat=True)
        )

    projetos = list(projetos)
    for projeto in projetos:
        projeto.na_revista = projeto.id in projetos_na_revista

    total_incluidos = sum(1 for p in projetos if p.na_revista)

    return render(request, 'coordenador/projetos_aprovados.html', {
        'turma': turma,
        'projetos': projetos,
        'revista': revista,
        'total_incluidos': total_incluidos,
        'total_nao_incluidos': len(projetos) - total_incluidos,
        'caderno_fechado': fechamento is not None,
    })
 
 
@login_required
def projeto_leitura_view(request, projeto_id):
    if request.user.tipo_usuario != 3:
        return HttpResponseForbidden()
 
    # data_envio = data da última submissão (o sistema não guarda a data da aprovação)
    projeto = get_object_or_404(
        Projeto.objects
        .select_related('aluno', 'turma__semestre', 'turma__responsavel')
        .annotate(data_envio=Max('submissoes__data_submissao')),
        id=projeto_id, status_projeto=2,
    )

    # Só consulta: a revista do semestre é criada ao incluir o primeiro resumo
    revista = Revista.objects.filter(semestre=projeto.turma.semestre).first()
    fechamento = fechamento_do_caderno(revista) if revista else None
    if fechamento:
        na_revista = any(resumo['projeto_id'] == projeto.pk for resumo in fechamento.resumos)
    else:
        na_revista = bool(revista) and ProjetoRevista.objects.filter(revista=revista, projeto=projeto).exists()

    return render(request, 'coordenador/projeto_leitura.html', {
        'projeto': projeto,
        'revista': revista,
        'na_revista': na_revista,
        'caderno_fechado': fechamento is not None,
    })


@login_required
def pdf_resumo_view(request, projeto_id):

    if request.user.tipo_usuario == 1:
        projeto = get_object_or_404(Projeto, id=projeto_id, aluno=request.user)
    elif request.user.tipo_usuario == 2:
        projeto = get_object_or_404(Projeto, id=projeto_id, turma__responsavel=request.user)
    elif request.user.tipo_usuario == 3:
        # Coordenador baixa qualquer resumo aprovado (mesma regra da tela de leitura)
        projeto = get_object_or_404(Projeto, id=projeto_id, status_projeto=2)
    else:
        return HttpResponseForbidden()


    # Texto puro: o to_tex escapa tudo para o LaTeX
    dados = {
        'document_type': 'resumo',
        'titulo_resumo': projeto.titulo_projeto,
        'autores': projeto.nome_autores,
        'disciplina': projeto.turma.disciplina,
        'pepict': ', '.join(p.nome for p in projeto.programa.all()),
        'objetivos': projeto.objetivos_trabalho,
        'metodologia': projeto.metodologia_projeto,
        'resultados': projeto.resultados_projeto,
        'ods': ', '.join(str(o) for o in projeto.ods.all()),
        'reflexao': projeto.reflexao_projeto,
        'referencias': projeto.referencia_projeto,
    }

    temporary_directory = tempfile.TemporaryDirectory()
    try:
        pdf_gerado = to_pdf(dados, temporary_directory.name)

        if os.path.exists(pdf_gerado):
            response = TemporaryFileResponse(
                open(pdf_gerado, 'rb'),
                temporary_directory,
                as_attachment=True,
            )
            response['Content-Disposition'] = f'attachment; filename="resumo_{projeto.id}.pdf"'
            return response

        temporary_directory.cleanup()
        messages.error(request, "O arquivo PDF não foi encontrado.")

    except Exception as e:
        temporary_directory.cleanup()
        messages.error(request, f"Erro ao gerar o PDF: {str(e)}")


    # Sem Referer, volta ao painel do próprio perfil (o do aluno daria 403 aos outros)
    return redirect(request.META.get('HTTP_REFERER') or PAINEL_POR_TIPO.get(request.user.tipo_usuario, 'dashboard_aluno'))


def projetos_do_caderno(revista):
    """
    Resumos aprovados incluídos na revista, na ordem do PDF: um capítulo por
    turma, resumos por título. Usado pelo PDF e pela tela do caderno.
    """
    return (
        Projeto.objects
        .filter(revistas__revista=revista, status_projeto=2)
        .select_related('turma')
        .prefetch_related('programa')
        .order_by('turma__disciplina', 'turma__nome_turma', 'turma__id', 'titulo_projeto', 'id')
    )


def gera_capitulos(revista, projetos=None):
    """
    Monta o LaTeX dos capítulos do caderno: um capítulo por turma, uma seção por resumo.
    O texto dos alunos é escapado aqui, porque entra no meio de comandos LaTeX montados
    pelo sistema; o resultado vai pronto para o to_tex (LatexPronto).
    """
    partes = []

    if projetos is None:
        projetos = projetos_do_caderno(revista)

    for turma, resumos_turma in groupby(projetos, key=lambda p: p.turma):

        partes.append(fr"\chapter{{{escapa_latex(turma.disciplina)}}}" + "\n\n")

        for projeto in resumos_turma:

            programas_vinculados = ", ".join([p.nome for p in projeto.programa.all()])

            # Texto do aluno vai escapado para não quebrar (nem injetar comandos no) LaTeX
            secoes = [
                ('Autores', projeto.nome_autores),
                ('Disciplina e Curso', turma.curso),
                ('Programa PEPICT vinculado', programas_vinculados),
                ('Objetivos', projeto.objetivos_trabalho),
                ('Metodologia', projeto.metodologia_projeto),
                ('Resultados e Produtos', projeto.resultados_projeto),
                ('Relação com os ODS', projeto.justificativa_ods),
                ('Reflexão Crítica', projeto.reflexao_projeto),
                ('Referências', projeto.referencia_projeto),
            ]

            partes.append(fr"\newpage" + "\n")
            partes.append(fr"\section{{{escapa_latex(projeto.titulo_projeto)}}}" + "\n")

            for rotulo, texto in secoes:
                partes.append(fr"\noindent" + "\n")
                partes.append(fr"\textbf{{{rotulo}}}" + "\n" + escapa_latex(texto) + "\n\n")
                partes.append(fr"\vspace{{0.7cm}}" + "\n")

    return LatexPronto("".join(partes))

def fechamento_do_caderno(revista):
    return FechamentoRevista.objects.defer('pdf').filter(revista=revista).first()


def compila_caderno(revista, pasta_temporaria, projetos=None):
    # Conteúdo salvo na tela "Caderno de Resumos"; em branco usa o padrão.
    # Texto puro: o to_tex escapa cada campo do jeito certo (linhas, parágrafos...)
    dados = {
        'document_type': 'revista',
        'titulo_revista': revista.titulo,
        'data': revista.data_criacao.strftime('%Y'),
        'introducao': revista.introducao or revista.introducao_padrao(),
        'coordenador_geral': revista.coordenador_geral or revista.coordenador_geral_padrao(),
        'coordenador_editorial': revista.coordenador_editorial,
        'comissao': revista.comissao,
        'revisao': revista.revisao,
        'diagramacao': revista.diagramacao,
        'organizadores': revista.organizadores,
        'capitulos': gera_capitulos(revista, projetos),
    }
    return to_pdf(dados, pasta_temporaria)


@login_required
def gera_revista_view(request, revista_id):
    if request.user.tipo_usuario != 3:
        return HttpResponseForbidden()

    revista = get_object_or_404(Revista.objects.select_related('semestre__coordenador'), pk=revista_id)
    pdf_final = FechamentoRevista.objects.filter(revista=revista).values_list('pdf', flat=True).first()
    if pdf_final is not None:
        return FileResponse(
            BytesIO(pdf_final), as_attachment=True, filename=f'caderno_{revista.pk}.pdf',
            content_type='application/pdf',
        )

    temporary_directory = tempfile.TemporaryDirectory()
    try:
        pdf_gerado = compila_caderno(revista, temporary_directory.name)

        if os.path.exists(pdf_gerado):
            response = TemporaryFileResponse(
                open(pdf_gerado, 'rb'),
                temporary_directory,
                as_attachment=True,
            )
            response['Content-Disposition'] = f'attachment; filename="caderno_{revista.id}.pdf"'
            return response

        temporary_directory.cleanup()
        messages.error(request, "O arquivo PDF não foi encontrado.")

    except Exception as e:
        temporary_directory.cleanup()
        messages.error(request, f"Erro ao gerar o PDF: {str(e)}")

 
    return redirect(request.META.get('HTTP_REFERER', 'dashboard_coordenador'))


@login_required
@require_POST
@transaction.atomic
def fechar_revista_view(request, revista_id):
    if request.user.tipo_usuario != 3:
        return HttpResponseForbidden()

    revistas = Revista.objects.select_related('semestre__coordenador').select_for_update(of=('self',))
    revista = get_object_or_404(revistas, pk=revista_id)
    if FechamentoRevista.objects.filter(revista=revista).exists():
        messages.info(request, 'Este caderno já está fechado.')
        return redirect('caderno', revista_id=revista.pk)

    projetos = list(projetos_do_caderno(revista))
    if not projetos:
        messages.error(request, 'Inclua pelo menos um resumo aprovado para fechar o caderno.')
        return redirect('caderno', revista_id=revista.pk)

    try:
        with tempfile.TemporaryDirectory(prefix='caderno-final-') as pasta:
            caminho_pdf = compila_caderno(revista, pasta, projetos)
            with open(caminho_pdf, 'rb') as arquivo:
                pdf = arquivo.read()
            if not pdf.startswith(b'%PDF-'):
                raise RuntimeError('O arquivo gerado não é um PDF.')
    except (OSError, RuntimeError):
        messages.error(request, 'Não foi possível gerar o PDF final. O caderno está aberto para nova tentativa.')
        return redirect('caderno', revista_id=revista.pk)

    FechamentoRevista.objects.create(
        revista=revista,
        fechado_por=request.user,
        nome_responsavel=request.user.get_full_name() or request.user.username,
        titulo=revista.titulo,
        resumos=[
            {
                'projeto_id': projeto.pk,
                'titulo': projeto.titulo_projeto,
                'autores': projeto.nome_autores,
                'turma': projeto.turma.nome_turma,
                'disciplina': projeto.turma.disciplina,
            }
            for projeto in projetos
        ],
        pdf=pdf,
    )
    messages.success(request, 'Caderno fechado. O PDF final está disponível para download.')
    return redirect('caderno', revista_id=revista.pk)


@login_required
@transaction.atomic
def caderno_view(request, revista_id):
    if request.user.tipo_usuario != 3:
        return HttpResponseForbidden()

    revistas = Revista.objects.select_related('semestre__coordenador')
    if request.method == 'POST':
        revistas = revistas.select_for_update(of=('self',))
    revista = get_object_or_404(revistas, pk=revista_id)
    fechamento = fechamento_do_caderno(revista)

    if request.method == 'POST':
        if fechamento:
            messages.error(request, 'O caderno fechado está disponível para consulta e download.')
            return redirect('caderno', revista_id=revista.pk)
        form = RevistaForm(request.POST, instance=revista)
        if form.is_valid():
            form.save()
            messages.success(request, 'Caderno salvo. O PDF já sai com as alterações.')
            return redirect('caderno', revista_id=revista.id)
    else:
        form = RevistaForm(instance=revista)

    # Mesma lista e ordem do PDF; o template agrupa por turma
    projetos = list(projetos_do_caderno(revista))

    return render(request, 'coordenador/caderno.html', {
        'revista': revista,
        'form': form,
        'projetos': projetos,
        'fechamento': fechamento,
        'caderno_fechado': fechamento is not None,
        'pode_fechar': fechamento is None and bool(projetos),
    })


@login_required
def gerencia_tipo_usuario_view(request):

    if request.user.tipo_usuario != 3:
        return HttpResponseForbidden()

    form = BuscaUsuarioForm(request.GET or None)
    usuarios = Usuario.objects.none()    

    if form.is_valid() and form.cleaned_data.get('username'):
        username_busca = form.cleaned_data.get('username')

        # num_turmas: turmas em que é docente (avisa antes de virar aluno)
        usuarios = (
            Usuario.objects
            .filter(username__icontains=username_busca, tipo_usuario__in=[1, 2])
            .annotate(num_turmas=Count('turmas_responsavel'))
            .order_by('username')
        )

    if request.method == 'POST':
            usuario_id = request.POST.get('usuario_id')
            # Só aluno e professor: um coordenador aqui deixava "menssagem" sem valor (erro 500)
            usuario_foco = get_object_or_404(Usuario, id=usuario_id, tipo_usuario__in=[1, 2])

            if usuario_foco.tipo_usuario == 1:
                usuario_foco.tipo_usuario = 2 
                menssagem = f"O usuário {usuario_foco.username} agora é Professor(a)."
            elif usuario_foco.tipo_usuario == 2:
                usuario_foco.tipo_usuario = 1 
                menssagem = f"O usuário {usuario_foco.username} agora é Aluno(a)."
            
            usuario_foco.save()
            messages.success(request, menssagem)
            
            
            return redirect(f"{request.path}?{urlencode({'username': request.GET.get('username', '')})}")

    return render(request, 'coordenador/gerenciar_usuarios.html', {
        'form': form,
        'usuarios': usuarios
    })


# Páginas do rodapé (Central de ajuda e Privacidade) --------------------------

# Nome da URL do painel de cada perfil (tipo_usuario), usado no "Voltar"
PAINEL_POR_TIPO = {
    1: 'dashboard_aluno',
    2: 'dashboard_professor',
    3: 'dashboard_coordenador',
}


@login_required
def ajuda_view(request):
    return render(request, 'ajuda.html', {
        'url_painel': PAINEL_POR_TIPO.get(request.user.tipo_usuario, 'dashboard_aluno'),
    })


@login_required
def privacidade_view(request):
    return render(request, 'privacidade.html', {
        'url_painel': PAINEL_POR_TIPO.get(request.user.tipo_usuario, 'dashboard_aluno'),
    })


@login_required(login_url='login')
def avaliacao_view(request):
    return render(request, 'avaliacao.html', {
        'url_painel': PAINEL_POR_TIPO.get(request.user.tipo_usuario, 'dashboard_aluno'),
    })
